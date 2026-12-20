-- CoopSync from the host (user 2026-12-19): a guest with another build was
-- only refused and had to fetch the installer. The host now offers its own
-- copy with the refusal; the guest is asked, gets it over the session's link,
-- the game closes, coopnet exchanges the files (coopnet/hostupdate.py), starts
-- the game again and this game joins the same host once more.
--
-- The two games are different builds, so these lines keep their form for good
-- (luatests/test_hostupdate_lua.py and coopnet/test_hostupdate.py have them word
-- for word). New fields only behind
-- the old ones; another way of updating gets another OFFER number.
--   refused|<seq>|<why>|<version>|<wire sig>|1|<release>|<build>|<bytes>
--                                  host: not let in; the last four are the offer
--   cupd|<seq>|get|1               guest: yes, send it
--   cupd|<seq>|no|<reason>         host: it cannot
-- The package itself goes as a file of coopnet. Everything else another build
-- says is left unread while the question stands (main.lua handle).
--
-- Between the mod and its own coopnet: selfupd|... (hostupdate.py command).
local M = {}
local T = require("text")
local log = require("log")
local net, lobby

M.OFFER = "1"
-- A note of the last start is followed this long: Steam takes a moment to
-- start the game, and whoever starts it by hand an hour later did not ask to
-- join anybody.
M.REJOIN_WITHIN = 600
-- coopnet may start after this module: asked again, each time after twice the
-- wait, up to a minute. One that never answers (an older coopnet.exe beside
-- newer scripts) was asked every 2 s for the whole session (test copies,
-- 2026-12-19).
local ASK_AGAIN, ASK_MOST = 2, 60

local can                       -- whether this copy may be exchanged (update.ini)
local askedAt, askWait = -100, ASK_AGAIN
local offer                     -- host: { release, build, bytes }, "none" or nil: not known yet
local offerAskedAt = -100
local refused = {}              -- host: slot -> true: offered to this guest
-- Guest: idle, asking, loading, checking, restart.
local state = "idle"
local theirs                    -- guest: { release, build, bytes, version, peer }
local percent = 0
local lastFailure               -- why the exchange at the last start went wrong

function M.init(netModule, lobbyModule, logFn)
    net, lobby, log = netModule, lobbyModule, log.of(logFn)
end

local function mb(bytes) return string.format("%.0f", math.max(1, (tonumber(bytes) or 0) / 1048576)) end
local function clean(s) return (tostring(s or ""):gsub("[^%w%.%-_ ]", ""):sub(1, 24)) end

-- Host --------------------------------------------------------------------

-- The fields behind a refusal, none when this copy cannot be offered.
function M.fields(slot)
    if type(offer) ~= "table" then return end
    refused[tonumber(slot) or 0] = true
    return M.OFFER, offer.release, offer.build, offer.bytes
end

function M.forgetSlot(slot) refused[tonumber(slot) or 0] = nil end

-- Guest -------------------------------------------------------------------

-- The host refused us. True: it offers its copy, the question stands.
function M.offered(msg, peer)
    if msg[6] ~= M.OFFER or not can or not peer then return false end
    local build = tostring(msg[8] or "")
    if not build:match("^%w+$") or build == lobby.BUILD then return false end
    state, percent = "asking", 0
    theirs = { version = msg[4], release = clean(msg[7]), build = build, bytes = tonumber(msg[9]) or 0, peer = tostring(peer) }
    log("update: the host has %s %s, here %s %s: offered by the host (%s MB)", theirs.release, build, lobby.release(), lobby.BUILD, mb(theirs.bytes))
    if M.onAsk then pcall(M.onAsk) end
    return true
end

-- The question stands or its answer is being carried out.
function M.active() return state ~= "idle" end
function M.pending() return state == "asking" end
function M.state() return state end

-- Both releases as the question names them. Of two builds of one release the
-- build tells them apart: "the host has 0.3.35, you have 0.3.35" said nothing.
local function names()
    local a, b = theirs.release, lobby.release()
    if a ~= b then return a, b end
    return a .. " (" .. theirs.build:sub(1, 6) .. ")", b .. " (" .. tostring(lobby.BUILD):sub(1, 6) .. ")"
end

function M.summary()
    if state == "loading" then return T("upd_loading", theirs.release, percent) end
    if state == "checking" then return T("upd_checking") end
    if state == "restart" then return T("upd_restarting") end
    if state == "asking" then return T("upd_ask1", names()) end
    return ""
end

