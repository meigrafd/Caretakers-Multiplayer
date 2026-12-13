-- Mods of the host to the guest (user 2026-12-07): the host says what it has
-- after the hello, the guest compares that with its own and asks before
-- anything is downloaded (menu, like Minecraft). Only a click in the menu makes
-- coopnet accept the chunks (modpack|want), and the host sends the world only
-- after the answer: a world saved with a mod the guest does not have breaks.
--
-- With up to 8 players the host asks each guest on its own (by slot): one
-- guest that has not answered, said no or is downloading holds up only its own
-- world, never another guest's (lobby.lua puts a guest into its waiting list
-- only once M.guestReady(slot) says so, or through M.onReady(slot)). The pack
-- goes to the guest that asked for it (@<slot>|modpack|pack, coopnet.py), and
-- the answers are taken from the slot that sent them. A guest talks to the
-- host only (net.sendHost), and takes modman and modhash only from the host.
local M = {}
local T = require("text")

local log = require("log")
local net
local own                  -- name -> { hash, size }: our own mods
local peerMan              -- guest: the host's mods, while the question stands
local packHash             -- guest: the hash the host announced for its pack
-- Host: slot -> { at = os.clock() when asked, state }: "asked", "ok" (has
-- them or said yes and got none to install), "timeout" (no answer in time:
-- the world goes as before), "sending" (asked for the pack), "no" (declined
-- or failed), "restart" (installed, restarts: no world).
local asked = {}
local pendingHello = {}    -- host: slot -> true, a hello before our manifest
local lastAsk
local progress             -- guest: "3/12" while the pack arrives
-- idle | asking | sending | installing | verifying | done | failed | declined
local state = "idle"
local failure
local installed
local notice               -- a text key that outlives the join (the decline)
local failureKey            -- which text the failure line uses
local verifyAt              -- guest: when the check after installing was asked for
local missing, differ, extra = {}, {}, {}
local ANSWER_SECONDS = 60  -- host: how long a guest may take to answer (someone is reading)
local ASK_COOPNET = 2
M.ANSWER_SECONDS = ANSWER_SECONDS

-- name=hash:size;name=hash:size - coopnet's encoding, one line.
local function parse(text)
    local out = {}
    for part in (text or ""):gmatch("[^;]+") do
        local name, rest = part:match("^([^=]+)=(.*)$")
        local hash, size, flags = (rest or ""):match("^([^:]*):?(%d*):?(%w*)$")
        if name and hash and hash ~= "" then
            out[name] = { hash = hash, size = tonumber(size) or 0,
                dll = (flags or ""):find("d", 1, true) ~= nil }
        end
    end
    return out
end

