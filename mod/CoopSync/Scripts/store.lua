-- This game's own values, kept in one file: io/<name>/state.json.
--
-- Until 0.3.27 each value had a small file of its own (the player name, the
-- last address joined, the log language, the host settings, the friend list,
-- a guest's place and progression per host world, the puppets of a hot
-- reload). Each module still reads its old file once, puts what it found here
-- and removes it (store.migrate).
--
-- What stays a file of its own: the lines to and from coopnet (in.log,
-- out.N.log, *.cur, coopnet.*, mods_*), steam_appid.txt (Steam reads it) and
-- the inventories (inv_*, spelare_*), which are large and written apart.
--
-- The sections, by their key in the file:
--   playerName       the name Steam last gave, used until it answers (lobby.lua)
--   formerNames      the names before it: copies of worlds are named after them (lobby.lua)
--   lastJoinAddress  the last address typed for "Join by IP" (lobby.lua)
--   hostSettings     the values this game hosts with (hostset.lua)
--   friends          steamId -> { name, state } (friends.lua)
--   playerColors     the host's: Steam id or name -> colour (colors.lua)
--   playerMarks      how this game shows the other players (marks.lua)
--   guestPositions   host world key -> where this player was as a guest (spot.lua)
--   guestProgression host world key -> own skills etc. as a guest (prog.lua)
--   npcDead          world -> save id -> time: creatures killed in a far zone (npc.lua)
--   worldIds         the host's: slot name -> the world's id, the guests' key (lobby.lua)
--                    and the name of each autosave -> the same
--   copies           a guest's: its copy of a host's world -> that world's id (lobby.lua)
--   copiedFrom       a copy's world id -> its guests' keys in the world it came from (lobby.lua)
--   slotSince        the host's: slot name -> when another world was put into it (lobby.lua)
--   puppets          the other players' puppets, for a hot reload (peers.lua)
--   uplinks          world -> uplink tower -> 2 charged, 3 activated by some player (uplink.lua)
--   worldChat        { on (joined, off until the player asks), filter (for likely scams), muted = { Steam id -> name } } (worldchat.lua)
--   chatView         how the chat looks to this player (chatview.lua)
--   questOpen        world -> mission steps others did that stay open here (questopen.lua)
--
-- Written whole on every change, through a .tmp file: a crash between
-- removing the old file and renaming the new one leaves the .tmp, which is
-- read then.
local json = require("json")

local M = {}

M.FILE = "state.json"
M.VERSION = 1

local dir           -- "ue4ss/Mods/CoopSync/io/<name>/"
local path
local data = {}
local log = require("log")
local writeWhole = require("wholefile")
local writeFailed = false   -- said once until a write goes through

local function readFile(p)
    local f = io.open(p, "rb")
    if not f then return nil end
    local s = f:read("a")
    f:close()
    return s
end

local function load()
    data = {}
    local s, from = readFile(path), path
    -- Empty: a write on a full disk before 0.3.37.
    if not (s and s:find("%S")) then s, from = readFile(path .. ".tmp"), path .. ".tmp" end
    if not (s and s:find("%S")) then return end
    local v, err = json.decode(s)
    if type(v) == "table" then
        data = v
    else
        -- Kept aside, not overwritten: a hand edit that broke it can be fixed.
        log.error("state.json could not be read (%s), starting over", tostring(err))
        os.remove(from .. ".bad")
        os.rename(from, from .. ".bad")
    end
end

local function save()
    if not path then return false end
    data.version = M.VERSION
    local ok, text = pcall(json.encode, data)
    if not ok then
        log.error("state.json could not be written: %s", tostring(text))
        return false
    end
    local done, why = writeWhole(path, text .. "\n")
    if not done and not writeFailed then
        log.error("state.json could not be written, the one before it is kept: %s", tostring(why))
    end
    writeFailed = not done
    return done
end

-- ioName: the game's io folder (main, or the bench's host/guest). Again with
-- the same name it keeps what it has; another name reads that folder's file.
function M.init(ioName, logFn)
    log = log.of(logFn)
    local d = "ue4ss/Mods/CoopSync/io/" .. ioName .. "/"
    if d == dir then return end
    dir, path = d, d .. M.FILE
    load()
end

function M.dir() return dir end

function M.get(key) return data[key] end

function M.set(key, value)
    data[key] = value
    return save()
end

-- One entry of a section that is a map (friends, guestPositions, ...).
function M.getIn(key, sub)
    local t = data[key]
    return type(t) == "table" and t[sub] or nil
end

function M.setIn(key, sub, value)
    local t = data[key]
    if type(t) ~= "table" then t = {} data[key] = t end
    t[sub] = value
    return save()
end

-- A file that has a new name: path `new`, after moving `old` there when only
-- the old one exists (both are paths from the game's folder).
function M.renamed(old, new)
    local f = io.open(new, "r")
    if f then f:close() return new end
    f = io.open(old, "r")
    if f then
        f:close()
        local ok, err = os.rename(old, new)
        if not ok then log.warn("%s could not be renamed to %s: %s", old, new, tostring(err)) return old end
    end
    return new
end

-- A guest's key by the host's player name (lobby.guestNameKey) began with
-- namn_ until 0.3.30: that spelling of a key, nil for every other key.
function M.oldKey(key)
    local rest = type(key) == "string" and key:match("^name_(.*)$")
    return rest and "namn_" .. rest or nil
end

-- An old file of this io folder: its text, or nil. done(text) moves it into
-- this file; the old one is removed only when that was saved.
function M.migrate(name, done)
    if not dir then return false end
    local old = dir .. name
    local s = readFile(old)
    if not s then return false end
    local ok, err = pcall(done, s)
    if not ok then
        log.error("%s could not be moved into state.json: %s", name, tostring(err))
        return false
    end
    if save() then os.remove(old) end
    return true
end

return M
