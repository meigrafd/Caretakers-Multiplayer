-- Host: world changes a guest made in a zone of its own, far from the host,
-- that this game could not make because the area was not loaded here
-- (docs/world-changes-stock-take.md, section 2). Kept per world in a file of
-- their own and made through the game's own functions once the area is loaded
-- here, as npc.lua does with creatures killed far away (npcDead).
--
-- Kinds register how they are made (M.register): props.lua "gone" (an item
-- the guest took), swarms.lua "swed" (an egg sack burst or destroyed). A kind's
-- function returns true when the change was made (or is no longer to be made),
-- false to try again later.
--
-- Why these limits (think-limits-through):
--   MAX 5000: the file is read once per world and written while changes come;
--     5000 entries are about 200 KB of JSON, a few ms to encode. A guest
--     roaming for hours picks up hundreds, not thousands; past MAX the oldest
--     go first (an old change that never found its actor is the likeliest to
--     be one that can never be made, e.g. an item the host took itself).
--   A pass goes through the whole list once every EVERY (10) s at most, the
--     same pace as npcDead; an area that loads stays loaded far longer.
--   It is spread over the ticks: at most PER_TICK entries a tick, and of a
--     kind at most COST[kind] a tick. An id is a table lookup (some us); a
--     path is StaticFindObject (up to 20 ms while the world streams,
--     docs/native-plan.md), so one path a tick at most. A full list of 5000
--     takes 5000 / PER_TICK ticks: well under a minute.
--   SAVE_EVERY 5 s: the whole file is written, so not on every change; a crash
--     loses at most the last 5 s.
local M = {}

M.MAX, M.EVERY, M.SAVE_EVERY, M.PER_TICK = 5000, 10, 5, 100
M.COST = { gone = 100, swed = 1, pwish = 1 }
-- Seconds between two tries of a kind whose miss is dear: a power wish that
-- misses looks up paths, about 8 ms (power.lua NP.wishWait).
M.GAP = { pwish = 2, swed = 1 }

local log = require("log")
local json = require("json")
local handlers = {}
local list, world, dirty, dirtyAt, passAt = nil, nil, false, 0, -100
local queue, qi = nil, 1     -- this pass's keys, and where it is
local count = 0              -- entries in list
local triedAt = {}           -- kind -> last try (M.GAP)
M.isHost = false

local function now() return os.clock() end

local function fileOf(w)
    if not M.isHost then return nil end
    local st = package.loaded.store
    local dir = st and st.dir and st.dir()
    if not dir then return nil end
    return dir .. "pending_" .. tostring(w):gsub("[^%w%-_]", "_") .. ".json"
end

local function currentWorld()
    if not M.isHost then return "guest" end
    local lobby = package.loaded.lobby
    return lobby and lobby.world and lobby.world() or nil
end

-- The list of the current world, read from its file the first time.
local function load()
    local w = currentWorld()
    if not w then return nil end
    if list and world == w then return list end
    list, world, dirty, count = {}, w, false, 0
    local p = fileOf(w)
    local f = p and io.open(p, "rb")
    if f then
        local ok, v = pcall(json.decode, f:read("a"))
        f:close()
        if ok and type(v) == "table" then
            for k, e in pairs(v) do
                if type(e) == "table" and type(e.k) == "string" then list[k] = e count = count + 1 end
            end
        end
    end
    return list
end

local function save()
    if not (list and world) then return end
    local p = fileOf(world)
    if not p then dirty = false return end
    local ok, text = pcall(json.encode, list)
    if not ok then log.error("pending: %s", tostring(text)) return end
    local f = io.open(p .. ".tmp", "wb")
    if not f then return end
    f:write(text)
    f:close()
    os.remove(p)
    os.rename(p .. ".tmp", p)
    dirty = false
end

function M.register(kind, fn) handlers[kind] = fn end

-- Kept for later (host only). data: a string the kind's function gets back.
-- anyGame: kept in a guest's game too, for as long as it runs: a thing of its
-- world that is only not loaded there. Never in a file: a guest's world is made
-- anew from the host's at every join.
function M.add(kind, key, data, anyGame)
    if not M.isHost and not anyGame then return end
    local t = load()
    if not t then return end
    local k = kind .. "|" .. tostring(key)
    if t[k] then
        t[k].d = data
    else
        -- The oldest is looked for only when full: a scan of MAX entries.
        if count >= M.MAX then
            local oldest, oldestK
            for x, e in pairs(t) do
                if not oldest or (e.at or 0) < oldest then oldest, oldestK = e.at or 0, x end
            end
            if oldestK then t[oldestK] = nil count = count - 1 end
        end
        t[k] = { k = kind, key = tostring(key), d = data, at = os.time() }
        count = count + 1
        log.debug("pending: %s %s kept until its area is loaded here", kind, tostring(key))
    end
    if not dirty then dirtyAt = now() end
    dirty = true
end

-- The thing has just come into this world: the next pass starts now.
function M.hurry(kind, key)
    if list and list[kind .. "|" .. tostring(key)] then queue, passAt = nil, -100 end
end

-- Not to be made any more (the change was made another way, or undone).
function M.clear(kind, key)
    local t = list
    local k = kind .. "|" .. tostring(key)
    if t and t[k] then
        t[k] = nil
        count = count - 1
        if not dirty then dirtyAt = now() end
        dirty = true
    end
end

function M.count()
    load()
    return count
end

-- Every tick: a few entries of the pass under way; a new pass every EVERY s.
function M.tick()
    if dirty and now() - dirtyAt >= M.SAVE_EVERY then save() end
    if not M.isHost and not list then return end
    local t = load()
    if not t then return end
    if not queue then
        if now() - passAt < M.EVERY or next(t) == nil then return end
        passAt = now()
        queue, qi = {}, 1
        for k in pairs(t) do queue[#queue + 1] = k end
    end
    local spent, made, done = {}, 0, 0
    while qi <= #queue and done < M.PER_TICK do
        local k = queue[qi]
        local e = t[k]
        if not e then
            qi = qi + 1
        else
            local fn, cap = handlers[e.k], M.COST[e.k] or 10
            if fn and (spent[e.k] or 0) >= cap then break end
            -- A dear kind waits its gap; the pass waits with it, in order.
            if fn and M.GAP[e.k] and now() - (triedAt[e.k] or -100) < M.GAP[e.k] then break end
            if M.GAP[e.k] then triedAt[e.k] = now() end
            qi, done = qi + 1, done + 1
            if fn then
                spent[e.k] = (spent[e.k] or 0) + 1
                local ok, res = pcall(fn, e.key, e.d)
                if not ok then
                    log.error("pending %s %s: %s", e.k, e.key, tostring(res))
                elseif res then
                    t[k] = nil
                    count = count - 1
                    made = made + 1
                end
            end
        end
    end
    if qi > #queue then queue = nil end
    if made > 0 then
        log("pending: %d change(s) from far zones made now that their area is loaded", made)
        if not dirty then dirtyAt = now() end
        dirty = true
    end
end

-- A new world (or none): what is unsaved goes to its file first.
function M.reset()
    if dirty then save() end
    list, world, dirty, passAt, queue, count, triedAt = nil, nil, false, -100, nil, 0, {}
end

return M
