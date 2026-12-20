-- Things the game itself says were destroyed for good.
-- The game tells its player state of every lasting thing that is destroyed
-- (VoyagePlayerState:OnPersistentActorDestroyed(Actor), read in its class
-- list 2026-12-18; the companion and the scatter system are told the same
-- way). Unlike an actor's end that says "destroyed, not unloaded" with the
-- game's own word, for every lasting thing at once and without a watch on
-- each. The DLL hands the thing over as class and path (native.onCallArg):
-- it is gone when Lua hears of it.
-- For now this only writes down what it hears, one line a thing, and how
-- many of which class when the world is left. When the game says it (also
-- for a thing that is only unloaded? for cables, placed things, crates?) is
-- not known before a session's log shows it; no module acts on it until then.
local M = {}

local CFG = {
    FN = "/Script/Voyage.VoyagePlayerState:OnPersistentActorDestroyed",
    HOOK_EVERY = 10,    -- s between tries until the DLL's hooks are there
    -- Lines per world: a session destroys ores, crates and enemies by the
    -- hundred, the classes are what the first lines are for; the count per
    -- class at the end is complete either way.
    LINES = 150,
}
M.CFG = CFG

local log = require("log")
local hookedAt
local done, tryAt = false, -100
local count, lines = {}, 0
local subs = {}

-- fn(class, path, address) for every destroyed thing (for a module that
-- will act on it; none does yet).
function M.on(fn) subs[#subs + 1] = fn end

local function heard(_, addr, cls, path)
    if cls == "" then return end
    count[cls] = (count[cls] or 0) + 1
    lines = lines + 1
    if lines <= CFG.LINES then
        log("gone: the game says %s was destroyed (%s)", path:match("[^.:]+$") or path, cls)
    end
    for _, fn in ipairs(subs) do
        local ok, err = pcall(fn, cls, path, addr)
        if not ok then log.error("gone: a handler failed: %s", tostring(err)) end
    end
end

function M.tick(t)
    if done or t - tryAt < CFG.HOOK_EVERY then return end
    tryAt = t
    local native = package.loaded.native or require("native")
    if not native.hooks() or type(native.onCallArg) ~= "function" then done = true return end
    local f = StaticFindObject(CFG.FN)
    if not (f and f:IsValid()) then return end
    local addr = f:GetAddress()
    if hookedAt == addr or native.onCallArg(CFG.FN, heard) then
        hookedAt, done = addr, true
        log.debug("gone: destroyed things are heard through the DLL")
    else
        done = true     -- refused: said by native.lua, not asked again in this world
    end
end

function M.reset()
    local out = {}
    for cls, n in pairs(count) do out[#out + 1] = cls .. " " .. n end
    table.sort(out)
    if #out > 0 then log("gone: destroyed in this world: %s", table.concat(out, ", ")) end
    done, tryAt, count, lines = false, -100, {}, 0
end

function M.init(logFn) log = log.of(logFn) end

return M
