-- The basketball hoop's score. Each game counted only the throws of its own
-- player (user 2026-12-15: after one hit each it should have said 1:1 and the
-- longest throw for both). The hoop (BP_BasketBall_Hoop_C) holds HomeScore and
-- GuestScore and hands them to the boards itself (UpdateScoreboards); a board
-- (BP_ScoreBoard_C) holds the longest throw (ThrowDistance, shown by
-- UpdateDistance). Both are polled; a change made here is sent as the value it
-- has now, and a game that gets one sets the same fields and lets the game's
-- own function show them. AddScoreboardsResource/AddResources, the reward for
-- a hit, are never called: it stays with the one who threw.
--
--   hoop|<path>|s,<home>,<guest>    a hoop's score
--   hoop|<path>|d,<distance>        a board's longest throw
--
-- "hoop" is a kind of net.lua's shared object store: the last word counts in
-- every game, and a player who joins gets it. A hoop not loaded here takes
-- it when it comes.
local M = {}

local CFG = {
    CHECK = 0.25,   -- s between two looks: two numbers per hoop
    LIST = 5,       -- s between two lists without the DLL's
    -- s after a hit another player sent in which the same step here is the
    -- copy of that ball going through this game's hoop: the copy runs up to
    -- 0.25 s behind the thrower's ball, the top and bottom trigger are passed
    -- within a fraction of a second, and the next throw needs the ball back.
    ECHO = 1.5,
}
M.CFG = CFG
local HOOP, BOARD = "BP_BasketBall_Hoop_C", "BP_ScoreBoard_C"

local log = require("log")
local native = require("native")
local net
local things = {}           -- path -> { a = actor, board = bool, now = text }
-- th.a is a hold (native.hold): a hoop or board of a cell streamed out is
-- freed, and IsValid on it then is an access violation past every pcall.
local thingEntry = native.heldFields("a")
local shared = {}           -- path -> the value every game has (text), once one was said
local heard = {}            -- path -> { at, home, guest }: steps of the last hit another player sent
local versions, lastList, lastCheck = {}, -100, -100

local function now() return os.clock() end

-- As in doors.lua: a level instance's number differs from game to game.
local function pathOf(a)
    local p = a:GetFullName():match("%S+%s+(%S+)")
    return p and (p:gsub("_LevelInstance_%d+%.", "_LevelInstance_#."))
end

local function read(th)
    if th.board then return string.format("d,%.2f", th.a.ThrowDistance) end
    return string.format("s,%d,%d", th.a.HomeScore, th.a.GuestScore)
end

local function score(text)
    local h, g = tostring(text):match("^s,(%-?%d+),(%-?%d+)$")
    return tonumber(h), tonumber(g)
end

-- The value put into the hoop or board and shown.
local function put(th, text)
    if th.board then
        local d = tonumber(text:match("^d,(.+)$"))
        if not d then return false end
        th.a.ThrowDistance = d
        th.a:UpdateDistance()
    else
        local h, g = score(text)
        if not h then return false end
        th.a.HomeScore, th.a.GuestScore = h, g
        th.a:UpdateScoreboards()
    end
    th.now = read(th)
    return true
end

local function short(path) return path:match("[^%.]+$") or path end

