-- Bug reports. coopnet copies, cleans, packs and posts the logs (report.py);
-- this sends the request and keeps the state the menus show. During a session
-- other games are asked to send their own logs under the same id: a guest
-- asks the host, the host asks every guest.
local M = {}
local T = require("text")
local net = require("net")
local MAX_PLAYERS = require("maxplayers")
local lobby = require("lobby")
local hostlost = require("hostlost")
local okRelease, RELEASE = pcall(require, "release")

local log = require("log")
local state, detail = "", ""
local sentAt = 0
-- The report the menu filed here. coopnet's answers name their report, and
-- one asked for by another player must not show in this player's menu.
local ownId
-- coopnet answers sent or failed; none means coopnet is not running.
local ANSWER_WAIT = 90
-- coopnet does not hold back reports asked for by another player (its 60 s
-- between reports is for the own ones), and each is an upload of up to 10 MB:
-- two per sender in this time (a report and its retry), by slot. A little under the 60 s the sender's
-- own coopnet keeps, so its next report is not turned away here.
local PEER_GAP = 45
local askedAt = {}
local leaveHooked = false
local disabled = false
M.pendingCrash = false   -- the last run crashed and its report is not sent
M.pendingLast = false    -- the last run's logs are kept and not sent
M.inWorld = false        -- a world was played this run: "now" holds its logs

function M.init(logFn)
    log = log.of(logFn)
    -- The slot goes to the next player that joins.
    if not leaveHooked and M.peers and M.peers.onLeave then
        leaveHooked = true
        M.peers.onLeave(function(slot) askedAt[slot] = nil end)
    end
end

local function clean(s) return ((s or ""):gsub("[|\r\n,]", " ")) end

-- How many other players are in the session and reachable. A guest counts
-- the roster while the host is heard; the host has the roster from coopnet
-- (hostlost.since() is 0 there with a guest in it).
local function othersConnected()
    if lobby.role() == nil or hostlost.since() >= 15 then return 0 end
    return lobby.guestCount()
end

-- What the report adds besides the logs: short fields for the header, a picture
-- of the game when it is sent, and what this player did in the last 30 s. Most
-- reports needed a question back about these (user 2026-12-02).
local headerFns, stateFns = {}, {}
local notes, NOTE_SECONDS, NOTE_MAX = {}, 30, 100

