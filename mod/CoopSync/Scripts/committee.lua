-- The committees at the space terminal, for everyone (user 2026-12-19: what one
-- player changes there must reach all, whoever does it). Each game keeps them
-- in its own player state (PlayerState.PlayerGameProgress): CommitteeData (a
-- committee formed, its seats, its packages on the way and what it received),
-- CommitteeHeldRewards (what waits for a committee to be formed) and HumanGrow
-- (the humans grown and delivered, who take the seats). Everything that changes
-- them ends there, whether the terminal, a rocket or a quest did it: so the
-- values are watched, not the buttons (read in the game's program, 2026-12-19).
-- The DLL compares them in memory each tick and turns them into the game's own
-- text and back (native.text): a field a later update adds goes along.
-- Sent is one entry: a committee's name with the fields that changed, a held
-- reward, a human by its UniqueID. The host's word is the last: it answers a
-- guest's change with the entry as it is then, to everyone, so two changes
-- that cross end the same in every game. A newcomer, whose world is the host's
-- save, asks once for what came after it.
-- The committee chosen at a terminal's console is the console's own (commsel);
-- what lies in its container goes with the other containers (boxes.lua).
local M = {}

local CFG = {
    ROOT = "PlayerGameProgress.",
    ASK_EVERY = 5,      -- s between a guest's questions until the host has answered
    TAG = 7300,         -- first tag of native.text.watch
    CONSOLE_FN = "/Game/Blueprints/Rocket/BP_Committee_Concole.BP_Committee_Concole_C:OnCommitteeChanged",
    HOOK_EVERY = 10,    -- s between tries to hook it: the class loads with the first console
}
M.CFG = CFG

local log = require("log")
local net, lobby, localPC

-- kind -> where it is kept; key: the field that names an entry of a list (nil:
-- a map, named by its key).
local KINDS = {
    { id = "c", prop = "CommitteeData" },
    { id = "r", prop = "CommitteeHeldRewards" },
    { id = "h", prop = "HumanGrow", key = "UniqueID" },
}
local BY_ID = {}
for i, k in ipairs(KINDS) do k.tag = CFG.TAG + i BY_ID[k.id] = k end

local known = {}        -- kind's id -> { order = { key, ... }, e = { key -> text } } as last read here
local hold              -- .ps: the player state watched, nil once the game freed it
local state             -- the same, for the time of one tick or message
local asked, askAt, off = false, -100, false
local hookedAt          -- the address OnCommitteeChanged was hooked at (kept over worlds)
local hookTry, hookDone = -100, false
local chosen = {}       -- a console's name -> the committee set there on another player's word

local function valid(o) return o ~= nil and o:IsValid() end
local function native() return package.loaded.native or require("native") end
local function text() return native().text end

-- The game's text form: "(a,b,...)", whose parts may hold commas of their own in
-- parentheses or quotes. -> { part, ... }; nil for anything else.
function M.parts(s)
    if type(s) ~= "string" or s:sub(1, 1) ~= "(" or s:sub(-1) ~= ")" then return s == "" and {} or nil end
    local out, depth, from, i, n, quoted = {}, 0, 2, 2, #s - 1, false
    while i <= n do
        local c = s:sub(i, i)
        if quoted then
            if c == "\\" then i = i + 1 elseif c == '"' then quoted = false end
        elseif c == '"' then quoted = true
        elseif c == "(" then depth = depth + 1
        elseif c == ")" then depth = depth - 1
        elseif c == "," and depth == 0 then
            out[#out + 1] = s:sub(from, i - 1)
            from = i + 1
        end
        i = i + 1
    end
    if quoted or depth ~= 0 then return nil end
    if from <= n then out[#out + 1] = s:sub(from, n) end
    return out
end

-- A struct's text -> { field -> text }, { field, ... } in order.
function M.fields(s)
    local ps = M.parts(s)
    if not ps then return nil end
    local f, order = {}, {}
    for _, p in ipairs(ps) do
        local k, v = p:match("^%s*([%w_]+)=(.*)$")
        if not k then return nil end
        f[k], order[#order + 1] = v, k
    end
    return f, order
end
local function struct(f, order)
    local out = {}
    for _, k in ipairs(order) do out[#out + 1] = k .. "=" .. f[k] end
    return "(" .. table.concat(out, ",") .. ")"
end

local function bare(s) return (s:match('^%s*"(.*)"%s*$') or s:match("^%s*(.-)%s*$")) end

-- The whole value of a kind -> its entries.
local function entries(kind, whole)
    local ps = M.parts(whole)
    if not ps then return nil, "not a list: " .. tostring(whole):sub(1, 60) end
    local got = { order = {}, e = {} }
    for _, p in ipairs(ps) do
        local key, value
        if kind.key then
            local f = M.fields(p)
            key, value = f and f[kind.key] and bare(f[kind.key]), p
        else
            local kv = M.parts(p)
            if kv and #kv == 2 then key, value = bare(kv[1]), kv[2]:match("^%s*(.*)$") end
        end
        if not key or key == "" then return nil, "an entry without a name: " .. p:sub(1, 60) end
        if not got.e[key] then got.order[#got.order + 1] = key end
        got.e[key] = value
    end
    return got
end
M.entries = function(id, whole) return entries(BY_ID[id], whole) end

local function whole(kind, got)
    local out = {}
    for _, key in ipairs(got.order) do
        if got.e[key] then out[#out + 1] = kind.key and got.e[key] or string.format('("%s", %s)', key, got.e[key]) end
    end
    return #out > 0 and "(" .. table.concat(out, ",") .. ")" or "()"
end

-- The game's text in one field of a message: no separator, no line end.
local function esc(x)
    return (x:gsub("[%%|\r\n]", function(c) return string.format("%%%02X", c:byte()) end))
end
local function unesc(x)
    return (x:gsub("%%(%x%x)", function(h) return string.char(tonumber(h, 16)) end))
end

local function fail(what, why)
    off = true
    log.error("committee: %s: %s; not shared in this world any more", what, tostring(why))
end

local function read(kind)
    local s, why = text().get(state, CFG.ROOT .. kind.prop)
    if not s then return nil, why end
    return entries(kind, s)
end

-- Of a committee only the fields that changed: two players who change different
-- things of one at the same moment both keep theirs.
local function changedFields(was, now)
    local a, b, order = was and M.fields(was), M.fields(now)
    if not (a and b) then return now end
    local out = {}
    for _, k in ipairs(order) do if a[k] ~= b[k] then out[#out + 1] = k end end
    return struct(b, out)
end
local function withFields(was, part)
    local a, orderA = M.fields(was or "()")
    local b, orderB = M.fields(part)
    if not (a and b) then return part end
    for _, k in ipairs(orderB) do
        if a[k] == nil then orderA[#orderA + 1] = k end
        a[k] = b[k]
    end
    return struct(a, orderA)
end

-- What differs here from what was last read goes to the others.
local function look(kind)
    local got, why = read(kind)
    if not got then return fail("reading " .. kind.prop, why) end
    local was = known[kind.id]
    known[kind.id] = got
    if not was then return end
    for _, key in ipairs(got.order) do
        local v = got.e[key]
        if v ~= was.e[key] then
            local part = kind.id == "c" and changedFields(was.e[key], v) or v
            log("committee: %s %s changed here, sent (%d bytes)", kind.prop, key, #part)
            net.send("comm", kind.id, esc(key), esc(part))
        end
    end
    for _, key in ipairs(was.order) do
        if was.e[key] and not got.e[key] then
            log("committee: %s %s gone here, sent", kind.prop, key)
            net.send("comm", kind.id, esc(key))
        end
    end
end

-- The screens and quests of this game are told as the game tells them.
local function tell(fn)
    local ok, err = pcall(function() state[fn]:Broadcast(state) end)
    if not ok then log.debug("committee: %s not told: %s", fn, tostring(err)) end
end

-- An entry made what another game has. value nil: gone there.
local function put(kind, key, value)
    local got, why = read(kind)
    if not got then return nil, why end
    if value and kind.id == "c" then value = withFields(got.e[key], value) end
    if got.e[key] == value then return "already so" end
    local ok
    if kind.id == "c" then
        if value then ok, why = text().call(state, "AddOrUpdateCommitteeData", key, value)
        else ok, why = text().call(state, "RemoveCommitteeData", key) end
    elseif kind.id == "r" and value then
        ok, why = text().call(state, "SetCommitteeHeldRewards", key, value)
    else
        if value and not got.e[key] then got.order[#got.order + 1] = key end
        got.e[key] = value
        ok, why = text().set(state, CFG.ROOT .. kind.prop, whole(kind, got))
        if ok and kind.id == "h" then tell("PlayerHumanSimulationChanged") end
    end
    if not ok then return nil, why end
    -- Read back: the game may write it otherwise, and that is no change made here.
    text().changed(kind.tag)
    known[kind.id] = read(kind) or known[kind.id]
    return value and "set here" or "removed here"
end

local function sendEntry(to, kind, key)
    local v = known[kind.id] and known[kind.id].e[key]
    if to then net.sendTo(to, "comm", kind.id, esc(key), v and esc(v) or nil)
    else net.send("comm", kind.id, esc(key), v and esc(v) or nil) end
end

-- Changes made here first: what comes from another game is put on top of them.
local function lookAll()
    for _, kind in ipairs(KINDS) do
        if off then return end
        local changed = text().changed(kind.tag)
        if changed == nil then state, hold = nil, nil return end
        if changed then look(kind) end
    end
end

local function ready()
    if off then return false end
    state = hold and hold.ps
    if valid(state) then return true end
    state, hold = nil, nil
    if not text() then
        off = true
        log.warn("committee: not shared without the DLL")
        return false
    end
    local pc = localPC()
    local ps = valid(pc) and pc.PlayerState
    if not valid(ps) then return false end
    for _, kind in ipairs(KINDS) do
        local ok, why = text().watch(ps, CFG.ROOT .. kind.prop, kind.tag)
        if not ok then fail("watching " .. kind.prop, why) return false end
    end
    hold = native().heldFields("ps")({ ps = ps })
    state, known = ps, {}
    for _, kind in ipairs(KINDS) do
        look(kind)
        if off then return false end
    end
    log.debug("committee: watched through the DLL (%d committees, %d held rewards, %d humans)",
        #known.c.order, #known.r.order, #known.h.order)
    return true
end

-- The console of this game had its committee chosen or cleared.
local function heard(console)
    local id = require("boxes").idOfActor(console)
    if not id then return end
    local name = console.ActiveCommittee:ToString()
    if chosen[id] == name then return end
    chosen[id] = nil
    local title = text().get(console, "ActiveCommitteeText") or ""
    log("committee: %s chosen at console %s, sent", name, id)
    net.send("commsel", id, esc(name), esc(title))
end

local function hook(t)
    if hookDone or t - hookTry < CFG.HOOK_EVERY then return end
    hookTry = t
    if not native().hooks() then hookDone = true return end
    local f = StaticFindObject(CFG.CONSOLE_FN)
    if not valid(f) then return end
    local addr = f:GetAddress()
    if hookedAt ~= addr and not native().onCall(CFG.CONSOLE_FN, heard) then return end
    hookedAt, hookDone = addr, true
    log.debug("committee: the console's choice is heard through the DLL")
end

local function choose(id, name, title)
    local console = require("boxes").actorOf(id)
    -- Not loaded with this player: the world's save of the host has it.
    if not console then return "not here" end
    if console.ActiveCommittee:ToString() == name then return "already so" end
    chosen[id] = name
    local ok, why = text().set(console, "ActiveCommittee", name)
    if ok then ok, why = text().set(console, "ActiveCommitteeText", title) end
    if not ok then return "not taken: " .. tostring(why) end
    console:OnCommitteeChanged(false)
    return "set here"
end

function M.tick(t)
    if off then return end
    local role = lobby.role()
    if role ~= "host" and role ~= "guest" then return end
    if not ready() then return end
    hook(t)
    lookAll()
    if role == "guest" and not asked and t - askAt >= CFG.ASK_EVERY then
        askAt = t
        net.sendHost("commask")
    end
end

function M.handle(msg)
    local what = msg[1]
    if what ~= "comm" and what ~= "commask" and what ~= "commall" and what ~= "commsel" then return false end
    if off or not ready() then return true end
    if what == "commsel" then
        local id, name = msg[3], unesc(msg[4] or "")
        if not id or id == "" or name == "" then return true end
        local ok, res = pcall(choose, id, name, unesc(msg[5] or ""))
        if not ok then log.error("committee: console %s: %s", id, tostring(res)) return true end
        log("committee: %s chosen at console %s by player %s, %s", name, id, tostring(msg.from or "?"), res)
        return true
    end
    lookAll()
    if off or not state then return true end
    local host = lobby.role() == "host"
    if what == "commask" then
        if not (host and msg.from) then return true end
        local n = 0
        for _, kind in ipairs(KINDS) do
            local keys = {}
            for i, key in ipairs(known[kind.id].order) do keys[i] = esc(key):gsub(";", "%%3B") end
            net.sendTo(msg.from, "commall", kind.id, table.concat(keys, ";"))
            for _, key in ipairs(known[kind.id].order) do sendEntry(msg.from, kind, key) n = n + 1 end
        end
        log("committee: %d entries sent to player %s, who asked", n, tostring(msg.from))
        return true
    end
    local kind = BY_ID[msg[3] or ""]
    if not kind then return true end
    if what == "commall" then
        -- What the host has of this kind: the rest is gone there.
        if host or msg.from ~= 1 then return true end
        asked = true
        local has = {}
        for k in (msg[4] or ""):gmatch("[^;]+") do has[unesc(k)] = true end
        for _, key in ipairs({ table.unpack(known[kind.id].order) }) do
            if not has[key] then
                local ok, why = put(kind, key, nil)
                if not ok then return fail("removing " .. key, why) or true end
                log("committee: %s %s is not at the host, %s", kind.prop, key, ok)
            end
        end
        return true
    end
    local key = msg[4] and unesc(msg[4])
    if not key or key == "" then return true end
    local value = msg[5] and msg[5] ~= "" and unesc(msg[5]) or nil
    local ok, why = put(kind, key, value)
    if not ok then
        -- One entry this game does not take (another language, another game
        -- version) is no reason to stop sharing the rest.
        log.error("committee: %s %s from player %s: %s", kind.prop, key, tostring(msg.from or "?"), tostring(why))
        return true
    end
    log("committee: %s %s from player %s, %s", kind.prop, key, tostring(msg.from or "?"), ok)
    if host and msg.from then sendEntry(nil, kind, key) end
    return true
end

function M.init(netModule, lobbyModule, logFn, localPCFn)
    net, lobby, log, localPC = netModule, lobbyModule, log.of(logFn), localPCFn
end

function M.reset()
    local t = text()
    if t then for _, kind in ipairs(KINDS) do t.drop(kind.tag) end end
    known, state, hold, asked, askAt, off = {}, nil, nil, false, -100, false
    hookTry, hookDone, chosen = -100, false, {}
end

return M