local function encode(man)
    local out = {}
    for name, e in pairs(man) do out[#out + 1] = name .. "=" .. e.hash .. ":" .. e.size end
    table.sort(out)
    return table.concat(out, ";")
end

local function count(t)
    local n = 0
    for _ in pairs(t) do n = n + 1 end
    return n
end

local function mb(bytes)
    return string.format("%.1f", (bytes or 0) / 1048576)
end

local function isHost() return net.me == net.HOST end

-- A guest's word to the host: from a guest slot, and only while hosting.
local function fromGuest(msg)
    local from = tonumber(msg.from)
    if not (from and from ~= net.HOST and isHost()) then return nil end
    return from
end

-- Only for a guest whose world was held (M.guestReady said no): one that got
-- its world already must not get a second.
local function ready(slot)
    local a = asked[slot]
    if not (a and a.held) then return end
    a.held = nil
    if M.onReady then pcall(M.onReady, slot) end
end

function M.init(netModule, logFn)
    net, log = netModule, log.of(logFn)
    net.send("modpack", "manifest")
    lastAsk = os.clock()
end

-- What this player has itself (for the menu and for the host's hello).
function M.own() return own or {} end

-- Host: the guest in slot joined. Say what we have and hold its world until
-- it answers (lobby asks M.guestReady(slot) before it sends). A guest that
-- already answered yes in this session is not asked again (a hello after
-- following the host to another world).
function M.hostHello(slot)
    slot = tonumber(slot)
    if not slot then return end
    local a = asked[slot]
    if a and a.state == "ok" then return end
    if not own then
        -- Asked once the manifest is here. The world is not held for it (as
        -- upstream): coopnet answers within a moment of the start.
        pendingHello[slot] = true
        net.send("modpack", "manifest")
        return
    end
    pendingHello[slot] = nil
    if count(own) == 0 then asked[slot] = nil return end   -- nothing to ask about
    net.sendTo(slot, "modman", encode(own))
    asked[slot] = { at = os.clock(), state = "asked" }
    log("mods: %d own mods offered to player %d", count(own), slot)
end

-- Lobby: may the world go out to this guest now? Without an answer the host
-- waits, but not forever: an older guest never answers.
function M.guestReady(slot)
    slot = tonumber(slot)
    local a = slot and asked[slot]
    if not a then return true end
    if a.state == "ok" or a.state == "timeout" then return true end
    if a.state == "asked" and os.clock() - a.at > ANSWER_SECONDS then return true end
    -- Held: M.onReady(slot) says when it may go.
    a.held = true
    return false
end

-- Host: what is known of each guest's answer (tests, the log).
function M.answerOf(slot) return asked[tonumber(slot)] and asked[tonumber(slot)].state end

-- Host: the player in slot has left; a new one there is asked afresh.
function M.forgetSlot(slot)
    slot = tonumber(slot)
    if slot then asked[slot], pendingHello[slot] = nil, nil end
end

local function compare(man)
    missing, differ, extra = {}, {}, {}
    own = own or {}
    for name, e in pairs(man) do
        local mine = own[name]
        if not mine then missing[#missing + 1] = name
        elseif mine.hash ~= e.hash then differ[#differ + 1] = name end
    end
    for name in pairs(own) do if not man[name] then extra[#extra + 1] = name end end
    table.sort(missing)
    table.sort(differ)
    table.sort(extra)
    return #missing + #differ
end

function M.pending()
    return state == "asking" and peerMan ~= nil and #missing + #differ > 0
end

-- The question is open, or a sync is running or failed: both get a line in
-- the menu (a finished one only gets the restart button).
function M.busy()
    return state == "sending" or state == "installing" or state == "verifying"
        or state == "failed" or state == "declined"
end

function M.toRestart() return state == "done" end
function M.installed() return installed end
function M.state() return state end
-- After the join is cancelled the state is gone, so the reason is kept here.
function M.notice() return notice end

function M.wanted()
    local out = {}
    for _, n in ipairs(missing) do out[#out + 1] = n end
    for _, n in ipairs(differ) do out[#out + 1] = n end
    return out
end

function M.summary()
    if state == "sending" and progress then return T("mods_sending", progress) end
    if state == "installing" or state == "verifying" then return T("mods_sending", "...") end
    if state == "failed" then return T(failureKey or "mods_failed", tostring(failure)) end
    if state == "declined" then return T("mods_declined") end
    local bytes, list = 0, M.wanted()
    for _, n in ipairs(list) do
        bytes = bytes + ((peerMan and peerMan[n] and peerMan[n].size) or 0)
    end
    return T("mods_pending", tostring(#list), mb(bytes))
end

-- The lines of the consent page: what, how big, and why this is not automatic.
function M.lines()
    local out = { T("mods_warn1"), T("mods_warn2"), M.summary() }
    local list = M.wanted()
    for i, name in ipairs(list) do
        if i > 4 then break end
        out[#out + 1] = "  " .. name
    end
    if #list > 4 then out[#out + 1] = T("mods_more", tostring(#list - 4)) end
    -- A DLL is native code, not Lua: the warning has to name it.
    local dll = {}
    for _, name in ipairs(list) do
        if peerMan and peerMan[name] and peerMan[name].dll then dll[#dll + 1] = name end
    end
    if #dll > 0 then out[#out + 1] = T("mods_dll", table.concat(dll, ", ")) end
    if #extra > 0 then out[#out + 1] = T("mods_extra", table.concat(extra, ", ")) end
    return out
end

-- Guest: yes. From here on coopnet takes the chunks.
function M.accept()
    if not M.pending() then return false end
    state, notice = "sending", nil
    net.send("modpack", "want")
    net.sendHost("modget", table.concat(M.wanted(), ","))
    log("mods: asked the host for %d mods", #M.wanted())
    return true
end

-- Guest: no. The host is told, so it does not sit waiting before the world.
-- The question stays on screen as a line instead of vanishing: without the
-- host's mods its world will not come, and that has to be readable.
function M.decline()
    if peerMan then net.sendHost("modno") end
    state, failure, failureKey = "declined", nil, nil
    notice = "mods_declined"
end

-- The session is over: nothing of it is kept but the notice, and a finished
-- install (the join ends with it, M.onDone, and the menu still offers the
-- restart).
function M.forget()
    peerMan, packHash, verifyAt = nil, nil, nil
    asked, pendingHello = {}, {}
    missing, differ, extra = {}, {}, {}
    if state == "done" then return end
    state, failure, failureKey, installed, progress = "idle", nil, nil, nil, nil
end

function M.setRole(r)
    if r == nil then M.forget() end
end

-- The manifest is cheap and asked again until coopnet answers (it may start
-- after this module); the timers are the only other work here. Called every
-- tick, also on the title screen (main.lua): a guest asks while joining.
function M.tick()
    if not own and os.clock() - (lastAsk or 0) > ASK_COOPNET then
        lastAsk = os.clock()
        net.send("modpack", "manifest")
    end
    for slot, a in pairs(asked) do
        if a.state == "asked" and os.clock() - a.at > ANSWER_SECONDS then
            a.state = "timeout"
            log.warn("mods: no answer from player %d, its world goes out as before", slot)
            ready(slot)
        end
    end
    if state == "verifying" and os.clock() - (verifyAt or 0) > 10 then
        failure, failureKey, state = "no manifest", "mods_failed", "failed"
        log.warn("mods: the check after installing timed out")
    end
end

-- Guest, after the unpack: the files on disk must be what the host announced.
-- A half-written mod would only show up later as a broken world.
function M.checkInstalled()
    local bad = {}
    for _, name in ipairs(M.wanted()) do
        local mine, theirs = (own or {})[name], peerMan and peerMan[name]
        if not (mine and theirs and mine.hash == theirs.hash) then bad[#bad + 1] = name end
    end
    if #bad > 0 then
        failure, failureKey, state = table.concat(bad, ", "), "mods_mismatch", "failed"
        log("mods: installed but different: %s", failure)
        net.sendHost("modno")
        return
    end
    state = "done"
    net.sendHost("modrestart")
    log("mods: installed: %s", tostring(installed))
    if M.onDone then M.onDone() end
end

-- coopnet's own answers (modpack|0|...). net.lua drops a modpack line from
-- another player (LOCAL_ONLY).
local function fromCoopnet(msg)
    local cmd = msg[3]
    if cmd == "manifest" then
        own = parse(msg[4])
        log("mods: %d own mods", count(own))
        if state == "verifying" then M.checkInstalled() end
        local hellos = {}
        for slot in pairs(pendingHello) do hellos[#hellos + 1] = slot end
        table.sort(hellos)
        for _, slot in ipairs(hellos) do M.hostHello(slot) end
    elseif cmd == "wanted" then
        log("mods: the pack may come now")
    elseif cmd == "progress" then
        progress = tostring(msg[4]) .. "/" .. tostring(msg[5])
    elseif cmd == "packed" then
        -- Host: the pack for one guest (msg[6]: its slot) is on its way.
        local slot = tonumber(msg[6])
        if slot then
            net.sendTo(slot, "modhash", msg[4] or "", msg[5] or "")
            log("mods: %s bytes on their way to player %d", tostring(msg[5]), slot)
        end
    elseif cmd == "packerror" then
        -- Host: no pack for that guest. It is told, so it does not wait.
        local slot = tonumber(msg[4])
        if slot and asked[slot] then asked[slot].state = "no" end
        if slot then net.sendTo(slot, "modno", tostring(msg[5])) end
        log("mods: no pack for player %s: %s", tostring(msg[4]), tostring(msg[5]))
    elseif cmd == "sent" then
        log("mods: the pack reached player %s", tostring(msg[4]))
    elseif cmd == "received" then
        state, progress = "installing", nil
        log("mods: pack is here (%s), installing", tostring(msg[4]))
        net.send("modpack", "install", packHash or "")
    elseif cmd == "installed" then
        installed, state, verifyAt = msg[5] ~= "" and msg[5] or "?", "verifying", os.clock()
        log("mods: installed %s, checking the files", tostring(installed))
        net.send("modpack", "manifest")
    elseif cmd == "error" then
        failure, failureKey, state, progress = tostring(msg[4]), "mods_failed", "failed", nil
        net.sendHost("modno")
        log.error("mods failed: %s", failure)
    end
end

function M.handle(msg)
    local kind = msg[1]
    if kind == "modpack" then
        if not msg.from then fromCoopnet(msg) end
        return true
    end
    -- The host's word, to a guest.
    if kind == "modman" then
        if msg.from ~= net.HOST or isHost() then return true end
        peerMan, notice = parse(msg[3]), nil
        if compare(peerMan) == 0 then
            peerMan = nil
            net.sendHost("modok")
            log("mods: the same as the host's")
        else
            state = "asking"
            log.warn("mods: %d missing, %d different, %d extra", #missing, #differ, #extra)
        end
        return true
    end
    if kind == "modhash" then
        if msg.from == net.HOST and not isHost() then packHash = msg[3] end
        return true
    end
    if not (kind == "modget" or kind == "modok" or kind == "modno" or kind == "modrestart") then return false end
    if kind == "modno" and msg.from == net.HOST and not isHost() then
        -- The host could not pack what we asked for: the join cannot go on.
        if state == "sending" or state == "installing" then
            failure, failureKey, state, progress = tostring(msg[3] or "?"), "mods_failed", "failed", nil
            log.error("mods: the host could not send them: %s", failure)
        end
        return true
    end
    -- A guest's answer, to the host: for that guest only.
    local slot = fromGuest(msg)
    if not slot then return true end
    local a = asked[slot] or { at = os.clock() }
    asked[slot] = a
    if kind == "modget" then
        -- No timeout from here on: the guest installs and restarts, and a
        -- world sent meanwhile would only be thrown away.
        a.state = "sending"
        net.sendTo(slot, "modpack", "pack", msg[3] or "")
        log("mods: player %d asks for %s", slot, tostring(msg[3]))
    elseif kind == "modok" then
        a.state = "ok"
        log("mods: player %d has them, its world goes out", slot)
        ready(slot)
    elseif kind == "modno" then
        a.state = "no"
        log("mods: player %d does not want them", slot)
    else
        a.state = "restart"
        log("mods: player %d restarts, no world", slot)
    end
    return true
end

return M
