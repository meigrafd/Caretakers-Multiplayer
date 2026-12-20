-- Mission steps another player did that the game keeps open in this player's
-- mission list. A step one player completes is completed in every game
-- (quests.lua, questtask), but the game's CompleteTask does nothing to a step
-- that is run by the mission's own logic: it stays open here. It still
-- counts: once every step is done by one player or another the mission is
-- completed for everyone. What the player sees, though, is an open step,
-- and a mission whose next steps only come after it stays where it is in
-- this game. Players took an open step for one each of them has to do
-- (user 2026-12-18).
-- Which steps these are is not listed anywhere: it is found out when it
-- happens. quests.lua completes the step here and looks whether the game
-- took it; if not, it is noted here with who did it. The player gets a short
-- note in the world, and the Multiplayer window lists every such step of
-- this world, also the ones of missions finished since, to read again.
-- Kept in state.json ("questOpen": world -> list) so it is still there after
-- a restart; a world's list is the missions of one world, a few dozen lines
-- at most, and is not cut.
-- Not noted at once: a step the mission's logic reads from the world (a bay
-- already unlocked) is completed by every game for itself, a little later
-- than at the player whose message came first. A mission the host began was
-- still starting at the guests when its first three steps came; their own
-- games completed the same steps 6 s later, and by then each guest had three
-- notes "done by <host>" in its list that were never true (report
-- 20261218-215834). A step is noted when it is still open GRACE s after the
-- other player's word: five times what was seen, and a note that comes half
-- a minute late loses nothing.
-- A step this player did as well is kept in the file but not listed: "done
-- by X and by you" is nothing a player has to know.
local M = {}
M.GRACE = 30

local log = require("log")
local store, lobby, notice
local list, listKey     -- this world's entries (oldest first) and the key they are kept under
local pending = {}      -- "quest#idx" -> { quest, idx, from, title, task, at }: told, not noted yet
local now, seq = 0, 0

local function worldKey()
    if lobby.role() == "guest" then return lobby.guestKey() end
    return lobby.worldId()
end

local function load()
    local k = worldKey()
    if not k then return nil end
    if listKey ~= k then
        listKey = k
        list = store.getIn("questOpen", k) or {}
    end
    return list
end

local function save() store.setIn("questOpen", listKey, list) end

local function find(l, quest, idx)
    for _, e in ipairs(l) do
        if e.quest == quest and e.idx == idx then return e end
    end
end

-- quests.lua: the step idx of quest, done by the player in slot `from`, is
-- still open in this game. title and task are the game's own texts for the
-- mission and the step (nil when they could not be read).
function M.note(quest, idx, from, title, task)
    local l = load()
    if not l then return end
    local key = quest .. "#" .. idx
    if find(l, quest, idx) or pending[key] then return end
    seq = seq + 1
    pending[key] = { quest = quest, idx = idx, from = from, title = title, task = task, at = now, world = listKey, n = seq }
end

-- On the mod tick: what is still open GRACE s after it was told is noted.
function M.tick(t)
    now = t
    local due = {}
    for key, p in pairs(pending) do
        if t - p.at >= M.GRACE or t < p.at then
            pending[key] = nil
            due[#due + 1] = p
        end
    end
    -- In the order they were told: the list is shown newest first.
    table.sort(due, function(a, b) return a.n < b.n end)
    for _, p in ipairs(due) do
        do
            local l = load()
            if l and listKey == p.world and not find(l, p.quest, p.idx) then
                local by = lobby.nameOf(p.from) or ("player " .. tostring(p.from))
                l[#l + 1] = { quest = p.quest, idx = p.idx, by = by, at = os.time(), title = p.title, task = p.task }
                save()
                log("quest %s: step %d done by %s stays open in this game's list, noted", p.quest, p.idx, by)
                notice.questStep(by)
            end
        end
    end
end

-- quests.lua: the step got done in this game after all (the player did it
-- too): no longer open.
function M.closed(quest, idx)
    pending[quest .. "#" .. idx] = nil
    local l = load()
    local e = l and find(l, quest, idx)
    if not e or e.state then return end
    e.state = "own"
    save()
end

-- quests.lua: the mission is completed here.
function M.finished(quest)
    for key, p in pairs(pending) do
        if p.quest == quest then pending[key] = nil end
    end
    local l = load()
    if not l then return end
    local any = false
    for _, e in ipairs(l) do
        if e.quest == quest and not e.state then e.state, any = "done", true end
    end
    if any then save() end
end

-- The Multiplayer window: newest first. state nil = open, "done" = the
-- mission is finished. One done here too ("own") is not listed.
function M.entries()
    local l = load() or {}
    local out = {}
    for i = #l, 1, -1 do
        if l[i].state ~= "own" then out[#out + 1] = l[i] end
    end
    return out
end

function M.openCount()
    local n = 0
    for _, e in ipairs(load() or {}) do
        if not e.state then n = n + 1 end
    end
    return n
end

function M.init(storeModule, lobbyModule, noticeModule, logFn)
    store, lobby, notice, log = storeModule, lobbyModule, noticeModule, log.of(logFn)
end

function M.reset() list, listKey, pending = nil, nil, {} end

return M
