-- Multiplayer sessions: which world the host plays, handing it to the guest,
-- and keeping singleplayer saves untouched. Worlds are in SaveGames\Coop only
-- during a session; coopnet lists, imports, moves and transfers the files and
-- guards the singleplayer saves (see coopnet/saves.py).
local M = {}
local T = require("text")
local notice = require("notice")
local MAX_PLAYERS = require("maxplayers")
local modsync = require("modsync")
local hostupdate = require("hostupdate")
local store = require("store")

-- 0.5-mp8 (upstream 0.4; one step per release, not per change): up to eight
-- players over a star session; coopnet compresses large frames and splits
-- long ones on the LAN; state streams (npc, boat, prop, ...) go unreliable
-- and net.lua drops stale ones by sequence, the last line of a stream goes
-- reliably (@*R|); pings (round trip table, link states, time in session),
-- boxr and the seq/ack fields of boxd/boxs; sum, the host's ledger digests
-- (drift.lua); hset, the host's settings (hostset.lua), and coopnet's
-- !kicked (steam|0|kicked, session.py kick). A 0.4 game or coopnet reads
-- none of this right, so the versions must not mix.
-- 0.5.1-mp8 (0.3.21, upstream 0.2.32 to 0.2.35): liftpos (the host's
-- elevator stops), swed (an egg sack burst at the host), questdone and
-- questtask (quests.lua), coopnet's key and typing (the report box), mod (mods.lua, 0.3.23),
-- savecut (where the host's save for a joining guest was made); doorstate
-- is sent as 2/0 from the polled wanted state (older games' raw 1/3 are still read).
-- 0.5.2-mp8 (0.3.27): coopnet's key and typing are gone (the report box is
-- the game's own text again, user 2026-12-09); hset has a last field, respawn
-- (hostset.lua; an older host's line without it still reads).
-- 0.5.3-mp8 (0.3.28): boxpos, where the host's buoys are (boxes.lua); cshape has
-- a last field, "b" for points relative to the boat (power.lua NP.toBoat);
-- same, a grabbed piece with a save id of its own per game (props.lua IX.sendSame).
-- 0.5.4-mp8: states carry a version as their last field (net.lua STATE_KEY);
-- sockst, the mode a socket has after F; charge's third field "f", a level far
-- from that guest; pings and pong end with net.lua's state number; fabq also
-- from the fabricator queue watch (machines.lua), a guest's queue the game did
-- not report to the QueueItem hook; queststart, a quest that became active
-- (quests.lua).
-- 0.5.5-mp8: ring, coopnet's marker that its lines come through the DLL's
-- shared memory from now on (net.lua); it never crosses between games.
-- Also veh field 12, the gyrocopter's control parts (vehicles.lua), and pos
-- fields 18-19, the aim (anim.aim); an older game ignores them. hset has a
-- last field, boatsafe (hostset.lua; an older host's line without it reads as on).
-- Also npcfx, a creature's attack effects (npcfx.lua); rkhatch, rkst, rkact, the Exodus rocket's hatches, door and console
-- (rocket.lua); vrest, where a vehicle nobody drives rests (vehicles.lua) and
-- veh fields 13-14 (rotor spin and state); npc field 13, a ball robot's form
-- (npc.lua); gear's layer and pose fields, shot's MetaSound fields and fx's
-- socket fields (gear.lua, shots.lua, zap.lua); a power module key
-- <actor>~<component> on actors with several modules (power.lua). Also hoop,
-- the basketball score (hoop.lua), cdoor, a container's door (cdoors.lua),
-- recrun, the pace of a recycler at work (recrun.lua), and
-- npcspring, a trap a guest set off, npc field 14, npcbite field 9 (npc.lua).
-- 0.5.6-mp8: roster has four fields per player, the last one the colour (colors.lua).
-- 0.5.7-mp8: colour, the colour a guest chose for itself (marks.lua, colors.choose);
-- wsnd, the sounds of a held tool (zap.lua); plc and plcx, a placed thing as the
-- game's save record and its removal (placed.lua).
-- 0.5.8-mp8: sigset, a signal module's saved settings, and sensv, the host's sensor readings (sigsync.lua); questtrig, a quest trigger that turned on (quests.lua); scan, an item a player scanned (scans.lua); qlogic, what a quest logic counted (questlogic.lua); uplink, an uplink tower charged or activated (uplink.lua); mapicon, mapask and mapicons, the icons placed on the map (mapicons.lua); mapmark, markask and marks, the marks on the map's places (mapmarks.lua); lock, lockask and locks, the doors' code locks (codelocks.lua); worldname wlogic, a world logic action that ran in one game (worldlogic.lua, only written down); comm, commask, commall and commsel, the committees at the space terminal (committee.lua); grow, growask and growall, a human growing in a Lazarus rack (growth.lua).
-- field 4, the world's id the guests keep their things by (lobby.worldId).
-- 0.5.9-mp8: pmark, a player's ping (pingmark.lua); hset ends with friendspawn,
-- whether the death screen offers the other players (hostset.lua).
-- 0.5.10-mp8: npcscrap, a wreck a follower took apart (npc.lua); a "t" drop, a
-- fruit hanging on a tree (fields 21 and 22: its size and its tree), and hung,
-- its size as it grows (ocean.lua); thrown and boom, a grenade (thrown.lua);
-- svault, a seed storage open or shut (seedvaults.lua);
-- cbag, what a companion wears and carries (compbag.lua);
-- chat, what a player writes (chat.lua); hset ends with solid, whether the
-- players block each other, and hostboat, whether the host's game runs the boat
-- (hostset.lua); rkpos, where the reward platform of a rocket drifts (rocket.lua);
-- helm, the levers of another player at the wheel of the boat the host's game runs,
-- and banch, an anchor worked by hand (boat.lua; fields 23 and 24 of boat: who is at
-- the wheel, and that the host's game runs it whoever steers); field 17 of veh, where a
-- vehicle is on the boat it stands on or is above (vehicles.lua).
-- Raise it once per release that changes the wire, in the smallest step (user
-- 2026-12-06: after 0.5.2-mp8 came 0.5.3-mp8, never a jump like 0.6),
-- not again for further changes before that release: a kind added, removed
-- or made unreliable (luatests/test_protocol.py fails until WIRE_SIG below
-- is taken again), and also a field added, dropped or moved inside a kind,
-- which no test sees. Not raised in 0.3.1 for hset's first field, which now
-- switches debug output (hostset.lua debuglog) instead of the echo of every
-- line: a 0.3.0 game still reads it as its echo, which only shows or hides
-- lines in its UE4SS console, so the two still play together.
M.VERSION = "0.5.10-mp8"
-- Hash of the kinds sent and handled (luatests/wire_kinds.txt). Only the test
-- reads it: a reminder to raise VERSION, not something compared on the wire.
M.WIRE_SIG = "8994171bfdffce59"
-- Which build of the mod this is (package.py: the version and every script).
-- Two builds with the same message kinds still act differently, and played
-- together that showed as bugs nobody could explain (analysis 2026-12-14; on
-- that evening the host had a newer build than its guests more than once).
-- The host lets in only its own build. "dev": run from the sources.
M.BUILD = select(2, pcall(require, "buildid"))
if type(M.BUILD) ~= "string" or M.BUILD == "" or M.BUILD:find("[^%w]") then M.BUILD = "dev" end
-- Up to eight players: the host and seven guests (coopnet/session.py gives
-- every game a slot, the host 1 and guests 2..MAX_PLAYERS from maxplayers.lua).
M.MAX_PLAYERS = MAX_PLAYERS
-- The limit this game asks coopnet for when it hosts (a host setting,
-- hostset.lua; MAX_PLAYERS by default). The player list and roster still go
-- by slot up to MAX_PLAYERS: who is in stays when the host lowers it.
M.playerLimit = M.MAX_PLAYERS
-- Guest: the host has kicked us (coopnet's steam|0|kicked). The session ends
-- through the title screen with no rejoin and no lost-host dialog.
M.kicked = false
-- The game autosaves after 5 min without a save (AutoSaveInterval, into the
-- singleplayer slot). Saving every 4 min to stay ahead stalled the game too often
-- (user 2026-11-27): every 10 min now, with the game's interval set to 15 in memory
-- during the session (never written to the ini) and the guard putting singleplayer
-- files back if the game autosaves anyway.
local SAVE_EVERY = 600
-- The host's interval is a host setting since 2026-12-04 (hostset "autosave":
-- 0 = off, 2, 5, 10, 30 min), saved without the game's notice: the notices
-- are hidden for QUIET_SECONDS after the request (pausemenu.lua). The guest
-- keeps SAVE_EVERY as its own fallback.
local QUIET_SECONDS = 15
M.quietUntil = 0
local function hostEvery()
    local ok, hs = pcall(require, "hostset")
    local m = ok and hs.get and hs.get("autosave")
    if m == nil then return SAVE_EVERY end
    return m > 0 and m * 60 or nil
end
-- A guest saves when the host has (hsaved); on its own after the host's
-- interval (upstream 0.2.44: the guest follows the host's choice), or
-- SAVE_EVERY with the host's saves off.
local function guestEvery() return hostEvery() or SAVE_EVERY end
-- The ten slots are written only by the player's own Save (user 2026-11-30); the
-- periodic saves and the save before sending the world to a guest go to
-- autosaves, Auto-<world>-<time>, of which the newest AUTOSAVES of all worlds are kept.
-- The host's setting "autokeep" (hostset.lua); 5 when it cannot be read.
local function AUTOSAVES()
    local ok, n = pcall(function() return require("hostset").get("autokeep") end)
    return ok and tonumber(n) or 5
end
-- RequestSaveGame answered true for a save from the Esc menu that was never
-- written (user 2026-11-30, the player left the world 4 s later): every save is
-- watched until the game says it is done, asked once more if not, and reported.
local SAVE_CHECK_AFTER, SAVE_TRIES = 6, 2
local SESSION_AUTOSAVE = 15
local HELLO_EVERY = 3
local MAP = "VoyageWorld2"
local CLIENT = "_client"

local log = require("log")
local net, levelName, setRole
-- The level as main's tick read it this tick (P11), for the per-tick and
-- menu questions; before the first tick it is read live. Handlers that act
-- on the world (join, load) keep the live levelName.
local cachedLevel = function() return levelName() end
local UEHelpers = require("UEHelpers")

local role, world
local home                       -- the world the autosaves belong to (the slot it came from)
local firstSave = false          -- a new world: its first save fills its own slot
local saveWatch                  -- the save asked for last, until the game has written it
local inWorldSince, lastSave = nil, 0
-- LV.id is the played world's id (M.worldId), kept while it is played: its autosave may be
-- pruned and its slot given to another world meanwhile.
-- The save before the host leaves its world (upstream 0.2.92): job is the one under way,
-- { at, before, asked, fn, failed }, written the last save known to be on disk, { at, name }.
-- WAIT is longer than checkSave needs for its two tries; a save younger than GAP s is not
-- made again each time the game's exit question opens (every autosave pushes an old one
-- out), but a world left for another one is always saved.
local LV = { GAP = 30, WAIT = 20, job = nil, written = nil }
local hostSaved = false          -- guest: the host saved (hsaved), save too
-- Host: guests waiting for the world, by slot, the one save being made for
-- them, and the transfers under way. Several guests that say hello together
-- share one save; a hello while it is being made is kept for the next one
-- (until 0.2.29 there was one flag for the one guest, and a second guest
-- waited for ever). The next save waits only for the save before it, not for
-- the transfers: one job for both held every later join behind a slow or
-- dead receiver (audit #25); coopnet reads the file at sendfile and serves
-- several transfers at once.
--   saveJob = { name = <save>, at = <os.time>, targets = { [slot] = true } }
--   sending = { [slot] = <save> }, until filesent / fileerror / the player leaves
local waiting, saveJob, sending = {}, nil, {}
local SAVE_JOB_LIMIT = 60        -- s for the save before the guests are put back to waiting
-- The save cut waits for main's backlog to drain (M.afterNet), CUT_HOLD s at
-- most; cutHeld is when it began to wait.
local CUT_HOLD, cutHeld = 5, nil
-- Guest: the host has let us in (welcome) and a world file is on its way; a
-- "savefile" at any other time is not loaded.
local expectWorld = false
-- Everyone in the session by slot: { name, link, epoch, mods, colour }. The host fills
-- it from coopnet (steam|0|peer / peerleft) and sends it to the guests
-- (roster); epoch tells a new player in a reused slot from the one before.
M.players = {}
local colors = require("colors")
local marks = require("marks")
local joinCount = 0
local rosterDirty, lastRoster, lastHostCmd = false, 0, 0
local ROSTER_EVERY, HOSTCMD_EVERY = 10, 3
-- Set by main.lua: a player is (still) in the session / has gone / the host
-- no longer knows this game.
M.onPlayer, M.onPlayerLeft, M.onDropped = nil, nil, nil
-- Set by main.lua: coopnet's linklost for a slot, (slot, why).
M.onLinkEvent = nil
-- Set by main.lua: the host's savecut reached this guest (M.afterNet).
M.onSaveCut = nil
-- The guest's copy of the host's world, "<host name>-<world>", saved each time the host
-- saves: either player can host it later and each keeps their own things (user
-- 2026-12-05, a player wanted to swap host). In the guest's copy the guest is the player.
local hostCopy
-- A copy this player has hosted since is a world of its own: it is left as it is, and the
-- host's goes into "<host name>-<world> (2)" (both played on, upstream 0.2.93). Section
-- copies in state.json: name -> the id of the host's world this game wrote there as a
-- guest. No entry, but a file: not ours to write over.
--   CP.ask = { at = os.time() } until coopnet has listed the worlds there are
--   CP.lists: lists asked for and not all here yet; CP.rows and CP.sp: the one coming in,
--   M.worlds and M.spSlots once it is whole (two asked for close together were added up)
--   CP.first: this session has not written the copy yet
local CP = { WAIT = 10, lists = 0, listAt = 0, rows = {}, sp = {} }
local function namePart(n) return ((n or ""):gsub("[%c\\/:*?\"<>|%.%s]", "_")) end
local function copyPrefix(n) local p = namePart(n) return (p ~= "" and p or "Host") .. "-" end
local joining, lastHello, joinPeer = false, 0, nil
-- A join the player started (menu, IP, invite, Steam's "Join game") ends
-- after JOIN_TIMEOUT s without a welcome: the hello is repeated for ever, and
-- "Joining..." stood with no way to tell a wrong address or a host that is
-- not hosting from a slow one. The rejoins after a lost host or a host that
-- changed world (rejoinFromTitle, hostGoneOnTitle) and the bench's guest wait
-- on purpose for a host that is still loading, so they get no clock. The
-- clock names the attempt it was started for (joinAttempt): only that join
-- can time out, never one started after it.
local JOIN_TIMEOUT = 30
-- joinClock = { attempt = n, at = os.time() }; at is nil until the title
-- screen is up for a join from the command line (Steam's invite / "Join
-- game" with the game closed), so the game's own boot uses none of the 30 s.
local joinAttempt, joinClock = 0, nil
local hostWorld              -- the host's world name, sent before the world file
-- The host's world by what it is, not by its slot (worldIds below): the guest's
-- own things are kept under it. nil from a host that sends none.
local hostWorldId
-- Where the host's world was copied from, by the name-file keys its guests had there
-- (originKeys), "" or nil when it is no copy or an older version made it.
local hostOrigin
-- The host's worlds counted: up by one each time the host leaves the map. It
-- rides on the worldname sent with the world file (hostSend), and a guest
-- takes it over with the file (nextGen until then). prog.lua binds every
-- snapshot to it, so one from a world left behind is not merged into the
-- next (audit #37).
local worldGen, nextGen = 0, nil
function M.worldGen() return worldGen end
local pendingLoad                -- slot name to load once on the title screen
local pendingNew                 -- world name to create once on the title screen

-- What the menu shows.
M.worlds, M.spSlots = {}, {}
-- Set by friends.lua: a host we joined, and Steam's "Join game"; by main.lua:
-- the multiplayer session ended (back on the title screen).
M.onJoinedHost, M.onJoinRequest, M.onLeave = nil, nil, nil
-- The player's own name (menu, hello/welcome, LAN) and the other player's.
-- M.peerName is the host's name on a guest and the first guest's on the host
-- (what the one "other player" was); M.nameOf(slot) is anyone's.
M.playerName, M.peerName = "", nil
-- "online" (Steam) or "lan" while hosting.
M.hostMode = nil
-- LAN servers heard recently: addr -> { addr, world, name, version, t }.
M.lanServers = {}
local LAN_SECONDS = 6
local LEAVE_SECONDS = 5
local wasInMp, onTitleSince = false, nil
-- The host leaving its world (Load in the Esc menu, back to the title to play
-- another slot) tells the guest, which goes to the title and joins again: the
-- host's next world comes over the usual join. Loading it inside the old
-- world crashed the guest (2026-11-17), so the way goes through the title.
local moveSent = false          -- host: told the guest about this departure
local followHost = false        -- guest: the host left, follow once settled
local FOLLOW_AFTER = 10         -- s in the world before the guest leaves it
-- Guest: the host left its world while this game was receiving or loading the
-- world file, which is then a save of the world the host has left. Once in
-- it the guest follows like one that was playing there.
local staleWorld = false
local progressTotal          -- size of the file M.progress is about: another size is another file
-- A world being loaded from the title screen: the title shows ("Empty") for
-- the whole load, and the session must not count as over meanwhile.
local travelingSince
local TRAVEL_LIMIT = 300
-- 2026-11-22: the guest's TravelToWorldWithSaveGame answered true but the game
-- never left the title (9 min, Spelstartare). A load normally leaves "Empty"
-- within 10 s, so a stuck one is asked again.
local travelSlot, travelRetries = nil, 0
local TRAVEL_RETRY_AFTER, TRAVEL_RETRIES = 45, 2
-- A new world left the map once more before it settled (2026-11-21: the
-- session ended 15 s after "New world"); for a while after creating one,
-- leaving the map counts as part of the load.
local CREATE_SECONDS = 90
-- Over once the new world has run this long: left standing, a world the host loaded soon
-- after making one never told the guests to follow, and they stayed behind (upstream 0.2.89).
local CREATED_AFTER = 30
local creatingUntil = 0
-- A world on its way in from the title (the session must not end meanwhile).
local function travelingNow()
    return (travelingSince and os.time() - travelingSince < TRAVEL_LIMIT) or os.time() < creatingUntil
end
-- That, or one asked for and not started yet (waiting for the guard): no
-- join now, it would load this world as a guest (audit #24). Not for the
-- tick's "traveling": the host's hostmove must still go out then.
local function loadingNow()
    return travelingNow() or pendingLoad ~= nil or pendingNew ~= nil
end
local lastLevel
-- Our name goes to the other player during a session (pname), again when it
-- changes and now and then, so it arrives whatever the timing of hello.
local sentName, lastNameSent = nil, 0
local wishSent, wishAt = nil, 0
local function firstLine(s) return s:match("[^\r\n]*") or "" end
-- io\main normally; -coopIo=<name> gives a copy its own (two copies on one PC).
local ioDir = [[ue4ss\Mods\CoopSync\io\main\]]
M.status, M.me, M.code, M.modWarning = "", nil, nil, nil

-- One-off messages ("Deleted x", "Invite copied") fade after a few seconds;
-- progress messages stay until something replaces them.
local STATUS_SECONDS = 6
local STICKY = { kicked = true, full = true, wire_differs = true, disk_full = true, join_timeout = true, joining = true, reconnecting = true, waiting = true, receiving = true, loading = true, loading_host = true, creating = true, restart_to_switch = true }
local statusAt, statusSticky = 0, false

local function status(key, ...)
    M.status = T(key, ...)
    statusAt, statusSticky = os.time(), STICKY[key] or false
end

function M.statusText()
    if M.status == "" then return "" end
    if statusSticky or os.time() - statusAt < STATUS_SECONDS then return M.status end
    return ""
end
M.progress = nil
M.guestSaves = true

-- Looked up every tick in a world: FindAllOf walks every object (0.7 ms a
-- tick, 2026-11-21), so the path is kept and the search only made again when
-- it no longer names a live subsystem (a new world).
local subPath
local function subsystem()
    if subPath then
        local s = StaticFindObject(subPath)
        if s and s:IsValid() then return s end
        subPath = nil
    end
    for _, s in ipairs(FindAllOf("VoyageGameStateSubsystem") or {}) do
        if s:IsValid() then
            subPath = s:GetFullName():match("%S+%s+(%S+)")
            return s
        end
    end
end

-- When the mod last asked for a save (pausemenu hides the save notice then).
function M.lastSaveAt() return lastSave end

local function originOf(name)
    return name and (name:match("^Auto%-(.+)%-%d%d%d%d%d%d%d%d%-%d%d%d%d%d%d$") or name)
end
function M.isAuto(name) return name ~= nil and originOf(name) ~= name end

-- "Slot3" as the menus write slots, an autosave as its world and time.
function M.displayName(name)
    if not M.isAuto(name) then
        local n = tonumber((name or ""):match("^[Ss]lot(%d+)$"))
        return n and T("slot_name", n) or tostring(name)
    end
    local d, t = name:match("(%d%d%d%d%d%d%d%d)%-(%d%d%d%d%d%d)$")
    local when = string.format("%s-%s-%s %s:%s", d:sub(1, 4), d:sub(5, 6), d:sub(7, 8), t:sub(1, 2), t:sub(3, 4))
    return T("autosave_entry", M.displayName(originOf(name)), when)
end

-- Newest first, from coopnet's list.
function M.autosaves()
    local out = {}
    for _, w in ipairs(M.worlds) do if M.isAuto(w.name) then out[#out + 1] = w end end
    table.sort(out, function(a, b) return (a.time or 0) > (b.time or 0) end)
    return out
end

-- The newest autosave of a world, when it is newer than the world's own save by more
-- than NEWER_BY seconds: played on after the last Save, which loading the slot lost
-- without a word (upstream 0.2.92, report 20261224-123811).
M.NEWER_BY = 60
function M.newerAutosave(name)
    if not name or M.isAuto(name) then return nil end
    local own
    for _, w in ipairs(M.worlds) do if w.name == name then own = w end end
    if not (own and own.time) then return nil end
    local since = tonumber(store.getIn("slotSince", name)) or 0
    for _, w in ipairs(M.autosaves()) do
        if originOf(w.name):lower() == name:lower() then
            local t = w.time or 0
            if not (t - own.time >= M.NEWER_BY and t > since) then return nil, own end
            -- An earlier world of this slot, played on from its autosave: not this one's.
            if M.idOf(w.name) == M.idOf(name) then return w, own end
        end
    end
end
-- The host's worlds by what they are, not by their slot: the guests keep
-- their own things (inventory, skills, place) under this id. A world saved
-- into another slot keeps its id there, so the guests in it keep theirs, and
-- the world that slot held before keeps its own under its old id. Under the
-- slot name, saving a test world into the real slot made the guests write
-- the test world's things over their real ones (user 2026-12-17).
-- Section worldIds in state.json: slot name -> id. A slot without an entry
-- is its own id (the slot name), as every world was before, so the files
-- the guests already have keep their names. An autosave has an entry of its
-- own: it outlives its slot's world, and taken by the slot it gave the guests
-- the next world's things.
local function worldIdOf(name)
    local o = originOf(name)
    if not o then return nil end
    for _, n in ipairs({ name, o }) do
        local id = store.getIn("worldIds", n)
        if type(id) == "string" and id ~= "" then return id end
    end
    return o
end
function M.worldId() return home and LV.id end
-- The played world's slot when no other world came into it since this version keeps track
-- (slotSince): what an older version filed under the slot's name is this world's.
function M.sameSlot() return home and not store.getIn("slotSince", home) and home or nil end
M.idOf = worldIdOf

-- Another world comes into this slot, or it is emptied: its autosaves keep the id they have
-- now. Not those from before the last such change (slotSince): whose they are is not known.
function LV.keepIds(slot)
    local since, id = tonumber(store.getIn("slotSince", slot)) or 0, worldIdOf(slot)
    for _, w in ipairs(M.worlds) do
        if M.isAuto(w.name) and originOf(w.name):lower() == slot:lower() and (w.time or 0) > since
            and not store.getIn("worldIds", w.name) then
            store.setIn("worldIds", w.name, id)
        end
    end
end

-- Another world comes into this slot with its file's old time: the autosaves there are
-- of the world that was in it before (a deleted one's outlive it).
local function newInSlot(name, from)
    LV.keepIds(name)
    store.setIn("slotSince", name, os.time())
    require("pending").newWorld(name, from)
end

-- The bench's own world keeps saving into itself.
local function nextSaveName()
    if firstSave or world == "testbank" then return world end
    return "Auto-" .. home .. "-" .. os.date("%Y%m%d-%H%M%S")
end

-- No worldname here: on a world change (loadWorld, newWorldFromGame) a
-- broadcast reached guests still in the old world, and their inventory save
-- wrote the old world's things under the next world's key (audit #21). The
-- next world's name goes to each guest before its file (hostSend).
local function setWorld(name)
    world, home = name, originOf(name)
    LV.id = worldIdOf(name)
end

-- A guest's copy is hosted later under an id of its own, and a third player's things are in
-- the file of the world it came from: under that world's id, which the copy's name does not
-- tell. Section copiedFrom in state.json: the copy's id -> the keys (M.guestNameKey) of the
-- world it is a copy of, and of the one that was copied from, "/" between them.
local ORIGINS = 4
local function originKeys(s)
    local out = {}
    for k in (s or ""):gmatch("[^/]+") do
        -- From another game, and part of a file's name here.
        if #out < ORIGINS and #k <= 200 and k:sub(1, 5) == "name_" then out[#out + 1] = namePart(k) end
    end
    return out
end
-- The world in slot `name` is written over or deleted: its entry goes, unless the same
-- world is in another slot as well.
local function dropOrigin(name)
    local id = store.getIn("worldIds", name)
    if not id or not store.getIn("copiedFrom", id) then return end
    for slot, other in pairs(store.get("worldIds")) do
        if other == id and slot ~= name then return end
    end
    store.setIn("copiedFrom", id, nil)
end
-- An autosave is gone.
function LV.forget(name)
    dropOrigin(name)
    if store.getIn("worldIds", name) then store.setIn("worldIds", name, nil) end
end
-- The last fields of "worldname": the id, and the keys when it is a copy.
local function idAndOrigin()
    local id = M.worldId() or ""
    local from = store.getIn("copiedFrom", id)
    if from then return id, from end
    return id
end

-- A new world's id: never a slot name, so no guest file of an earlier world
-- in the same slot is taken for it.
local function freshWorldId()
    return "w" .. os.date("%Y%m%d%H%M%S") .. tostring(math.random(100, 999))
end

-- Names Windows may take for one file: lower() knows a-z only, so other letters all count
-- as the same (at worst a number too many).
function CP.fold(name) return (name:lower():gsub("[\128-\255]+", "?")) end
-- The name for the guest's copy, by M.worlds as just listed.
function CP.pick(base, id)
    local there, last, most = {}, 1, 1
    for _, w in ipairs(M.worlds) do
        local f = CP.fold(w.name)
        there[f] = true
        local n = f:sub(1, #CP.fold(base)) == CP.fold(base) and tonumber(f:sub(#CP.fold(base) + 1):match("^ %((%d%d?%d?)%)$"))
        most = math.max(most, n or 1)
    end
    local function name(n) return n == 1 and base or base .. " (" .. n .. ")" end
    -- One written before may lie behind a gap (a copy deleted by hand).
    for n = 1, most do
        if there[CP.fold(name(n))] then
            last = n
            if store.getIn("copies", name(n)) == id then return name(n) end
        end
    end
    for n = 1, last + 1 do
        if not there[CP.fold(name(n))] then return name(n) end
    end
end
-- Guest: the host has saved the world `base` is the copy of.
function CP.heard(base)
    -- Never nil: a file without an entry would pass for this world's copy.
    local id = hostWorldId or hostWorld or base
    if CP.base == base and CP.id == id and hostCopy then return end
    CP.base, CP.id, hostCopy = base, id, nil
    CP.ask = { at = os.time() }
    M.refresh()
end
function CP.listed()
    CP.lists = math.max(0, CP.lists - 1)
    if not CP.ask or CP.lists > 0 or role ~= "guest" then return end
    CP.ask, CP.first, hostCopy = nil, true, CP.pick(CP.base, CP.id)
    log("the host's world is kept here as %s", hostCopy)
end
-- The guest's save of it is asked for.
function CP.saved()
    store.setIn("copies", hostCopy, CP.id)
    if not CP.first then return end
    CP.first = false
    -- What was kept under the name is of the world that was there: hosted without a save, or
    -- deleted. And a name renamed away took its id along (M.renameWorld).
    newInSlot(hostCopy)
    dropOrigin(hostCopy)
    local id, from = freshWorldId(), originKeys((M.guestNameKey() or "") .. "/" .. (hostOrigin or ""))
    store.setIn("worldIds", hostCopy, id)
    if from[1] then store.setIn("copiedFrom", id, table.concat(from, "/")) end
end
function CP.forget() CP.ask, CP.base, CP.id, hostCopy = nil, nil, nil, nil end
-- Written by this player as the host (an autosave of it too): theirs from now on.
function CP.hosted(name)
    if store.getIn("copies", originOf(name)) then store.setIn("copies", originOf(name), nil) end
end

-- UE4SS's own mods, and those that are off or not there, change nothing in the game: they
-- were told as a difference all the same (upstream 0.2.61, 0.2.68). CoopSync's version is
-- compared on its own.
function CP.loads(name)
    local own = " CoopSync ActorDumperMod BPML_GenericFunctions BPModLoaderMod CheatManagerEnablerMod "
        .. "ConsoleCommandsMod ConsoleEnablerMod Keybinds LineTraceMod SplitScreenMod jsbLuaProfilerMod shared "
    if own:find(" " .. name .. " ", 1, true) then return false end
    for _, p in ipairs({ "/Scripts/main.lua", "/dlls/main.dll" }) do
        local f = io.open("ue4ss/Mods/" .. name .. p, "r")
        if f then f:close() return true end
    end
    return false
end

local function readModList()
    local f = io.open("ue4ss/Mods/mods.txt", "r")
    if not f then return "" end
    local mods = {}
    for line in f:lines() do
        local name, on = line:match("^%s*([^;:%s][^:]-)%s*:%s*(%d)")
        if name and on == "1" and CP.loads(name) then mods[#mods + 1] = name .. ":" .. on end
    end
    f:close()
    table.sort(mods)
    return table.concat(mods, ",")
end

local function compareMods(theirs, theirVersion)
    local mine, other = {}, {}
    for e in readModList():gmatch("[^,]+") do mine[e] = true end
    for e in (theirs or ""):gmatch("[^,]+") do other[e] = true end
    local diff = {}
    for e in pairs(mine) do if not other[e] then diff[#diff + 1] = T("only_here", e) end end
    for e in pairs(other) do if not mine[e] then diff[#diff + 1] = T("only_there", e) end end
    if theirVersion ~= M.VERSION then diff[#diff + 1] = T("version", M.VERSION, tostring(theirVersion)) end
    table.sort(diff)
    local text = #diff > 0 and table.concat(diff, "; ") or nil
    if text then log("mods differ: %s", text) end
    return text
end

function M.nameOf(id)
    local p = M.players[tonumber(id) or -1]
    return p and p.name or nil
end
function M.hostName() return M.nameOf(1) end
function M.playerCount()
    local n = 0
    for _ in pairs(M.players) do n = n + 1 end
    return n
end
function M.guestCount()
    local n = 0
    for id in pairs(M.players) do if id ~= net.me then n = n + 1 end end
    return n
end

-- The warning line of the menu: on the host one part per guest that differs.
local function rebuildWarning()
    local parts = {}
    for id, p in pairs(M.players) do
        if p.mods then parts[#parts + 1] = (role == "host" and ((p.name or ("#" .. id)) .. ": ") or "") .. p.mods end
    end
    table.sort(parts)
    M.modWarning = #parts > 0 and table.concat(parts, " | ") or nil
end

local function refreshPeerName()
    if role == "guest" then
        M.peerName = M.nameOf(1)
        return
    end
    M.peerName = nil
    for id = 2, MAX_PLAYERS do
        if M.players[id] and M.players[id].name then M.peerName = M.players[id].name break end
    end
end

-- net.alone (net.lua): hosting with no guest in, so game lines are not
-- written. Set the moment the roster or the role changes: the welcome to a
-- player that just came goes out in the same frame as its "peer".
local function syncAlone()
    net.alone = role == "host" and M.guestCount() == 0
end

-- colour: from the host's roster; the host gives them out itself (colors.lua).
local function setPlayer(id, name, link, epoch, colour)
    local p = M.players[id]
    if p and epoch and p.epoch ~= epoch then
        -- Another player in a slot that became free: nothing of the last one stays.
        if M.onPlayerLeft then pcall(M.onPlayerLeft, id) end
        if p.noticed then pcall(notice.left, p.name) end
        p = nil
    end
    if not p then
        p = { epoch = epoch or 0 }
        M.players[id] = p
    end
    if name and name ~= "" then p.name = name end
    if link then p.link = link end
    if colour then p.colour = colour end
    if role == "host" then colors.assign(M.players) end
    refreshPeerName()
    syncAlone()
    if id ~= net.me and not p.noticed then
        if not notice.active() then
            -- Here before this game settled in its world: one of those
            -- already there, no note.
            p.noticed = true
        elseif p.ready and p.name then
            p.noticed = true
            pcall(notice.joined, p.name)
        end
    end
    if id ~= net.me and M.onPlayer then pcall(M.onPlayer, id, p.name, p.epoch) end
    return p
end

local function dropPlayer(id)
    if not M.players[id] then return end
    if M.players[id].noticed then pcall(notice.left, M.players[id].name) end
    M.players[id] = nil
    waiting[id], sending[id] = nil, nil
    if saveJob then saveJob.targets[id] = nil end
    refreshPeerName()
    rebuildWarning()
    syncAlone()
    if M.onPlayerLeft then pcall(M.onPlayerLeft, id) end
end

-- Host: who is here, to every guest. Guests hear nothing from coopnet about
-- each other, so this is how they learn of a player that came or went.
local function sendRoster()
    lastRoster, rosterDirty = os.time(), false
    colors.assign(M.players)
    local f = { 1, 0, M.playerName ~= "" and M.playerName or "-", M.players[1] and M.players[1].colour or "-" }
    for id = 2, MAX_PLAYERS do
        local p = M.players[id]
        if p then
            f[#f + 1] = id
            f[#f + 1] = p.epoch
            f[#f + 1] = (p.name and p.name ~= "") and p.name or "-"
            f[#f + 1] = p.colour or "-"
        end
    end
    net.send("roster", table.unpack(f))
end

local function loadSlot(slot)
    local save = UEHelpers.GetGameplayStatics():LoadGameFromSlot(slot, 0)
    if not (save and save:IsValid()) then
        log.warn("LoadGameFromSlot(%s): does not exist", slot)
        status("not_found", slot)
        return false
    end
    local gi = UEHelpers.GetGameInstance()
    local okS, st = pcall(function() return gi:GetCurrentState():ToString() end)
    local ok = gi:TravelToWorldWithSaveGame(MAP, save, slot, { InternalId = 0 })
    log("loading %s: %s (state %s)", slot, tostring(ok), okS and tostring(st) or "?")
    if ok then
        travelingSince = os.time()
        if travelSlot ~= slot then travelSlot, travelRetries = slot, 0 end
    end
    return ok
end

-- coopnet moves the worlds into SaveGames\Coop when the guard goes on (they live
-- outside SaveGames between sessions, out of singleplayer's reach); a world is
-- loaded once that is done, or after GUARD_WAIT if coopnet does not answer.
-- coopnet empties out.log when it starts, so a question sent before that is lost:
-- on the bench coopnet came up 22 s after the mod and the world was loaded
-- without the guard and not found (2026-11-30). The question is repeated.
local GUARD_WAIT, GUARD_ASK_AGAIN = 30, 3
local guardReady, guardAskedAt, guardLastAsk = false, nil, 0
local function askGuard()
    guardReady, guardAskedAt, guardLastAsk = false, os.time(), os.time()
    net.send("save", "guard", "on")
end

local function becomeRole(r, w)
    local was = role
    role = r
    M.kicked = false
    if r == "host" then
        -- Slot 1 at once: coopnet says so too (steam|0|slot), but not again
        -- when it is already hosting.
        net.me, lastHostCmd = net.HOST, 0
        -- A new world from the Esc menu goes through here mid-session: the
        -- guests and the ones waiting for the world stay (coopnet keeps them).
        if was ~= "host" then
            M.players, waiting, saveJob, sending = {}, {}, nil, {}
            M.players[1] = { name = M.playerName, epoch = 0 }
        end
    end
    syncAlone()
    setWorld(w)
    firstSave, saveWatch = false, nil
    setRole(r)
    askGuard()
end

function M.init(netModule, logFn, levelNameFn, setRoleFn, ioName, cachedLevelFn)
    net, log, levelName, setRole = netModule, log.of(logFn), levelNameFn, setRoleFn
    if cachedLevelFn then
        cachedLevel = function() return cachedLevelFn() or levelName() end
    end
    ioDir = [[ue4ss\Mods\CoopSync\io\]] .. ioName .. [[\]]
    store.init(ioName, logFn)
    -- Until 0.3.27 each in a file of its own.
    store.migrate("spelarnamn.txt", function(s) store.set("playerName", (firstLine(s):gsub("[|\r\n]", ""))) end)
    store.migrate("senaste_ip.txt", function(s) store.set("lastJoinAddress", (firstLine(s):gsub("%s", ""))) end)
    local name = store.get("playerName")
    if type(name) == "string" then M.playerName = name:gsub("[|\r\n]", "") end
end

function M.setPlayerName(name)
    name = (name or ""):gsub("[|\r\n]", ""):gsub("^%s+", ""):gsub("%s+$", "")
    if name == "" then return false end
    if name == M.playerName then return true end
    -- A copy of a world is named after its player ("<name>-<world>"): the names
    -- had before are kept, or a copy made under one was no longer known as own.
    if M.playerName ~= "" then
        local former = { M.playerName }
        for _, n in ipairs(store.get("formerNames") or {}) do
            if n ~= name and n ~= M.playerName and #former < 10 then former[#former + 1] = n end
        end
        store.set("formerNames", former)
    end
    M.playerName = name
    store.set("playerName", name)
    return true
end
-- What a copy of this player's own begins with: by the name now, then the former ones.
local function ownPrefixes()
    local out = { copyPrefix(M.playerName) }
    for _, n in ipairs(store.get("formerNames") or {}) do out[#out + 1] = copyPrefix(n) end
    return out
end

-- Joining a LAN host by address (another network over Tailscale carries no
-- broadcast, so the host is never found by itself). The last address is kept.
M.lastIp = ""
local LAN_PORT = 47020
function M.loadLastIp()
    local addr = store.get("lastJoinAddress")
    if type(addr) == "string" then M.lastIp = addr:gsub("%s", "") end
    return M.lastIp
end
function M.joinIp(text)
    local addr = (text or ""):gsub("%s", "")
    if not (addr:match("^[%w%.%-]+$") or addr:match("^[%w%.%-]+:%d+$")) then
        status("bad_ip")
        return false
    end
    M.lastIp = addr
    store.set("lastJoinAddress", addr)
    if not addr:find(":", 1, true) then addr = addr .. ":" .. LAN_PORT end
    return M.join("lan:" .. addr)
end

function M.lanList()
    local out = {}
    for _, s in pairs(M.lanServers) do
        if os.time() - s.t <= LAN_SECONDS then out[#out + 1] = s end
    end
    table.sort(out, function(a, b) return a.world < b.world end)
    return out
end

function M.deleteWorld(name)
    -- A slot emptied: a world made in it later gets an id of its own.
    if name and not M.isAuto(name) then
        LV.keepIds(name)
        dropOrigin(name)
        store.setIn("worldIds", name, nil)
        store.setIn("copies", name, nil)
    end
    if name then require("pending").drop(name) end
    net.send("save", "delete", name)
end

function M.role() return role end
function M.world() return world end
function M.home() return home end
-- A guest in a world copied from one it hosted itself ("<own name>-<world>"): the
-- world it came from, whose host file holds its things (user 2026-12-05).
function M.ownOrigin()
    if role ~= "guest" or not hostWorld then return nil end
    for _, p in ipairs(ownPrefixes()) do
        if hostWorld:sub(1, #p) == p and #hostWorld > #p then return hostWorld:sub(#p + 1) end
    end
end
-- A copy's name without the number CP.pick gave it, nil when it has none.
function M.unnumbered(name) return name and name:match("^(.+) %(%d+%)$") end
-- A guest in a copy another guest made ("<first host>-<world>", audit #22):
-- its things are in the name file written as the first host's guest in that
-- world. The name says neither where the host's name ends nor whether it is a
-- copy, so every "-" gives a key, left to right; the split of the own name is
-- ownOrigin's. nil when there is none.
function M.copyNameKeys()
    if role ~= "guest" or not hostWorld then return nil end
    -- Told by the host: exact, so the name is not guessed from. A file by the slot's name
    -- may be of an earlier world there.
    local told = originKeys(hostOrigin)
    if told[1] then return told end
    local keys, own = {}, {}
    for _, p in ipairs(ownPrefixes()) do own[p] = true end
    local i = hostWorld:find("-", 2, true)
    while i and i < #hostWorld do
        local prefix = hostWorld:sub(1, i)
        if not own[prefix] then
            local rest = hostWorld:sub(i + 1)
            for _, w in ipairs({ rest, M.unnumbered(rest) }) do
                keys[#keys + 1] = "name_" .. namePart(hostWorld:sub(1, i - 1)) .. "_" .. w:gsub("[^%w_-]", "_")
            end
        end
        i = hostWorld:find("-", i + 1, true)
    end
    return keys[1] and keys or nil
end
function M.hostCopy() return hostCopy end
-- The same host's world by its player name: the key above follows the way in (Steam
-- id, LAN address, which changes), and a friend coming back another way started empty.
function M.guestNameKey()
    if role ~= "guest" or not hostWorld or not M.peerName or M.peerName == "" then return nil end
    return "name_" .. namePart(M.peerName) .. "_" .. (hostWorldId or hostWorld):gsub("[^%w_-]", "_")
end
-- The guest keeps its own inventory per host and world: the world's id
-- (worldIds), which is its slot name for every world older than the ids.
function M.guestKey()
    if role ~= "guest" or not hostWorld then return nil end
    return ((joinPeer or "okand"):gsub("[^%w_-]", "_")) .. "_" .. (hostWorldId or hostWorld):gsub("[^%w_-]", "_")
end

local COOPNET = [[ue4ss\Mods\CoopSync\coopnet\coopnet.exe]]
local STEAM_DLL = [[..\..\..\Engine\Binaries\ThirdParty\Steamworks\Steamv164\Win64\steam_api64.dll]]

-- coopnet empties the file before it writes the time anew: read just then, the last time
-- seen counts, or a second coopnet was started beside a live one (upstream 0.2.93). None
-- seen yet: the file as if just written, startCoopnet looks again.
local lastBeat
local function coopnetAlive()
    local f = io.open(ioDir .. "coopnet.alive", "r")
    if not f then lastBeat = nil return false end
    lastBeat = tonumber(f:read("*l") or "") or lastBeat or os.time()
    f:close()
    return os.time() - lastBeat < 10
end

-- A normal start (no test bench) runs coopnet.exe next to the mod; it quits
-- by itself when the game closes. A sign of life may be the last one of the
-- coopnet before (it ended with the last game, seconds ago): looked at again
-- once that one would be too old, and started then if nobody renewed it.
local ALIVE_AGAIN = 12
local aliveCheckAt
function M.startCoopnet()
    aliveCheckAt = nil
    if coopnetAlive() then
        log("coopnet already running")
        aliveCheckAt = os.clock() + ALIVE_AGAIN
        return
    end
    local f = io.open(COOPNET, "rb")
    if not f then log.warn("coopnet.exe missing") status("no_coopnet") return end
    f:close()
    local cmd = string.format('start "" /B "%s" --watchgame --dir "%s" --dll "%s"', COOPNET, ioDir:sub(1, -2), STEAM_DLL)
    local ok, err = pcall(os.execute, cmd)
    log("starting coopnet: %s", ok and "ok" or tostring(err))
end

-- Command line (test bench): -coopRole=host -coopSlot=<slot> loads directly,
-- -coopJoin=<steamid|udp> joins as soon as the title screen is up.
-- -coopHost=<world> (Spelstartare's split screen) hosts that multiplayer world
-- as soon as the title screen is up, without clicking through the menu.
function M.fromCommandLine(cmdRole, cmdSlot, cmdJoin, cmdHost)
    if cmdHost then
        becomeRole("host", cmdHost)
        -- Without Steam (a headless server under wine) a LAN host; coopnet's
        -- "nosteam" may also come later (handle switches it then).
        M.hostMode = M.noSteam and "lan" or "online"
        status("loading", cmdHost)
        pendingLoad = "Coop/" .. cmdHost
    elseif cmdJoin then
        M.join(cmdJoin)
        if cmdRole or cmdJoin == "udp" then
            -- The bench's guest, started together with the host's game, which
            -- may take longer than the join timeout to be up: waits like before.
            joinClock = nil
        else
            -- Steam started the game for an invite or "Join game"
            -- (coopnet's rich presence connect = -coopJoin=<host>): the host
            -- is hosting already, a stale invite must end like any join. The
            -- clock starts on the title screen, this runs at mod load.
            if joinClock then joinClock.at = nil end
        end
    elseif cmdRole == "host" and cmdSlot then
        becomeRole("host", cmdSlot:match("^Coop/(.+)$") or cmdSlot)
        pendingLoad = cmdSlot
    elseif cmdRole == "host" then
        becomeRole("host", "testbank")
        pendingLoad = cmdSlot
    elseif cmdRole then
        -- The bench's guest: through the same hello as any other (its coopnet
        -- knows the host as --peer).
        M.join("udp")
        joinClock = nil
    end
end

function M.refresh()
    -- An answer that never came (coopnet started over) is not waited for for ever.
    if os.time() - CP.listAt >= CP.WAIT then CP.lists, CP.rows, CP.sp = 0, {}, {} end
    CP.lists, CP.listAt = CP.lists + 1, os.time()
    net.send("save", "list")
    net.send("save", "splist")
end

-- Tells coopnet to host, again every few seconds while hosting: coopnet may
-- have started (or started over) after the first time, and without a session
-- it passes nothing on. On the LAN the announcement carries the world played now.
local function hostCommand()
    lastHostCmd = os.time()
    if M.hostMode == "lan" then
        net.send("steam", "lanhost", home or world or "", M.playerName, M.VERSION, M.playerLimit)
    else
        net.send("steam", "host", M.playerLimit, M.VERSION)
    end
end

-- The host command again with the next tick (a new player limit).
function M.resendHost() lastHostCmd = 0 end

local function startHosting(name, mode)
    -- Without Steam (coopnet runs on its LAN link only) every host is a LAN host.
    M.hostMode = M.noSteam and "lan" or mode or "online"
    hostCommand()
end

function M.host(name, mode)
    becomeRole("host", name)
    startHosting(name, mode)
    status("loading", name)
    pendingLoad = "Coop/" .. name
    return true
end

-- A world name becomes a file name in SaveGames\Coop and travels in the
-- "|"-separated lines to coopnet, so those characters are refused.
local function cleanName(name)
    name = (name or ""):gsub("^%s+", ""):gsub("%s+$", "")
    if name == "" or name == CLIENT or name:find('[\\/:*?"<>|]') or name:sub(1, 1) == "." then
        status("bad_name")
        return nil
    end
    return name
end

-- From coopnet's list: between sessions the files are outside SaveGames.
local function worldExists(name)
    for _, w in ipairs(M.worlds) do
        if w.name:lower() == name:lower() then return true end
    end
    return false
end

function M.renameWorld(old, new)
    new = cleanName(new)
    if not new then return false end
    if new == old then return true end
    if worldExists(new) then status("name_taken", new) return false end
    newInSlot(new, old)
    -- The same world still: the guests keep their things, and their copy of a world that
    -- once had this name is not taken for one of this.
    store.setIn("worldIds", new, worldIdOf(old))
    if M.isAuto(old) then store.setIn("worldIds", old, nil) end
    store.setIn("copies", old, nil)
    store.setIn("copies", new, nil)
    net.send("save", "rename", old, new)
    return true
end

-- Returns false (and says why) when the name cannot be used.
function M.newWorld(name, mode)
    name = cleanName(name)
    if not name then return false end
    if worldExists(name) then status("name_taken", name) return false end
    becomeRole("host", name)
    startHosting(name, mode)
    status("creating", name)
    -- An empty save game starts the game from the beginning. Passing a Lua
    -- table as FGameProgress to TravelToWorldWithGameProgess crashes the game.
    local slot = "Coop/" .. name
    local ok, res = pcall(function()
        local save = UEHelpers.GetGameplayStatics():CreateSaveGameObject(StaticFindObject("/Script/Voyage.VoyageSaveGame"))
        save:SetToDefaults()
        save:SetSlotName(slot)
        return UEHelpers.GetGameInstance():TravelToWorldWithSaveGame(MAP, save, slot, { InternalId = 0 })
    end)
    log("new world %s: %s", name, tostring(res))
    if res then creatingUntil = os.time() + CREATE_SECONDS end
    -- The first periodic save writes Coop/<name>.sav (also with the
    -- periodic saves off: the world needs its file).
    lastSave = -1e9
    firstSave = true
    require("pending").newWorld(name)
    if res then
        LV.keepIds(name)
        store.setIn("slotSince", name, os.time())
        LV.id = freshWorldId()
        store.setIn("worldIds", name, LV.id)
    end
    return true
end

-- Set by main.lua: false while the game still puts a loaded world together
-- (cableload.lua); a save then takes the cables out of it.
M.maySave = nil
local function mustWait() return M.maySave ~= nil and not M.maySave() end
local queuedSave            -- the Esc menu's save asked for meanwhile
-- While the game still writes a save it refuses the next one: the host's Save
-- in the second of an autosave said "failed" (two copies on one PC, 2026-12-19).
local function stillSaving(sub)
    local ok, pending = pcall(function() return sub:HasPendingSaveGame() end)
    return ok and pending == true
end

local function requestSave(sub, name, why)
    local slot = "Coop/" .. name
    local okT, since = pcall(function() return sub:GetTimeSinceLastSave() end)
    local ok, res = pcall(function() return sub:RequestSaveGame(slot) end)
    log("saving %s%s: %s", slot, why, tostring(res))
    if ok and res then
        -- Only now: refused, a new world would never get its own file.
        firstSave = false
        CP.hosted(name)
        if M.isAuto(name) then store.setIn("worldIds", name, LV.id) end
        saveWatch = { slot = slot, name = name, at = os.clock(), tries = 1, menu = why == " (menu)", quiet = why == " (quiet)",
            since = okT and since or 1e9, waiting = require("pending").snapshot() }
    end
    return ok and res
end

-- The host's Save in the Esc menu: into one of the ten slots, which from then
-- on is the world being played.
function M.saveNow(name)
    if role ~= "host" or not world or pendingLoad then return false end
    local sub = subsystem()
    if not sub then return false end
    local loading = mustWait()
    if loading or stillSaving(sub) then
        log("saving %s waits until %s", name, loading and "the loaded world is put together" or "the save before it is written")
        queuedSave, M.saveResult = name, "saving"
        return true
    end
    queuedSave = nil
    lastSave = os.time()
    if not requestSave(sub, name, " (menu)") then
        M.saveResult = "failed"
        return false
    end
    M.saveResult = "saving"
    local was = home
    -- The world keeps its id in the slot it now goes to: the guests in it
    -- keep their things, and what they had in the world that slot held
    -- stays theirs under that world's id.
    -- An old autosave saved back into its own slot too: another world may be there by now.
    local id, slot = LV.id, originOf(name)
    if worldIdOf(slot) ~= id then
        LV.keepIds(slot)
        store.setIn("slotSince", slot, os.time())
        store.setIn("worldIds", slot, id)
    end
    require("pending").carry(name)
    setWorld(name)
    LV.id = id
    -- The new slot name goes to the guests (their copies of a world are named
    -- after it); the id is the same, so their files stay the same.
    if was and home ~= was then pcall(net.send, "worldname", home, "", idAndOrigin()) end
    -- The guest's copy follows the host's own saves too.
    hostSaved = false
    net.send("hsaved", M.playerName or "", home or "")
    return true
end

-- Host: an autosave before the world is left. True while there is one to wait for
-- (M.leaveResult "saving", then "saved" or "failed"). None with the player's autosaves off
-- (a new world still gets its file), nor in the first minute, as for the periodic saves.
function M.leaveSave(gap)
    if LV.job then return true end
    M.leaveResult = nil
    if role ~= "host" or not world or pendingLoad or pendingNew or levelName() ~= MAP then return false end
    if not inWorldSince then return false end
    -- One already on its way is waited for: it holds the world as it is now.
    local under = saveWatch ~= nil or queuedSave ~= nil
    if not under then
        if os.time() - inWorldSince <= 60 then return false end
        if LV.written and os.time() - LV.written.at < (gap or LV.GAP) then
            M.leaveResult = "saved"
            return false
        end
        if not hostEvery() and not firstSave then return false end
    end
    LV.job = { at = os.clock(), before = LV.written, asked = under }
    M.leaveResult = "saving"
    return true
end

-- fn leaves the world, and runs once the save is written. Not written: failed() asks the
-- player, and the world stays as it is until they answer.
function M.saveThen(fn, failed)
    if LV.job and LV.job.fn then return end
    if not M.leaveSave(0) then return fn() end
    LV.job.fn, LV.job.failed = fn, failed
end

-- On the way to another world, while this one is written.
function M.leaving() return LV.job ~= nil and LV.job.fn ~= nil end

-- What the exit question says about it.
function M.leaveText()
    if M.leaveResult ~= "saved" then return M.leaveResult and T("leave_" .. M.leaveResult) end
    local name = LV.written and LV.written.name
    return M.isAuto(name) and T("leave_saved") or T("saved", M.displayName(name))
end

function LV.done(result)
    local job = LV.job
    LV.job, M.leaveResult = nil, result
    log("save before leaving: %s", result)
    if not job.fn then return end
    if result == "saved" then job.fn() elseif job.failed then job.failed() end
end

function LV.tick(sub)
    local job = LV.job
    if not job then return end
    -- A second after the save before: checkSave tells a new one by its age going down.
    local okT, since = pcall(function() return sub:GetTimeSinceLastSave() end)
    if not job.asked and not mustWait() and not stillSaving(sub) and not (okT and since < 1) then
        job.asked, lastSave = true, os.time()
        if requestSave(sub, nextSaveName(), " before leaving") then
            net.send("hsaved", M.playerName or "", home or "")
        end
    end
    if job.asked and not saveWatch and not queuedSave then
        LV.done(LV.written ~= job.before and "saved" or "failed")
    elseif os.clock() - job.at > LV.WAIT then
        LV.done("failed")
    end
end

-- Done when the game has no save pending and has saved since the request;
-- otherwise asked again, and in the end reported as failed.
local function checkSave(sub)
    local w = saveWatch
    if not w then return end
    local okP, pending = pcall(function() return sub:HasPendingSaveGame() end)
    local okT, since = pcall(function() return sub:GetTimeSinceLastSave() end)
    local waited = os.clock() - w.at
    if okP and not pending and okT and since < waited + 0.5 and since < w.since then
        saveWatch = nil
        LV.written = { at = os.time(), name = w.name }
        require("pending").savedAs(w.name, w.waiting)
        log("saved %s after %.1f s", w.slot, waited - since)
        if w.menu then M.saveResult = "saved" end
        -- The silent autosave's small "Saved", unless the host turned it off.
        if w.quiet then
            pcall(function()
                local hs = require("hostset")
                if hs.get("savenote") ~= false then require("notice").saved() end
            end)
        end
        -- Not on the way to another world: the one picked may be the oldest autosave, and
        -- would be gone before it is loaded. The next autosave clears up.
        if M.isAuto(w.name) and not (LV.job and LV.job.fn) then net.send("save", "prune", AUTOSAVES()) end
        M.refresh()
        return
    end
    if waited < SAVE_CHECK_AFTER then return end
    if w.tries < SAVE_TRIES then
        local ok, res = pcall(function() return sub:RequestSaveGame(w.slot) end)
        log("save of %s did not arrive (waiting %s), asking again: %s", w.slot, tostring(pending), tostring(res))
        w.at, w.tries, w.since = os.clock(), w.tries + 1, okT and since or w.since
        w.waiting = require("pending").snapshot()
        return
    end
    saveWatch = nil
    log("save of %s was never written", w.slot)
    if w.menu then M.saveResult = "failed" end
end

-- With target (an empty coop slot such as Slot3, picked in the menu) the
-- singleplayer save goes straight into that slot; without, under a dated name
-- in Other worlds. Returns false (and says why) when the slot is taken.
function M.import(index, target)
    if target then
        target = cleanName(target)
        if not target then return false end
        if worldExists(target) then status("name_taken", target) return false end
    end
    status("importing", index)
    if target then newInSlot(target) store.setIn("worldIds", target, freshWorldId()) net.send("save", "import", index, target) else net.send("save", "import", index) end
    return true
end

function M.copyInvite() net.send("steam", "clip") end

-- The guest waits for a host that went away: once back on the title screen
-- (leave), the same join again; it repeats its hello until the host answers.
local rejoinPeer
function M.rejoinFromTitle()
    rejoinPeer = joinPeer
end

-- Host: load a multiplayer world from its last save (the Esc menu's list, the
-- current world too). Through the title screen like the guest, so every
-- module starts over from the save; the guest follows (hostmove).
function M.loadWorld(name)
    name = name or world
    if role ~= "host" or not name or levelName() ~= MAP then return false end
    log("loading %s from the latest save (played %s)", name, tostring(world))
    status("loading", name)
    -- What the teardown removes is not news for the guest.
    pcall(function() require("props").pause() require("drops").pause() end)
    -- The Multiplayer window goes first: its widgets must not outlive the
    -- world they belong to (a load from the window crashed, 2026-12-09).
    pcall(function() require("mpwindow").beforeTravel() end)
    -- world changes on the title screen (tick): until then the old world's
    -- player and saves must not be written under the new name.
    pendingLoad = "Coop/" .. name
    -- Left on purpose, not the bounce of a new world still settling: the guests follow.
    creatingUntil = 0
    pcall(function() UEHelpers.GetGameInstance():GotoInitialState() end)
    return true
end

function M.reloadWorld() return M.loadWorld(world) end

-- Host: a new world from the Esc menu's empty slot, through the title screen
-- like loadWorld; the guest follows (hostmove).
function M.newWorldFromGame(name)
    if role ~= "host" or levelName() ~= MAP or pendingLoad or pendingNew then return false end
    name = cleanName(name)
    if not name then return false end
    if worldExists(name) then status("name_taken", name) return false end
    log("new world %s from the game", name)
    status("creating", name)
    pcall(function() require("props").pause() require("drops").pause() end)
    -- The Multiplayer window goes first: its widgets must not outlive the
    -- world they belong to (a load from the window crashed, 2026-12-09).
    pcall(function() require("mpwindow").beforeTravel() end)
    pendingNew = name
    creatingUntil = 0
    pcall(function() UEHelpers.GetGameInstance():GotoInitialState() end)
    return true
end

function M.isJoining() return joining end
-- A guest on the title screen on its way into the host's world: joining,
-- waiting for or receiving the world, or loading it.
function M.isConnecting()
    return joining or (role == "guest" and cachedLevel() ~= MAP)
end
-- Cancel works until the world starts loading; loaded then it would open the
-- host's world as a singleplayer game.
function M.canCancel()
    return joining or (role == "guest" and cachedLevel() == "Empty" and not pendingLoad
        and not (travelingSince and os.time() - travelingSince < TRAVEL_LIMIT))
end

local leave
function M.join(peer)
    -- Joining from inside a running world loaded the host's world on top of
    -- it, and the guest crashed on objects of the old world (2026-11-17): a
    -- join (Steam's "Join game" too) only starts from the title screen, and
    -- not while a world of the own session is loading there.
    if levelName() == MAP or loadingNow() then
        log.warn("connection to %s denied: inside a world", tostring(peer))
        status("join_in_world")
        -- false: friends.lua keeps a Steam invite refused here for the title.
        return false
    end
    -- A session still open (a host on the title within LEAVE_SECONDS, a
    -- guest joining or following its host) ends first, as on the title: with
    -- wasInMp left set the new join was ended 5 s after its welcome (audit #24).
    if role then
        rejoinPeer = nil
        leave()
    end
    -- On the test bench a friend's id is udp:<port>; the link is fixed there.
    if tostring(peer):match("^udp") then peer = "udp" end
    -- The slot of a session hosted before is not ours any more: with it left
    -- at 1 the hello (to the host only) was never written.
    net.reset()
    M.kicked = false
    M.players, waiting, saveJob, sending, expectWorld = {}, {}, nil, {}, false
    staleWorld, M.progress = false, nil
    role = "guest"
    setWorld(CLIENT)
    setRole("guest")
    joining, lastHello, joinPeer = true, 0, peer
    joinAttempt = joinAttempt + 1
    joinClock = { attempt = joinAttempt, at = os.time() }
    status("joining")
    return true
end

-- The save made for the waiting guests goes to each of them, and to nobody
-- else: a guest already playing that got the file would load it mid-game.
local function hostSend()
    -- The save is done with: the next one may be made at once.
    local job = saveJob
    saveJob = nil
    -- Only the save's name: coopnet finds it in its own Coop folder. A path
    -- from os.getenv is in the ANSI code page and not UTF-8 for coopnet.
    local path = job.name .. ".sav"
    local n = 0
    for id in pairs(job.targets) do
        if M.players[id] then
            net.sendTo(id, "worldname", home, worldGen, idAndOrigin())
            net.sendTo(id, "sendfile", path, CLIENT .. ".sav")
            sending[id] = job.name
            n = n + 1
        end
    end
    log("sending world %s to %d guest(s)", path, n)
end

-- Back on the title screen after a multiplayer world: the session is over.
-- The guard puts singleplayer files back one last time and stops, so
-- singleplayer can be played and saved in the same run.
local autosaveWas            -- the player's own interval, put back when the session ends
local function userSettings()
    for _, o in ipairs(FindAllOf("VoyageGameUserSettings") or {}) do
        if o:IsValid() and not o:GetFullName():find("Default__", 1, true) then return o end
    end
end
local heldAt                 -- the interval set for the session
-- The game's own autosave must come after the mod's (it saves "after N min
-- without a save", with its notice): 15 min, or longer than the host's
-- setting; with the mod's saves off, an hour.
local function sessionInterval()
    local every = role == "host" and hostEvery() or guestEvery()
    if not every then return 60 end
    return math.max(SESSION_AUTOSAVE, math.floor(every / 60) + 10)
end
local function holdAutosave(on)
    -- Asked every tick in a world: the object walk only when there is work.
    local want = on and sessionInterval() or nil
    if (on and autosaveWas and heldAt == want) or (not on and not autosaveWas) then return end
    pcall(function()
        local gus = userSettings()
        if not gus then return end
        if on then
            if not autosaveWas then autosaveWas = gus.CustomSettings.AutoSaveInterval end
            gus.CustomSettings.AutoSaveInterval = want
            heldAt = want
            log("game autosave: %s -> %d min during the session", tostring(autosaveWas), want)
        elseif not on and autosaveWas then
            gus.CustomSettings.AutoSaveInterval = autosaveWas
            log("game autosave back to %s min", tostring(autosaveWas))
            autosaveWas, heldAt = nil, nil
        end
    end)
end

-- The mod's release as shown in the menu, "dev" from the sources.
function M.release()
    local ok, r = pcall(require, "release")
    return ok and type(r) == "string" and r or "dev"
end

-- The host's game does not fit ours (WIRE_SIG or BUILD): leave, and say so.
function M.wireDiffers(hostVersion, hostSig)
    log.warn("the host's build does not fit ours: host %s protocol %s, here %s %s protocol %s: leaving", tostring(hostVersion), tostring(hostSig),
        M.release(), M.BUILD, M.WIRE_SIG)
    joining, rejoinPeer = false, nil
    leave()
    status("wire_differs", tostring(hostVersion))
end

-- The host's copy was declined (why is nil) or did not come.
function M.updateEnded(why, hostVersion)
    leave()
    if why then status("upd_failed", why) else status("wire_differs", tostring(hostVersion)) end
end

leave = function()
    log("multiplayer ended: guard off, role %s reset", tostring(role))
    holdAutosave(false)
    if role == "host" then net.send("hostbye") end
    net.send("save", "guard", "off")
    net.send("steam", "leave")
    net.reset()
    local gone = {}
    for id in pairs(M.players) do gone[#gone + 1] = id end
    M.players, waiting, saveJob, sending, expectWorld, M.modWarning = {}, {}, nil, {}, false, nil
    for _, id in ipairs(gone) do
        if M.onPlayerLeft then pcall(M.onPlayerLeft, id) end
    end
    role, world, home, hostWorld, joinPeer, M.peerName, M.hostMode = nil, nil, nil, nil, nil, nil, nil
    CP.forget()
    hostWorldId, hostOrigin = nil, nil
    firstSave, saveWatch, M.saveResult, nextGen = false, nil, nil, nil
    queuedSave, LV.job, LV.written, M.leaveResult = nil, nil, nil, nil
    wasInMp, onTitleSince, sentName = false, nil, nil
    followHost, staleWorld, joinClock, creatingUntil = false, false, nil, 0
    if M.onLeave then M.onLeave() end
    if rejoinPeer then
        local p = rejoinPeer
        rejoinPeer = nil
        log("reconnecting to %s", tostring(p))
        M.join(p)
        -- The host is gone or loading its next world: waited for however long.
        joinClock = nil
        if joining then status("reconnecting") end
    end
end

-- Waiting to join (again) on the title screen: the game's PRESS ANY KEY is
-- passed by itself, so the menu with the status and Cancel shows at once
-- (user 2026-11-21). Same as the key would do: log the player in, go to the
-- main menu state (tried on the bench).
local lastWelcomeSkip = 0
local function skipWelcome()
    if os.time() - lastWelcomeSkip < 2 then return end
    lastWelcomeSkip = os.time()
    local gi = UEHelpers.GetGameInstance()
    local okS, st = pcall(function() return gi:GetCurrentState():ToString() end)
    if not (okS and st == "Welcome") then return end
    pcall(function() gi:RequestPrimaryLocalPlayerLogin(false) end)
    local ok, err = pcall(function() gi:GotoState(FName("MainMenu")) end)
    if ok then
        log.debug("title: PRESS ANY KEY skipped while connecting: %s", "ok")
    else
        log("title: PRESS ANY KEY skipped while connecting: %s", tostring(err))
    end
end

-- Guest, let in and waiting on the title for the world file, when the host
-- ends its session (hostbye) or no longer knows this game (dropped): no file
-- will come, and the host-lost dialog only exists inside a world. Back to
-- saying hello, as after a host that went away; a host that starts again lets
-- us in, and Cancel still ends it. Returns true when that was the case.
local function hostGoneOnTitle(why)
    if role == "guest" and hostupdate.hostGone() then return true end
    if role ~= "guest" or joining or not expectWorld or levelName() == MAP then return false end
    -- Kicked: the host's !who and hostbye that follow are no reason to come back.
    if M.kicked then return false end
    log("host %s while waiting for the world: reconnecting", why)
    joining, lastHello, expectWorld, M.progress = true, 0, false, nil
    -- The roster goes too, as in leave(): slots are handed out anew in hello
    -- order, and a record kept here could be another player's in the slot we
    -- get next. Not net.reset(): coopnet does not repeat steam|slot for the
    -- same slot (welcome carries it).
    local gone = {}
    for id in pairs(M.players) do gone[#gone + 1] = id end
    M.players, M.modWarning = {}, nil
    for _, id in ipairs(gone) do
        if M.onPlayerLeft then pcall(M.onPlayerLeft, id) end
    end
    status("reconnecting")
    return true
end

-- Guest: the host kicked us. Off the title screen (joining, waiting for the
-- world) the session ends at once; in a world, or with the world loading,
-- tick() takes the game to the title and leave() follows there, as for a
-- guest that quits from the lost-host dialog. Never a rejoin: a hello would
-- only be answered !kicked again.
local kickedGoAt = -100
local function guestKicked()
    if role ~= "guest" then return end
    local first = not M.kicked
    M.kicked = true
    rejoinPeer, followHost, staleWorld = nil, false, false
    status("kicked")
    if not first then return end
    log("host kicked us out: session ends, no reconnection")
    pcall(function() require("bugreport").note("kicked by the host") end)
    local loading = travelingSince and os.time() - travelingSince < TRAVEL_LIMIT
    if levelName() ~= MAP and not loading then
        joining, expectWorld, pendingLoad, M.progress = false, false, nil, nil
        leave()
    else
        -- The load runs on, but nothing may start it again (the stuck-load
        -- retry would reload the host's world after the kick), and the
        -- title-screen leave in tick() must fire even on a first join that
        -- never reached the world (wasInMp was still false then).
        kickedGoAt = -100
        travelSlot, travelRetries, pendingLoad, pendingNew = nil, 0, nil, nil
        joining, wasInMp = false, true
    end
end

-- The guest stops waiting for a host (menu): the session ends here.
function M.cancelJoin()
    if not M.canCancel() then return end
    log.warn("connection aborted")
    joining, rejoinPeer, pendingLoad, pendingNew = false, nil, nil, nil
    leave()
    M.status = ""
end

-- modsync: this guest answered (or did not in time), so its world may go
-- out now. Only that guest: the others wait or play on as they are.
function M.guestReadyNow(id)
    id = tonumber(id)
    if role ~= "host" or not id or id == net.HOST or not M.players[id] then return end
    if not ((saveJob and saveJob.targets[id]) or sending[id]) then waiting[id] = true end
end

function M.tick()
    if aliveCheckAt and os.clock() >= aliveCheckAt then
        aliveCheckAt = nil
        if not coopnetAlive() then
            log("the coopnet that ran has ended")
            M.startCoopnet()
        end
    end
    local level = cachedLevel()
    -- Not while joining: the hello carries the name, and a line ahead of the
    -- hello makes the host's coopnet turn the whole frame away.
    if role and not joining and M.playerName ~= "" and (M.playerName ~= sentName or os.time() - lastNameSent >= 30) then
        sentName, lastNameSent = M.playerName, os.time()
        net.send("pname", M.playerName)
        if role == "host" then
            if M.players[1] then M.players[1].name = M.playerName end
            rosterDirty = true
        end
    end
    -- The colour this player chose (marks.lua, the Settings page): the host
    -- takes it when nobody else has it. Asked again every 30 s while the
    -- roster shows another, so it comes once the colour is free.
    local wish = marks.get("mycolour")
    local mine = role and not joining and wish and wish > 0 and M.players[net.me]
    if mine and mine.colour ~= wish and (wish ~= wishSent or os.time() - wishAt >= 30) then
        wishSent, wishAt = wish, os.time()
        if role == "host" then
            if colors.choose(M.players, net.me, wish) then rosterDirty = true end
        else
            net.sendHost("colour", wish)
        end
    end
    if role == "host" then
        if os.time() - lastHostCmd >= HOSTCMD_EVERY then hostCommand() end
        if rosterDirty or (M.guestCount() > 0 and os.time() - lastRoster >= ROSTER_EVERY) then sendRoster() end
        -- A save that never came, or the host left the world before it was
        -- written: the guests go back to waiting and get the next one (a
        -- save of the world just left is not sent, and the session can end:
        -- a job left standing held it open for ever).
        if saveJob and (level ~= MAP or os.time() - saveJob.at > SAVE_JOB_LIMIT) then
            log("save before transfer never arrived: guests wait for the next one")
            for id in pairs(saveJob.targets) do waiting[id] = true end
            saveJob = nil
        end
    end
    if level ~= lastLevel then
        log("level: %s -> %s", tostring(lastLevel), tostring(level))
        -- Before main.lua's pumpNet: a snapshot of the world left is dropped.
        if role == "host" and lastLevel == MAP then worldGen = worldGen + 1 end
        lastLevel = level
        -- Arrived: the "Loading <world>" line is not left in the menu for later.
        if level == MAP and statusSticky then M.status, statusSticky = "", false end
    end
    if role and level == MAP then wasInMp = true end
    if level == MAP then travelingSince, travelSlot = nil, nil end
    if travelSlot and travelingSince and level == "Empty" and not pendingLoad
        and travelRetries < TRAVEL_RETRIES and os.time() - travelingSince >= TRAVEL_RETRY_AFTER then
        travelRetries = travelRetries + 1
        log("loading never started (%d s on title), attempt %d", os.time() - travelingSince, travelRetries)
        loadSlot(travelSlot)
    end
    -- Kicked with a load that never left the title: a load normally leaves
    -- "Empty" within 10 s, so after TRAVEL_RETRY_AFTER it is not waited for
    -- the whole TRAVEL_LIMIT; the session ends on the title below.
    if M.kicked and role == "guest" and level == "Empty" and travelingSince
        and os.time() - travelingSince >= TRAVEL_RETRY_AFTER then
        travelingSince = nil
    end
    local traveling = travelingNow()
    if level == MAP then
        moveSent = false
    elseif role == "host" and wasInMp and not moveSent and not traveling then
        -- Left the world: the guest follows wherever the host goes next.
        moveSent = true
        net.send("hostmove")
        log("host leaves the world: guest follows")
    end
    if M.kicked and role == "guest" and level == MAP and os.time() - kickedGoAt >= 5 then
        -- Repeated now and then: a GotoInitialState asked during a load is lost.
        kickedGoAt = os.time()
        log("kicked out: to the title screen")
        -- The inventory file now, not up to 20 s old (audit #18).
        pcall(function() require("inv").flush("kicked") end)
        pcall(function() require("props").pause() require("drops").pause() end)
        -- The Multiplayer window goes first: its widgets must not outlive the
        -- world they belong to (a load from the window crashed, 2026-12-09).
        pcall(function() require("mpwindow").beforeTravel() end)
        pcall(function() UEHelpers.GetGameInstance():GotoInitialState() end)
    end
    if followHost and role == "guest" and level ~= MAP then followHost = false end
    if staleWorld and role == "guest" and level == MAP then staleWorld, followHost = false, true end
    if followHost and role == "guest" and level == MAP and inWorldSince and os.time() - inWorldSince > FOLLOW_AFTER then
        followHost = false
        log("following host: to the title screen and reconnecting")
        M.rejoinFromTitle()
        status("joining")
        pcall(function() require("inv").flush("followhost") end)
        pcall(function() require("props").pause() require("drops").pause() end)
        -- The Multiplayer window goes first: its widgets must not outlive the
        -- world they belong to (a load from the window crashed, 2026-12-09).
        pcall(function() require("mpwindow").beforeTravel() end)
        pcall(function() UEHelpers.GetGameInstance():GotoInitialState() end)
    end
    if wasInMp and level == "Empty" and not pendingLoad and not pendingNew and not joining and not saveJob and not next(sending) and not traveling then
        onTitleSince = onTitleSince or os.time()
        if os.time() - onTitleSince >= LEAVE_SECONDS then leave() end
    else
        onTitleSince = nil
    end
    local guardWait = pendingLoad and pendingLoad ~= "Coop/" .. CLIENT and not guardReady
        and guardAskedAt and os.time() - guardAskedAt < GUARD_WAIT
    if guardWait and os.time() - guardLastAsk >= GUARD_ASK_AGAIN then
        guardLastAsk = os.time()
        net.send("save", "guard", "on")
    end
    if pendingNew and level == "Empty" then
        local name = pendingNew
        pendingNew = nil
        M.newWorld(name, M.hostMode)
    end
    if pendingLoad and level == "Empty" and not guardWait then
        if not guardReady and pendingLoad ~= "Coop/" .. CLIENT then log("guard did not respond, loading anyway") end
        local slot = pendingLoad
        pendingLoad = nil
        if role == "host" then setWorld(slot:match("^Coop/(.+)$") or world) end
        loadSlot(slot)
    end
    if level == MAP then
        inWorldSince = inWorldSince or os.time()
        if creatingUntil ~= 0 and os.time() - inWorldSince >= CREATED_AFTER then creatingUntil = 0 end
    else
        inWorldSince, LV.job, LV.written, M.leaveResult = nil, nil, nil, nil
        -- What this world still had to save is not for the next one: Save pressed, then
        -- another world loaded, wrote that world into the slot meant for this one.
        saveWatch, queuedSave = nil, nil
    end

    if joining and level == "Empty" then skipWelcome() end
    if joining and joinClock and not joinClock.at and level == "Empty" then joinClock.at = os.time() end
    if joining and joinClock and joinClock.at and joinClock.attempt == joinAttempt and os.time() - joinClock.at >= JOIN_TIMEOUT then
        log.warn("connection to %s: no reply in %d s, aborted", tostring(joinPeer), os.time() - joinClock.at)
        joining, rejoinPeer = false, nil
        leave()
        status("join_timeout")
        return
    end
    if joining and os.time() - lastHello >= HELLO_EVERY then
        lastHello = os.time()
        -- Repeated with every hello: coopnet may have started after the first one.
        net.send("steam", "join", joinPeer)
        -- To the host only: the others have no use for our mod list.
        -- WIRE_SIG last: VERSION stays the same until a release while the
        -- kinds change, so two builds of one VERSION can still not fit.
        net.sendHost("hello", M.VERSION, readModList(), M.playerName, M.WIRE_SIG, M.BUILD)
    end

    if not (role and inWorldSince and os.time() - inWorldSince > 10) then return end
    -- Leaving for another world (loadWorld): world already names the next one,
    -- and a save now would write the old world's state into its file.
    if pendingLoad or pendingNew then return end
    local sub = subsystem()
    if not sub then return end
    holdAutosave(true)
    checkSave(sub)
    if queuedSave and not mustWait() and not stillSaving(sub) then M.saveNow(queuedSave) end
    LV.tick(sub)
    -- On its way out by now.
    if pendingLoad or pendingNew then return end

    -- The save for the waiting guests is asked for in M.afterNet.
    if saveJob and os.time() - saveJob.at >= 1 and not sub:HasPendingSaveGame() then
        hostSend()
    end

    -- Saving while a large world is still streaming in crashed the game.
    -- The guest's copy is never used (each join brings the host's world), but saving it
    -- holds the game's autosave off the singleplayer slots: without it the guest's game
    -- autosaved into them 5 min after loading (bench 2026-11-19, the guard put them back).
    -- Each save stalls its game 100-500 ms; host and guest saving on their
    -- own clocks gave a stall about every other minute (bench 2026-11-27, the saves at
    -- the measured stalls). The guest saves when the host has (hsaved), so both stall
    -- at once, and on its own only if the host's word does not come.
    if role == "guest" and not M.guestSaves then return end
    local since = os.time() - lastSave
    local every = hostEvery()
    local due = (firstSave and since >= 60) or (every ~= nil and since >= every)
    if role == "guest" then
        due = (hostSaved and since >= 60) or since >= guestEvery() + 30
        if CP.ask and os.time() - CP.ask.at < CP.WAIT then due = false end
    end
    if due and os.time() - inWorldSince > 60 then
        lastSave, hostSaved = os.time(), false
        if role == "host" then
            M.quietUntil = os.time() + QUIET_SECONDS
            requestSave(sub, nextSaveName(), " (quiet)")
            net.send("hsaved", M.playerName or "", home or "")
        else
            local slot = hostCopy or CLIENT
            local ok, res = pcall(function() return sub:RequestSaveGame("Coop/" .. slot) end)
            if ok and res and hostCopy then CP.saved() end
            log("saving Coop/%s: %s", slot, ok and tostring(res) or tostring(res))
        end
    end
end

-- Host, called by main.lua's pumpNet after the tick's lines are handled
-- (drained: nothing left in its backlog). A guest waiting for the world keeps
-- every line of the session until its world has settled, but what happened
-- before the save is already in the file: savecut tells it, in the same
-- ordered stream, where the save was made, and it drops what it kept up to
-- there. Not cut while the backlog holds lines: coopnet has relayed them to
-- the guest already, before the cut, but this game has not applied them yet,
-- so they would be in neither the file nor the guest's buffer. A backlog that
-- does not drain is waited for CUT_HOLD s at most.
function M.afterNet(drained)
    -- Nor while the host leaves for another world: they get that one.
    if role ~= "host" or not next(waiting) or saveJob or pendingLoad or pendingNew or LV.job and LV.job.fn then cutHeld = nil return end
    if not (inWorldSince and os.time() - inWorldSince > 10) then return end
    if mustWait() then return end
    if not drained then
        cutHeld = cutHeld or os.time()
        if os.time() - cutHeld < CUT_HOLD then return end
        log("transfer: the queue does not drain, saving anyway after %d s", os.time() - cutHeld)
    end
    local sub = subsystem()
    if not sub then return end
    -- The save before may be written since the last tick: its name and lists hang on that
    -- being seen, and this one takes its place. Still being written, the game would
    -- refuse this one.
    checkSave(sub)
    if stillSaving(sub) then return end
    cutHeld = nil
    -- Everyone waiting now shares this save. Its name (os.date) is a second
    -- past the one before: hostSend waits a second after asking for that.
    saveJob ={ name = nextSaveName(), at = os.time(), targets = waiting }
    waiting = {}
    for id in pairs(saveJob.targets) do
        net.sendTo(id, "savecut")
        pcall(function() require("props").noteSave(id) end)
        pcall(function() require("drift").savedFor(id) end)
    end
    lastSave = os.time()
    requestSave(sub, saveJob.name, " before transfer")
end

function M.handle(msg)
    local kind = msg[1]
    local from = msg.from
    -- What only the host may say: since guests' lines are passed on by the
    -- host, "it arrived, so the host sent it" no longer holds.
    local fromHost = from == net.HOST
    if kind == "hsaved" then
        if fromHost then
            hostSaved = true
            if role == "guest" and msg[4] and msg[4] ~= "" then CP.heard(copyPrefix(msg[3] ~= "" and msg[3] or M.peerName) .. msg[4]) end
        end
        return true
    elseif kind == "ready" then
        -- A player is in the world (its "ready", passed on by the host to
        -- every guest): the join note now, not when it connected, while it
        -- still waited for the world. Once per player, with its name; the
        -- host hears a guest's hello long before.
        local p = from and from ~= net.me and M.players[from]
        if p and not p.ready then
            p.ready = true
            setPlayer(from)
        end
        return false
    elseif kind == "hello" then
        if role == "host" and from and from ~= net.HOST then
            -- A guest coming back after a world change starts its drift
            -- comparison over (drift.lua says when it is one).
            -- Another set of message kinds (WIRE_SIG): the two games would
            -- not understand each other's lines, which showed as odd bugs
            -- with only a warning (analysis 2026-12-14). Not let in; a
            -- guest without the field is older than this check.
            if msg[6] ~= M.WIRE_SIG then
                log.warn("player %s refused: protocol %s, ours %s (version %s)", tostring(from), tostring(msg[6]), M.WIRE_SIG, tostring(msg[3]))
                net.sendTo(from, "refused", "wire", M.VERSION, M.WIRE_SIG, hostupdate.fields(from))
                return true
            end
            -- The same kinds but another build (M.BUILD): not let in either.
            -- A guest without the field is older than this check.
            if msg[7] ~= M.BUILD then
                log.warn("player %s refused: build %s, ours %s (version %s)", tostring(from), tostring(msg[7]), M.BUILD, tostring(msg[3]))
                net.sendTo(from, "refused", "build", M.release() .. " " .. M.BUILD, M.WIRE_SIG, hostupdate.fields(from))
                return true
            end
            pcall(function() require("drift").hello(from) end)
            local p = setPlayer(from, msg[5], nil, nil)
            p.mods = compareMods(msg[4], msg[3])
            rebuildWarning()
            -- Only to the one who asked: any welcome ends a guest's hello.
            net.sendTo(from, "welcome", M.VERSION, readModList(), M.playerName, from, M.playerLimit, M.WIRE_SIG, M.BUILD)
            -- The host's settings (hostset.lua) to the one who came, and its
            -- kick counters start over: it is loading a world again.
            pcall(function() require("hostset").hello(from) end)
            -- The host's mods come before the world (modsync.lua): a world
            -- saved with a mod the guest does not have breaks there. Asked
            -- per guest; one that has not answered yet waits on its own and
            -- comes into waiting with modsync.onReady (M.guestReadyNow).
            pcall(modsync.hostHello, from)
            -- Always remembered, also while a save is made or sent for
            -- someone else; not again while its own is (a slow welcome).
            if not ((saveJob and saveJob.targets[from]) or sending[from]) and modsync.guestReady(from) then
                waiting[from] = true
            end
            rosterDirty = true
        end
        return true
    elseif kind == "refused" then
        if joining and fromHost then
            -- The host may offer its own copy with it (hostupdate.lua): the
            -- session stays open for the package until the player has answered.
            if hostupdate.offered(msg, joinPeer) then
                joining, rejoinPeer, joinClock = false, nil, nil
                status("wire_differs", tostring(msg[4]))
            else
                M.wireDiffers(msg[4], msg[5])
            end
        end
        return true
    elseif kind == "welcome" then
        -- A host older than the check in "hello" lets anyone in.
        if joining and fromHost and msg[8] ~= M.WIRE_SIG then
            M.wireDiffers(msg[3], msg[8])
            return true
        end
        -- A host older than the build check lets any build in.
        if joining and fromHost and msg[9] ~= M.BUILD then
            M.wireDiffers(tostring(msg[3]) .. " " .. tostring(msg[9] or "?"), msg[8])
            return true
        end
        if joining and fromHost then
            -- Let in: the world transfer that follows takes as long as it
            -- takes, the join clock is done.
            joining, expectWorld, joinClock = false, true, nil
            net.me = tonumber(msg[6]) or net.me
            setPlayer(1, msg[5], nil, 0)
            if joinPeer:match("^%d+$") and M.onJoinedHost then M.onJoinedHost(joinPeer) end
            M.players[1].mods = compareMods(msg[4], msg[3])
            rebuildWarning()
            status("waiting")
        end
        return true
    elseif kind == "roster" then
        -- msg[3..]: slot, epoch, name, colour for everyone in the session.
        -- Not before the own slot is known (a roster left unread from before a
        -- rejoin): the own row would be made as another player's.
        if role == "guest" and fromHost and net.me then
            local seen = {}
            for i = 3, #msg - 3, 4 do
                local id, epoch = tonumber(msg[i]), tonumber(msg[i + 1])
                local name = msg[i + 2] ~= "-" and msg[i + 2] or nil
                local colour = colors.valid(msg[i + 3])
                if id and id >= 1 and id <= MAX_PLAYERS then
                    seen[id] = true
                    if id == net.me then
                        -- A record of another epoch is the player that had
                        -- this slot before us: nothing of it stays.
                        local p = M.players[id]
                        if p and p.epoch ~= epoch then
                            if M.onPlayerLeft then pcall(M.onPlayerLeft, id) end
                            p = nil
                        end
                        p = p or { name = M.playerName, epoch = epoch }
                        p.colour = colour or p.colour
                        M.players[id] = p
                    else
                        setPlayer(id, name, nil, epoch or 0, colour)
                    end
                end
            end
            local gone = {}
            for id in pairs(M.players) do
                if not seen[id] then gone[#gone + 1] = id end
            end
            for _, id in ipairs(gone) do dropPlayer(id) end
        end
        return true
    elseif kind == "hostmove" then
        -- A guest playing in a world follows; one still joining (or waiting
        -- on the title for a world file not yet begun) gets the host's next
        -- world over the join it is already in.
        if role == "guest" and fromHost and not joining then
            if levelName() == MAP then
                followHost = true
                log("host is switching world")
            elseif not expectWorld or M.progress then
                -- The file being received or loaded was saved in the world
                -- the host has now left (one not yet started is made in the
                -- host's next world).
                staleWorld = true
                log("host is switching world while we load the previous one: following on arrival")
            end
        end
        return true
    elseif kind == "hostbye" then
        -- Inside a world this is hostlost's (main.lua); here for the guest
        -- still waiting for the world on the title.
        if fromHost then hostGoneOnTitle("ended the session") end
        return true
    elseif kind == "colour" then
        -- A guest's own colour (colors.choose); refused while another has it.
        if role == "host" and from and from ~= net.HOST and M.players[from] then
            local ok, holder = colors.choose(M.players, from, msg[3])
            if ok then
                rosterDirty = true
                log("player %d took colour %s", from, tostring(msg[3]))
            else
                log.debug("player %d asked for colour %s, held by %s", from, tostring(msg[3]), tostring(holder))
            end
        end
        return true
    elseif kind == "pname" then
        if from and M.players[from] and (msg[3] or "") ~= "" then
            local was = M.players[from].name
            setPlayer(from, msg[3])
            -- Every player repeats its name every 30 s: the roster goes out
            -- again only for a name that changed.
            if role == "host" and was ~= msg[3] then rosterDirty = true end
        end
        return true
    elseif kind == "worldname" then
        if fromHost then
            hostWorld = msg[3]
            hostWorldId = (msg[5] or "") ~= "" and msg[5] or nil
            hostOrigin = msg[6]
            -- Only the one sent with the file has a number (not a rename).
            if tonumber(msg[4]) then
                nextGen = tonumber(msg[4])
                CP.forget()
            end
        end
        return true
    elseif kind == "savecut" then
        -- The host's save for us is being made (M.afterNet): what main.lua
        -- kept so far is in it. Only while a world file is promised: a guest
        -- playing keeps nothing, and another guest cannot cut.
        if role == "guest" and fromHost and expectWorld and M.onSaveCut then M.onSaveCut() end
        return true
    elseif kind == "fileprogress" then
        local pct = math.floor(100 * tonumber(msg[3]) / tonumber(msg[4]))
        -- A transfer that starts (over) is a new file: M.progress stays set
        -- after one that broke. Begun after the hostmove it can only be a save
        -- of the host's next world (the host sends from inside the map only,
        -- hostmove goes out on leaving it), so nothing stale is on its way.
        if not M.progress or pct < M.progress or msg[4] ~= progressTotal then staleWorld = false end
        M.progress, progressTotal = pct, msg[4]
        status("receiving", M.progress)
        return true
    elseif kind == "savefile" then
        log("world received: %s", msg[3])
        M.progress = nil
        -- Only the world the host said it would send (welcome): never one
        -- that turns up while playing.
        if role == "guest" and expectWorld then
            expectWorld, followHost = false, false
            if nextGen then worldGen, nextGen = nextGen, nil end
            askGuard()
            status("loading_host")
            pendingLoad = "Coop/" .. CLIENT
            if levelName() ~= "Empty" then
                -- Already in a world: loading straight away travels from there.
                pendingLoad = nil
                loadSlot("Coop/" .. CLIENT)
            end
        end
        return true
    elseif kind == "filesent" then
        -- msg[4]: the slot it went to.
        log("world sent: %s to player %s", msg[3], tostring(msg[4]))
        local id = tonumber(msg[4])
        if id then sending[id] = nil end
        return true
    elseif kind == "fileerror" then
        log.error("file error: %s (player %s)", tostring(msg[3]), tostring(msg[4]))
        local id = tonumber(msg[4])
        if role == "guest" and expectWorld and not from then
            -- Our coopnet could not take the world (broken, or the write
            -- failed): the host counts it as sent, so the join ends here and
            -- the player joins again; no rejoin by itself.
            joining, expectWorld, pendingLoad, M.progress, rejoinPeer = false, false, nil, nil, nil
            leave()
            status("error", tostring(msg[3]))
        elseif id then
            -- Still here: the guest has stopped saying hello and waits, so it
            -- gets the next save. Gone: coopnet's peerleft has removed it.
            if sending[id] and M.players[id] then waiting[id] = true end
            sending[id] = nil
        elseif next(sending) then
            -- coopnet is not hosting (it started over): every transfer waits
            -- for the next save. A save being made stays: it is sent once
            -- written, and a transfer that fails then comes back here by slot.
            for t in pairs(sending) do waiting[t] = true end
            sending = {}
            lastHostCmd = 0
        end
        return true
    elseif kind == "save" then
        local what = msg[3]
        if what == "world" then
            CP.rows[#CP.rows + 1] = { name = msg[4], time = tonumber(msg[5]) }
        elseif what == "listdone" then
            M.worlds, CP.rows = CP.rows, {}
            CP.listed()
        elseif what == "sp" then CP.sp[#CP.sp + 1] = { index = tonumber(msg[4]), time = tonumber(msg[5]) }
        elseif what == "spdone" then M.spSlots, CP.sp = CP.sp, {}
        elseif what == "imported" then
            status("imported", msg[4])
            M.refresh()
        elseif what == "renamed" then
            status("renamed", msg[5])
            M.refresh()
        elseif what == "pruned" then
            require("pending").drop(msg[4])
            LV.forget(msg[4])
            log.debug("autosave %s removed (keeping the %d most recent)", tostring(msg[4]), AUTOSAVES())
        elseif what == "deleted" then
            -- A slot's own entries went when it was asked for: a new world may be in it by now.
            if M.isAuto(msg[4]) then LV.forget(msg[4]) end
            status("deleted", msg[4])
            M.refresh()
        elseif what == "error" then status("error", tostring(msg[4])) log.error("save error: %s", tostring(msg[4]))
        elseif what == "guarded" then log("guard restored %s singleplayer files", tostring(msg[4]))
        elseif what == "guardfail" then
            -- Without the guard the game's autosave could write over singleplayer
            -- saves, so the session does not start (full disk, user report 2026-11-26).
            log.error("guard could not be enabled: %s", tostring(msg[5]))
            pendingLoad, pendingNew = nil, nil
            if role then leave() end
            status(msg[4] == "disk" and "disk_full" or "error", tostring(msg[5]))
        elseif what == "guard" then
            guardReady = msg[4] == "on"
            log("guard %s, worlds %s", msg[4], guardReady and "in SaveGames" or "moved out")
        end
        return true
    elseif kind == "steam" then
        local what = msg[3]
        if what == "me" then M.me, M.code = msg[4], msg[5]
        elseif what == "clipped" then status("copied", tostring(msg[4]))
        elseif what == "clipcode" then M.join(msg[4])
        elseif what == "clipbad" then status("no_invite")
        elseif what == "lanserver" then
            -- players/max are nil for a two-player host of the older mod.
            M.lanServers[msg[4]] = { addr = msg[4], world = msg[5] or "", name = msg[6] or "", version = msg[7] or "",
                players = tonumber(msg[8]), max = tonumber(msg[9]), t = os.time() }
        elseif what == "joinrequest" then
            log("Steam: join %s", tostring(msg[4]))
            if M.onJoinRequest then M.onJoinRequest(msg[4]) end
        elseif what == "slot" then
            -- net.lua has taken the slot; here only the log.
            log("slot %s of %s", tostring(msg[4]), tostring(msg[5]))
        elseif what == "peer" then
            -- Host: coopnet has let a player in (msg[4] slot, msg[5] its address).
            local id = tonumber(msg[4])
            if role == "host" and id then
                joinCount = joinCount + 1
                dropPlayer(id)
                setPlayer(id, nil, msg[5], joinCount)
                rosterDirty = true
                log("player %d connected (%s)", id, tostring(msg[5]))
            end
        elseif what == "peerleft" then
            local id = tonumber(msg[4])
            if role == "host" and id then
                log("player %d gone (%s)", id, tostring(msg[5]))
                dropPlayer(id)
                rosterDirty = true
            end
        elseif what == "linklost" then
            -- coopnet: the link to player msg[4] broke (Steam's session) or
            -- has been backed up for seconds (msg[5]). For a guest whose host
            -- it is, the lost-host dialog need not wait for the silence, but
            -- only when the session broke: "congested" is this guest's own
            -- upload backing up while the host's lines may still come in.
            log.warn("link to player %s broken (%s)", tostring(msg[4]), tostring(msg[5]))
            -- Shown in the pause menu's player overview (overview.lua), both kinds.
            if M.onLinkEvent then pcall(M.onLinkEvent, msg[4], msg[5]) end
            if role == "guest" and tonumber(msg[4]) == 1 and msg[5] == "session" and M.onLinkLost then
                pcall(M.onLinkLost)
            end
        elseif what == "joinfull" then
            if joining then
                log("connection: host has no free slots")
                joining, rejoinPeer = false, nil
                leave()
                status("full")
            end
        elseif what == "dropped" then
            -- The host no longer knows us (it timed us out or hosts anew): the
            -- way back in is over the title, like a lost host.
            log("host no longer recognizes us")
            if role == "guest" and not joining and not M.kicked and not hostGoneOnTitle("let go of us") and M.onDropped then pcall(M.onDropped) end
        elseif what == "kicked" then
            -- coopnet: the host kicked us (session.py, !kicked), repeated for
            -- every hello that still reaches it.
            log("host has kicked us")
            guestKicked()
        elseif what == "joinfail" then
            log.warn("connection: cannot find %s", tostring(msg[4]))
            joining = false
            leave()
            status("ip_unknown", tostring(msg[4]))
        elseif what == "error" then status("no_steam", tostring(msg[4])) log.error("steam error: %s", tostring(msg[4]))
        elseif what == "nosteam" then
            M.noSteam = true
            status("no_steam", tostring(msg[4]))
            log("without Steam: LAN only (%s)", tostring(msg[4]))
            -- Hosting already (-coopHost before coopnet said it): a Steam host
            -- reaches nobody, the LAN one opens UDP 47020 for "Join by IP".
            if role == "host" and M.hostMode ~= "lan" then
                M.hostMode = "lan"
                log("host without Steam: switching to LAN")
                hostCommand()
            end
        end
        return true
    end
    return false
end

return M
