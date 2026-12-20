-- Friend list: Steam ids (udp:<port> on the test bench) with a state of their
-- own. Two players see each other's status only when both have approved:
-- adding someone sends a request, the other approves it in the menu.
-- Status comes from asking the friend's coopnet directly (channel 1), so it
-- works when the friend shows as offline or invisible in Steam.
-- The states: ok, requested (request sent), declined, incoming (request
-- received), removed (the friend removed us). Kept in state.json ("friends",
-- store.lua) as id -> { name, state }, ok written as "friend"; until 0.3.27
-- in vanner.txt, one line per friend: id|name|state, in OLD_STATES' words.
local M = {}
local T = require("text")
local store = require("store")

local STATES = { friend = "ok", requested = "requested", declined = "declined", incoming = "incoming", removed = "removed" }
local OLD_STATES = { ok = "friend", vantar = "requested", nekad = "declined", inkommen = "incoming", borttagen = "removed" }

local ASK_EVERY = 5         -- status rounds while the friend list is open
-- Steam friends with the mod (the Multiplayer window, user 2026-12-09):
-- coopnet lists the online Steam friends (sfriend) and asks each whether the
-- mod runs there (modfriend). A round every PROBE_EVERY s while asked for;
-- one not heard from for PROBE_KEEP s drops off the list.
local PROBE_EVERY, PROBE_KEEP = 15, 40
-- "Refresh" on the Friends page (user 2026-12-11): everything is asked again
-- at once. REFRESH_WAIT s later the answers are in: a Steam friend who has not
-- answered by then goes off the list, without waiting out PROBE_KEEP.
local REFRESH_WAIT = 5
local ONLINE_SECONDS = 12   -- a friend who answered this recently is online
local RESEND_EVERY = 30     -- requests and our own state go out again
local RANK = { host = 1, full = 2, guest = 3, menu = 4 }

local log = require("log")
local net, lobby
M.entries = {}              -- id -> entry
M.message = nil             -- last error for the menu (bad id)
M.steam = {}                -- Steam id -> { name, version, at } (modfriend)
local steamNames = {}       -- Steam id -> name, from the last sfriend round
local lastProbe = -100
local refreshedAt           -- os.time() of the last M.refresh
local active = false
local lastAsk, lastResend = -100, -100
local lastTick
local sentState

-- A Steam invite (or "Join game" in the overlay) that arrives inside a world
-- cannot be followed there: lobby.join refuses it (loading the host's world on
-- top of a running one crashed, 2026-11-17), and before this it was simply
-- lost. It is kept for INVITE_SECONDS so the title screen can offer
-- "Join <name>" once the player gets there. Never joined by itself: leaving a
-- world for the title is not a "yes" to an invite that came minutes ago.
-- Not cleared on leaving a session (lobby.onLeave): the point is to outlive it.
M.INVITE_SECONDS = 120
local held                  -- { id = host, name = shown name or nil, at = os.time() }

local function save()
    local t = {}
    for id, e in pairs(M.entries) do
        t[id] = { name = (e.name or ""):gsub("[|\r\n]", "/"), state = e.state == "ok" and "friend" or e.state }
    end
    store.set("friends", t)
end

