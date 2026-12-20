-- The world's own logic: which of it runs in one game only.
-- Places in the world carry small logic blocks (read in the game's program
-- 2026-12-18): an event handler (LogicEvent_*: a door changed, a switch, a
-- module's state, something touched or broke an actor, an interaction) checks
-- its conditions and runs its actions (LogicAction_*: lock or unlock a door,
-- destroy an actor, lights, physics, data layers, spawners, quests, items).
-- They lie in 58 of the world's map cells. Every game runs them for itself.
-- Where the event comes from something the mod carries (a door, a switch, a
-- module's state) every game runs the action; where it comes from what only
-- one game saw (a touch, a hit, an interaction) the action runs there alone,
-- and its result (a door unlocked, a barrier gone) is not carried by anything.
-- Which of the two a place is cannot be read from the program: the blocks
-- are wired in the maps. So this only listens, for the reports: every
-- action calls LogicActionBase_C:Execute first (all 21 kinds), heard through
-- the DLL (native.onCall). A game tells the others which action ran; a game
-- that is told and whose own copy did not run within WINDOW s either way
-- writes that down, with whether the action is loaded here at all. Nothing
-- is set in any game (CFG.APPLY, as with uplink.lua): which kinds may be run
-- again for the others is decided from a session's log, not guessed.
-- WINDOW: the same event reaches another game with the door or switch that
-- caused it, in well under a second; the action's own delay is the same in
-- both. 10 s leaves room for a hitch and is short against a player walking
-- to the place and causing it again.
-- SEND_GAP and LINES: a touch event can fire many times a second; the same
-- action is told once a SEND_GAP and written LINES times a world, the counts
-- at the end are complete either way.
local M = {}

local CFG = {
    FN = "/Game/Blueprints/Logic/Actions/LogicActionBase.LogicActionBase_C:Execute",
    HOOK_EVERY = 10,
    WINDOW = 10,
    SEND_GAP = 1,
    LINES = 200,
    KEY_MAX = 300,
    APPLY = false,
}
M.CFG = CFG

local log = require("log")
local net, lobby
local hookedAt, hookDone, hookTry = nil, false, -100
local now = 0
local ran = {}          -- key -> when it last ran here
local said = {}         -- key -> when it was last sent
local waiting = {}      -- key -> { from, at, class }: told, not run here yet
local lines = 0
local count = { here = {}, both = {}, there = {}, away = {} }

local function valid(o) return o ~= nil and o:IsValid() end
local function native() return package.loaded.native or require("native") end
local function okKey(k) return type(k) == "string" and k ~= "" and #k <= CFG.KEY_MAX and not k:find("[|%c]") end
local function short(key) return key:match("([^%.:]+)$") or key end
local function add(t, cls) t[cls] = (t[cls] or 0) + 1 end

local function line(fmt, ...)
    lines = lines + 1
    if lines <= CFG.LINES then log(fmt, ...) end
end

-- An action ran here (the DLL's event, on the next tick).
local function heard(a)
    if not valid(a) then return end
    local key = a:GetFullName():match("%S+%s+(%S+)")
    local cls = a:GetClass():GetFName():ToString()
    if not okKey(key) then return end
    ran[key] = now
    local w = waiting[key]
    if w then
        waiting[key] = nil
        add(count.both, cls)
        log.debug("world logic: %s %s ran here too, after player %s", cls, short(key), tostring(w.from))
    else
        add(count.here, cls)
    end
    local role = lobby.role()
    if role ~= "host" and role ~= "guest" then return end
    if said[key] and now - said[key] < CFG.SEND_GAP then return end
    said[key] = now
    net.send("wlogic", key, cls)
    log.debug("world logic: %s %s ran here, told", cls, short(key))
end

local function hook(t)
    if hookDone or t - hookTry < CFG.HOOK_EVERY then return end
    hookTry = t
    local n = native()
    if not n.hooks() then hookDone = true return end
    local f = StaticFindObject(CFG.FN)
    if not valid(f) then return end
    local addr = f:GetAddress()
    if hookedAt == addr or n.onCall(CFG.FN, heard) then
        hookedAt, hookDone = addr, true
        log.debug("world logic: every action is heard through the DLL")
    end
end

function M.tick(t)
    now = t
    local role = lobby.role()
    if role ~= "host" and role ~= "guest" then return end
    hook(t)
    for key, w in pairs(waiting) do
        if t - w.at > CFG.WINDOW then
            waiting[key] = nil
            local ok, here = pcall(function() return valid(StaticFindObject(key)) end)
            if ok and here then
                add(count.there, w.class)
                line("world logic: %s %s ran at player %s and not here (it is loaded here)", w.class, short(key), tostring(w.from))
            else
                add(count.away, w.class)
                log.debug("world logic: %s %s ran at player %s, not loaded here", w.class, short(key), tostring(w.from))
            end
        end
    end
end

function M.handle(msg)
    if msg[1] ~= "wlogic" then return false end
    local key, cls = msg[3], msg[4]
    if not okKey(key) or type(cls) ~= "string" or not cls:match("^[%w_]+$") or #cls > 80 then return true end
    if ran[key] and now - ran[key] <= CFG.WINDOW then
        add(count.both, cls)
        return true
    end
    if not waiting[key] then waiting[key] = { from = msg.from, at = now, class = cls } end
    return true
end

function M.init(netModule, lobbyModule, logFn)
    net, lobby, log = netModule, lobbyModule, log.of(logFn)
end

local function sum(t)
    local names = {}
    for cls in pairs(t) do names[#names + 1] = cls end
    table.sort(names)
    for i, cls in ipairs(names) do names[i] = cls .. " " .. t[cls] end
    return #names > 0 and table.concat(names, ", ") or "-"
end

function M.reset()
    if next(count.here) or next(count.both) or next(count.there) or next(count.away) then
        log("world logic in this world: ran here: %s | here and at another player: %s | at another player only, loaded here: %s | at another player, not loaded here: %s",
            sum(count.here), sum(count.both), sum(count.there), sum(count.away))
    end
    hookDone, hookTry, now, lines = false, -100, 0, 0
    ran, said, waiting = {}, {}, {}
    count = { here = {}, both = {}, there = {}, away = {} }
end

return M
