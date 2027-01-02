-- World chat: everyone who plays with this mod and has joined can write to
-- each other, whatever game they are in (user 2026-12-31). coopnet keeps the
-- room (a Steam lobby, coopnet/worldchat.py); here is whether the player wants
-- it, what state it is in, who is muted. chat.lua draws it and types.
--
-- Off until the player joins: on the chat line's World tab or on the Settings
-- page, both the same switch. Works playing alone too (main.lua hands the lines
-- over before it asks for a role).
--
-- What is written, by whom and their Steam ids are never logged: a bug report
-- brings the log along.
--
--   steam|<seq>|world|join, |leave, |say|<nonce>|<text>            to coopnet
--   steam|<seq>|world|mute|<steamid>,<steamid>,...  all the muted, to coopnet:
--       it drops theirs before its limits, or they would use those up
--   steam|<seq>|world|filter|<strict/normal/off>     for likely scams, to coopnet
--   steam|<seq>|world|forgive|<steamid>     undoes a mute for spam; without an id all
--   steam|<seq>|world|muted                 asks who is muted for spam
--   steam|0|world|state|<off/joining/on/failed/nosteam>|<members>  from it
--   steam|0|world|msg|<steamid>|<name>|<text>    another player's message;
--       "|folded" behind it: a likely scam, shown after a click
--   steam|0|world|muted|<steamid>|<name>|<seconds>|<1/0>   coopnet muted someone
--       for spam (0 s: until the game ends); 1: the player is told
--   steam|0|world|sent|<nonce>|<1/0>             what became of an own one;
--       "|link", "|repeat" or "|rate" behind a 0: why it was not sent
-- Text and names packed as chat.lua packs them. What is spam coopnet decides
-- (coopnet/guard.py), for the world chat only.
local store = require("store")
local log = require("log")
local M = {}

M.CFG = {
    REPEAT = 30,        -- s between two "join": coopnet may have started anew
    SILENT = 75,        -- s without a word on the state: it is not known any more
    ANSWER = 15,        -- s in which coopnet says what became of a message
    WINDOW = 10, FROM_ONE = 20, FROM_ALL = 40,  -- messages taken in WINDOW s
}
-- The Settings page's rules (mpwindow.lua keeper, as marks.lua).
M.DEFAULTS = { worldchat = false, scamfilter = "normal" }
local FILTERS = { "strict", "normal", "off" }
local SECTION = "worldChat"
local STATES = { off = true, joining = true, on = true, failed = true, nosteam = true }

local net
local on, muted = false, {}         -- muted: Steam id -> name
local filter = M.DEFAULTS.scamfilter
local filterSaid = false            -- coopnet was told of another: "normal" is news too
local spam = {}                     -- muted by coopnet for spam: Steam id -> os.clock when that ends
local spamAsked = false             -- coopnet outlives a reload of the mod, and with it its mutes
local state, members = "off", 0
local joinAt, heardAt = nil, 0      -- os.clock of the last "join", of the last state
local pending, nonce = {}, 0        -- nonce -> { text, at }
local muteSaid = false              -- coopnet was told of someone muted: an empty list is news too
local heard, heardAll = {}, {}      -- Steam id -> times of its messages; everyone's
-- Set by chat.lua: a message came (id, name, text, folded); an own one went out
-- (nonce) or failed (nonce, text, known, why); someone was muted for spam (id,
-- name, until the game ends); the player left; everyone was unmuted.
M.onMessage, M.onSent, M.onFailed, M.onSpam, M.onLeft, M.onUnmuted = nil, nil, nil, nil, nil, nil

local function save()
    local t = { on = on, filter = filter, muted = {} }
    for id, name in pairs(muted) do t.muted[id] = name end
    store.set(SECTION, t)
end

function M.ready() return net ~= nil end

function M.get(key) if key == "scamfilter" then return filter end return on end
function M.steps(key) return key == "scamfilter" and FILTERS or { true, false } end
function M.takes(key, v)
    if key == "worldchat" then return type(v) == "boolean" end
    for _, f in ipairs(FILTERS) do if key == "scamfilter" and v == f then return true end end
    return false
end

-- What the player sees: "off", "joining", "on", "failed" or "nosteam".
function M.state() return on and (state == "off" and "joining" or state) or "off" end
function M.members() return M.state() == "on" and members or 0 end