local function list(t)
    -- Neither the DLL's lists nor the class here yet: a list costs a walk
    -- over every object, so seldom.
    if not (native.liveOn and versions[1] and versions[2]) and t - lastList < CFG.LIST then return end
    local seen, changed = {}, false
    local all = {}
    for i, cls in ipairs({ HOOP, BOARD }) do
        local objs, v = {}, nil
        if native.known(cls) then objs, v = native.all(cls, native.LIVE_BANNED) end
        all[i] = objs
        if v == nil or v ~= versions[i] then changed = true end
        versions[i] = v
    end
    lastList = t
    if not changed then return end
    for i, objs in ipairs(all) do
        for _, a in ipairs(objs) do
            pcall(function()
                if not a:IsValid() then return end
                local path = pathOf(a)
                if not path or path:find("Default__", 1, true) then return end
                seen[path] = true
                local th = things[path]
                local had = th and th.a
                if had and had:GetAddress() == a:GetAddress() then return end
                th = thingEntry({ a = a, board = i == 2 })
                -- As it loads is no change by a player: the save's value, the
                -- same in every game, or what was said since.
                th.now = read(th)
                things[path] = th
                if shared[path] and shared[path] ~= th.now then
                    log.debug("hoop: %s came, set to %s (was %s)", short(path), shared[path], th.now)
                    put(th, shared[path])
                end
            end)
        end
    end
    for path in pairs(things) do if not seen[path] then things[path] = nil end end
end

-- The same step up as the one just heard, right after it: that ball's copy.
local function isEcho(path, was, is, t)
    local e = heard[path]
    if not e then return false end
    if t - e.at > CFG.ECHO then heard[path] = nil return false end
    local h0, g0 = score(was)
    local h1, g1 = score(is)
    if not (h0 and h1) or h1 - h0 ~= e.home or g1 - g0 ~= e.guest then return false end
    heard[path] = nil       -- one ball, one copy
    return true
end

local function look(path, th, t)
    if not th.a then things[path] = nil return end
    local v = read(th)
    if v == th.now then return end
    if not th.board and isEcho(path, th.now, v, t) then
        log.debug("hoop: %s counted another player's ball again (%s), back to %s", short(path), v, th.now)
        put(th, th.now)
        return
    end
    log("hoop: %s %s -> %s here, sent", short(path), th.now, v)
    th.now, shared[path] = v, v
    net.send("hoop", path, v)
end

function M.init(netModule, logFn)
    net, log = netModule, log.of(logFn)
end

function M.tick()
    local t = now()
    if t - lastCheck < CFG.CHECK then return end
    lastCheck = t
    list(t)
    for path, th in pairs(things) do
        local ok, err = pcall(look, path, th, t)
        if not ok then
            things[path], versions = nil, {}
            log.error("hoop error %s: %s", short(path), tostring(err))
        end
    end
end

function M.handle(msg)
    if msg[1] ~= "hoop" then return false end
    local path = msg[3]
    local v = msg[4]
    if not (path and v and (score(v) or tonumber(v:match("^d,(.+)$") or ""))) then return true end
    local t = now()
    shared[path] = v
    local th = things[path]
    if not (th and th.a) then return true end
    local ok, err = pcall(function()
        -- Scored here since the last look: the newer word is the one that
        -- came (net.lua let it through); this one's own hit is added to it
        -- by the look below only if it is not that ball's copy.
        local own = read(th)
        local h0, g0 = score(th.now)
        local h1, g1 = score(v)
        if h0 and h1 and (h1 > h0 or g1 > g0) then heard[path] = { at = t, home = h1 - h0, guest = g1 - g0 } end
        local mineH, mineG = 0, 0
        if not th.board and own ~= th.now and not isEcho(path, th.now, own, t) then
            local h, g = score(own)
            if h and h >= h0 and g >= g0 then mineH, mineG = h - h0, g - g0 end
        end
        put(th, v)
        if mineH + mineG > 0 then
            local both = string.format("s,%d,%d", h1 + mineH, g1 + mineG)
            put(th, both)
            shared[path] = both
            net.send("hoop", path, both)
        end
    end)
    if ok then log("hoop: %s is %s (player %s)", short(path), shared[path], tostring(msg.from))
    else log.error("hoop error %s: %s", short(path), tostring(err)) end
    return true
end

-- gameev.lua: the game's own call for what this module looks at was heard.
function M.soon() lastCheck = -100 end

function M.reset()
    things, shared, heard, versions = {}, {}, {}, {}
    lastList, lastCheck = -100, -100
end

return M