-- The page in the title menu.
function M.lines()
    if state ~= "asking" then return { M.summary() } end
    local out = { M.summary(), T("upd_ask2", mb(theirs.bytes)), T("mods_warn1"), T("mods_warn2") }
    if lastFailure then out[#out + 1] = T("upd_failed", lastFailure) end
    return out
end

function M.accept()
    if state ~= "asking" then return false end
    state, percent = "loading", 0
    -- coopnet first: a chunk that comes before its yes is dropped.
    net.send("selfupd", "want", theirs.build)
    return true
end

-- The end without an update: the session is left, the reason stays on the
-- Join page. forget() runs from there (lobby.onLeave).
local function ended(why)
    local t = theirs
    if not t then return end
    state, theirs = "idle", nil
    net.send("selfupd", "cancel")
    lobby.updateEnded(why, t.version)
end

function M.decline()
    if state ~= "asking" then return end
    log("update: not taken from the host")
    ended(nil)
end

local function fail(why)
    if state == "idle" then return end
    log.error("update: from the host failed: %s", tostring(why))
    ended(tostring(why))
end

-- The host left or let go of us before all of it was here. True: it was ours.
function M.hostGone()
    if state == "idle" then return false end
    if state == "asking" or state == "loading" then fail(T("upd_gone")) end
    return true
end

-- The session ended (lobby.leave): coopnet drops what it had by itself, and
-- keeps a package this game is closing for.
function M.forget()
    refused = {}
    if state ~= "restart" then state, theirs = "idle", nil end
end

-- Both --------------------------------------------------------------------

function M.tick()
    if not net then return end
    local t = os.clock()
    if can == nil and t - askedAt > askWait then
        if askedAt >= 0 then askWait = math.min(askWait * 2, ASK_MOST) end
        askedAt = t
        net.send("selfupd", "can")
    end
    if can and offer == nil and net.me == net.HOST and t - offerAskedAt > ASK_AGAIN then
        -- Hashing the files takes coopnet a moment; asked again only if it
        -- never answers.
        offerAskedAt = t + 8
        net.send("selfupd", "info", lobby.BUILD)
    end
end

local function fromCoopnet(msg)
    local cmd = msg[3]
    if cmd == "can" then
        can = msg[4] == "1"
    elseif cmd == "info" then
        offer = { release = clean(msg[4]), build = tostring(msg[5]), bytes = tonumber(msg[6]) or 0 }
        log("update: this copy (%s %s) is offered to guests of another build", offer.release, offer.build)
    elseif cmd == "none" then
        offer = "none"
        log("update: this copy is not offered to guests: %s", tostring(msg[4]))
    elseif cmd == "sending" then
        log("update: %s bytes on their way to player %s", tostring(msg[5]), tostring(msg[4]))
    elseif cmd == "sent" then
        log("update: player %s has all of it", tostring(msg[4]))
    elseif cmd == "senderror" then
        log.error("update: nothing to send to player %s: %s", tostring(msg[4]), tostring(msg[5]))
        offer = "none"
        if tonumber(msg[4]) then net.sendTo(tonumber(msg[4]), "cupd", "no", tostring(msg[5])) end
    elseif cmd == "wanted" then
        if state == "loading" then net.sendHost("cupd", "get", M.OFFER) end
    elseif cmd == "progress" then
        local got, all = tonumber(msg[4]), tonumber(msg[5])
        if got and all and all > 0 then percent = math.floor(100 * got / all) end
    elseif cmd == "received" then
        if state == "loading" then state = "checking" end
    elseif cmd == "ready" then
        if state == "checking" or state == "loading" then
            state = "checking"
            net.send("selfupd", "install", theirs.peer)
        end
    elseif cmd == "armed" then
        if state == "checking" then
            state = "restart"
            log("update: %s is ready, the game closes for it", theirs.release)
            if M.onRestart then M.onRestart() end
        end
    elseif cmd == "error" then
        fail(msg[4])
    end
end

function M.handle(msg)
    if msg[1] == "selfupd" then
        if not msg.from then fromCoopnet(msg) end
        return true
    elseif msg[1] == "cupd" then
        local from = tonumber(msg.from)
        if net.me == net.HOST then
            if msg[3] == "get" and from and refused[from] and msg[4] == M.OFFER then
                log("update: player %d takes this copy", from)
                net.sendTo(from, "selfupd", "send")
            end
        elseif from == net.HOST and msg[3] == "no" then
            fail(clean(msg[4]))
        end
        return true
    end
    return false
end

-- What coopnet wrote down after the exchange: ok|<time>|<peer>|<release>, or
-- failed|<time>|<peer>|<reason> with the old files back. Either way the same
-- host again: after a failure it offers its copy once more, and the page says
-- what went wrong. Read once.
function M.afterStart(path)
    local f = io.open(path, "r")
    if not f then return nil end
    local line = f:read("l") or ""
    f:close()
    os.remove(path)
    local how, at, peer, text = line:match("^(%a+)|(%d+)|([^|]+)|(.*)$")
    if not how then return nil end
    local age = os.time() - tonumber(at)
    if how == "ok" then log("update: now %s, from the host", text)
    else
        log.error("update: the files could not be exchanged: %s", text)
        lastFailure = text
    end
    if age < 0 or age > M.REJOIN_WITHIN then
        log("update: %d s ago, not joining again", age)
        return nil
    end
    return peer
end

return M
