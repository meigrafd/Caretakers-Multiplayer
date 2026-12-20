-- The icons a player places on the map, for everyone (user 2026-12-18: a
-- marker set or removed on the map must be set or removed for the others
-- too, both ways).
-- The game keeps them in one list per game: VoyageMapIconSubsystem.Icons,
-- each an icon id and a place on the map (FVoyagePlacedMapIcon: IconId,
-- Location), with AddIcon(IconId, Location), RemoveIcon(Index) and
-- ClearIcons. Names and parameters are from the game's class list (the four
-- functions are in the current game, script_objects_dump 2026-12-18; the
-- parameters from UE4SS' header dump, which is older). Not tried in a running
-- game yet: every call into the game is guarded, and the first one that
-- fails switches this off for the world and says so.
-- Each game sends what changed in its own list (mapicon + / -), the others
-- do the same to theirs. A guest asks the host for its whole list once it is
-- in the world (mapask -> mapicons) and makes its own list the same.
-- The map calls AddIcon from its own code, past everything the DLL hears, so
-- the list is looked at: its length once a second (one read), all of it when
-- the length changed, when the map was clicked (heard through the DLL,
-- OnBackgroundImageMouseDown) and every 10 s for what both missed. Only in a
-- session; alone nothing is read.
-- The waypoint set by holding the mouse on the map is another thing (a
-- virtual locator) and is not shared here.
local M = {}

local CFG = {
    CLASS = "VoyageMapIconSubsystem",
    CLICK_FN = "/Script/Voyage.VoyageMinimapWidget:OnBackgroundImageMouseDown",
    COUNT_EVERY = 1,    -- s between reads of the list's length
    FULL_EVERY = 10,    -- s between reads of the whole list with nothing heard
    HOOK_EVERY = 10,
    NEAR = 1.0,         -- map units: the same place (places go over the wire with one decimal)
    ASK_EVERY = 5,      -- s until a guest asks the host again while unanswered
}
M.CFG = CFG

local log = require("log")
local net, lobby
local known             -- the list as last read or made here: { { id, x, y }, ... }; nil: not read in this world
local off = false       -- a call into the game failed in this world
local countAt, fullAt, soon = -100, -100, false
local hookedAt, hookDone, hookTry = nil, false, -100
local asked, askAt = false, -100

local function valid(o) return o ~= nil and o:IsValid() end

local function sub()
    local native = package.loaded.native or require("native")
    local s = native.first(CFG.CLASS)
    return valid(s) and s or nil
end

local function fail(what, err)
    off = true
    log.error("map icons: %s failed, not shared in this world any more (%s)", what, tostring(err))
end