local function sayMuted()
    local ids = {}
    for id in pairs(muted) do ids[#ids + 1] = id end
    if #ids == 0 and not muteSaid then return end
    muteSaid = true
    table.sort(ids)
    net.send("steam", "world", "mute", table.concat(ids, ","))
end

local function sayFilter()
    if filter == M.DEFAULTS.scamfilter and not filterSaid then return end
    filterSaid = true
    net.send("steam", "world", "filter", filter)
end

local function join()
    joinAt = os.clock()
    net.send("steam", "world", "join")
    sayFilter()
    sayMuted()
    if not spamAsked then
        spamAsked = true
        net.send("steam", "world", "muted")
    end
end

function M.set(want)
    want = want and true or false
    if not net or want == on then return false end
    on, state, members = want, "off", 0
    save()
    log("world chat: %s", on and "joined by the player" or "left by the player")
    if on then
        heardAt = os.clock()
        join()
    else
        joinAt, pending, heard, heardAll = nil, {}, {}, {}
        net.send("steam", "world", "leave")
        if M.onLeft then M.onLeft() end
    end
    return true
end

local function setFilter(v)
    if not net or v == filter then return false end
    filter = v
    save()
    if on then sayFilter() end
    return true
end

-- The window's Apply; the keys that changed.
function M.setMany(values)
    local changed = {}
    local f, v = values.scamfilter, values.worldchat
    if M.takes("scamfilter", f) and setFilter(f) then changed[#changed + 1] = "scamfilter" end
    if M.takes("worldchat", v) and M.set(v) then changed[#changed + 1] = "worldchat" end
    return changed
end

function M.isMuted(id) return id ~= nil and muted[id] ~= nil end
function M.setMuted(id, name, off)
    muted[id] = off and (name or "") or nil
    save()
    if on then sayMuted() end
    if not off then M.forgive(id) end
end
-- A mute for spam undone. coopnet keeps those also while the player is out of the room.
function M.forgive(id)
    if spam[id] == nil then return end
    spam[id] = nil
    net.send("steam", "world", "forgive", id)
end
-- Those the player muted and those muted for spam.
function M.mutedCount()
    local n, t = 0, os.clock()
    for _ in pairs(muted) do n = n + 1 end
    for id, till in pairs(spam) do
        if t >= till then spam[id] = nil elseif not muted[id] then n = n + 1 end
    end
    return n
end
function M.unmuteAll()
    local n = M.mutedCount()
    local mine, theirs = next(muted) ~= nil, next(spam) ~= nil
    muted, spam = {}, {}
    if n > 0 then
        if mine then save() end
        if mine and on then sayMuted() end
        if theirs then net.send("steam", "world", "forgive") end
        if M.onUnmuted then M.onUnmuted() end
    end
    return n
end

-- An own message on its way; its number. coopnet says what became of it.
function M.say(text)
    nonce = nonce + 1
    pending[nonce] = { text = text, at = os.clock() }
    net.send("steam", "world", "say", nonce, require("chat").pack(text))
    return nonce
end

-- known: coopnet said so; else no word came at all. why: "link", "repeat" or
-- "rate", when the others' games would have hidden it.
local function failed(n, known, why)
    local p = pending[n]
    pending[n] = nil
    if p and M.onFailed then M.onFailed(n, p.text, known, why) end
end

-- Those of the last WINDOW s; whether one more fits, noted by the caller.
local function room(times, most, t)
    for i = #times, 1, -1 do if t - times[i] >= M.CFG.WINDOW then table.remove(times, i) end end
    return #times < most
end

local function isId(id) return id and #id <= 20 and id:find("^%d+$") ~= nil end

local function take(id, name, text, folded)
    if not (isId(id) and name and text) or M.isMuted(id) then return end
    local t = os.clock()
    local own = heard[id] or {}
    if not (room(own, M.CFG.FROM_ONE, t) and room(heardAll, M.CFG.FROM_ALL, t)) then return end
    own[#own + 1], heardAll[#heardAll + 1] = t, t
    heard[id] = own
    local chat = require("chat")
    if M.onMessage then M.onMessage(id, chat.unpack(name), chat.unpack(text), folded) end
end

local function takeSpam(id, name, seconds, tell)
    seconds = tonumber(seconds)
    if not (isId(id) and name and seconds and seconds >= 0) then return end
    spam[id] = seconds > 0 and os.clock() + seconds or math.huge
    if tell and M.onSpam then M.onSpam(id, require("chat").unpack(name), seconds == 0) end
end

function M.handle(msg)
    if msg[1] ~= "steam" or msg.from then return false end
    -- coopnet has started anew and emptied its inbox: asked again at once.
    if msg[3] == "me" then joinAt = nil end
    if msg[3] ~= "world" then return false end
    local what = msg[4]
    if what == "state" and STATES[msg[5]] then
        local was = state
        state, members, heardAt = msg[5], tonumber(msg[6]) or 0, os.clock()
        if state ~= was then log.debug("world chat: %s", state) end
        -- A "leave" that got lost: still in the room.
        if not on and (state == "on" or state == "joining") then net.send("steam", "world", "leave") end
    elseif what == "msg" and on then
        take(msg[5], msg[6], msg[7], msg[8] == "folded")
    elseif what == "muted" and on then
        takeSpam(msg[5], msg[6], msg[7], msg[8] == "1")
    elseif what == "sent" then
        local n = tonumber(msg[5])
        if n and msg[6] == "1" then
            pending[n] = nil
            if M.onSent then M.onSent(n) end
        elseif n then
            failed(n, true, msg[7])
        end
    end
    return true
end

-- Every tick, also on the title screen and playing alone.
function M.tick()
    if not net then return end
    local t = os.clock()
    if on then
        if not joinAt or t - joinAt >= M.CFG.REPEAT then join() end
        if state ~= "off" and t - heardAt >= M.CFG.SILENT then state, members = "off", 0 end
    end
    for n, p in pairs(pending) do
        if t - p.at >= M.CFG.ANSWER then
            failed(n, false)
            break       -- the table changed: the next one next tick
        end
    end
    -- Who has been quiet is forgotten: the table grows with everyone who wrote.
    for id, times in pairs(heard) do
        if t - (times[#times] or 0) >= M.CFG.WINDOW then heard[id] = nil end
    end
end

function M.init(netModule, logFn)
    net, log = netModule, log.of(logFn)
    local t = store.get(SECTION)
    t = type(t) == "table" and t or {}
    on, muted, spam, spamAsked = t.on == true, {}, {}, false
    filter = M.takes("scamfilter", t.filter) and t.filter or M.DEFAULTS.scamfilter
    for id, name in pairs(type(t.muted) == "table" and t.muted or {}) do
        if type(id) == "string" and type(name) == "string" then muted[id] = name end
    end
    state, members, joinAt, pending, heard, heardAll = "off", 0, nil, {}, {}, {}
end

return M