local function sendApproved()
    local ids = {}
    for id, e in pairs(M.entries) do if e.state == "ok" then ids[#ids + 1] = id end end
    net.send("steam", "approved", table.concat(ids, ","))
end

local function changed()
    save()
    sendApproved()
end

-- Counted on from the number of friends; after a removal that number may be
-- in use ("Friend 3" twice), so the next free one is taken.
local function nextName()
    local n, used = 1, {}
    for _, e in pairs(M.entries) do
        n = n + 1
        if e.name then used[e.name] = true end
    end
    while used[T("friend_n", n)] do n = n + 1 end
    return T("friend_n", n)
end

local function q(id, ...) net.send("steam", "qsend", id, ...) end

local function request(id) q(id, "req", lobby.playerName) end

local function newEntry(id, name, state)
    local given = name and name ~= ""
    -- auto: the name is ours ("Friend 3") until Steam tells the real one.
    local e = { id = id, name = given and name or nextName(), state = state, auto = not given }
    M.entries[id] = e
    if not given and not id:match("^udp:") then net.send("steam", "name", id) end
    return e
end

function M.addId(id, name)
    if not id or id == "" or id == lobby.me then M.message = T("bad_id") return false end
    M.message = nil
    local e = M.entries[id]
    if not e then
        newEntry(id, name, "requested")
        request(id)
    elseif e.state == "incoming" then
        e.state = "ok"
        q(id, "ok")
    elseif e.state == "declined" or e.state == "removed" then
        e.state = "requested"
        request(id)
    end
    changed()
    return true
end

-- Typed text (id, invite code, profile address) goes to coopnet to be read.
function M.add(text)
    text = (text or ""):gsub("[|\r\n]", "")
    net.send("steam", "resolve", text)
end

function M.approve(id)
    local e = M.entries[id]
    if not e then return end
    e.state = "ok"
    q(id, "ok")
    changed()
end

function M.decline(id)
    q(id, "no")
    M.entries[id] = nil
    changed()
end

function M.remove(id)
    local e = M.entries[id]
    if e and (e.state == "ok" or e.state == "requested") then q(id, "bye") end
    M.entries[id] = nil
    changed()
end

function M.rename(id, name)
    local e = M.entries[id]
    name = (name or ""):gsub("^%s+", ""):gsub("%s+$", "")
    if not e or name == "" then return false end
    e.name, e.auto = name, false
    save()
    return true
end

function M.online(e)
    return e.seen ~= nil and os.time() - e.seen < ONLINE_SECONDS
end

-- What the list shows for a friend: hosting, in the menu, waiting...
function M.statusOf(e)
    if e.state == "requested" then return "waiting" end
    if e.state == "declined" then return "declined" end
    if e.state == "removed" then return "removed" end
    if not M.online(e) then return "offline" end
    return e.mode or "menu"
end

-- Approved and pending friends, hosting first; requests are separate.
function M.list()
    local out = {}
    for _, e in pairs(M.entries) do
        if e.state ~= "incoming" then out[#out + 1] = e end
    end
    local function rank(e)
        local s = M.statusOf(e)
        return RANK[s] or (s == "offline" and 5 or 6)
    end
    table.sort(out, function(a, b)
        if rank(a) ~= rank(b) then return rank(a) < rank(b) end
        return a.name:lower() < b.name:lower()
    end)
    return out
end

-- Steam friends where the mod runs and who are not in the friend list in any
-- state (asked, declined, removed): one to add without an invite code.
function M.steamWithMod()
    local out, now = {}, os.time()
    local since = refreshedAt and now - refreshedAt >= REFRESH_WAIT and refreshedAt or 0
    for id, s in pairs(M.steam) do
        if now - s.at <= PROBE_KEEP and s.at >= since and not M.entries[id] and id ~= lobby.me then
            out[#out + 1] = { id = id, name = s.name or steamNames[id] or id, version = s.version, release = s.release }
        end
    end
    table.sort(out, function(a, b) return a.name:lower() < b.name:lower() end)
    return out
end

-- A probe round now and then while the window's Friends page asks for it.
function M.probeSteam()
    local now = os.time()
    if now - lastProbe < PROBE_EVERY then return end
    lastProbe = now
    net.send("steam", "modfriends")
end

-- Asks every friend and Steam friend now instead of at the next round; the
-- approved list, our own state and unanswered requests go out again too (the
-- next tick). False while the last refresh still waits for its answers.
function M.refresh()
    if M.refreshing() then return false end
    refreshedAt = os.time()
    lastAsk, lastResend, lastProbe, lastTick = -100, -100, -100, nil
    M.probeSteam()
    return true
end

function M.refreshing()
    return refreshedAt ~= nil and os.time() - refreshedAt < REFRESH_WAIT
end

-- How many friends are online now, for the line after a refresh.
function M.onlineCount()
    local n = 0
    for _, e in pairs(M.entries) do if e.state == "ok" and M.online(e) then n = n + 1 end end
    return n
end

function M.requests()
    local out = {}
    for _, e in pairs(M.entries) do if e.state == "incoming" then out[#out + 1] = e end end
    table.sort(out, function(a, b) return a.name:lower() < b.name:lower() end)
    return out
end

-- The held invite while it is still good, else nil (and forgotten).
function M.invite()
    if held and os.time() - held.at >= M.INVITE_SECONDS then
        log("invite from %s expired", tostring(held.id))
        held = nil
    end
    return held
end

-- Who the invite is from, for the menu: a friend's name, Steam's name once
-- coopnet has told it, else nil (the menu says "Join from invite").
function M.inviteName(inv)
    inv = inv or held
    if not inv then return nil end
    local e = M.entries[inv.id]
    return (e and e.name) or inv.name
end

-- Seconds the held invite is still good (0 when there is none).
function M.inviteLeft()
    local inv = M.invite()
    return inv and math.max(0, M.INVITE_SECONDS - (os.time() - inv.at)) or 0
end

-- The player clicked "Join <name>": the one way a held invite is followed.
function M.joinInvite()
    local inv = M.invite()
    if not inv then return false end
    log("joining %s from a saved invite", tostring(inv.id))
    -- Refused (the own world still loading, audit #24): kept to click again.
    if not lobby.join(inv.id) then return false end
    held = nil
    return true
end

local function keepInvite(host)
    host = tostring(host or "")
    if host == "" or host == lobby.me then return end
    held = { id = host, at = os.time() }
    -- A host who is not a friend yet has no name here: Steam is asked (the
    -- answer is picked up in handle's "name"). The bench's udp ids have none.
    if not M.entries[host] and not host:match("^udp") then net.send("steam", "name", host) end
    log("invite from %s saved for %d s (inside a world)", host, M.INVITE_SECONDS)
end

-- lobby.onJoinRequest: on the title screen the join starts as before (the
-- player accepted it in Steam just now); inside a world lobby refuses it and
-- it is kept instead.
function M.joinRequest(host)
    if lobby.join(host) then
        held = nil
    else
        keepInvite(host)
    end
end

function M.setActive(on)
    if on and not active then lastAsk, lastTick = -100, nil end
    active = on
end

-- What friends are told about this game. A host stays "host" with guests in
-- its world: whether there is room for one more is answered by the host's
-- coopnet to each friend that asks ("full" only when every slot is taken and
-- the asker is not one of the players), so no player count goes out here.
local function myState()
    local role, world = lobby.role(), lobby.home()
    if role == "host" and world then return lobby.hostMode == "lan" and "lan" or "host", world end
    if role == "guest" then return "guest", "" end
    return "menu", ""
end

local function ask()
    local ids = {}
    for id, e in pairs(M.entries) do if e.state == "ok" then ids[#ids + 1] = id end end
    if #ids > 0 then net.send("steam", "ask", table.concat(ids, ",")) end
end

function M.tick()
    local now = os.time()
    -- Everything below counts in whole seconds: once a second is enough.
    if now == lastTick then return end
    lastTick = now
    local mode, world = myState()
    local st = mode .. "|" .. world
    -- coopnet may start after the mod, so the state goes out again now and then.
    if st ~= sentState or now - lastResend >= RESEND_EVERY then
        sentState = st
        net.send("steam", "state", mode, world, lobby.VERSION, lobby.release())
        net.send("steam", "presence", mode, world)
    end
    if now - lastResend >= RESEND_EVERY then
        lastResend = now
        sendApproved()
        -- coopnet may have said who we are before the mod listened.
        if not lobby.me then net.send("steam", "whoami") end
        if lobby.me and lobby.playerName == "" then
            -- No Steam name on the bench: the player is named after the port.
            if lobby.me:match("^udp:") then lobby.setPlayerName(T("player_n", lobby.me:sub(5)))
            else net.send("steam", "name", lobby.me) end
        end
        for id, e in pairs(M.entries) do if e.state == "requested" then request(id) end end
    end
    if active and now - lastAsk >= ASK_EVERY then
        lastAsk = now
        ask()
    end
end

function M.handle(msg)
    -- coopnet's own word only: net.lua drops a "steam" line from another
    -- player, the check here is for whoever reads this alone.
    if msg[1] ~= "steam" or msg.from then return false end
    local what, id = msg[3], msg[4]
    if what == "me" then
        -- coopnet has (re)started and emptied out.log: what was sent before it
        -- came up is lost, so the list and our state go out again now.
        sentState, lastResend, lastTick = nil, -100, nil
        for fid, e in pairs(M.entries) do
            if e.auto and not fid:match("^udp:") then net.send("steam", "name", fid) end
        end
        return false
    elseif what == "friendstate" then
        local e = M.entries[id]
        if e then e.mode, e.world, e.version, e.release, e.seen = msg[5], msg[6], msg[7], msg[8], os.time() end
    elseif what == "request" then
        local e = M.entries[id]
        if e and (e.state == "ok" or e.state == "requested") then
            e.state = "ok"
            q(id, "ok")
        elseif e then
            e.state = "incoming"
        else
            newEntry(id, msg[5], "incoming")
        end
        log("friend request from %s", id)
        changed()
    elseif what == "accepted" then
        -- Only an answer to our own request counts; an "ok" nobody asked for
        -- must not make a stranger approved.
        local e = M.entries[id]
        if e and e.state == "requested" then
            e.state = "ok"
            changed()
        elseif not e then
            q(id, "bye")
        end
    elseif what == "declined" then
        local e = M.entries[id]
        if e and e.state == "requested" then e.state = "declined" changed() end
    elseif what == "removed" then
        local e = M.entries[id]
        if e and e.state == "incoming" then
            M.entries[id] = nil
            changed()
        elseif e then
            e.state, e.seen = "removed", nil
            changed()
        end
    elseif what == "resolved" then
        if id == "" then M.message = T("bad_id") return true end
        M.addId(id)
    elseif what == "name" then
        local name = msg[5] or ""
        if id == lobby.me then
            if lobby.playerName == "" and name ~= "" then lobby.setPlayerName(name) end
        else
            if held and held.id == id and name ~= "" then held.name = name end
            local e = M.entries[id]
            if e and name ~= "" and e.auto then e.name, e.auto = name, false save() end
        end
    elseif what == "sfriend" then
        steamNames[id] = msg[5]
        if M.steam[id] then M.steam[id].name = msg[5] end
    elseif what == "sfrienddone" then
        return true
    elseif what == "modfriend" then
        M.steam[id] = { name = steamNames[id], version = msg[5], release = msg[6], at = os.time() }
    elseif what == "invited" then
        -- coopnet's answer to an invite into this session (mpwindow.lua).
        M.invited = { id = id, ok = msg[5] == "1" }
        if msg[5] == "1" then log("invite to %s sent", tostring(id))
        else log.warn("invite to %s failed", tostring(id)) end
    elseif what == "clippedid" then
        M.message = T("copied_id")
    else
        return false
    end
    return true
end

-- Hosts joined before the list existed (recent.txt) become friend requests once.
local function migrateRecent(dir)
    local old = dir .. "recent.txt"
    local f = io.open(old, "r")
    if not f then return end
    for line in f:lines() do
        local id, name = line:match("^(%d+)|(.*)$")
        if id and not M.entries[id] then newEntry(id, name, "requested") end
    end
    f:close()
    os.remove(old .. ".old")
    os.rename(old, old .. ".old")
    save()
end

function M.init(netModule, logFn, lobbyModule, ioName)
    net, log, lobby = netModule, log.of(logFn), lobbyModule
    local dir = "ue4ss/Mods/CoopSync/io/" .. ioName .. "/"
    store.init(ioName, log)
    -- Until 0.3.27 the list had a file of its own.
    store.migrate("vanner.txt", function(s)
        local t = {}
        for line in s:gmatch("[^\r\n]+") do
            local id, name, state = line:match("^([^|]+)|([^|]*)|(%a+)$")
            if id then t[id] = { name = name, state = OLD_STATES[state] or state } end
        end
        store.set("friends", t)
    end)
    local saved = store.get("friends")
    for id, e in pairs(type(saved) == "table" and saved or {}) do
        local state = type(e) == "table" and STATES[e.state]
        if state then M.entries[tostring(id)] = { id = tostring(id), name = type(e.name) == "string" and e.name or "", state = state } end
    end
    migrateRecent(dir)
    -- A host we joined becomes a friend (a request when not one already).
    lobby.onJoinedHost = function(host)
        -- In the invite's session after all (Join, or a join from the friend
        -- list): nothing left to offer.
        if held and held.id == host then held = nil end
        if not M.entries[host] then M.addId(host) end
    end
    lobby.onJoinRequest = function(host) M.joinRequest(host) end
end

return M