function M.addHeader(fn) headerFns[#headerFns + 1] = fn end
function M.addState(name, fn) stateFns[#stateFns + 1] = { name, fn } end

function M.note(text)
    notes[#notes + 1] = { os.time(), text }
    if #notes > NOTE_MAX then table.remove(notes, 1) end
end

local function extraHeader()
    local out = {}
    for _, fn in ipairs(headerFns) do
        local ok, s = pcall(fn)
        if ok and s and s ~= "" then out[#out + 1] = (tostring(s):gsub("[|\r\n]", " ")) end
    end
    return #out > 0 and (" " .. table.concat(out, " ")) or ""
end

local function logPicture()
    log("state at report:")
    for _, s in ipairs(stateFns) do
        local ok, v = pcall(s[2])
        log("  %s: %s", s[1], ok and tostring(v) or ("error: " .. tostring(v)))
    end
    local t, any = os.time(), false
    log("last %d s:", NOTE_SECONDS)
    for _, n in ipairs(notes) do
        if t - n[1] <= NOTE_SECONDS then
            log("  -%d s %s", t - n[1], n[2])
            any = true
        end
    end
    if not any then log("  (nothing changed)") end
end

-- The own name and everyone's in the session, for coopnet to clean out of the logs.
local function sessionNames()
    local names = { clean(lobby.playerName) }
    for id = 1, MAX_PLAYERS do
        local p = id ~= net.me and lobby.players[id]
        if p and p.name and p.name ~= "" then names[#names + 1] = clean(p.name) end
    end
    return table.concat(names, ",")
end

-- quiet: asked for by another player. Nothing the menu shows changes then.
local function sendAs(id, which, text, quiet)
    if disabled then
        if not quiet then state = "disabled" end
        return
    end
    if which ~= "last" then pcall(logPicture) end
    local others = othersConnected()
    -- The role token names the upload (report-<id>-<role>.zip): with the slot,
    -- several guests' uploads of one report can be told apart.
    local role = lobby.role() or "menu"
    if role == "guest" and net.me then role = role .. net.me end
    local header = string.format("version=%s role=%s link=%s peer=%s players=%d/%d slot=%s", okRelease and RELEASE or lobby.VERSION,
        role, lobby.hostMode or "-", others > 0 and "connected" or "not connected",
        lobby.role() and others + 1 or 0, net.max or lobby.MAX_PLAYERS, tostring(net.me or "-"))
        .. (which ~= "last" and extraHeader() or "")
    net.send("report", "send", id, which, sessionNames(), header, clean(text))
    if not quiet then
        ownId = id
        state, detail, sentAt = "sending", "", os.time()
    end
    log("bug report %s (%s) requested", id, which)
end

-- At the title screen the logs of a world played this run are still being
-- written ("now"); "last" is the run before, kept by coopnet when it ended.
function M.which() return M.inWorld and "now" or "last" end

function M.send(which, text)
    local id = os.date("%Y%m%d-%H%M%S") .. string.format("-%04x", math.random(0, 0xffff))
    sendAs(id, which, text)
    if which == "now" and othersConnected() > 0 and not disabled then
        -- A guest asks the host only: the host's logs hold the session, and
        -- seven games uploading for every report is too much. The host asks
        -- all its guests.
        if lobby.role() == "guest" then
            net.sendHost("bugreport", id, clean(text))
        else
            net.send("bugreport", id, clean(text))
        end
    end
end

function M.dismiss()
    net.send("report", "dismiss")
    M.pendingCrash, M.pendingLast = false, false
end

-- Where hello, welcome and pname carry a player's name; the host's roster
-- carries everyone's (a guest never sees another guest's hello). coopnet keeps
-- every name of the session to clean a "last" report sent after they left, so
-- each name is told once.
local NAME_FIELD = { hello = 5, welcome = 5, pname = 3 }
local namesSeen, namesCount, namesOwn = {}, 0, nil
local NAMES_MAX = 64     -- a player sending ever new names does not fill coopnet's list

local function noteName(name)
    name = clean(name)
    local own = clean(lobby.playerName)
    if own ~= namesOwn then namesOwn, namesSeen, namesCount = own, {}, 0 end
    if name == "" or namesSeen[name] or namesCount >= NAMES_MAX then return end
    namesSeen[name], namesCount = true, namesCount + 1
    net.send("report", "names", own .. "," .. name)
end

function M.handle(msg)
    local kind = msg[1]
    local f = NAME_FIELD[kind]
    if f and (msg[f] or "") ~= "" then
        noteName(msg[f])
        return false
    end
    if kind == "roster" then
        -- msg[3..]: slot, epoch, name for everyone (lobby.lua); only looked at here.
        if msg.from == net.HOST then
            for i = 3, #msg - 2, 3 do
                local name = msg[i + 2]
                if tonumber(msg[i]) ~= net.me and name ~= "-" then noteName(name) end
            end
        end
        return false
    end
    if kind == "steam" and msg[3] == "me" and not msg.from then
        -- coopnet has started over and knows no names: they are told again
        -- as they come by (pname, roster).
        namesSeen, namesCount = {}, 0
        return false
    end
    if kind == "bugreport" then
        -- Since guests' lines are passed on, "it arrived" no longer says who
        -- asked: a guest answers the host only, the host anyone in its session.
        local from = msg.from
        local role = lobby.role()
        if not from or not role or (msg[3] or "") == "" then return true end
        if role == "guest" and from ~= net.HOST then return true end
        if role == "host" and not lobby.players[from] then return true end
        local now = os.time()
        -- The last two are kept: a report whose own upload failed is filed
        -- again at once under a new id, and that retry must get our logs
        -- too. Only a third within the gap is turned away.
        local at = askedAt[from]
        if at and at[1] and now - at[1] < PEER_GAP then
            log.warn("bug report %s from player %d denied: too soon", tostring(msg[3]), from)
            return true
        end
        askedAt[from] = { at and at[2], now }
        local who = string.format("(from %s, player %d) ", clean(lobby.nameOf(from) or "?"), from)
        sendAs(msg[3], "peer", who .. (msg[4] or ""), true)
        return true
    end
    if kind ~= "report" then return false end
    -- Only the own coopnet says these (net.lua drops them from other players).
    if msg.from then return true end
    local what = msg[3]
    -- sent and failed name their report (msg[4]); one sent for another player
    -- changes neither the menu's state nor the waiting last-run report.
    local mine = (msg[4] or "") == "" or msg[4] == ownId
    if what == "sent" then
        if mine then
            state = "sent"
            M.pendingCrash, M.pendingLast = false, false
        end
    elseif what == "failed" then
        if mine then state, detail = "failed", msg[5] or "" end
        log.error("bug report failed: %s", msg[5] or "")
    elseif what == "disabled" then
        disabled = true
    elseif what == "enabled" then
        -- A guest without a webhook, now in the session of a host that keeps
        -- the reports (coopnet tells it whenever that changes).
        disabled = false
    elseif what == "pending" then
        M.pendingCrash, M.pendingLast = msg[4] == "1", true
    end
    return true
end

function M.disabled() return disabled end
function M.reset() state, detail = "", "" end
function M.sent() return state == "sent" end
function M.canSend() return state ~= "sent" and state ~= "sending" end

function M.status()
    if disabled then return T("report_disabled") end
    if state == "sending" and os.time() - sentAt > ANSWER_WAIT then state, detail = "failed", "no answer from coopnet" end
    if state == "sending" then return T("report_sending") end
    if state == "sent" then return T("report_sent") end
    if state == "failed" then return T("report_failed", detail) end
    return ""
end

return M