local function read(s)
    local out = {}
    s.Icons:ForEach(function(_, v)
        local e = v:get()
        local loc = e.Location
        out[#out + 1] = { e.IconId:ToString(), loc.X, loc.Y }
    end)
    return out
end

local function same(a, id, x, y)
    return a[1] == id and math.abs(a[2] - x) <= CFG.NEAR and math.abs(a[3] - y) <= CFG.NEAR
end

local function find(list, id, x, y)
    for i, a in ipairs(list) do
        if same(a, id, x, y) then return i end
    end
    return nil
end

local function okId(id) return type(id) == "string" and id ~= "" and not id:find("[|,:%c]") end

-- What changed between the list as known and as it is now, sent.
local function diff(now)
    local left = {}
    for i, a in ipairs(known) do left[i] = a end
    for _, a in ipairs(now) do
        local i = find(left, a[1], a[2], a[3])
        if i then table.remove(left, i)
        elseif okId(a[1]) then
            log("map icon: %s set here at %.0f, %.0f, sent", a[1], a[2], a[3])
            net.send("mapicon", "+", a[1], string.format("%.1f", a[2]), string.format("%.1f", a[3]))
        end
    end
    for _, a in ipairs(left) do
        if okId(a[1]) then
            log("map icon: %s removed here at %.0f, %.0f, sent", a[1], a[2], a[3])
            net.send("mapicon", "-", a[1], string.format("%.1f", a[2]), string.format("%.1f", a[3]))
        end
    end
end

local function look(s)
    local ok, now = pcall(read, s)
    if not ok then return fail("reading the list", now) end
    if known then diff(now) end
    known = now
end

local function add(s, id, x, y)
    s:AddIcon(FName(id), { X = x, Y = y })
end

-- Another player's change, done to the list here. The list is read anew
-- after it, so the look that follows finds nothing to send back.
local function apply(s, op, id, x, y)
    local now = read(s)
    local i = find(now, id, x, y)
    if op == "+" then
        if i then return "already here" end
        add(s, id, x, y)
    else
        if not i then return "not here" end
        s:RemoveIcon(i - 1)
    end
    known = read(s)
    return op == "+" and "set here" or "removed here"
end

local function pack(list)
    local parts = {}
    for _, a in ipairs(list) do
        if okId(a[1]) then parts[#parts + 1] = string.format("%s:%.1f:%.1f", a[1], a[2], a[3]) end
    end
    return #parts > 0 and table.concat(parts, ",") or "-"
end

-- The host's whole list: this game's list made the same.
local function takeAll(s, text)
    local want = {}
    if text ~= "-" then
        for id, x, y in text:gmatch("([^,:]+):([^,:]+):([^,:]+)") do
            x, y = tonumber(x), tonumber(y)
            if okId(id) and x and y then want[#want + 1] = { id, x, y } end
        end
    end
    local now, added, removed = read(s), 0, 0
    for i = #now, 1, -1 do
        local a = now[i]
        local j = find(want, a[1], a[2], a[3])
        if j then table.remove(want, j)
        else
            s:RemoveIcon(i - 1)
            removed = removed + 1
        end
    end
    for _, a in ipairs(want) do
        add(s, a[1], a[2], a[3])
        added = added + 1
    end
    known = read(s)
    return added, removed
end

function M.tick(t)
    if off then return end
    local role = lobby.role()
    if role ~= "host" and role ~= "guest" then return end
    if not hookDone and t - hookTry >= CFG.HOOK_EVERY then
        hookTry = t
        local native = package.loaded.native or require("native")
        if not native.hooks() then hookDone = true
        else
            local f = StaticFindObject(CFG.CLICK_FN)
            if valid(f) then
                local addr = f:GetAddress()
                if hookedAt == addr or native.onCall(CFG.CLICK_FN, function() soon = true end) then
                    hookedAt, hookDone = addr, true
                    log.debug("map icons: a click on the map is heard through the DLL")
                end
            end
        end
    end
    if not soon and t - countAt < CFG.COUNT_EVERY then return end
    countAt = t
    local s = sub()
    if not s then return end
    if role == "guest" and not asked and t - askAt >= CFG.ASK_EVERY then
        askAt = t
        net.sendHost("mapask")
    end
    local full = soon or known == nil or t - fullAt >= CFG.FULL_EVERY
    if not full then
        local ok, n = pcall(function() return s.Icons:GetArrayNum() end)
        if not ok then return fail("reading the list's length", n) end
        full = n ~= #known
    end
    if full then
        soon, fullAt = false, t
        look(s)
    end
end

function M.handle(msg)
    local kind = msg[1]
    if kind ~= "mapicon" and kind ~= "mapask" and kind ~= "mapicons" then return false end
    if off then return true end
    local s = sub()
    if kind == "mapask" then
        if lobby.role() ~= "host" or not msg.from or not s then return true end
        local ok, list = pcall(read, s)
        if not ok then fail("reading the list", list) return true end
        net.sendTo(msg.from, "mapicons", pack(list))
        log("map icons: %d sent to player %s, who asked", #list, tostring(msg.from))
        return true
    end
    if kind == "mapicons" then
        if lobby.role() ~= "guest" or msg.from ~= 1 or not s or type(msg[3]) ~= "string" then return true end
        local ok, added, removed = pcall(takeAll, s, msg[3])
        if not ok then fail("taking the host's list", added) return true end
        asked = true
        log("map icons: the host's list taken, %d set and %d removed here", added, removed)
        return true
    end
    local op, id, x, y = msg[3], msg[4], tonumber(msg[5]), tonumber(msg[6])
    if not ((op == "+" or op == "-") and okId(id) and x and y and s) then return true end
    local ok, res = pcall(apply, s, op, id, x, y)
    if not ok then fail(op == "+" and "setting an icon" or "removing an icon", res) return true end
    log("map icon: %s %s at %.0f, %.0f by player %s: %s", id, op == "+" and "set" or "removed", x, y, tostring(msg.from or "?"), res)
    return true
end

function M.init(netModule, lobbyModule, logFn)
    net, lobby, log = netModule, lobbyModule, log.of(logFn)
end

function M.reset()
    known, off, countAt, fullAt, soon = nil, false, -100, -100, false
    hookDone, hookTry, asked, askAt = false, -100, false, -100
end

return M
