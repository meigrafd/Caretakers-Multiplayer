-- Carried objects: whatever the local player's PhysicsGrabComponent holds is
-- sent 20 times a second, and for a few seconds after release so the landing
-- matches. Objects are matched by their save id (VoyagePersistentActorComponent
-- .PersistentUniqueId), because the actors themselves get runtime names that
-- differ between the two games. The receiver places the object every frame
-- with physics off, eased between updates and relative to the boat it is on.
local M = {}

-- This file's settings, in one table: each one a local, the chunk would
-- pass Lua's limit of 200 locals.
local CFG = {}
-- A part that takes items into a snap socket (BP_Module_Human_Pod: the seed).
CFG.SNAP = "/Script/Voyage.VoyagePhysicalSnapSocketComponent"
CFG.GRAB_CLASS = "/Script/Voyage.PhysicsGrabComponent"
CFG.PERSIST_CLASS = "/Script/Voyage.VoyagePersistentActorComponent"
CFG.MISC = "/Script/Voyage.Default__VoyageMiscBlueprintFunctionLibrary"
CFG.KML = "/Script/Engine.Default__KismetMathLibrary"
CFG.REMOTE_TIMEOUT = 1.5

local log = require("log")
local native = require("native")
-- Dead objects answer false without a line in the report log (see alive.lua).
local alive = require("alive")
local stack = require("stack")
-- Physics off with the body of a piece with joints coming along (see still.lua).
-- A field: the chunk is at Lua's limit of 200 locals.
M.still = require("still")
local net, localPC, now

-- The frame's time (boat.frameNow, upstream 0.2.37), or this module's clock
-- where boat.lua is not loaded or set up (offline tests). A field, not a local: the
-- chunk is at Lua's limit of 200.
function M.frameNow()
    local b = package.loaded.boat
    return b and b.frameNow and b.frameNow() or now()
end
function M.prevFrameNow()
    local b = package.loaded.boat
    return b and b.prevFrameNow and b.prevFrameNow() or now()
end
local held, heldId = nil, nil
-- The DLL's hold on held (native.hold), taken where held is set: from one tick
-- to the next held is only read through it (heldNow), never asked IsValid
-- itself, so a component the game freed meanwhile is nil, not freed memory.
local heldK = nil
local function heldNow()
    if held == nil then return nil end
    held = native.held(heldK)
    return held
end
-- The held component's path, to see whether it still exists: the recycler
-- destroys an item let go into it, and once the game had freed it, the next
-- call through the kept object read freed memory and crashed the game
-- (guest, 2026-12-04). StaticFindObject never touches the old object.
-- The same for every component kept over ticks (watching, awaiting, remote):
-- each entry keeps its path from when it was made, and stillHere is asked
-- before any call through the component (audit #40).
local heldPath = nil
local function pathOf(comp)
    local ok, full = pcall(function() return comp:GetFullName() end)
    return ok and full and full:match("%S+%s+(%S+)") or nil
end
-- Whether the object at path is still this component; no path: gone.
local function stillHere(comp, path)
    if not (comp and path) then return false end
    local ok, here = pcall(function()
        local o = StaticFindObject(path)
        return o ~= nil and o:IsValid() and o:GetAddress() == comp:GetAddress()
    end)
    return ok and here == true
end
local hiddenOnBack = {}   -- wired id -> slot of the player who carries it on the back
CFG.HELD_INTERVAL = 1 / 30
local lastHeldSent = -100
local weldSent = false
-- id -> { comp, lastUpdate, prev, to, span, boatKey, buf,
--   src = slot of the player whose poses are followed (nil: nobody's yet),
--   hand = that player carries it (not a watch after a release),
--   released = the carrier let go: the next stream, rest or weld is anyone's,
--   waitUntil = no timeout before this time, waited = it has had its extra wait }
local remote = {}
-- A remote entry's piece and its owner are holds (native.heldFields): read
-- every frame, and the game frees the piece (recycler, pile merge, pickup,
-- streaming) between frames; rem.comp is nil then, not freed memory.
local remEntry = native.heldFields("comp", "owner")
-- With several players two of them can stream the same object for a moment (two
-- grabs at once, or the physics owner's watch still running when someone
-- grabs). While both streams are live a carrier beats a watch and otherwise
-- the lower slot wins, the same in every game.
CFG.SRC_LIVE = 0.3
local boxQuiet = {}  -- box root address -> until time: placed by a message, not moved here
local current, place, loosen
-- Crates the guest lets go of are settled by the host. On the guest's boat,
-- which the mod moves every frame, they bounced around, knocked other crates
-- loose and never welded. So the guest freezes its crate and follows the
-- host's copy, which falls on the host's steady boat and is welded there.
CFG.FREEZE_GRACE = 2
CFG.LIFT_ON_RELEASE = 40
CFG.WATCH_SECONDS = 15
CFG.REST_MOVE, CFG.REST_TICKS = 3, 10
CFG.WELD_IGNORE = { 6, 22 }
CFG.WELDED_TYPE, CFG.LOOSE_TYPE = 22, 5
M.isHost = false
M.isGuest = false
M.sentDrops = {}    -- own ids drops.lua sent, so ocean.lua does not send them again
-- Pieces of the world itself, sent as "w" (drops.lua leaves their scrapping
-- to the game): the host's by save id (ocean.lua), the copies by path.
M.worldIds, M.worldLoot = {}, {}
M.claimedPaths = {} -- actor paths drops.lua made as copies of the peer's drops
local missing = {}
-- Poses, rest and weld for a drop whose copy is not made here yet: the owner's
-- grinder output landed and rested before the copy existed, which then hung at
-- the outlet (2026-11-19). Replayed when drops.lua links the copy (M.claimed).
local early = {}    -- id -> { t, pose, rest, weld }
CFG.EARLY_SECONDS = 30
local function noteEarly(id, field, value)
    local e = early[id]
    if not e or now() - e.t > CFG.EARLY_SECONDS then e = { t = now() } early[id] = e end
    e[field] = value
end

-- Persistent components are looked up on demand. NotifyOnNewObject is not used
-- here: thousands of them are created on the streaming thread, and entering Lua
-- from there while the game thread runs the mod crashes UE4SS.
-- Held (native.heldMap): kept for the whole world and read for every prop
-- message; a component the game freed (picked up, recycled, streamed out)
-- reads nil instead of an access violation in IsValid.
local byId = native.heldMap()
local indexed = {}          -- component address -> raw save id once in byId

-- The index pass (P18). A miss used to walk every persistent component right
-- inside the message handler (up to 28 ms, 75 ms with a charge line of
-- unknown modules; at most every 2 s, and with players spread other games
-- name things not loaded here all the time, so it ran about every 2 s in
-- every game, in the frame path too through prop). Now a miss only notes
-- the id as wanted; props.tick runs the pass over several ticks, about
-- SLICE_MS of it per tick, and only when something new can have loaded:
-- an actor began play (drops.lua's hook, noteBegin), the player moved
-- MOVE_CM, or the backoff (2, 4, 8, 10 s) ran out. One-off events for an id
-- not found yet are parked and run again once a pass that started after the
-- miss is done (or after PARK_SECONDS); a miss inside the old 2 s throttle
-- lost them.
--   wanted   local id -> { at, need }: missed, and the first pass that counts
--   pending  wire id -> list of { kind, fn, need, untilT } (parkIfUnsure)
--   arr, cursor   the pass's component list and where it is
--   started, done the number of the last pass started / finished
--   unsure, asked whether the last findById's miss may still be found (no
--                 pass since it), and for which id
--   joinNames host: our save id -> wire name, given only in joiners' id
--                 maps (nameForJoiners); kept here for the file's locals
--   ownGone   wire id -> { at, item, count, inv0, cable }: what this game
--             removed itself, for a gone of another that crosses it (audit
--             #41; see IX.crossedGone); here for the file's locals too
--   dropNext  list of { id, from }: a piece let go for an inventory over
--             there, removed on the next tick
--   announced own bare ids sent as an "a" drop when grabbed (drops.announce)
--   quiet     address -> true: a piece removed by place for another player's
--             gone, whose own end of play is not sent back
--   restAt    local id -> { X, Y, Z, P, Yaw, R }: where a shared piece last came
--             to rest on land, for when the game loads it again elsewhere
--             (IX.backToRest)
--   touched   address -> true: a piece this player held; only its removal
--             goes out by item and place (the game removes others itself)
local IX = { SLICE_MS = 1.5, MOVE_CM = 5000, BACKOFF_MAX = 10, WANT_SECONDS = 30, PARK_SECONDS = 10, started = 0 }
function IX.reset()
    IX.wanted, IX.pending, IX.arr, IX.cursor, IX.pass = {}, {}, nil, 1, nil
    IX.done, IX.lastPassAt, IX.backoff = IX.started, -100, 2
    IX.dirty, IX.seenDirty, IX.lastPos, IX.force = 0, 0, nil, true
    IX.unsure, IX.asked, IX.replaying, IX.lastNow, IX.nowAt = false, nil, false, -100, -100
    IX.joinNames = {}
    -- our id -> when its thing was destroyed here, for one that has a name
    -- (toPeer, ownNew, joinNames): see queueForJoiner.
    IX.endedAt = {}
    -- our id -> true for a thing of a level instance that ended here: the save does
    -- not know the level's own things, loaded or not (measured 2026-12-29), and the
    -- level makes them again (M.keepGone).
    IX.levelIds = {}
    if IX.placeGone then IX.placeGone.reset() IX.waitedAt = {} end
    -- wire id -> the weld this game last sent for it (IX.toldThere).
    IX.told = {}
    IX.ownGone, IX.dropNext = {}, {}
    IX.announced, IX.quiet, IX.touched, IX.restAt = {}, {}, {}, {}
end
IX.reset()

-- The class objects are looked up once, not by name each time: grabbed() and
-- stowed() run several times a tick, and every StaticFindObject searches all
-- objects in the game. An invalid one (world change) is looked up again. In
-- IX, not locals: the main chunk is at Lua's limit of 200 (as below).
IX.classCache = {}
function IX.cls(path)
    if not path then return nil end
    local c = IX.classCache[path]
    if c and c:IsValid() then return c end
    c = StaticFindObject(path)
    IX.classCache[path] = c
    return c
end

-- What the own player has in the hand: the grabbed component, or nil. A pawn
-- without a grab component holds nothing: at the helm the pawn is the boat,
-- with the camera drone it is the drone. Two places asked the pawn's "grab"
-- for its GrabbedComponent without looking whether there was one, and each
-- wrote a pcall error line into the log (host's log 2026-12-20, 00:17:35 and
-- 00:21:07, the host steering).
function IX.heldComp()
    local pawn = localPC().Pawn
    if not (pawn and pawn:IsValid()) then return nil end
    local grab = pawn:GetComponentByClass(IX.cls(CFG.GRAB_CLASS))
    if not (grab and grab:IsValid()) then return nil end
    local comp = grab.GrabbedComponent:Get()
    if comp and comp:IsValid() then return comp end
    return nil
end

local function rawIdOf(pc) return pc.PersistentUniqueId end

-- Only the save id is shared; runtime ids differ between the two games.
-- Actors placed in the level (_UAID_ in the name) go by their path, the same
-- in both games: three quay solar panels shared one save id (2026-11-16), and
-- cables and repairs went to the wrong one.
local function idOf(pc)
    if not pc then return nil end
    local id = pc.PersistentUniqueId
    if not id or id == 0 then return nil end
    -- A component can have no owner (yet): that is no error, it goes by its id.
    local okP, path = pcall(function()
        local owner = pc:GetOwner()
        if not alive.of(owner) then return nil end
        local full = owner:GetFullName()
        return full and full:match("%S+%s+(%S+)")
    end)
    if okP and path and path:find("_UAID_", 1, true) then return path end
    return tostring(id)
end

CFG.DOOR_CLASS = "/Game/Blueprints/Modules/Utility/Door/BP_DoorBase.BP_DoorBase_C"

-- Both games start from the same save, so they hand out the same new save
-- ids: the guest's copy of one host drop got the id of another host drop, and
-- the scan below let it answer for that one (2026-11-15). Paired ids win.
local aliased = native.heldMap()   -- peer id -> our component (held)
-- The game may give a thing a new save id while the others know it by the
-- old one: loose loot adopted with a made-up id (adoptLoose) had a game id
-- two seconds later, the guest's pallet was carried and let go on the
-- host's boat under that unknown id, and it hung in the air for the guest
-- and stayed on the quay for the host (user 2026-12-04). See stableId.
local remember, stableId
local known = {}            -- component address -> { id, name } it was linked under
local renamed = native.heldMap()   -- our old id -> component, after the game renamed it (held)
local pairedLocal = {}      -- our ids that are copies of a peer object

-- Things made during the session carry their maker on the wire: "h<id>" was
-- made by the host, "g<slot>x<n>_<id>" by a guest. Both games hand out the same new
-- ids in step, so a bare new id named one thing here and another there: the
-- host's rubber and the guest's cloth shared one, and poses moved the wrong
-- copy (2026-11-19); a flamethrower the guest dropped vanished when the host
-- picked it up (2026-11-20). Ids from the save stay bare, the same in both.
local ownNew = {}           -- our ids made here this session
-- A guest's tag names its slot and a number drawn anew for every world it
-- loads: with a plain "g" two guests' new things shared their names, and a
-- slot is given to the next player while the others still know the things of
-- the one who left under it (that player starts from the save and hands out
-- the same ids again). Only this file reads the tag.
local guestTag
local function myTag()
    if M.isHost then return "h" end
    if not guestTag then
        guestTag = string.format("g%dx%d_", net and net.me or 0, (math.random(0, 999999) + os.time()) % 1000000)
    end
    return guestTag
end
local function splitTag(id)
    local tag, rest = id:match("^(h)(%-?%d+)$")
    if not tag then tag, rest = id:match("^(g%d+x%d+_)(%-?%d+)$") end
    return tag, rest
end

-- A player who joins later starts from the host's save. What was made during
-- the session is in that save under the host's own save id, while everyone
-- else names it by its maker's tagged id; the joiner could not find it and
-- the others could not find what the joiner named. The host tells the joiner
-- which of its save ids go by which name (idmap, to that guest only).
local saved, savedLocal = {}, {}    -- wire id -> our save id, and back
local madeAt = {}           -- our id -> when it was made or linked here (host: is it in a joiner's save?)
local firstSeen, saveAt = {}, {}    -- slot -> when the player came / when its save was asked for
local sendQueue = {}        -- host: lines for a joiner, a few a tick: { slot, kind, f = fields }
CFG.IDMAP_PAIRS, CFG.QUEUE_PER_TICK = 30, 4
-- Guest: the map changes what wire() answers for things already in its world,
-- some seconds after the world settled. The host ends the map with a marker;
-- modules that keep state under wire ids wait for it (M.idsReady), or for
-- IDS_WAIT after the world settled if it never comes.
local idsDone, idsFrom = false, nil
CFG.IDS_WAIT = 20

-- A lookup in the index only; a miss is noted for the next pass (see IX).
local function findLocal(id)
    local hit = byId[id]
    if hit and hit:IsValid() then return hit end
    local w = IX.wanted[id]
    if not w then
        w = { at = now(), need = IX.started + 1 }
        IX.wanted[id] = w
    end
    IX.unsure, IX.need = IX.done < w.need, w.need
    return nil
end

-- One component into the index. Keyed by address and raw id together: a
-- freed address is reused. IsValid first, every time: the pass's list is
-- kept over ticks and the game may have freed a component since.
local function indexOne(pc)
    if not pc:IsValid() then return end
    local addr = pc:GetAddress()
    local okR, raw = pcall(rawIdOf, pc)
    if okR and raw and raw ~= 0 and indexed[addr] ~= raw then
        -- Without an owner it names nothing: what is left of a thing the
        -- world unloaded (up to a minute, 920 of 2175 of them after one
        -- flight). In the index it stood for the thing itself, so nobody
        -- looked for that when it was back (2026-12-19). Looked at again by
        -- the next pass: a new one may get its owner yet.
        local okO, owner = pcall(function() return pc:GetOwner() end)
        if not (okO and alive.of(owner)) then return end
        -- The one that ended: valid for up to a minute more, and found after the
        -- one its level loaded again it stood for the id in place of that.
        local dead = IX.RELOAD.dead[addr]
        if dead and (dead.name == owner:GetFullName() or IX.endedName(owner)) then return end
        local okId, pid = pcall(idOf, pc)
        if okId and pid then
            -- Renamed by the game since we last saw it: linked on (stableId).
            local fresh = indexed[addr] == nil
            if indexed[addr] then pcall(stableId, pc) end
            local before = byId[pid]
            byId[pid] = pc indexed[addr] = raw
            if fresh then require("pending").hurry("gone", pid) end
            if fresh and pid:find("_LevelInstance_", 1, true) then IX.RELOAD.seen[pid] = now() end
            if fresh and IX.restAt[pid] and IX.backToRest then
                local okB, errB = pcall(IX.backToRest, pid, pc)
                if not okB then log.error("rest error: %s", tostring(errB)) end
                -- No actor behind it (IX.backToRest): not indexed. The piece
                -- stays missing, so IX.restTick asks for it while the player
                -- is near its place, and the passes that follow look at this
                -- component again, as new, for as long as it lives.
                if okB and errB == "later" then byId[pid], indexed[addr] = before, nil end
            end
        end
    end
end

-- A thing just met by somebody who has it in hand: listed at once, not by the
-- next pass. A cable that came back with the player was made what the others
-- have by its name, which was not found yet: nothing was done, and the end
-- another player had pulled out was told as plugged in (two copies on one PC,
-- 2026-12-19).
function M.indexNow(pc) return (pcall(indexOne, pc)) end

-- Levels of a portable module (barrel, battery): each game counts its resources
-- itself, and a half-full diesel barrel carried by one came out full or empty at
-- the other (user 2026-11-18). The one who let it go sends what it held, the
-- other sets its copy exactly. Resource types 0..31 with a capacity.
CFG.MODULE_CLASS = "/Script/Voyage.VoyageModuleComponent"
local function levelsOf(actor)
    -- The game hands back null components too (a merged-away actor keeps one), and
    -- IsValid itself threw into the log on those (upstream 0.2.48).
    if not alive.of(actor) then return nil end
    local m = actor:GetComponentByClass(StaticFindObject(CFG.MODULE_CLASS))
    if not alive.of(m) then return nil end
    local out = {}
    for t = 0, 31 do
        local okM, max = pcall(function() return m:GetMaxResourceAmount(t) end)
        if okM and max and max > 0 then
            out[#out + 1] = string.format("%d=%.2f", t, m:GetTotalResourcesAmountForType(t))
        end
    end
    if #out > 0 then return table.concat(out, ",") end
end

local function sendLevels(comp, wiredId)
    local okL, lv = pcall(function() return levelsOf(comp:GetOwner()) end)
    if okL and lv then net.send("lvl", wiredId, lv) end
end

-- wire id -> the save id of the copy of it here (M.alias): the component kept
-- in aliased is gone once the world unloads the copy, and no message about it
-- found it again when it had come back (two copies on one PC, 2026-12-19).
IX.localOf = {}
IX.compNames = {}       -- names of save components the DLL was told of as they went
local function findCopy(id)
    local paired = aliased[id]
    if paired and paired:IsValid() then return paired end
    local l = IX.localOf[id]
    if not (l and IX.toPeerOf(l) == id) then return nil end
    paired = findLocal(l)
    if paired then aliased[id] = paired end
    return paired
end

-- The save id a wire id has in this game, whether its thing is loaded or not;
-- nil for one this game has never had.
function M.localIdOf(id)
    local tag, rest = splitTag(id)
    if tag and tag == myTag() then return rest end
    if IX.localOf[id] then return IX.localOf[id] end
    if saved[id] then return saved[id] end
    if tag or pairedLocal[id] or ownNew[id] then return nil end
    return id
end

-- Has this game's world the thing, loaded or not? Asked of the game's own
-- records (native.saveHas), for one that was not found.
function M.findLocal(id) return findLocal(id) end
function M.savedHere(id) return M.recorded(M.localIdOf(id)) end
-- The same for this game's own save id, whatever its name in the others.
function M.recorded(localId)
    local l = math.tointeger(tonumber(localId or ""))
    if not l then return false end
    local ok, has = pcall(function() return native.saveHas(native.first("VoyagePersistentSubsystem"), l) end)
    return ok and has == true
end

-- Removed by another player while it is not loaded here: kept to be removed
-- when it is (pending.lua), else it was back for this player alone. One flew
-- 1.5 km off, the other took a cable away meanwhile, and the first came back
-- to a cable nobody else had (two copies on one PC, 2026-12-19). True when kept.
-- place: what it is over there (IX.otherThing), or nil.
function M.keepGone(id, place)
    if not (M.savedHere(id) or IX.levelIds[M.localIdOf(id) or ""]) then return false end
    require("pending").add("gone", M.localIdOf(id), IX.kindText("l", id, place), true)
    return true
end

local function findById(id)
    IX.unsure, IX.asked = false, id
    -- Save ids are mostly large negative numbers.
    local tag, rest = splitTag(id)
    if tag then
        if tag == myTag() then
            local r = renamed[rest]
            if r and r:IsValid() then return r end
            return findLocal(rest)
        end
        local paired = findCopy(id)
        if paired then return paired end
        -- Made before this game joined: in the save under the host's id.
        if saved[id] then return findLocal(saved[id]) end
        return nil
    end
    local paired = findCopy(id)
    if paired then return paired end
    if saved[id] then return findLocal(saved[id]) end
    -- Our copy of some other peer object that happens to carry this id. Checked
    -- before the index too: there the peer's pose for its own new item moved our
    -- unrelated copy, and the two games removed each other's items (2026-11-19).
    if pairedLocal[id] then return nil end
    -- Nor something we made this session: the peer names those "h"/"g". A bare
    -- id here is something the peer's game made unmarked; its removal took
    -- the guest's own fresh iron with the same id (2026-11-20).
    if ownNew[id] then return nil end
    return findLocal(id)
end

-- Objects that disappear for real (picked up into the inventory, demolished)
-- end play with reason Destroyed; streaming out uses other reasons. The other
-- game removes the same object. Ids removed on request are not echoed back.
CFG.END_DESTROYED = 0
local removedByPeer = {}

-- Items dropped by one player get a different save id in each game; toPeer
-- translates our id to theirs when sending, byId maps theirs to our component.
local toPeer = {}
function IX.toPeerOf(localId) return toPeer[localId] end
local function wire(id)
    if toPeer[id] then return toPeer[id] end
    if ownNew[id] then return myTag() .. id end
    return id
end

M.wire = wire
-- Counts every change to what wire() answers (markOwn, registerOwn, alias,
-- the host's id map): power.lua's cable poll keeps keys per cable and per
-- socket owner and reads them again when this moves (P7).
M.version = 0
-- Something made here this session (a drop, a module, a cable, ocean loot).
local function noteMade(id)
    if not madeAt[id] then madeAt[id] = now and now() or 0 end
    IX.endedAt[id] = nil
end
-- A name from the host's id map turned out to belong to something made or
-- linked here since: the live link is right.
local function forgetSaved(localId)
    local w = savedLocal[localId]
    if not w then return end
    M.version = M.version + 1
    savedLocal[localId], saved[w] = nil, nil
    if toPeer[localId] == w then toPeer[localId], pairedLocal[localId] = nil, nil end
end
function M.markOwn(id)
    if not id then return end
    id = tostring(id)
    noteMade(id)
    if not ownNew[id] then M.version = M.version + 1 end
    ownNew[id] = true
end
-- Host: a name for something here that only a player joining later needs.
-- build.lua's real copy of a guest's blueprint is in the save under our own
-- save id, while every game names it by its placer's key; the joiner learns
-- the pair from the id map and renames its save blueprint. Not in toPeer:
-- the host's own wire() and lookups stay as they are.
function M.nameForJoiners(localId, wireId)
    if not (M.isHost and localId and wireId) then return end
    localId, wireId = tostring(localId), tostring(wireId)
    if localId == wireId then return end
    noteMade(localId)
    IX.joinNames[localId] = wireId
end
-- Our copy of something the peer made.
function M.isCopy(id) return toPeer[id] ~= nil end
-- Something this game made new and announced (its drops, machine output, loot).
function M.isOwnNew(id) return id ~= nil and ownNew[tostring(id)] == true end
-- The rest of a component's piece kept now, and the rest check (tests).
function M.noteRestOf(pc) IX.noteRest(pc) end
function M.restTick() IX.restTickAt = -100 IX.restTick() end
-- An actor whose end is nobody's news (thrown.lua: a grenade, told by its own
-- lines): nothing is sent when it ends. The mark goes with the actor.
function M.endIsQuiet(actor) IX.quiet[actor:GetAddress()] = true end
-- Marks an actor as held by this player (the grab code; tests), or as broken
-- by it (drops.lua, the game's scrap call).
function M.touch(actor) IX.touched[actor:GetAddress()] = now() end
-- The address of the actor the own player holds now, or nil (drops.nearLoose
-- never takes that one for another player's piece).
function M.grabbedOwnerAddr()
    local ok, addr = pcall(function()
        local comp = IX.heldComp()
        local owner = comp and comp:GetOwner()
        if owner and owner:IsValid() then return owner:GetAddress() end
    end)
    return ok and addr or nil
end
function M.suppressGone(localId) removedByPeer[localId] = true end
-- Local clean-ups (the guest emptying its copy of the host's inventory) are
-- not removals the peer should mirror.
local muteUntil = 0
local goneQueue = {}
-- The game's own helper of a dismantling: it stands at the piece for a moment,
-- breaks it (its owner, BP_Actor_Recycler's RecycleTarget) and ends itself. It
-- is made only in the game that takes the piece apart, with a save id of its
-- own, so its end is told to nobody. It was told with its class and place
-- (upstream 0.2.47, taken for the junk itself), and no game ever had one
-- there: 882 misses and not one hit in the reports of December 2026, while
-- the piece that was broken stayed for the others (told by drops.lua's scrap
-- hook and props.touch now). Its id alone could also have named another
-- thing in the other game. Fields, not locals (Lua's 200-local limit).
-- The placeholder barge is how a game shows its unloaded boat: it ends whenever the
-- boat loads, and was told on each trip back to it (seen in the game 2026-12-29).
M.NOT_TOLD = { BP_Actor_Recycler_C = true, BP_Boat_Barge_PlaceHolder_C = true }
-- A vehicle another game runs that ends here is told only if it was taken apart here:
-- that helper ends at the same moment beside it (upstream 0.3.00-n1, report
-- 20261228-135537: the host cut the gyro up, the guest still had it and did so too).
IX.CUT = { held = {}, done = {}, REACH = 1500, WAIT = 1 }
function IX.cutFlush()
    local C = IX.CUT
    for i = #C.held, 1, -1 do
        local v, cut = C.held[i], false
        for _, d in ipairs(C.done) do
            local dx, dy, dz = d.l.X - v.l.X, d.l.Y - v.l.Y, d.l.Z - v.l.Z
            if math.abs(d.t - v.t) <= C.WAIT and dx * dx + dy * dy + dz * dz <= C.REACH ^ 2 then cut = true end
        end
        if cut then
            table.remove(C.held, i)
            goneQueue[#goneQueue + 1] = v.g
        elseif now() - v.t > C.WAIT then
            table.remove(C.held, i)
            log("vehicle gone here, but not driven or taken apart here: not told to the others: %s", v.g.name)
        end
    end
    for i = #C.done, 1, -1 do
        if now() - C.done[i].t > 2 * C.WAIT then table.remove(C.done, i) end
    end
end
function M.muteGone(seconds) muteUntil = os.time() + seconds end

-- Two players take the same piece within the network delay: each game
-- removed its copy, the item went into both inventories, and each gone found
-- nothing in the other game (audit #41). Every game notes its own removal at
-- EndPlay (a gone may come before this game's flushGone), with the item, the
-- stack and what the player's inventory held then. When another player's
-- gone crosses it within IX.RACE_SECONDS the lower slot keeps the item, the
-- same in every game; the other takes back what its inventory gained since,
-- at most the stack. Cables are power.lua's (they go to whoever removed them).
IX.RACE_SECONDS = 3
IX.PLAYER_INVENTORY = 1   -- EVoyageInventoryType::PlayerInventory
-- The item is held (native.heldFields): read again when another player's gone
-- crosses this one, seconds later.
local ownGoneEntry = native.heldFields("item")
-- Watched and awaited components are held too: a weld or a rest is waited
-- for over many ticks, and the game may free the piece meanwhile.
local watchEntry = native.heldFields("comp")
function IX.noteOwnGone(actor, key)
    local e = ownGoneEntry({ at = now() })
    local cableClass = StaticFindObject("/Script/Voyage.ModulesConnectCable")
    if cableClass and cableClass:IsValid() and actor:IsA(cableClass) then e.cable = true end
    if not e.cable then
        pcall(function()
            local item = actor.CurrentVisualizeItem
            if not (item and item:IsValid()) then return end
            local n = 1
            pcall(function()
                local inv = actor:GetComponentByClass(StaticFindObject("/Script/Voyage.VoyageBaseInventoryComponent"))
                local k = inv and inv:IsValid() and inv:GetNumItems(item)
                if k and k > 0 then n = k end
            end)
            local have = localPC():GetInventoryComponent(IX.PLAYER_INVENTORY):GetNumItems(item)
            e.item, e.count, e.inv0 = item, n, have
        end)
    end
    IX.ownGone[key] = e
end

-- Another player's gone for id: true when it crossed this game's own removal
-- (then handled here). The higher slot gives the item back.
function IX.crossedGone(id, from)
    local e = IX.ownGone[id]
    if not e then return false end
    if e.cable or not from or now() - e.at > IX.RACE_SECONDS then
        IX.ownGone[id] = nil
        return false
    end
    -- The note stays for the whole window: a third player may have taken the
    -- piece as well. Dropped at the first gone, the next one found none, and
    -- two players kept the item, or a piece like it next to it went too.
    if e.given then return true end
    if not (net.me and from < net.me) then
        log("gone message for %s from player %d crossed my removal: I keep it", id, from)
        return true
    end
    e.given = true
    local taken = 0
    if e.item then
        local okR, errR = pcall(function()
            local inv = localPC():GetInventoryComponent(IX.PLAYER_INVENTORY)
            local take = math.min(e.count, inv:GetNumItems(e.item) - e.inv0)
            if take > 0 then
                inv:RemoveItem(e.item, take, -1, true)
                taken = take
            end
        end)
        if not okR then log.error("gone message for %s: taking it back failed: %s", id, tostring(errR)) end
    end
    log("gone message for %s from player %d crossed my removal: the player with the lower slot keeps it, %d taken back out of the inventory",
        id, from, taken)
    return true
end
M.findById = function(id) return findById(id) end

-- Whether the last findById(id) missed an id that a pass still to come may
-- find (P18): not an answer yet. Callers that would act on "not here"
-- (make a copy, say it is missing for good) wait for the pass instead.
function M.missUnsure(id) return IX.unsure and IX.asked == id end

-- The number of the last index pass that finished: power.lua tries the
-- states it could not apply again when this moves (audit #5).
function M.passNo() return IX.done end

-- Park a one-off event whose object findById(id) just missed while that
-- miss is unsure: fn runs again (once) when a pass that started after the
-- miss is done, or after PARK_SECONDS; then the lookup's answer is final
-- and the handler does what it did on a miss before. kind: the newest event
-- of that kind for the id replaces an older one (nil: kept, every one runs).
-- Returns false when nothing was parked: the caller goes on with its miss.
-- Something waits for the next pass (a parked event, a cable not copied
-- yet): the backoff starts over at 2 s. Passes still come at most every 2 s.
function M.hurry() IX.backoff = 2 end

function M.parkIfUnsure(kind, id, fn)
    if IX.replaying or not M.missUnsure(id) then return false end
    local list = IX.pending[id]
    if not list then
        list = {}
        IX.pending[id] = list
    end
    if kind then
        for i = #list, 1, -1 do
            if list[i].kind == kind then table.remove(list, i) end
        end
    end
    -- seq: the order they came. Events parked while one tick's messages are
    -- pumped share untilT (os.clock), and a fabq/fabx pair ran newest first.
    IX.seq = (IX.seq or 0) + 1
    list[#list + 1] = { kind = kind, fn = fn, need = IX.need or (IX.started + 1), untilT = now() + IX.PARK_SECONDS,
        seq = IX.seq }
    M.hurry()
    return true
end

-- A newer word about the object (a pose taken, its removal) makes parked
-- events of these kinds stale; without kinds, all of them.
local function clearParked(id, ...)
    local list = IX.pending[id]
    if not list then return end
    local kinds = select("#", ...) > 0 and { ... } or nil
    for i = #list, 1, -1 do
        local hit = not kinds
        if kinds then
            for _, k in ipairs(kinds) do if list[i].kind == k then hit = true end end
        end
        if hit then table.remove(list, i) end
    end
    if #list == 0 then IX.pending[id] = nil end
end

-- drops.lua's BeginPlay hook: something that may carry a save id has come
-- into the world (no game call here).
function M.noteBegin() IX.dirty = IX.dirty + 1 end

-- Parked events that are due: all whose pass is done, or whose time is up.
local function runParked()
    local t = now()
    local due = {}
    for id, list in pairs(IX.pending) do
        for i = #list, 1, -1 do
            local e = list[i]
            if IX.done >= e.need or t >= e.untilT then
                table.remove(list, i)
                due[#due + 1] = e
            end
        end
        if #list == 0 then IX.pending[id] = nil end
    end
    if #due == 0 then return end
    -- In the order they came (each list was walked from its end).
    table.sort(due, function(a, b) return a.seq < b.seq end)
    IX.replaying = true
    for _, e in ipairs(due) do
        local ok, err = pcall(e.fn)
        if not ok then log.error("pending event (%s): %s", tostring(e.kind), tostring(err)) end
    end
    IX.replaying = false
end

local function pawnPlace()
    local pawn = localPC().Pawn
    if pawn and pawn:IsValid() then return pawn:K2_GetActorLocation() end
end

-- One step of the index pass, from props.tick (outside the message pump and
-- the frame path).
local function indexStep()
    local t = now()
    if t < IX.lastNow then IX.lastPassAt = -100 end   -- the world's clock started over
    IX.lastNow = t
    if not IX.arr then
        if next(IX.pending) then runParked() end
        if not (IX.force or next(IX.wanted)) then return end
        if t - IX.lastPassAt < 2 then return end
        local why
        if IX.force then why = "start"
        elseif IX.dirty > IX.seenDirty then why = "new in the world"
        end
        local here
        if not why then
            local okP, p = pcall(pawnPlace)
            here = okP and p or nil
            local last = IX.lastPos
            if here and last and (here.X - last.X) ^ 2 + (here.Y - last.Y) ^ 2 + (here.Z - last.Z) ^ 2 > IX.MOVE_CM ^ 2 then
                why = "relocation"
            elseif t - IX.lastPassAt >= IX.backoff then
                why = "wait time"
            end
        end
        if not why then return end
        if why == "wait time" then
            IX.backoff = math.min(IX.backoff * 2, IX.BACKOFF_MAX)
        else
            IX.backoff = 2
        end
        if not here then
            local okP, p = pcall(pawnPlace)
            here = okP and p or nil
        end
        if here then IX.lastPos = { X = here.X, Y = here.Y, Z = here.Z } end
        IX.force, IX.seenDirty = false, IX.dirty
        -- 0x30: no class defaults or templates (see boxes.scan), a third fewer.
        local ok, found = pcall(native.all, "VoyagePersistentActorComponent", 0x30)
        if not ok or not found then
            ok, found = pcall(native.all, "VoyagePersistentActorComponent")
        end
        IX.arr, IX.cursor = (ok and found) or {}, 1
        IX.started = IX.started + 1
        IX.pass = { no = IX.started, why = why, steps = 0, ms = 0 }
    end
    local c0 = os.clock()
    local arr, i = IX.arr, IX.cursor
    -- The list is walked over several ticks: one the game freed since is
    -- skipped by the DLL's live list, not asked IsValid (freed memory).
    local live = native.liveSet("VoyagePersistentActorComponent")
    while i <= #arr do
        local pc = arr[i]
        if not live or live[pc:GetAddress()] then pcall(indexOne, pc) end
        i = i + 1
        if (os.clock() - c0) * 1000 >= IX.SLICE_MS then break end
    end
    IX.cursor = i
    local P = IX.pass
    P.steps, P.ms = P.steps + 1, P.ms + (os.clock() - c0) * 1000
    if i <= #arr then return end
    IX.arr = nil
    IX.done, IX.lastPassAt = P.no, t
    local open = 0
    for id, w in pairs(IX.wanted) do
        local hit = byId[id]
        if (hit and hit:IsValid()) or t - w.at > IX.WANT_SECONDS then IX.wanted[id] = nil else open = open + 1 end
    end
    log.debug("searched props (%s): %d found, %d steps, %.1f ms, %d still missing", P.why, #arr, P.steps, P.ms, open)
    -- What M.savedHere needs to know of the things here, while they are.
    pcall(function() native.saveNames(native.first("VoyagePersistentSubsystem")) end)
    runParked()
end
M.indexStep = indexStep

-- A lookup that must have its answer now (a build placed on a mount, once
-- per build): a miss that is still unsure indexes everything at once, as
-- every miss did before (at most every 2 s).
function M.findByIdNow(id)
    local pc = findById(id)
    if pc or not M.missUnsure(id) then return pc end
    if now() - IX.nowAt < 2 and now() >= IX.nowAt then return nil end
    IX.nowAt = now()
    local ok, found = pcall(native.all, "VoyagePersistentActorComponent", 0x30)
    if not ok or not found then
        ok, found = pcall(native.all, "VoyagePersistentActorComponent")
    end
    for _, c in ipairs((ok and found) or {}) do pcall(indexOne, c) end
    return findById(id)
end

-- The owner's class, not its name: the game renames an actor when it gives it
-- a save id (BP_DynamicMeshActor_C_2147470938 -> BP_DynamicMeshActor_C-5845...),
-- and with the name compared the pallet was taken for another thing and still
-- went out under an id the host did not know (2026-12-04).
local function ownerName(pc)
    local o = pc:GetOwner()
    return o and o:IsValid() and o:GetClass():GetFName():ToString() or nil
end

remember = function(pc, id)
    if not (pc and id) then return end
    pcall(function() known[pc:GetAddress()] = { id = tostring(id), name = ownerName(pc) } end)
end

-- idOf, and when the game renamed a thing the others know, the new id goes
-- on the wire under the old name. Same address and same class: a freed
-- address taken by another kind of thing is not linked.
stableId = function(pc)
    local id = idOf(pc)
    if not id then return nil end
    local okA, addr = pcall(function() return pc:GetAddress() end)
    local k = okA and known[addr]
    if not k or k.id == id then return id end
    local okN, name = pcall(ownerName, pc)
    if not (okN and name and name == k.name) then known[addr] = nil return id end
    if (toPeer[k.id] or ownNew[k.id]) and not toPeer[id] then
        local w = wire(k.id)
        toPeer[id], pairedLocal[id], renamed[k.id] = w, true, pc
        if IX.localOf[w] then IX.localOf[w] = id end
        madeAt[id] = madeAt[k.id] or (now and now() or 0)
        M.version = M.version + 1
        log.debug("item %s got a new save id %s from the game, still sent as %s", k.id, id, w)
    end
    k.id = id
    return id
end
M.stableId = stableId

-- drops.lua: an own drop just sent. The index is refreshed only every 2 s, and the
-- other game's poses for it came first: reported as missing here, and the grinder's output hung
-- at the outlet in this game (2026-11-19).
function M.registerOwn(id, pc)
    forgetSaved(id)
    noteMade(id)
    if not ownNew[id] then M.version = M.version + 1 end
    ownNew[id] = true
    byId[id] = pc
    local ok, addr, raw = pcall(function() return pc:GetAddress(), pc.PersistentUniqueId end)
    if ok then indexed[addr] = raw end
    remember(pc, id)
end

function M.alias(peerId, localId, pc)
    forgetSaved(localId)
    if saved[peerId] then forgetSaved(saved[peerId]) end
    -- Linked now: later than any save a waiting joiner may already have.
    madeAt[localId] = now and now() or 0
    if toPeer[localId] ~= peerId then M.version = M.version + 1 end
    toPeer[localId] = peerId
    aliased[peerId] = pc
    IX.localOf[peerId] = localId
    if localId ~= peerId then pairedLocal[localId] = true end
    remember(pc, localId)
end

-- The player character and what hangs on it (equipment, weapons, named after
-- the character) carry the same save id in both games, since both load one
-- save. The host leaving its world sent its character as gone, and the guest
-- removed its own (2026-11-21). Equipment is synced by gear.lua, never here.
-- Matched by name only: a crate stowed on the back hangs on the character too
-- and still counts when it goes.
CFG.PLAYER_CLASS = "BP_FirstPersonCharacter_New_C"
local function onPlayerBody(actor)
    if not alive.of(actor) then return false end
    local ok, res = pcall(function() return actor:GetFName():ToString():find(CFG.PLAYER_CLASS, 1, true) ~= nil end)
    return ok and res
end

-- An actor destroyed more than 30 m from this player is the world unloading
-- it, not a removal (a safety net from Not The Last Caretaker).
-- Creatures and things placed in the level (_UAID_ in the name: nests,
-- cameras) are shot from far away: a camera 63 m off and a nest 40 m off were
-- taken for unloads and stayed alive for the others (upstream 0.2.52).
-- Streaming out does not end play with Destroyed, so their reach can be long.
-- Egg sacks too: the night water sacks the host's game spawns around the
-- moored boat went 30-90 m from the host after about two minutes, were taken
-- for unloads, and stayed at the guest with what hatched from them (40 in a
-- quarter of an hour, 2026-12-16: "for the guest the enemies are back").
CFG.GONE_FAR, CFG.GONE_FAR_PLACED = 3000, 20000
function IX.farLimit(actor)
    local limit = CFG.GONE_FAR
    pcall(function()
        local cls = actor:GetClass():GetFName():ToString()
        -- A cable is as long as 50 m and more, and stands where its first
        -- end is: rolled up from the other one it was taken for unloaded.
        if cls:find("^BP_NPC_") or cls:find("^BP_ModuleCable_") or cls:find("^BP_MountedCable_") or cls:lower():find("eggsack", 1, true)
            -- One shot 40 m off stayed for the others (upstream 0.2.65).
            or cls:find("^BP_SeaMine")
            or actor:GetFName():ToString():find("_UAID_", 1, true) then
            limit = CFG.GONE_FAR_PLACED
        end
    end)
    return limit
end
function IX.farAway(actor)
    local far = false
    pcall(function()
        local pawn = localPC().Pawn
        local a, b = pawn:K2_GetActorLocation(), actor:K2_GetActorLocation()
        local dx, dy, dz = a.X - b.X, a.Y - b.Y, a.Z - b.Z
        local limit = IX.farLimit(actor)
        far = dx * dx + dy * dy + dz * dz > limit * limit
    end)
    return far
end
M.farAway = IX.farAway
-- The same for one that ended a while ago (g.at, on boat g.boat g.off from its middle):
-- whether this player is too far off by now to know what became of it.
function IX.farFrom(g)
    local ok, far = pcall(function()
        local a, l, limit = localPC().Pawn:K2_GetActorLocation(), g.at, g.limit
        if g.boat then
            local b = package.loaded.boat.find(g.boat)
            if not b then return true end
            l, limit = b:K2_GetActorLocation(), limit + g.off
        end
        return (a.X - l.X) ^ 2 + (a.Y - l.Y) ^ 2 + (a.Z - l.Z) ^ 2 > limit ^ 2
    end)
    return ok and far
end

-- A shared piece came to rest on land here (the owner's rest, or this game's
-- own piece once still): its place is kept. Robot_38 lay in a cave in both
-- games; the host went up, the game unloaded the piece and loaded it again
-- elsewhere, and it was gone at the host until the guest lifted it again
-- (user 2026-12-08).
IX.RESET_CM = 300
function IX.noteRest(comp)
    local owner = comp:GetOwner()
    local pc = owner:GetComponentByClass(IX.cls(CFG.PERSIST_CLASS))
    local id = pc and pc:IsValid() and idOf(pc)
    if not id then return end
    local l, r = owner:K2_GetActorLocation(), owner:K2_GetActorRotation()
    if M.onBoat(l) then IX.restAt[id] = nil return end
    IX.restAt[id] = { X = l.X, Y = l.Y, Z = l.Z, P = r.Pitch, Yaw = r.Yaw, R = r.Roll }
end

-- Pieces with a kept rest whose component is gone while the player is near
-- the place: asked for, so the next index pass finds them when the game
-- loads them again (indexOne -> IX.backToRest). Every RESTTICK s.
IX.RESTTICK, IX.REST_NEAR, IX.REST_MAX, IX.restTickAt = 3, 5000, 300, -100
function IX.restTick()
    if now() - IX.restTickAt < IX.RESTTICK then return end
    IX.restTickAt = now()
    local p
    pcall(function() p = localPC().Pawn:K2_GetActorLocation() end)
    if not p then return end
    local n = 0
    for id, rest in pairs(IX.restAt) do
        n = n + 1
        local c = byId[id]
        if not alive.of(c) then
            local d = math.sqrt((p.X - rest.X) ^ 2 + (p.Y - rest.Y) ^ 2 + (p.Z - rest.Z) ^ 2)
            if d < IX.REST_NEAR then findById(id) end
        end
    end
    -- A long session: the oldest kept places go (any will do, they are few).
    if n > IX.REST_MAX then
        for id in pairs(IX.restAt) do
            IX.restAt[id] = nil
            n = n - 1
            if n <= IX.REST_MAX then break end
        end
    end
end

-- The game loaded a piece with a kept rest again (indexOne, a new address):
-- put back where it rested when it turned up elsewhere. Not while another
-- player streams it or this player holds it.
function IX.backToRest(id, pc)
    local rest = IX.restAt[id]
    if not rest or remote[wire(id)] then return end
    local owner = pc:GetOwner()
    -- A component whose actor is gone: the game unloads the piece, its end of
    -- play frees the component's entry in the index (onEndPlay), and the pass
    -- finds the component, still valid until the game collects it, as a new
    -- one. Every call on the null actor threw ("rest error ... nullptr", eight
    -- times in the guests' logs while the host was away from its pieces), and
    -- the component then counted as seen: a piece loaded again at that very
    -- address would not have been put back. "later": not seen yet.
    if not alive.of(owner) then return "later" end
    if M.grabbedOwnerAddr() == owner:GetAddress() then return end
    local l = owner:K2_GetActorLocation()
    local d = math.sqrt((l.X - rest.X) ^ 2 + (l.Y - rest.Y) ^ 2 + (l.Z - rest.Z) ^ 2)
    if d < IX.RESET_CM then return end
    owner:K2_SetActorLocationAndRotation({ X = rest.X, Y = rest.Y, Z = rest.Z }, Rot(rest.P, rest.Yaw, rest.R), false, {}, true)
    log("item %s loaded again %.0f cm from where it rested, moved back to %.0f %.0f %.0f", id, d, rest.X, rest.Y, rest.Z)
end

-- "class|x|y|z|item" for a loose piece of loot (a dynamic mesh actor showing
-- an item), the place a gone carries when the others may not know its id.
function IX.looseItem(actor)
    local dyn = IX.cls("/Script/Voyage.VoyageDynamicMeshActor")
    if not (dyn and dyn:IsValid() and actor:IsA(dyn)) then return nil end
    local it = actor.CurrentVisualizeItem
    if not (it and it:IsValid()) then return nil end
    return it:GetFullName():match("%S+%s+(%S+)")
end
function IX.loosePlace(actor)
    local path = IX.looseItem(actor)
    if not path then return nil end
    local l = actor:K2_GetActorLocation()
    return string.format("%s|%.0f|%.0f|%.0f|%s", actor:GetClass():GetFName():ToString(), l.X, l.Y, l.Z, path)
end

local function onEndPlay(ctx, reason)
    local okR, r = pcall(function() return reason:get() end)
    local actor = ctx:get()
    -- Only for a destroy or a streaming unload (EEndPlayReason 0 and 3): a
    -- level transition or quit ends play for every actor of the world at once,
    -- and the reset that follows clears these tables anyway.
    if not okR or (r ~= CFG.END_DESTROYED and r ~= 3) then return end
    -- In a pcall: this runs for every actor that ends play this way, and an
    -- error here must not fill the log.
    local okP, pc = pcall(function()
        local c = actor:GetComponentByClass(StaticFindObject(CFG.PERSIST_CLASS))
        return c and c:IsValid() and c or nil
    end)
    -- Its address is free again, whatever the reason (an unload frees it too):
    -- the game gave it to a new loose item of the same class, and stableId
    -- linked that one to this object's wire id.
    if okP and pc then
        local okA, addr = pcall(function() return pc:GetAddress() end)
        local okI, id
        -- The index forgets it as well. The game leaves what it unloads as an
        -- empty shell (the component still valid, its owner null) until the
        -- next collection, up to a minute, while the thing itself may be back
        -- under the same id: the index answered with the shell, and a cable
        -- "not here" was made a second time beside the real one (two copies on
        -- one PC, 2026-12-19). Destroyed: no copy to look for any more.
        local okN, name = pcall(function() return pc:GetFName():ToString() end)
        if okN and r == 3 and not IX.compNames[name] then
            IX.compNames[name] = true
            pcall(function() native.saveNames(native.first("VoyagePersistentSubsystem"), pc) end)
        end
        okI, id = pcall(idOf, pc)
        if okI and id then
            local hit = byId[id]
            if hit and hit:GetAddress() == addr then byId[id] = nil end
            local w = toPeer[id]
            if w then
                aliased[w] = nil
                if r == CFG.END_DESTROYED then IX.localOf[w] = nil end
            end
            if r == CFG.END_DESTROYED and (w or ownNew[id] or IX.joinNames[id]) then IX.endedAt[id] = now() end
        end
        if okA and addr then
            known[addr], indexed[addr] = nil, nil
            local okF, full = pcall(function() return actor:GetFullName() end)
            if okF and full:find("_LevelInstance_", 1, true) then
                if okI and id and tonumber(id) then IX.levelIds[id] = true end
                if r == CFG.END_DESTROYED then IX.RELOAD.dead[addr] = { name = full, t = now() } end
            end
        end
    end
    -- The actor's address is free as well, and for every reason too: the two
    -- marks kept by it were cleared only further down, for a destroy that got
    -- that far. A held piece the game unloaded (or one removed while removals
    -- were muted) left its mark, and the next loose piece at that address
    -- counted as held: removed by the game itself, it went out as a gone by
    -- item and place and took the others' real piece. A mark left in quiet
    -- swallowed one real removal there. Both are taken here, for what follows.
    local okQ, qa = pcall(function() return actor:GetAddress() end)
    local quiet = okQ and IX.quiet[qa]
    local touched = okQ and IX.touched[qa]
    if okQ then IX.quiet[qa], IX.touched[qa] = nil, nil end
    if r ~= CFG.END_DESTROYED then return end
    if os.time() < muteUntil then return end
    if onPlayerBody(actor) then return end
    if not (okP and pc) then return end
    local okH, helper = pcall(function() return actor:GetClass():GetFName():ToString() == "BP_Actor_Recycler_C" end)
    if okH and helper then
        pcall(function()
            local l = actor:K2_GetActorLocation()
            IX.CUT.done[#IX.CUT.done + 1] = { l = { X = l.X, Y = l.Y, Z = l.Z }, t = now() }
        end)
    end
    -- Removed here for another player's gone by place (IX.goneByPlace): the
    -- removal came from there and is not sent back.
    if quiet then return end
    -- A part of another thing (a lamp's button) goes with it in every game.
    -- Its save id is this game's own: sent, the others took away whatever has
    -- that number there (power.lua partKey, 2026-12-19).
    local okC, part = pcall(function()
        local c = actor.ParentComponent:Get()
        return c ~= nil and c:IsValid()
    end)
    if okC and part then return end
    local id = idOf(pc)
    -- Only a piece this player held or broke goes out by item and place: the
    -- game removes untouched loose loot by itself (IX.touched).
    -- Removed for good (picked up, recycled): no place to go back to.
    if id then IX.restAt[id] = nil end
    -- Loose loot without a save id: the others have their own piece of it,
    -- found by item and place (wire id "0", drops.nearLoose).
    if not id then
        if not touched then return end
        local okL, loose = pcall(IX.loosePlace, actor)
        if okL and loose and not IX.farAway(actor) then
            goneQueue[#goneQueue + 1] = { id = "0", wireId = "0", name = actor:GetFullName(), place = loose, addr = okQ and qa or nil }
        end
        return
    end
    -- The wire name is taken before the id is freed below: the other game knows
    -- this object by it ("h"/"g" for something made this session).
    local wireId = wire(id)
    -- Our object with this id is gone, so the id belongs to the save again: both
    -- games hand out the same new save ids, and this tag kept the id ours for
    -- the rest of the session. A save object sharing the id stayed unreachable
    -- (the guest's barrel was not found at the host after the host's scraps with
    -- the same id went, and a throw of it did nothing, 2026-12-07).
    local own = ownNew[id]
    if own then
        ownNew[id] = nil
        -- Still in the save of a player who is loading, and the gone goes by this name:
        -- a teddy's blueprint finished meanwhile stayed there without a name and made
        -- that player a second teddy (report 20270101-232648).
        if M.isHost then IX.joinNames[id] = wireId end
        M.version = M.version + 1
    end
    if byId[id] then
        if not alive.of(byId[id]) then byId[id] = nil end
    end
    if removedByPeer[id] then removedByPeer[id] = nil return end
    -- A creature another game runs (npc.lua, M.endNotTold): its end here is
    -- not the creature's, and a gone took the wreck away in its own game.
    local np = package.loaded.npc
    if np and np.endNotTold then
        local okN, why = pcall(np.endNotTold, actor)
        if okN and why then
            if log.debugOn then log.debug("gone not told, %s: %s (id %s)", why, actor:GetFName():ToString(), id) end
            return
        end
    end
    -- A copy the game itself threw out (placed.lua, thrownOut): the thing is
    -- still there in its placer's game, and this went out under its name.
    if M.thrownOut then
        local okT, out = pcall(M.thrownOut, id)
        if okT and out then return end
    end
    -- Two safety nets from Not The Last Caretaker: an actor destroyed more than
    -- 30 m from this player is the world unloading it, not a removal; and a tick
    -- with more than 25 removals is a mass unload, sent as nothing (flushGone),
    -- but for what the game says it destroyed in play (IX.PLAYED).
    if IX.farAway(actor) then
        if log.debugOn then log.debug("gone far away, counted as unloading: %s (id %s)", actor:GetFullName(), id) end
        return
    end
    if M.NOT_TOLD[actor:GetClass():GetFName():ToString()] then return end
    local g = { id = id, wireId = wireId, name = actor:GetFullName(), addr = okQ and qa or nil }
    if wireId == id and touched then
        -- A bare id the others may not know (unshared loose loot), held or
        -- broken by this player: item and place go with it.
        local okL, loose = pcall(IX.loosePlace, actor)
        if okL and loose then g.place = loose end
    end
    if wireId == id and not g.place and tonumber(id) then
        -- What it is, for the others to check: their thing of that number can be
        -- another one (IX.otherThing). Without a place, so none is taken by place.
        local okK, kind = pcall(function()
            return actor:GetClass():GetFName():ToString() .. "|" .. (IX.looseItem(actor) or "")
        end)
        if okK then g.kind = kind end
    end
    pcall(function()
        local l = actor:K2_GetActorLocation()
        g.at = { X = l.X, Y = l.Y, Z = l.Z }
    end)
    -- For a thing of a level that may be back at once (IX.RELOAD).
    g.limit, g.own, g.peerName, g.endedAt = IX.farLimit(actor), own, toPeer[id], IX.endedAt[id]
    g.mine = touched and now() - touched <= IX.RELOAD.MINE
    local vm = package.loaded.vehicles
    if vm and vm.notMine and g.at then
        local okV, theirs = pcall(vm.notMine, actor, wireId)
        if okV and theirs then
            IX.CUT.held[#IX.CUT.held + 1] = { g = g, l = g.at, t = now() }
            return
        end
    end
    goneQueue[#goneQueue + 1] = g
    local okN, errN = pcall(IX.noteOwnGone, actor, wireId)
    if not okN then log.error("gone error: %s", tostring(errN)) end
end

-- What the game itself destroyed in play. More than 25 removals in a tick
-- count as the game unloading its things and are not sent (flushGone), and
-- play makes as many: the host picked 208 scraps up in two seconds, 30 to 49 a
-- tick, none of it was told, and for the two guests the scrap lay there still
-- (user 2026-12-21, report 20261221-002611); a crate thrown into the recycler
-- spilled 74 stacks that the recycler took in at once, 40 and 64 a tick, and
-- at the guests they hung in the air before it (report 20261221-005049). The
-- number says nothing; the game does, in two calls heard through the DLL:
--   an item's Collect (VoyageItemInterface) for each piece a player takes;
--     the piece is gone when the call returns, so the DLL tells it by its
--     address (native.onCallSelf, needs the DLL of 0.3.37);
--   the save system's "destroyed" for each of its things that is removed for
--     good, told to the scatter subsystem with the thing (onCallArg). For a
--     thing it only unloads it does not say so: in the journals of 32 reports
--     the call stands in 1 of 61 seconds with a cell unloaded and in 5 of 140
--     with the unloading's own GetUnloadedActorClass.
-- A removal with such a mark is sent, however many there are; the rest are
-- counted as before. The marks come at the tick's pump, before the flush of
-- the same tick, and are taken with their removal. KEEP: one left over (a
-- removal that is not this game's to tell, a Collect that took a part of a
-- stack) is dropped after 2 s, so that it cannot speak for another thing that
-- gets the address later.
IX.PLAYED = { KEEP = 2, ASK = 5, MASS = 25, at = {}, took = {}, asked = -100, said = false,
    HEAR = {
        { fn = "/Script/Voyage.VoyageItemInterface:Collect", what = "pick-ups", self = true },
        { fn = "/Script/Voyage.VoyageScatterSubsystem:OnPersistentActorDestroyed", what = "things destroyed for good" },
    } }
function IX.listenPlayed()
    local C = IX.PLAYED
    if C.all or now() - C.asked < C.ASK then return end
    C.asked = now()
    local missing
    for _, h in ipairs(C.HEAR) do
        if not h.on then
            if h.self then
                h.on = native.onCallSelf(h.fn, function(addr) C.at[addr], C.took[addr] = now(), true end) == true
            else
                h.on = native.onCallArg(h.fn, function(_, addr) if addr and addr ~= 0 then C.at[addr] = now() end end) == true
            end
            if h.on then
                log("props: the game's %s are heard through the DLL: such removals are told to the others, however many at once", h.what)
            else
                missing = (missing and missing .. ", " or "") .. h.what
            end
        end
    end
    C.all = missing == nil
    if missing and not C.said then
        C.said = true
        log("props: not heard from the game (no DLL hooks, or an older DLL): %s; more than %d such removals in one tick are not told to the others", missing, C.MASS)
    end
end

-- The boat's level (its crates, furniture, modules) loads again under a new name when
-- the player comes back from far away, and its things end play as destroyed right
-- beside the player: the host told two of the boat's crates as gone on each trip
-- (upstream 0.2.55; they were back after more than 5 s once). A thing of a level
-- instance is told only when nothing with its id is back after WAIT seconds; one the
-- player just took or broke at once. Until then it counts as here: it keeps its names,
-- and another player's removal of it waits and is done when it comes back. If the
-- player has left the place meanwhile, or the world, nobody can tell a removal from an
-- unload, and only what the game called destroyed for good is told.
IX.RELOAD = { WAIT = 15, MOST = 30, LOOK = 1, LOOK_PATH = 5, MINE = 5, BOAT = 10000, DEAD = 120, list = {}, dead = {}, seen = {} }
-- The game renames what it destroyed to 32 hex digits (measured upstream, 2026-12-28).
function IX.endedName(actor)
    local n = actor:GetFName():ToString()
    return #n == 32 and n:find("^%x+$") ~= nil
end
-- drops.lua: a piece just taken away is valid for up to a minute more, and was
-- found again at its place for the next removal there.
M.endedName = IX.endedName
function IX.samePath(path) return (path:gsub("_LevelInstance_%d+%.", "_LevelInstance_#.")) end
function IX.isLevels(g)
    return g.id ~= "0" and not g.took and not g.mine and g.name:find("_LevelInstance_", 1, true) ~= nil
end
-- Its names, freed as it ended (onEndPlay): given back, or freed after all.
function IX.reloadNames(g, back)
    local id, w = g.id, g.peerName
    if w and toPeer[id] == w then IX.localOf[w] = back and id or nil end
    IX.endedAt[id] = not back and g.endedAt or nil
    if g.own then
        ownNew[id] = back or nil
        M.version = M.version + 1
    end
end
function IX.reloadHold(g)
    local R = IX.RELOAD
    g.waited, g.actor, g.since = true, g.addr, now()
    g.look = now() + (tonumber(g.id) and R.LOOK or R.LOOK_PATH)
    IX.ownGone[g.wireId] = nil           -- not known to be this game's removal
    IX.reloadNames(g, true)
    -- The boat sails on with its things: the place is told by the boat then.
    pcall(function()
        local best = R.BOAT
        for key, b in pairs(package.loaded.boat.list()) do
            local l = b:K2_GetActorLocation()
            local d = math.sqrt((l.X - g.at.X) ^ 2 + (l.Y - g.at.Y) ^ 2 + (l.Z - g.at.Z) ^ 2)
            if d < best then best, g.boat, g.off = d, key, d end
        end
    end)
    R.list[#R.list + 1] = g
end
function IX.reloadOf(wireId)
    for _, g in ipairs(IX.RELOAD.list) do if g.wireId == wireId then return g end end
    -- Ended in this very tick, not looked at yet (flushGone).
    for _, g in ipairs(goneQueue) do
        if g.wireId == wireId and not g.waited and IX.isLevels(g) and not IX.PLAYED.took[g.addr or 0] then return g end
    end
end
-- Another player's removal that waited for g: done as if it came now, under the name
-- the thing has there; kept for later where it is not here (M.keepGone).
function IX.reloadTheirs(g, name)
    local e = g.theirs
    if not e then return end
    g.theirs = nil
    local was = IX.replaying
    IX.replaying = true                 -- looked for long enough: not parked
    local ok, err = pcall(IX.handleGone, name or g.wireId, e.from, nil, e.place)
    IX.replaying = was
    if not ok then log.error("gone error: %s", tostring(err)) end
end
-- g did not come back. True when this game's own removal is still to be told: nobody
-- else took it, or what they took under its number was another thing.
function IX.reloadOver(g)
    local class = g.theirs and (g.theirs.place and g.theirs.place[1] or "")
    IX.reloadTheirs(g)
    IX.reloadNames(g, false)
    return not class or class ~= "" and class ~= g.name:match("^%S+")
end
-- The component that is back, or nil and whether the index has not looked yet. A
-- thing placed in the level goes by its path, with the instance's number in it, which
-- is another one after the reload: paths holds those (made once per flush), but for
-- what was here before: the same level can stand in two places.
function IX.reloadBack(g, paths)
    local function other(pc)
        local ok, res = pcall(function()
            local o = pc:GetOwner()
            return alive.of(o) and not IX.endedName(o) and (o:GetFullName() ~= g.name or o:GetAddress() ~= g.actor)
        end)
        return ok and res
    end
    local pc = findLocal(g.id)
    local unsure = not pc and IX.unsure
    if pc and other(pc) then return pc end
    if not tonumber(g.id) then
        if not paths.made then
            paths.made = true
            for k, c in pairs(byId) do
                if k:find("_LevelInstance_", 1, true) then
                    local p = IX.samePath(k)
                    paths[p] = paths[p] or {}
                    table.insert(paths[p], { c = c, at = IX.RELOAD.seen[k] or -1 })
                end
            end
        end
        for _, e in ipairs(paths[IX.samePath(g.id)] or {}) do
            if e.at >= g.since and other(e.c) then return e.c end
        end
    end
    return nil, unsure
end
-- What waited long enough and is not back, into the queue.
function IX.reloadFlush()
    local R, t, paths = IX.RELOAD, now(), {}
    for addr, d in pairs(R.dead) do if t - d.t > R.DEAD then R.dead[addr] = nil end end
    for i = #R.list, 1, -1 do
        local g = R.list[i]
        if t >= g.look then
            g.look = t + (tonumber(g.id) and R.LOOK or R.LOOK_PATH)
            local pc, unsure = IX.reloadBack(g, paths)
            if pc then
                table.remove(R.list, i)
                if log.debugOn then log.debug("gone but loaded again (its level), not told: %s (id %s)", g.name, g.id) end
                IX.reloadTheirs(g, not tonumber(g.id) and idOf(pc) or nil)
            elseif t - g.since >= R.MOST or t - g.since >= R.WAIT and not unsure then
                table.remove(R.list, i)
                -- The level brings its own copy of a thing back on each load, and the
                -- game takes that away again when the thing was moved off or removed:
                -- known to the save, it is somewhere else.
                local elsewhere = not g.played and tonumber(g.id) and M.savedHere(g.wireId)
                if not IX.reloadOver(g) then
                    log.debug("gone message for %s: gone here too", g.wireId)
                elseif elsewhere then
                    if log.debugOn then log.debug("gone, but the save has it, not told: %s (id %s)", g.name, g.id) end
                elseif g.played or not IX.farFrom(g) then
                    goneQueue[#goneQueue + 1] = g
                elseif log.debugOn then
                    log.debug("gone, and this player has left the place: counted as unloading: %s (id %s)", g.name, g.id)
                end
            end
        end
    end
end
-- This game leaves the world: only what is sure.
function IX.reloadLeave()
    local list = IX.RELOAD.list
    IX.RELOAD.list = {}
    for _, g in ipairs(list) do
        if IX.reloadOver(g) and g.played then pcall(net.send, "gone", g.wireId, g.place or g.kind) end
    end
end

local function flushGone()
    local C = IX.PLAYED
    IX.reloadFlush()
    IX.listenPlayed()
    IX.cutFlush()
    local q = goneQueue
    local played, took, rest, late = 0, 0, 0, 0
    for _, g in ipairs(q) do
        if g.waited then
            if g.played then played = played + 1 else late = late + 1 end
        elseif g.addr and C.at[g.addr] then
            if C.took[g.addr] then took = took + 1 g.took = true end
            C.at[g.addr], C.took[g.addr] = nil, nil
            g.played = true
            played = played + 1
        else
            rest = rest + 1
        end
    end
    if next(C.at) ~= nil then
        for addr, t in pairs(C.at) do if now() - t > C.KEEP then C.at[addr], C.took[addr] = nil, nil end end
    end
    if #q == 0 then return end
    goneQueue = {}
    local mass = rest > C.MASS
    if log.debugOn and (mass or #q > C.MASS) then
        local eg
        for _, g in ipairs(q) do if not g.played then eg = g.name break end end
        if not mass then
            log.debug("%d removals at once, %d of them destroyed by the game in play (%d collected): all sent", #q, played, took)
        elseif played > 0 then
            log.debug("%d removals at once: %d destroyed by the game in play (%d collected) are sent, %d are not (unloading), e.g. %s", #q, played, took, rest, eg)
        else
            log.debug("%d removals at once are not sent (unloading), e.g. %s", #q, eg)
        end
    end
    for _, g in ipairs(q) do
        -- One that waited was counted with those of its own tick then.
        if not g.played and (g.waited and late > C.MASS or not g.waited and mass) then
            -- The game unloading: not told. Another player's removal of it counts.
            if g.theirs then
                IX.ownGone[g.wireId] = nil
                IX.reloadNames(g, true)
                IX.reloadOver(g)
            end
        elseif not g.waited and IX.isLevels(g) then
            IX.reloadHold(g)
        else
            if g.place or g.kind then
                net.send("gone", g.wireId or wire(g.id), g.place or g.kind)
            else
                net.send("gone", g.wireId or wire(g.id))
            end
            if log.debugOn then log.debug("gone: %s (id %s)", g.name, g.id) end
        end
    end
end

local playerLeft
local leaveHooked = false
function M.init(netModule, logFn, localPCFn, nowFn)
    net, log, localPC, now = netModule, log.of(logFn), localPCFn, nowFn
    -- main sets M.peers before any init; the listener is registered once.
    if not leaveHooked and M.peers then
        leaveHooked = true
        M.peers.onLeave(function(slot) playerLeft(slot) end)
    end
end

-- How many other players there are. With one, nobody else can take over
-- what that one stops doing, so nothing waits for a third game.
local function others()
    local ok, n = pcall(function() return M.peers.count() end)
    return ok and n or 1
end

-- Guest: bumping a welded crate on the boat unwelds it (the game detaches
-- crates on impact). Loose on the guest's boat it bounced or fell through,
-- and the host never knew; it is welded back where it was.
CFG.DETACH_HOOK = "/Script/Voyage.VoyageLocatorSubsystem:OnActorDetached"
-- Queued by the hook: { child = path, parent = path, ch, ph = the DLL's
-- handles for the two (native.keep; nil without the DLL) }. The host took
-- modules off the boat: at the guests each came off the hull here and was
-- gone before the tick, and the tick looked up 26 paths that no longer
-- existed, about 20 ms each (582 ms in one tick; the DLL's own lookup has
-- its first hundred misses checked against the game's, native.lua). A handle
-- answers nil for a gone object at once, and a module is not queued at all.
local detached = {}
-- Modules the game of the boat's driver took off the hull: { h = handle, at }.
-- A canister set on the deck was pulled into the generator's socket by the
-- game a while later with no hand on it (user 2026-12-17, 02:34:17): its
-- new place was never sent, and the guest saw it still standing on the deck
-- beside the one in the socket. MOVED_WAIT s later, a module fastened to a
-- part again with nobody holding it goes out as a weld at its new place;
-- one carried, streamed or watched is left to those.
IX.moved = {}
IX.MOVED_WAIT = 1.0
-- The two objects of a queued entry, or nil for one that is gone; its
-- handles are given back.
function IX.detachedObjects(d)
    if d.ch and d.ph then
        local a, b = native.get(d.ch), native.get(d.ph)
        native.release(d.ch)
        native.release(d.ph)
        d.ch, d.ph = nil, nil
        return a, b
    end
    return StaticFindObject(d.child), StaticFindObject(d.parent)
end

function IX.frameStep()
    return math.max(0, math.min(M.frameNow() - M.prevFrameNow(), 0.05))     -- the game counts 50 ms at most
end
function IX.speedUp(comp, x, y) comp:SetPhysicsLinearVelocity({ X = x, Y = y, Z = 0 }, true, FName("None")) end

-- Picked up (the game's own tag while a piece flies into the backpack): per second the
-- game adds 12 times (pull + speed of what the player stands on - speed of the piece). A
-- followed hull has the boat's speed (boat.lua, M.DRIVE); what it lacks of it, put in its place
-- once or held, is added here (LACKS cm/s or more). And a piece that lay fastened on deck has no
-- speed of its own as it comes off: it gets the boat's, once.
CFG.COLLECTING, CFG.COLLECT_DRAG, CFG.COLLECT_LACKS = "Collecting", 12, 200
IX.taken = {}           -- { piece, boat } (native.hold), everything that came off since the last frame
function IX.pullTaken()
    local list = IX.taken
    if #list == 0 then return end
    IX.taken = {}
    for _, e in ipairs(list) do
        local a, b = native.held(e.piece), native.held(e.boat)
        if a and b and not a:IsActorBeingDestroyed() and a:ActorHasTag(FName(CFG.COLLECTING)) then
            local boat = require("boat")
            local v, hull = boat.speedOf(b), boat.body(b)
            local has = hull and hull:GetPhysicsLinearVelocity(FName("None")) or { X = 0, Y = 0 }
            local x, y = v.X - has.X, v.Y - has.Y
            local k = x * x + y * y >= CFG.COLLECT_LACKS ^ 2 and CFG.COLLECT_DRAG * IX.frameStep() or 0
            x, y = x * k, y * k
            if not e.met then
                local own = a.RootComponent:GetPhysicsLinearVelocity(FName("None"))
                if 4 * (own.X ^ 2 + own.Y ^ 2) < v.X ^ 2 + v.Y ^ 2 then x, y = x + v.X, y + v.Y end
            end
            e.met = true
            if x ~= 0 or y ~= 0 then IX.speedUp(a.RootComponent, x, y) end
            IX.taken[#IX.taken + 1] = e
        end
    end
end

-- A new piece at l that the game draws to a player: its physics back on, and drawn along
-- with the boat it is on as above. False for any other piece.
function M.flies(a, l)
    if not a:ActorHasTag(FName(CFG.COLLECTING)) then return false end
    a.RootComponent:SetSimulatePhysics(true)
    local b = M.deckBoat(l, a)
    if b then IX.taken[#IX.taken + 1] = { piece = native.hold(a), boat = native.hold(b) } end
    return true
end

-- Registered once the world has settled; during loading EndPlay runs for many
-- actors and entering Lua that often has crashed UE4SS.
-- The hooks stay registered when a world is left and the next one loads; they
-- only act while live (from arm in a settled world until pause/reset). Live
-- through a reload, the teardown and the load sent removals of the save's
-- own objects to the other game.
-- pause holds until the world is left (reset): main arms every tick, and
-- re-armed before the teardown ran, the host still sent its own pawn as gone.
-- (The flag was named held like the carried component above and was the same
-- variable: the tick cleared it within a second and the hold was lost. Now
-- every other player would remove what a leaving game tears down.)
-- A hold that outlives PAUSE_MAX was for a world change that never came.
CFG.PAUSE_MAX = 120
local armed, live, paused, pausedAt = false, false, false, 0
function M.pause() live, paused, pausedAt = false, true, os.time() IX.reloadLeave() end
function M.arm()
    if paused and os.time() - pausedAt > CFG.PAUSE_MAX then paused = false end
    if not paused then live = true end
    if live and not idsFrom then idsFrom = os.time() end
    if armed then return end
    armed = true
    local ok, err = pcall(RegisterEndPlayPreHook, function(ctx, reason)
        if not live then return end
        local okCb, errCb = pcall(onEndPlay, ctx, reason)
        if not okCb then log.error("endplay error: %s", tostring(errCb)) end
    end)
    if ok then log.debug("removal sync: %s", "ok") else log.error("removal sync: %s", tostring(err)) end
    local okD, errD = pcall(RegisterHook, CFG.DETACH_HOOK, function(_, child, parent)
        if not live then return end
        pcall(function()
            -- child is the actor that came off, parent the component it was
            -- on (OnActorDetached(AActor* Child, USceneComponent*
            -- ParentComponent) in the game's header dump).
            local c, p = child:get(), parent:get()
            if not (c and c:IsValid() and p and p:IsValid()) then return end
            if p:GetFName():ToString() ~= "VehicleMesh" then
                -- Off a pallet on a boat: picked up, it needs the boat's speed as well.
                local b = stack.isPallet(p) and stack.carrier(p)
                if b and require("boat").isBoat(b) and not M.ownsBoat(b) then
                    IX.taken[#IX.taken + 1] = { piece = native.hold(c), boat = native.hold(b) }
                end
                return
            end
            local mine = M.ownsBoat(p:GetOwner())
            -- A module the game detaches is being dismantled or moved and is
            -- never welded back (reweld): not queued, so nothing is looked
            -- up for it once it is gone.
            if alive.of(c:GetComponentByClass(IX.cls(CFG.MODULE_CLASS))) then
                -- A wind turbine and a power distributor built on the roof were gone in the
                -- steering guest's game until it rejoined, with nothing in any log (user
                -- 2026-12-10). A built module coming off the hull is logged in every game.
                -- (The line asked the class of the actor's owner, which a module
                -- does not have, and never came.)
                if log.debugOn then
                    log.debug("module came off the boat: %s (%s)", c:GetFName():ToString(), mine and "I steer the boat" or "I follow the boat")
                end
                -- (IX.placeOn: where a built-in module was on the part, for
                -- IX.putBack; in every game, also one that follows the boat.)
                local okW, was = pcall(IX.placeOn, c, p)
                was = okW and was or nil
                if mine or was then
                    IX.moved[#IX.moved + 1] = { h = native.keep(c), at = now(), tell = mine, was = was, ph = was and native.keep(p) or nil }
                    return
                end
                -- One a player can carry goes back on as a crate does: two human pods
                -- knocked loose at the host while a guest sailed were left behind in
                -- the sea there, and stood on deck at the guest (user 2027-01-01).
                if IX.fixedPiece(c) then return end
            end
            -- On the boat this game moves, what the game's weld lets go of (run into, or what it
            -- stood on was taken away) falls as it should, and the others are shown it: it stood in
            -- its old place in their games. A piece that was built there (a couch) goes back.
            if not mine then IX.taken[#IX.taken + 1] = { piece = native.hold(c), boat = native.hold(p:GetOwner()) } end
            detached[#detached + 1] = { mine = mine, built = mine and c:ActorHasTag(FName(CFG.FAB_TAGS[1])) == true, child = c:GetFullName():match("%S+%s+(%S+)"), parent = p:GetFullName():match("%S+%s+(%S+)"),
                ch = native.keep(c), ph = native.keep(p), was = select(2, pcall(IX.relTo, c, p)) }
        end)
    end)
    if okD then log.debug("unload hook: %s", "ok") else log.error("unload hook: %s", tostring(errD)) end
end

-- Returns the grabbed primitive component and the save id of its actor.
local function grabbed()
    local pawn = localPC().Pawn
    if not (pawn and pawn:IsValid()) then return nil end
    local grab = pawn:GetComponentByClass(IX.cls(CFG.GRAB_CLASS))
    if not (grab and grab:IsValid()) then return nil end
    local ok, comp = pcall(function() return grab.GrabbedComponent:Get() end)
    if not ok or not (comp and comp:IsValid()) then return nil end
    local owner = comp:GetOwner()
    if not (owner and owner:IsValid()) then return nil end
    -- Doors are grabbed too, but they are synced by doors.lua.
    local door = IX.cls(CFG.DOOR_CLASS)
    if door and door:IsValid() and owner:IsA(door) then return nil end
    -- Cables are synced by power.lua; moving the whole actor would tear them.
    local cable = StaticFindObject("/Script/Voyage.ModulesConnectCable")
    if cable and cable:IsValid() and owner:IsA(cable) then return nil end
    -- Levers (the wheel, the throttle) are grabbed to turn them; carried like
    -- a crate, the other game's wheel was turned 90 degrees (2026-11-18).
    -- boat.lua and power.lua sync their values.
    local lever = StaticFindObject("/Script/Voyage.VoyageModuleGenericSwitchActor")
    if lever and lever:IsValid() and owner:IsA(lever) then return nil end
    -- Vehicles (the gyro) are vehicles.lua's. Grabbed by 2an and handed over like
    -- a crate, the host's gyro got the crate's physics, flew 19 m in a second
    -- and was destroyed in both games (user 2026-12-01).
    local vehicle = StaticFindObject("/Script/Voyage.VoyageVehiclePawn")
    if vehicle and vehicle:IsValid() and owner:IsA(vehicle) then return nil end
    local pc = owner:GetComponentByClass(IX.cls(CFG.PERSIST_CLASS))
    if not (pc and pc:IsValid()) then return comp, nil end
    return comp, stableId(pc)
end

-- What the game itself has on the player's back (PhysicsGrabComponent
-- .StowedComponent): anything grabbable under MaxMassStow and
-- MaxStowBoundsRadius, stowed from the hand or straight from the ground.
local function stowed()
    local pawn = localPC().Pawn
    if not (pawn and pawn:IsValid()) then return nil end
    local grab = pawn:GetComponentByClass(IX.cls(CFG.GRAB_CLASS))
    if not (grab and grab:IsValid()) then return nil end
    local comp = grab.StowedComponent:Get()
    if not (comp and comp:IsValid()) then return nil end
    local owner = comp:GetOwner()
    if not (owner and owner:IsValid()) then return nil end
    local pc = owner:GetComponentByClass(IX.cls(CFG.PERSIST_CLASS))
    if not (pc and pc:IsValid()) then return comp, nil end
    return comp, stableId(pc)
end

local function f1(v) return string.format("%.1f", v or 0) end

-- The game welds a crate to whatever it lands on (bAutoWeld). The welded
-- position is sent relative to the parent's component, both matched by save
-- id and component name, so the other game welds its copy the same way.
--
-- The numbers the engine hands out while playing count down from 2^31; the
-- level's own pieces and those from the save have others.
function IX.ownName(owner)
    local n = alive.of(owner) and owner:GetFullName():match("_(%d+)$")
    return n and #n == 10 and tonumber(n) >= 2000000000 or false
end
-- item id -> { pid, msg, t }: a weld onto a piece whose copy is not made here
-- yet, done when it is (M.claimed). A later word about the item ends it.
IX.hung = {}
-- The weld this game last sent for a piece: its parent's address and its
-- place on it. A piece the game moves by itself is noticed in more than one
-- way (the part it came off, IX.movedTick; the game's weld of a piece at
-- rest, awaitTick; its place, IX.pollBox): the later one finds it told there
-- and says nothing. TOLD_SAME is the same place read twice, not a move.
-- A word from another game about the piece ends it (IX.told[id] = nil): from
-- then on the others have it where that game said.
CFG.TOLD_SAME = 1
function IX.toldThere(id, root)
    local t = IX.told[wire(id)]
    if not t then return false end
    local pa = root:GetAttachParent()
    if not (alive.of(pa) and pa:GetAddress() == t.pa) then return false end
    local l = root.RelativeLocation
    if not (l and l.X) then return false end
    return (l.X - t.X) ^ 2 + (l.Y - t.Y) ^ 2 + (l.Z - t.Z) ^ 2 < CFG.TOLD_SAME ^ 2
end
local function sendWeld(comp, id)
    local parent = comp:GetAttachParent()
    if not (parent and parent:IsValid()) then log("welded id %s but no parent", id) return end
    local owner = parent:GetOwner()
    pcall(function() stack.freeChain(comp:GetOwner()) end)
    -- Both characters have the same path, so a crate on the back sent as welded
    -- to the character was fastened in the other's own body there and threw them
    -- 100+ m about (player report 29/11). onback covers the back.
    if onPlayerBody(owner) then return end
    -- Welded to a part of itself (the human pod's part to its screen): no
    -- weld to another thing. Sent, the other game put the pod onto itself
    -- (user 2026-12-13).
    local okS, selfWeld = pcall(function() return owner:GetAddress() == comp:GetOwner():GetAddress() end)
    if okS and selfWeld then return end
    -- To an elevator's floor for the ride, by this game alone (liftload.lua).
    if require("liftload").rides(comp) then return end
    local ppc = owner and owner:IsValid() and owner:GetComponentByClass(StaticFindObject(CFG.PERSIST_CLASS))
    local pid = ppc and ppc:IsValid() and idOf(ppc)
    -- Loose loot this game spawned by itself has no save id yet, and its name
    -- is a running number of this game alone: sent by path, no other game found
    -- it, and the lookup's empty answer ended two games (user 2026-12-15, a
    -- pallet). It gets an id and goes out as a drop first, as when grabbed; the
    -- others have it, or a copy, by the time they weld onto it (IX.hung). What
    -- cannot go out so is nothing to weld to over there: the piece rests.
    if not pid and IX.ownName(owner) then
        local okA, aid = pcall(M.adoptLoose, parent)
        if not okA then log.error("weld parent error: %s", tostring(aid)) end
        pid = okA and aid or nil
        if not pid then
            net.send("rest", wire(id))
            if log.debugOn then log.debug("welded id %s on %s, which only this game has: sent as resting", id, owner:GetFullName()) end
            return
        end
    end
    -- A wall of the world has no save id; it goes by its path ("p" + path),
    -- or a crate hung on it fell in the other game (2026-11-24).
    local path = not pid and owner and owner:IsValid() and owner:GetFullName():match("%S+%s+(%S+)")
    if not pid and not path then log("welded id %s on %s without save id, not sent", id, owner and owner:GetFullName() or "?") return end
    local kml = IX.kml()
    local rel = kml:MakeRelativeTransform(comp:K2_GetComponentToWorld(), parent:K2_GetComponentToWorld())
    local l = rel.Translation
    local r = kml:Quat_Rotator(rel.Rotation)
    net.send("weld", wire(id), pid and wire(pid) or "p" .. path, parent:GetFName():ToString(),
        f1(l.X), f1(l.Y), f1(l.Z), f1(RotP(r)), f1(r.Yaw), f1(r.Roll))
    local rl = comp.RelativeLocation
    IX.told[wire(id)] = rl and rl.X and { pa = parent:GetAddress(), X = rl.X, Y = rl.Y, Z = rl.Z } or nil
    if log.debugOn then log.debug("welded id %s on %s/%s, sent", id, owner:GetFullName(), parent:GetFName():ToString()) end
end

-- For drops.lua: a new piece of this game that the game fastened itself as
-- it made it goes out as welded there (id: this game's save id of it).
function M.sendFastened(id, comp) sendWeld(comp, id) end

-- GetActorBounds has out parameters, which UE4SS 3.0.1 never frees (see
-- boat.moveActor), and it ran 30 times a second while a crate was carried:
-- each boat's bounds are kept for BOUNDS_SECONDS, their middle from where she is:
-- at full speed she sails 14 m in that time, and her bow counted as the sea.
CFG.BOUNDS_SECONDS = 1
local boundsCache = {}      -- actor address -> { at, c, x }

-- at: where the boat is now.
local function bounds(actor, at)
    local key = actor:GetAddress()
    local b = boundsCache[key]
    if b and now() - b.at < CFG.BOUNDS_SECONDS then
        return { X = at.X + b.c.X, Y = at.Y + b.c.Y, Z = at.Z + b.c.Z }, b.x
    end
    local o, e = {}, {}
    actor:GetActorBounds(true, o, e, false)
    local c, x = (o.X and o) or o.Origin, (e.X and e) or e.BoxExtent
    boundsCache[key] = { at = now(), c = { X = c.X - at.X, Y = c.Y - at.Y, Z = c.Z - at.Z }, x = { X = x.X, Y = x.Y, Z = x.Z } }
    return c, x
end

-- The boat whose bounds hold the location, and not under its deck: the bounds reach
-- 7 m below the root, and trash floating under the hull counted as on board and was
-- welded into it (2026-11-19). On the barge, crates on deck rest at -330.
CFG.DECK_MIN_Z = -420

-- The math library, looked up once and asked again only when it is gone: it
-- was a lookup by path for every pose sent and every place tested.
IX.libs = {}
function IX.lib(path)
    local o = IX.libs[path]
    if not alive.of(o) then
        o = StaticFindObject(path)
        IX.libs[path] = o
    end
    return o
end
function IX.kml() return IX.lib(CFG.KML) end

-- The boats of one tick or one frame. Every pose sent asked boat.list() anew
-- (a new table and three game calls per boat), read the boat's transform, and
-- its sender then asked for the boat's key and the transform again: about 26
-- game calls per pose, 30 poses a second for a carried piece and 20 for each
-- watched one. Inside M.tick, M.frame and M.withBoats (drops.lua's followed
-- drops) the list is read once and each boat's transform once, when first
-- asked for; nothing in there moves a boat, so they are the same values.
--   open   inside such a run; outside it (a message handler, a hook, another
--          module's tick) every call reads anew, as before
--   frame  the run is M.frame: the boats' poses are the frame's own
--          (boat.poseNow, shared with everything else placed on a boat)
--   list   { key, b, tf, at } per usable boat, for this run
--   keys   the keys boat.list() gave last; dropped when the next tick starts,
--          so the frames in between ask boat.poseNow by key (which checks the
--          boat itself) and a boat that came or went is seen a tick later
-- Nothing is kept by address here, and nothing outlives the run but the keys
-- (strings); M.reset drops those too.
IX.bt = { open = false, frame = false }
function IX.boatsNow()
    local bt = IX.bt
    if bt.open and bt.list then return bt.list end
    local boat = require("boat")
    local list = {}
    if bt.open and bt.frame and bt.keys and boat.poseNow then
        for _, key in ipairs(bt.keys) do
            local b, tf = boat.poseNow(key)
            if b then list[#list + 1] = { key = key, b = b, tf = tf } end
        end
    else
        local keys = {}
        for key, b in pairs(boat.list()) do
            list[#list + 1] = { key = key, b = b }
            keys[#keys + 1] = key
        end
        if bt.open then bt.keys = keys end
    end
    if bt.open then bt.list = list end
    return list
end

-- Runs fn with the boats read once (see IX.bt). A run inside a run is part of
-- the outer one. An error in fn closes the run and is passed on.
function IX.withBoats(frame, fn, ...)
    local bt = IX.bt
    if bt.open then return fn(...) end
    bt.open, bt.frame, bt.list = true, frame, nil
    -- A tick asks boat.list() again; the frames after it go by its keys.
    if not frame then bt.keys = nil end
    local ok, res = pcall(fn, ...)
    bt.open, bt.list = false, nil
    if not ok then error(res, 0) end
    return res
end
-- drops.lua: its followed drops send a pose each, in its own tick.
function M.withBoats(fn, ...) return IX.withBoats(false, fn, ...) end

-- A deck built on to the boat (the gyro platform) is an actor of its own and not in
-- the boat's bounds: by her heading its far half counted as the sea, and what a guest
-- set down there under way stayed behind and sank (rig 2027-01-02). Their boxes in the
-- boat's frame, from the deck's origin up (under it is water), read as often as the bounds.
CFG.DECK_CLASS = "BP_BoatExtension_Base_C"
CFG.DECK_REACH = 2000   -- cm past the boat's own bounds such a deck can lie (the platform: 15 m)
function IX.decksOf(b)
    local e = boundsCache[b:GetAddress()]
    if e.decks then return e.decks end
    e.decks = {}
    if not native.known(CFG.DECK_CLASS) then return e.decks end
    for _, d in ipairs(native.all(CFG.DECK_CLASS, 0x30)) do
        pcall(function()
            if d:GetAttachParentActor():GetAddress() ~= b:GetAddress() then return end
            local lo, hi = {}, {}
            d.Platform:GetLocalBounds(lo, hi)
            local kml, boatTf, tf = IX.kml(), b:GetTransform(), d.Platform:K2_GetComponentToWorld()
            local box = { kml:InverseTransformLocation(boatTf, d:K2_GetActorLocation()).Z, math.huge, -math.huge, math.huge, -math.huge }
            for _, x in ipairs({ lo.X, hi.X }) do
                for _, y in ipairs({ lo.Y, hi.Y }) do
                    local p = kml:InverseTransformLocation(boatTf, kml:TransformLocation(tf, { X = x, Y = y, Z = hi.Z }))
                    box = { box[1], math.min(box[2], p.X), math.max(box[3], p.X), math.min(box[4], p.Y), math.max(box[5], p.Y) }
                end
            end
            e.decks[#e.decks + 1] = box
        end)
    end
    return e.decks
end

-- Returns the boat, its key, its transform and the place in the boat's frame.
local function boatAt(l)
    local list = IX.boatsNow()
    for i = 1, #list do
        local e = list[i]
        local b = e.b
        e.at = e.at or b:K2_GetActorLocation()
        local c, x = bounds(b, e.at)
        local hull = math.abs(l.X - c.X) <= x.X and math.abs(l.Y - c.Y) <= x.Y
        local decks = not hull and math.abs(l.X - c.X) <= x.X + CFG.DECK_REACH and math.abs(l.Y - c.Y) <= x.Y + CFG.DECK_REACH and IX.decksOf(b)
        if (hull or decks and decks[1]) and l.Z >= c.Z - x.Z and l.Z <= c.Z + x.Z + 200 then
            local tf = e.tf
            if not tf then
                tf = b:GetTransform()
                e.tf = tf
            end
            local rel = IX.kml():InverseTransformLocation(tf, l)
            if hull and rel.Z >= CFG.DECK_MIN_Z then return b, e.key, tf, rel end
            for _, d in ipairs(decks or {}) do
                if rel.Z >= d[1] and rel.X >= d[2] and rel.X <= d[3] and rel.Y >= d[4] and rel.Y <= d[5] then return b, e.key, tf, rel end
            end
        end
    end
end

-- The game turns off collision between a carried piece and the boat (per pair,
-- in the persistent subsystem) and was seen not to turn it back on: chests the host
-- built and pallets a guest carried fell through the hull wherever they were set
-- down, while the floor held everything else (2026-12-10). Turning it back on for
-- each boat made them stay. Returns how many boats it was turned on for.
local function collideWithBoats(comp)
    local ps = FindFirstOf("VoyagePersistentSubsystem")
    if not (ps and ps:IsValid()) then return 0 end
    local owner = comp:GetOwner()
    if not (owner and owner:IsValid()) then return 0 end
    local n = 0
    for _, b in pairs(require("boat").list()) do
        if pcall(function() ps:EnableCollisionsBetweenActors(owner, b, true) end) then n = n + 1 end
    end
    return n
end
M.collideWithBoats = collideWithBoats

-- boatAt with what is under the place: the bounds reach 200 cm over the boat, and a
-- battery set on a quay hanging over the deck was welded to the hull and swung with it
-- (user 2026-11-24). Something fixed under it that is not the boat (or fastened to it)
-- means the world; nothing under it keeps boatAt's answer. One trace with an out
-- parameter, so only for single decisions (a drop, the end of a watch), not per tick.
CFG.UNDER_DEPTH = 300
local function partOfBoat(c, b)
    local ba = b:GetAddress()
    local owner = c:GetOwner()
    if owner:GetAddress() == ba then return true end
    if c:GetFullName():find(b:GetFName():ToString() .. "LevelInstance", 1, true) then return true end
    -- Also what hangs on a piece of hers: a thing that lies on the gyro platform
    -- or a box is fastened to that, and one dropped over it stayed behind in the
    -- world (rig 2027-01-02).
    local p = owner:GetAttachParentActor()
    for _ = 1, 6 do
        if not (p and p:IsValid()) then break end
        if p:GetAddress() == ba then return true end
        p = p:GetAttachParentActor()
    end
    -- A loose crate resting on deck in the game that runs the boat's physics.
    return c:IsSimulatingPhysics(FName("None"))
end

local function deckBoat(l, ignore)
    local b = boatAt(l)
    if not b then return nil end
    local o = {}
    local col = { R = 0, G = 0, B = 0, A = 0 }
    local ok, hit = pcall(function()
        return StaticFindObject("/Script/Engine.Default__KismetSystemLibrary"):LineTraceSingle(ignore or b, l,
            { X = l.X, Y = l.Y, Z = l.Z - CFG.UNDER_DEPTH }, 0, false, ignore and { ignore } or {}, 0, o, ignore ~= nil, col, col, 0)
    end)
    if not (ok and hit == true) then return b end
    local okC, own, what = pcall(function()
        local c = (o.OutHit or o).Component:get()
        return partOfBoat(c, b), c:GetFullName()
    end)
    if okC and own == false then
        log.debug("above the boat but standing on %s, counts as world", tostring(what))
        return nil
    end
    return b
end
M.deckBoat = deckBoat

-- The boat's key and transform where l stands on its deck (deckBoat), else nil.
-- vehicles.lua: a vehicle's resting place goes in the boat's frame.
function M.boatFrameAt(l, ignore)
    if not deckBoat(l, ignore) then return nil end
    local _, key, tf = boatAt(l)
    return key, tf
end
function M.kml() return IX.kml() end

-- Physics on a boat runs in the game that moves the boat (whoever drives or
-- moored last, boat.lua); the other game places its boat every frame and
-- crates there bounce metres. Off a boat the host keeps it, as before.
-- (Was always the host until 2026-11-16; the boat can now be the guest's.)
-- key: the boat's key where the caller has it (boatAt gives it); asked of
-- boat.lua otherwise, which reads the boat's save id for it.
function IX.notPeers(boat, b, key) return not boat.peerControls(key or boat.keyOf(b)) end
local function ownsBoatPhysics(b, key)
    local ok, mine = pcall(IX.notPeers, require("boat"), b, key)
    if ok then return mine end
    return M.isHost
end

M.ownsBoat = ownsBoatPhysics

-- Off a boat: the game of the zone there (zone.authorityAt; the host
-- without zones).
local function ownsGround(l)
    local z = package.loaded.zone
    if z and z.ownsAt then
        local ok, mine = pcall(z.ownsAt, l)
        if ok then return mine end
    end
    return M.isHost
end
M.ownsGround = ownsGround
function M.ownsPhysicsAt(l)
    local b, key = boatAt(l)
    if b then return ownsBoatPhysics(b, key) end
    return ownsGround(l)
end

-- A boat this game cannot find is not its to simulate: falling back to the
-- host there, the host took over crates on a boat another game moves, next
-- to that game's own stream.
local function ownsPhysicsForKey(key)
    if key then
        local b = require("boat").find(key)
        if b then return ownsBoatPhysics(b) end
        return false
    end
    return M.isHost
end

-- Whether this game simulates what its player lets go of there. On a boat
-- the game that moves the boat does. Off a boat the one who let go does, and
-- streams it to its rest: handed to the host as before, nobody simulated a
-- crate let go where the host is not (the area is not loaded there, so the
-- host has no copy), and every game near it fell back on its own.
local function simulatesRelease(l)
    local b, key = boatAt(l)
    if b then return ownsBoatPhysics(b, key) end
    return true
end

-- The game welds crates to the boat's VehicleMesh.
local function hullOf(b)
    local comps = b:K2_GetComponentsByClass(StaticFindObject("/Script/Engine.PrimitiveComponent"))
    for _, el in ipairs(comps or {}) do
        local cc = el
        pcall(function() cc = el:get() end)
        local okN, n = pcall(function() return cc:GetFName():ToString() end)
        if okN and n == "VehicleMesh" then return cc end
    end
end

-- Where a crate is, for the log: in the boat's frame when it is on one.
local function where(comp)
    if not alive.of(comp) then return "gone" end
    local l = comp:K2_GetComponentLocation()
    local b, _, _, r = boatAt(l)
    if not b then return string.format("world %.0f %.0f %.0f, no boat", l.X, l.Y, l.Z) end
    return string.format("on the boat %.0f %.0f %.0f", r.X, r.Y, r.Z)
end
M.where = where

-- How a piece handed to another game's physics stood when it was let go of,
-- for the log. A plant a guest "set on the wheelhouse roof" hung under the
-- roof at the host, three times, each time where the guest had let go of it
-- (the same place in both logs to 10 cm, user 2026-12-21); by the players'
-- places it was some 85 cm under the guest's own feet. The game turns the
-- collision of a carried piece with the boat off, so a piece can be carried
-- through a roof; whether it was, the logs did not say. One trace, at the
-- let-go only.
function M.letGoText(comp, owner)
    local parts = {}
    pcall(function()
        local l = comp:K2_GetComponentLocation()
        local r = comp:K2_GetComponentRotation()
        parts[#parts + 1] = string.format("turned %.0f %.0f %.0f", r.Pitch, r.Yaw, r.Roll)
        pcall(function()
            local p = localPC().Pawn:K2_GetActorLocation()
            parts[#parts + 1] = string.format("my middle %.0f cm above it", p.Z - l.Z)
        end)
        local o = {}
        local col = { R = 0, G = 0, B = 0, A = 0 }
        local hit = StaticFindObject("/Script/Engine.Default__KismetSystemLibrary"):LineTraceSingle(owner, l,
            { X = l.X, Y = l.Y, Z = l.Z - CFG.UNDER_DEPTH }, 0, false, { owner }, 0, o, true, col, col, 0)
        if hit ~= true then
            parts[#parts + 1] = string.format("nothing under it within %d cm", CFG.UNDER_DEPTH)
            return
        end
        local h = o.OutHit or o
        local at = h.ImpactPoint or h.Location
        local okN, name = pcall(function() return h.Component:get():GetFullName():match("([^%.:]+%.[^%.:]+)$") end)
        parts[#parts + 1] = string.format("%.0f cm over %s", l.Z - at.Z, okN and name or "something")
    end)
    return table.concat(parts, ", ")
end

-- Collision and physics state, for the log: the host's copy of a crate the
-- guest let go of fell through the boat and the sea floor.
local function physState(comp)
    local parts = {}
    local function add(label, fn)
        local ok, v = pcall(fn)
        parts[#parts + 1] = label .. " " .. (ok and tostring(v) or "?")
    end
    add("actor collision", function() return comp:GetOwner():GetActorEnableCollision() end)
    add("collision", function() return comp:GetCollisionEnabled() end)
    add("profil", function() return comp:GetCollisionProfileName():ToString() end)
    add("type", function() return comp:GetCollisionObjectType() end)
    add("physics", function() return comp:IsSimulatingPhysics(FName("None")) end)
    add("skala", function() local sc = comp:K2_GetComponentScale() return string.format("%.2f/%.2f/%.2f", sc.X, sc.Y, sc.Z) end)
    add("parent", function() local pa = comp:GetAttachParent() return pa and pa:IsValid() and pa:GetFName():ToString() or "-" end)
    add("massa", function() return string.format("%.1f", comp:GetMass()) end)
    add("actor physics", function() local o = comp:GetOwner() return tostring(o.bSimulatePhysics) .. "/" .. tostring(o.bAwake) end)
    -- Responses per channel (0 WorldStatic, 1 WorldDynamic, 2 Pawn,
    -- 3 Visibility, 4 Camera, 5 PhysicsBody, 6 Vehicle, 7 Destructible, then
    -- the game's own): 0 ignore, 1 overlap, 2 block.
    add("reply", function()
        local r = {}
        for ch = 0, 31 do r[#r + 1] = tostring(comp:GetCollisionResponseToChannel(ch)) end
        return table.concat(r)
    end)
    add("objekt", function() return comp:GetFName():ToString() end)
    return table.concat(parts, ", ")
end
M.physState = physState

-- Positions are sent relative to the boat the crate is on: the boats are a
-- little apart in the two games, and moving, world positions put the crate
-- inside the hull.
-- inHand: the own player carries it (a last field "1"); without it the pose
-- is a watch or a move. The others tell a carrier's stream from a leftover
-- watch by it, and two carriers of one crate settle who keeps it.
-- st: the frame time the pose belongs to (see boat.frameNow); by default the
-- latest frame's, which is right outside the frame hook.
-- sure: the last pose before a rest, weld or letgo. prop lines go unreliable
-- (a lost one is replaced by the next), but nothing replaces the last one:
-- the copies would rest where an earlier pose put them.
-- Returns what it read, for a caller that goes on with it (watchTick): the
-- place in the world, the boat and its key, and the place in the boat's frame
-- (boatAt's; the world place off a boat), on a boat also its turn in that frame.
-- inHand: true for the hand ("1"), "load" for what lies on a fork ("2").
local function sendProp(id, comp, inHand, sure, st)
    st = string.format("%.3f", st or M.frameNow())
    local l = comp:K2_GetComponentLocation()
    local b, key, tf, p = boatAt(l)
    local hand = inHand and (inHand == "load" and "2" or "1") or nil
    local send = sure and net.sendSure or net.send
    if b then
        local kml = IX.kml()
        local rel = kml:MakeRelativeTransform(comp:K2_GetComponentToWorld(), tf)
        local t, r = rel.Translation, kml:Quat_Rotator(rel.Rotation)
        send("prop", id, f1(t.X), f1(t.Y), f1(t.Z), f1(RotP(r)), f1(r.Yaw), f1(r.Roll), key, st, hand)
        return l, b, key, p, r
    end
    local r = comp:K2_GetComponentRotation()
    send("prop", id, f1(l.X), f1(l.Y), f1(l.Z), f1(RotP(r)), f1(r.Yaw), f1(r.Roll), "", st, hand)
    return l, nil, nil, l
end
M.sendProp = sendProp

-- A welded crate differs from a loose one in its collision object type (the
-- game's welded type 22 instead of PhysicsBody 5) and in ignoring channels 6
-- (Vehicle, the hull) and 22; the game switches back when its own player
-- grabs the crate. Set loose as welded, the host's copy fell through the boat
-- and the sea floor. (The PhysicsActor profile also changed the game's other
-- channels, and the guest's crates could then be grabbed only once.)
-- The game's weld also tags the actor Detachable and WeldChain and its grab
-- removes them; without Detachable the grab refuses a welded crate
-- (GetGrabbableComponent gave nil), so a crate the mod welded went up only once.
-- A pallet (a WeldBase itself) goes without WeldChain, or it drops its load when
-- lifted (stack.lua).
CFG.WELD_TAGS = { "Detachable", "WeldChain" }

local function setWeldTags(actor, welded)
    local keep, has = {}, {}
    local base = welded and stack.isBase(actor.RootComponent)
    actor.Tags:ForEach(function(_, e)
        local n = e:get():ToString()
        has[n] = true
        local isWeldTag = n == CFG.WELD_TAGS[1] or n == CFG.WELD_TAGS[2]
        if welded or not isWeldTag then keep[#keep + 1] = n end
    end)
    if welded then
        for _, t in ipairs(CFG.WELD_TAGS) do
            if not has[t] and not (base and t == stack.CHAIN) then actor.Tags[#actor.Tags + 1] = FName(t) end
        end
        if base then stack.freeChain(actor) end
    elseif #keep < #actor.Tags then
        actor.Tags:Empty()
        for i, n in ipairs(keep) do actor.Tags[i] = FName(n) end
    end
end

-- A built-in module is no crate. The marks below are the game's marks of a
-- loose piece welded down: with "Detachable" the game lets it go again when
-- a player lifts it or walks into it. The mod put them on every copy it
-- welded, also on a module built for another player: the host walked over a
-- signal chip a guest had built, it came off the boat (four times in one
-- log) and lay 651 m behind and 500 m deep while its builder still had it
-- (user 2026-12-19, "module came off the boat" at 02:02, 02:13 twice and
-- 02:16; read live: the game's own chips and actuators have no "Detachable",
-- object type 1 and block channel 6, the mod's copies had the tag, type 22
-- and ignored 6).
-- Told by the game's own data, no list of names: every piece the game lets a
-- player carry has its VoyageDynamicCollisionComponent (player boxes, the
-- portable generator, gas containers); a built-in module has none. Of 404
-- module actors in the host's world 76 had it, and the one without it that
-- still wore "Detachable" was the mod's copy of a guest's actuator.
-- The component alone does not make a loose piece: wind turbines, solar
-- panels, the water purifier and the diesel generator have it too. A guest's
-- large wind turbine wore "Detachable" at the host, and the game lets a piece
-- with that tag and "WeldChain" go when anything hits it (its own rule,
-- IsActorDetachableFromImpacts): one shot in a fight, and it hung upside down
-- through the deck (report 20261222-003820). The game's own weld (AttachActor)
-- gives the tag to a piece whose root has physics of its own and takes it off
-- any other. So the piece's class is asked: its root as the class makes it
-- has physics on for whatever is carried and off for what is built in. Read
-- live in the host's world: true for all 43 pieces the game had fastened itself.
CFG.LOOSE_CLASS = "/Script/Voyage.VoyageDynamicCollisionComponent"
CFG.FIXED_BASE = "VoyageModuleActor"
CFG.TEMPLATE = "_GEN_VARIABLE"
-- The root component as the piece's class makes it: the blueprint's template
-- of that name, of the class itself or the nearest one above that has it; for
-- a root made in the game's code the class default object's. nil: not to be told.
function IX.rootTemplate(owner)
    local name = owner.RootComponent:GetFName():ToString() .. CFG.TEMPLATE
    local first
    local cls = owner:GetClass()
    while alive.of(cls) do
        local pkg, short = cls:GetFullName():match("%S+%s+(.*)%.([^%.]+)$")
        if not pkg or pkg:sub(1, 8) == "/Script/" then break end
        first = first or pkg .. ".Default__" .. short
        local t = StaticFindObject(pkg .. "." .. short .. ":" .. name)
        if alive.of(t) then return t end
        cls = cls:GetSuperStruct()
    end
    local def = first and StaticFindObject(first)
    local own = alive.of(def) and def.RootComponent
    return alive.of(own) and own or nil
end
-- Whether a piece of this class is built in though it has the component of a
-- loose one. Kept by class name: a class does not change while the game runs.
IX.builtIn = {}
function IX.builtInClass(owner)
    local name = owner:GetClass():GetFullName()
    local known = IX.builtIn[name]
    if known ~= nil then return known end
    local t = IX.rootTemplate(owner)
    local sim = t and t.BodyInstance.bSimulatePhysics
    if type(sim) ~= "boolean" then return false end     -- not to be told: as a piece one can carry
    IX.builtIn[name] = not sim
    return not sim
end
function IX.fixedPiece(owner)
    local ok, fixed = pcall(function()
        local loose = IX.cls(CFG.LOOSE_CLASS)
        -- Not to be told (the class is not there): as before.
        if not alive.of(loose) then return false end
        if not alive.of(owner:GetComponentByClass(IX.cls(CFG.MODULE_CLASS))) then return false end
        return not alive.of(owner:GetComponentByClass(loose)) or IX.builtInClass(owner)
    end)
    return ok and fixed == true
end

local function hasTag(owner, name)
    local has = false
    owner.Tags:ForEach(function(_, e) if e:get():ToString() == name then has = true end end)
    return has
end

-- A built-in module that still wears the crate's marks (made by an older
-- build, kept by the save): "Detachable" off, the collision type and the
-- answers the weld changed as the module's own class has them (type 1,
-- blocking, read live). True when it wore them.
function IX.undress(owner)
    if not (alive.of(owner) and IX.fixedPiece(owner) and hasTag(owner, CFG.WELD_TAGS[1])) then return false end
    local keep = {}
    owner.Tags:ForEach(function(_, e)
        local n = e:get():ToString()
        if n ~= CFG.WELD_TAGS[1] then keep[#keep + 1] = n end
    end)
    owner.Tags:Empty()
    for i, n in ipairs(keep) do owner.Tags[i] = FName(n) end
    pcall(function()
        local root, own = owner.RootComponent, IX.rootTemplate(owner)
        if not own then return end
        root:SetCollisionObjectType(own:GetCollisionObjectType())
        for _, ch in ipairs(CFG.WELD_IGNORE) do root:SetCollisionResponseToChannel(ch, own:GetCollisionResponseToChannel(ch)) end
    end)
    return true
end

-- Once per world, when it has settled: every module actor (the DLL's list,
-- 4 ms for 404 with their tags, measured live).
function IX.undressAll()
    local n = 0
    for _, a in ipairs(native.all(CFG.FIXED_BASE, 0x30) or {}) do
        local ok, did = pcall(IX.undress, a)
        if ok and did then
            n = n + 1
            if log.debugOn then log.debug("built-in module %s wore a crate's marks from an older build: taken off", a:GetFName():ToString()) end
        end
        local okL, lost = pcall(IX.lostCopy, a, ok and did)
        if okL and lost then IX.lost[lost] = true end
    end
    if n > 0 then log("%d built-in modules had a crate's marks (the game let them go when walked into): taken off", n) end
    return n
end
M.fixedPiece, M.undress, M.undressAll = IX.fixedPiece, IX.undress, IX.undressAll

-- A loose piece made by drops.lua comes into the world with the actor's own
-- bSimulatePhysics off, and with that the game holds it for a fixed one: asked
-- whether it may be grabbed (VoyagePersistentSubsystem:IsActorDetachable) it says no
-- and takes "Detachable" off again. So every player could carry what they had dropped
-- themselves and nobody else could (user 2027-01-01, read in the game's code and live).
-- On as the class has it: a mooring cable's socket is a fixed one by its class.
function IX.canBeCarried(owner)
    local ok, err = pcall(function()
        if owner.bSimulatePhysics == false and owner:GetClass():GetCDO().bSimulatePhysics == true then owner.bSimulatePhysics = true end
    end)
    if not ok then log.error("a dropped piece cannot be grabbed here: %s", tostring(err)) end
end
M.canBeCarried = IX.canBeCarried

-- spawning: still inside its spawn, where the game would turn physics on by it.
local function setWelded(comp, welded, spawning)
    -- Welded as the game welds its own: only the chain tag its modules have.
    local fixedOwner = comp:GetOwner()
    if alive.of(fixedOwner) and IX.fixedPiece(fixedOwner) then
        if welded and not hasTag(fixedOwner, CFG.WELD_TAGS[2]) then fixedOwner.Tags[#fixedOwner.Tags + 1] = FName(CFG.WELD_TAGS[2]) end
        return
    end
    pcall(function() comp:SetCollisionObjectType(welded and CFG.WELDED_TYPE or CFG.LOOSE_TYPE) end)
    for _, ch in ipairs(CFG.WELD_IGNORE) do
        pcall(function() comp:SetCollisionResponseToChannel(ch, welded and 0 or 2) end)
    end
    -- The root of an item still being made or going has no owner yet or any
    -- more (a dropped material, 151 errors in half an hour, 2026-12-16).
    local owner = comp:GetOwner()
    if not alive.of(owner) then return end
    if not spawning then IX.canBeCarried(owner) end
    local ok, err = pcall(setWeldTags, owner, welded)
    if not ok then log.error("weld tags: %s", tostring(err)) end
end
M.setWelded = setWelded

-- Components made query only (collision 1) by the mod: catchFallingBoxes
-- looks only at these (P20), not at every player box every frame. Added where
-- the mod sets 1 (fastenWithoutWeld, build.lua through M.watchQueryOnly),
-- removed where it gives full collision back (3); refreshBoxes adds any box
-- found query only every BOX_LIST s, so one fastened some other way is
-- caught after that at the latest. address -> component.
local queryOnly = native.heldMap()   -- held: read every frame, kept for good
-- Player boxes registered by build.lua before the next box list has them in
-- boxByAddr: catchFallingBoxes checks these too, so a box built or moved on a
-- boat is caught at once, not up to BOX_LIST s later. Cleared by that list.
local queryOnlyBox = {}

-- box: the caller knows comp is a player box's root (build.lua).
function M.watchQueryOnly(comp, box)
    local ok, addr = pcall(function() return comp:GetAddress() end)
    if ok and addr then
        queryOnly[addr] = comp
        if box then queryOnlyBox[addr] = true end
    end
end

local function unwatch(comp)
    local ok, addr = pcall(function() return comp:GetAddress() end)
    if ok and addr then queryOnly[addr] = nil end
end

loosen = function(comp)
    setWelded(comp, false)
    pcall(function() comp:SetCollisionEnabled(3) end)
    unwatch(comp)
end

-- Welded with the game's own function. Its second
-- argument is welded into the first: (crate, hull) welded the boat into the
-- crate and the guest fell through the whole boat.
local fastenWithoutWeld

-- Under way a weld changes the moving hull's body: a piece dropped on the deck at
-- full throttle was welded in, the boat jerked the same second and lay 27/22
-- degrees against the quay when the piece was taken away again (player report
-- 2026-12-02), like machine output at the outlet before (2026-11-27).
M.underwaySpeed = 50
local function underway(parent, carrier)
    local owner = carrier or alive.of(parent) and parent:GetOwner()
    if not alive.of(owner) then return false end
    local v = owner:GetVelocity()
    return math.sqrt(v.X * v.X + v.Y * v.Y) > M.underwaySpeed
end

-- A whole inventory thrown onto the deck of a standing boat: 83 piles in 8 s,
-- 75 welded into the hull (43 by the game, 32 here) within 10 s. The boat
-- rolled to 77 degrees and was flung 57 m in one frame (host 2026-12-04
-- 19:53). Each weld rebuilds the hull's body; past WELD_BURST welds into one
-- hull within WELD_BURST_SECONDS the mod fastens without welding, as under way.
-- The game's own welds count towards it (noteWeld) but are left as they are.
M.WELD_BURST, M.WELD_BURST_SECONDS = 6, 10
local weldTimes = {}        -- hull address -> times of recent welds into it
local function recentWelds(addr)
    local t = weldTimes[addr] or {}
    local keep = { quiet = t.quiet }
    for _, at in ipairs(t) do
        if now() - at < M.WELD_BURST_SECONDS then keep[#keep + 1] = at end
    end
    weldTimes[addr] = keep
    return keep
end
function M.noteWeld(addr)
    local t = recentWelds(addr)
    t[#t + 1] = now()
end
-- True when one more weld into this hull would be one too many; then it is not counted.
function M.weldBurst(addr)
    local t = recentWelds(addr)
    if #t < M.WELD_BURST then weldTimes[addr].quiet = nil return false end
    if not weldTimes[addr].quiet then
        weldTimes[addr].quiet = true
        log.debug("many items on the boat at once (%d welds in %d s): attached without welding", #t, M.WELD_BURST_SECONDS)
    end
    return true
end

-- Physics on before a weld, as every weld of the mod had it. A built-in module
-- stays without physics of its own, as the game welds it: with physics on, the
-- game's own weld (AttachActor) gives it the loose piece's tag, and coming off
-- it would fall.
function IX.wakeToWeld(comp)
    local ok, fixed = pcall(function() return IX.fixedPiece(comp:GetOwner()) end)
    if not (ok and fixed) then comp:SetSimulatePhysics(true) end
end

-- The weld the game itself makes (AttachActor is its autoweld's own function), for
-- a piece that is its actor's root. True when the piece hangs on parent after it.
function IX.gameWeld(comp, parent)
    local ok, on = pcall(function()
        local owner = comp:GetOwner()
        if owner.RootComponent:GetAddress() ~= comp:GetAddress() then return false end
        comp:SetCollisionEnabled(3)
        unwatch(comp)
        IX.wakeToWeld(comp)
        if not require("persist").attach(owner, parent) then return false end
        local pa = comp:GetAttachParent()
        if not (alive.of(pa) and pa:GetAddress() == parent:GetAddress()) then return false end
        stack.freeChain(owner)
        return true
    end)
    return ok and on == true
end

-- A loose piece on a boat is fastened and never welded, at rest as under way. In the game of a
-- player who rides along, what he carries goes through the boat's machines, and he may let go of it
-- inside one. Welded there, solid, it pushed the hull away from within for ever: a cylinder let go of
-- in the engine, a box of ammunition in the fabricator, and the boat at anchor turned over (61 to 92
-- degrees). Let fall there instead it is pushed out first, and is the game's own affair.
-- A built-in module stays solid: it is a part of the boat.
function IX.looseOnBoat(comp, carrier, boat)
    if IX.fixedPiece(comp:GetOwner()) then return false end
    return boat ~= nil or require("boat").isBoat(carrier) or require("build").boatAbove(carrier) ~= nil
end

-- boat: given when parent is a part of a module standing on that boat.
local function weldInto(comp, parent, boat)
    pcall(function() comp:GetOwner():SetActorEnableCollision(true) end)
    pcall(function() stack.quiet(comp:GetOwner(), false) end)
    -- On a pallet: what counts is the boat the pallet is on, not the pallet.
    local onPallet = stack.isPallet(parent)
    local okC, carrier = pcall(function() return onPallet and stack.carrier(parent) or boat or parent:GetOwner() end)
    if not okC then carrier = parent:GetOwner() end
    -- On a boat whose physics runs in the other game the hull is placed every
    -- frame; each piece welded in shifted its body and the whole boat shook
    -- until the piece was picked up (2026-11-18). Fastened without welding.
    local okO, foreign = pcall(function() return not ownsBoatPhysics(carrier) end)
    local okU, moving = pcall(underway, parent, carrier)
    local okB, burst = pcall(function() return not (okO and foreign) and M.weldBurst(parent:GetAddress()) end)
    if okB and burst then
        fastenWithoutWeld(comp, parent)
        local pa = comp:GetAttachParent()
        return pa ~= nil and pa:IsValid() and pa:GetAddress() == parent:GetAddress(), false
    end
    local okL, loose = pcall(IX.looseOnBoat, comp, carrier, boat)
    if not onPallet and okL and loose or okU and moving and not (okO and foreign) then
        fastenWithoutWeld(comp, parent)
        if log.debugOn then log.debug("%s: attached without welding", okU and moving and "boat is underway" or "loose on a boat") end
        local pa = comp:GetAttachParent()
        return alive.of(pa) and pa:GetAddress() == parent:GetAddress(), false
    end
    if okO and foreign then
        fastenWithoutWeld(comp, parent)
        local pa = comp:GetAttachParent()
        return alive.of(pa) and pa:GetAddress() == parent:GetAddress(), false
    end
    if onPallet and IX.gameWeld(comp, parent) then
        pcall(M.noteWeld, parent:GetAddress())
        if log.debugOn then log.debug("welding: crate on a pallet, by the game's own weld: %s", where(comp)) end
        return true, StaticFindObject(CFG.MISC):IsPrimitiveWelded(comp)
    end
    pcall(function() comp:SetCollisionEnabled(3) end)
    unwatch(comp)
    pcall(IX.wakeToWeld, comp)
    pcall(M.noteWeld, parent:GetAddress())
    -- WeldPrimitive only welds into a hull with physics on; a moored boat's hull has
    -- it off, and the crate was only attached, without physics or the hull's body
    -- (13 435 of 13 559 welds in player logs). On just for the call: the weld stays
    -- when it goes off again, and the boat does not move (bench 2026-12-06).
    -- Only the hull itself: a built part on it would come loose with physics on.
    local hullOff, body = false, parent
    pcall(function()
        body = boat and hullOf(boat) or parent
        local hp = body:GetAttachParent()
        if body:GetFName():ToString() == "VehicleMesh" and not (hp and hp:IsValid())
            and not body:IsSimulatingPhysics(FName("None")) then
            body:SetSimulatePhysics(true)
            hullOff = true
        end
    end)
    local ok, res = pcall(function() return StaticFindObject(CFG.MISC):WeldPrimitive(parent, comp) end)
    if hullOff then pcall(function() body:SetSimulatePhysics(false) end) end
    local welded = StaticFindObject(CFG.MISC):IsPrimitiveWelded(comp)
    if not welded then
        log("WeldPrimitive returned %s, attaching with Unreal's welding", ok and tostring(res) or tostring(res))
        pcall(function() comp:K2_AttachToComponent(parent, FName("None"), 1, 1, 1, true) end)
        welded = StaticFindObject(CFG.MISC):IsPrimitiveWelded(comp)
    end
    -- WeldPrimitive leaves the collision as it was.
    setWelded(comp, true)
    local pa = comp:GetAttachParent()
    if log.debugOn then
        local hp = parent:GetAttachParent()
        log.debug("welding: crate parent %s, hull parent %s", pa and pa:IsValid() and pa:GetFName():ToString() or "-",
            hp and hp:IsValid() and hp:GetFName():ToString() or "-")
    end
    return alive.of(pa) and pa:GetAddress() == parent:GetAddress(), welded
end

-- A built-in module that comes off the boat and is still there a moment
-- later was taken down by nobody: dismantled it is gone at once, moved by
-- the game it hangs on a part again (IX.movedTick). The host walked over a
-- guest's signal chip, the game let it go, and it sank 500 m while its
-- builder had it in place; every cable to it then popped up at the host and
-- was removed again four tries later ("socket ...#InputSocket1 missing
-- here", "not plugged in after 4 attempts, loose copy removed", five times
-- in the host's log of 2026-12-19). Such a module is put back where it was.
-- placeOn: its place on the part it came off, as plain numbers (read in the
-- detach hook, where it still stands there); nil for anything a player can
-- carry.
function IX.placeOn(a, part)
    if not IX.fixedPiece(a) then return nil end
    return IX.relTo(a, part)
end
function IX.relTo(a, part)
    local kml = IX.kml()
    local rel = kml:MakeRelativeTransform(a.RootComponent:K2_GetComponentToWorld(), part:K2_GetComponentToWorld())
    local l, r = rel.Translation, kml:Quat_Rotator(rel.Rotation)
    return { X = l.X, Y = l.Y, Z = l.Z, Pitch = r.Pitch, Yaw = r.Yaw, Roll = r.Roll }
end
-- weldInto takes the root alone: a machine's other parts with it (build.fastenParts).
-- On a boat only: on land there is no hull to shove, and a part keeps its collision.
function IX.partsToo(a)
    if not IX.fixedPiece(a) then return end
    local ok, err = pcall(function()
        local build = require("build")
        if build.boatAbove(a) then build.fastenParts(a) end
    end)
    if not ok then log.error("parts of %s not fastened: %s", a:GetFName():ToString(), tostring(err)) end
end
function IX.placeBack(root, part, was)
    local kml = IX.kml()
    pcall(M.still.off, root)
    root:K2_SetWorldLocationAndRotation(kml:TransformLocation(part:K2_GetComponentToWorld(), { X = was.X, Y = was.Y, Z = was.Z }),
        kml:ComposeRotators(Rot(was.Pitch, was.Yaw, was.Roll), part:K2_GetComponentRotation()), false, {}, true)
end
function IX.putBack(a, root, part, was)
    IX.placeBack(root, part, was)
    local attached, welded = weldInto(root, part)
    IX.partsToo(a)
    log("built-in module %s came off the boat with nobody taking it down: put back (attached %s, welded %s)",
        a:GetFName():ToString(), tostring(attached), tostring(welded))
end

-- One that fell before this build could do that, or while nothing knew its
-- place: this game asks the others where they have it ("weldask"), and a
-- game that has it on a part answers with the weld every game understands.
-- Asked for copies only: a piece that wore the crate's marks (IX.undress) or
-- that another player built, lying on no part. Asked again when a player
-- joins (the host loads its world alone), until a weld for it came.
IX.lost, IX.lostFor = {}, 0
function IX.lostCopy(a, wore)
    if not IX.fixedPiece(a) then return nil end
    local root = a.RootComponent
    if not alive.of(root) or alive.of(root:GetAttachParent()) then return nil end
    local pc = a:GetComponentByClass(IX.cls(CFG.PERSIST_CLASS))
    local id = alive.of(pc) and idOf(pc)
    if not id then return nil end
    local w = wire(id)
    local tag = splitTag(w)
    if not (wore or (tag and tag ~= myTag())) then return nil end
    return w
end
function IX.askLost()
    local n = others()
    if n <= IX.lostFor then IX.lostFor = n return end
    IX.lostFor = n
    local asked = 0
    for id in pairs(IX.lost) do
        net.send("weldask", id)
        asked = asked + 1
    end
    if asked > 0 then log("%d built-in modules of this world lie on no part here: the other games asked where they have them", asked) end
end
function IX.answerLost(msg)
    local pc = findById(msg[3])
    local a = pc and pc:GetOwner()
    local root = alive.of(a) and a.RootComponent
    if not (alive.of(root) and IX.fixedPiece(a) and alive.of(root:GetAttachParent())) then return end
    if log.debugOn then log.debug("player %s asks where built-in module %s is: on a part here, its weld sent", tostring(msg.from), msg[3]) end
    sendWeld(root, idOf(pc))
end
M.placeOn, M.putBack, M.lostCopy, M.askLost, M.answerLost = IX.placeOn, IX.putBack, IX.lostCopy, IX.askLost, IX.answerLost
function M.lostList() return IX.lost end

-- b: the boat when the caller knows it (a built module hangs on it, at the bow
-- or on a wall outside boatAt's deck box). part: what it hangs on there, when that is not
-- the hull (a data port on a battery): it stays on it.
function M.weldOnBoat(comp, l, b, part)
    b = b or deckBoat(l, comp:GetOwner())
    local hull = b and hullOf(b)
    if not hull then
        -- Frozen over the deck but resting on the quay: it lies there like any drop.
        pcall(function() comp:SetSimulatePhysics(true) end)
        return
    end
    local attached, welded = weldInto(comp, part or hull, b)
    log.debug("frozen release welded directly to the boat (attached %s, welded %s)", tostring(attached), tostring(welded))
end

-- This game's machine output on the boat the other game drives is not shown
-- at the outlet but with the other game's copy, from its first pose on: it is
-- seen to fall and lies where that one lies (user 2026-12-05). Shown only once
-- that one lay still, it came 1 s later in half the cases and up to 15 s in the
-- players' logs. SECONDS without a pose (that game stalls or is gone), it is
-- shown where it came out. Frozen at the outlet, unattached pieces
-- wedged the hull and the boat stood still with full throttle (craftcore14).
-- Picked up or used over there first, the gone message removes it unseen.
local HO = { SECONDS = 3, list = {} }  -- list: actor address -> { path, untilT }
-- By path: a held reference to an actor destroyed meanwhile crashed the game
-- when touched 35 s later (bench 2026-12-05).

function M.hideOutput(actor)
    pcall(function() actor:SetActorHiddenInGame(true) end)
    pcall(function() actor:SetActorEnableCollision(false) end)
    HO.list[actor:GetAddress()] = { path = actor:GetFullName():match("%S+%s+(%S+)"), untilT = now() + HO.SECONDS }
end

local function revealOutput(actor, why)
    if not alive.of(actor) then return end
    local addr = actor:GetAddress()
    if not HO.list[addr] then return end
    HO.list[addr] = nil
    pcall(function() actor:SetActorHiddenInGame(false) end)
    if log.debugOn then log.debug("machine output shown (%s): %s", why, actor:GetFName():ToString()) end
end
M.revealOutput = revealOutput

local function revealLateOutput()
    for addr, h in pairs(HO.list) do
        if now() > h.untilT then
            HO.list[addr] = nil
            local a = h.path and StaticFindObject(h.path)
            if a and a:IsValid() then
                HO.list[addr] = h
                local root = a.RootComponent
                local pa = root:GetAttachParent()
                if pa and pa:IsValid() then pcall(function() a:SetActorEnableCollision(true) end)
                else M.weldOnBoat(root, root:K2_GetComponentLocation()) end
                revealOutput(a, "no reply")
            end
        end
    end
end

-- Machine output under way: welded at the outlet it shoved the hull sideways
-- 6 m/s and stopped the boat (bench 2026-11-27), as on the guest 2026-11-18.
-- A copy of another player's drop the moment it is spawned on a boat: until
-- it is placed it had no physics and full collision, a fixed block in the
-- world the moving hull ran into. The boat stopped dead each time the guest's
-- recycler gave something out (user 2026-12-12/13). Fastened (query only)
-- from the start; M.unfasten before it gets physics.
function M.holdOnBoat(comp, b)
    local hull = b and b:IsValid() and hullOf(b)
    if not hull then return false end
    fastenWithoutWeld(comp, hull, true)
    return true
end

-- Off what it hangs on. Through the game's persistent subsystem
-- (DetachActor), which drops the parent from the save too; Unreal's detach
-- where the subsystem is missing or the piece stays on. True when it hung on
-- something.
-- Every way a piece leaves its parent goes through here. A copy another
-- player lifted was taken off with Unreal's detach alone: the game still had
-- it down as fastened, and the save the host made for a joiner put it back on
-- the boat. Two human pods the players had carried to the rocket stood on
-- the boat for the guest who joined next, who took them and so moved them
-- back for everyone (report 20261219-223715: both last fastened by the
-- host's game on the boat, lifted by a guest, at rest 100 m away for
-- 6 and 12 min when the save was made).
-- And the record the game keeps of the piece is written anew (persist.rewrite):
-- it is that record that named the old parent, whichever detach was used.
function IX.takeOff(comp)
    local pa = comp:GetAttachParent()
    if not (pa and pa:IsValid()) then return false end
    local owner = comp:GetOwner()
    local whole = owner and owner.RootComponent:GetAddress() == comp:GetAddress()
    local off = false
    if whole and require("persist").detach(owner) then
        local still = comp:GetAttachParent()
        off = not (still and still:IsValid())
    end
    if not off then comp:K2_DetachFromComponent(1, 1, 1, false) end
    if whole then pcall(require("persist").rewrite, owner) end
    return true
end
M.takeOff = IX.takeOff

-- Hidden or shown with what hangs on it: the seed of a pod on a player's back stood in
-- the air where the pod had been (user 2027-01-01).
function IX.hide(owner, on)
    owner:SetActorHiddenInGame(on)
    local list = {}
    owner:GetAttachedActors(list, true, true)
    for _, e in ipairs(list) do
        local a = e.get and e:get() or e
        if alive.of(a) then a:SetActorHiddenInGame(on) end
    end
end

-- Off the boat again, full collision, ready for physics.
function M.unfasten(comp)
    pcall(IX.takeOff, comp)
    loosen(comp)
end

function M.fastenOnBoat(comp, b)
    local hull = b and b:IsValid() and hullOf(b)
    if not hull then return false end
    fastenWithoutWeld(comp, hull)
    if log.debugOn then log.debug("machine output attached without welding on moving boat: %s", physState(comp)) end
    return true
end

-- Follows the boat without becoming part of the hull's body and without
-- physics: loose on the guest's boat, which the mod places every frame, a
-- piece shook until picked up (2026-11-18).
fastenWithoutWeld = function(comp, hull, spawning)
    pcall(M.still.off, comp)
    -- Through the game's persistent subsystem (AttachActor) where the piece is
    -- an actor's root, as the game attaches what it saves: the save gets the
    -- hull as the parent (stock-take 2026-12-14). Unreal's attach where the
    -- subsystem is missing or the piece did not end up on the hull.
    local onHull = false
    pcall(function()
        local owner = comp:GetOwner()
        if owner and owner.RootComponent:GetAddress() == comp:GetAddress() and require("persist").attach(owner, hull) then
            local pa = comp:GetAttachParent()
            onHull = pa ~= nil and pa:IsValid() and pa:GetAddress() == hull:GetAddress()
            -- The subsystem may have turned physics back on: off, as fastened.
            if onHull then M.still.off(comp) end
        end
    end)
    if not onHull then pcall(function() comp:K2_AttachToComponent(hull, FName("None"), 1, 1, 1, false) end) end
    setWelded(comp, true, spawning)
    -- Query only: seen, aimed at and picked up, but it cannot push. With full
    -- collision, grinder output fastened at the outlet kept shoving the hull once
    -- this game moved the boat (2026-11-19).
    pcall(function() comp:SetCollisionEnabled(1) end)
    M.watchQueryOnly(comp)
    IX.fastened[comp:GetAddress()] = comp
    -- Fastened the moment it is spawned it has yet to be put in its place.
    IX.KEEP.list[comp:GetAddress()] = nil
    if not spawning then pcall(IX.keepPlace, comp, hull) end
end

-- The game's attach turns the piece's physics on for a moment. Off again in the same
-- frame, it still gets what that moment came to, a frame later: where it was in the world
-- before the boat sailed on. Built under way a crate stood 10-19 cm further aft in one
-- game than in the others (rig 2027-01-02). So its place on the hull is looked at for
-- SECONDS, once at least, and given back.
IX.KEEP = { SECONDS = 0.1, OFF = 1, list = {} }      -- cm; list: address (of IX.fastened) -> its place
function IX.keepPlace(comp, hull)
    local l, r = comp.RelativeLocation, comp.RelativeRotation
    IX.KEEP.list[comp:GetAddress()] = { hull = hull:GetAddress(), untilT = now() + IX.KEEP.SECONDS,
        p = { X = l.X, Y = l.Y, Z = l.Z }, r = Rot(RotP(r), r.Yaw, r.Roll) }
end
local function keepOne(c, e)
    local pa = alive.of(c) and c:GetAttachParent()
    if not (alive.of(pa) and pa:GetAddress() == e.hull) then return false end
    local l = c.RelativeLocation
    local d = math.sqrt((l.X - e.p.X) ^ 2 + (l.Y - e.p.Y) ^ 2 + (l.Z - e.p.Z) ^ 2)
    if d > IX.KEEP.OFF then
        c:K2_SetRelativeLocationAndRotation(e.p, e.r, false, {}, true)
        if log.debugOn then log.debug("fastened piece was %.0f cm off its place on the boat, put back: %s", d, where(c)) end
    end
    return now() <= e.untilT
end
function IX.keepPlaces()
    for addr, e in pairs(IX.KEEP.list) do
        local ok, more = pcall(keepOne, IX.fastened[addr], e)
        if not (ok and more) then IX.KEEP.list[addr] = nil end
    end
end

-- Host: the other player's crate after they let go falls with physics on
-- the host's steady boat, its position streamed back to them, and once it
-- rests in the boat's frame it is welded there like the game does on release.
local watching = {}  -- id -> { comp, untilT, still, last, own }
-- id -> { comp, untilT }: this game's own piece at rest, until the game welds it.
local awaiting = {}

-- Query only lets a carried thing through as well: a monitor set on a table of the
-- followed boat sank into it, and the boat's owner, where the table is solid, threw it
-- out again. So what is fastened is solid while something is carried or comes to rest
-- within NEAR, LINGER seconds longer. On the own boat as well: no loose piece is welded there
-- (IX.looseOnBoat), and what is fastened does not answer the hull and its parts
-- (CFG.WELD_IGNORE), so solid it shoves neither.
-- And at a machine's outlet, within OUTLET of it, while the machine has something to hand out:
-- the game asks there whether something solid is in the way, and a recycler in the game that
-- does not move the boat never found its outlet full.
-- bAutoWeld off meanwhile, or the engine welds the table into the hull as its collision
-- comes on. Found and tried out by Bemno (upstream 2026-12-26).
IX.fastened = native.heldMap()      -- address -> component fastened without a weld
IX.SOLID = { NEAR = 350, OUTLET = 60, LINGER = 1, EVERY = 0.2, at = -100, on = {} }      -- on: address -> solid until
function IX.setSolid(c, on)
    c.BodyInstance.bAutoWeld = not on
    c:SetCollisionEnabled(on and 3 or 1)
    if not on then M.watchQueryOnly(c) end
end
function M.solidTick()
    local G, t = IX.SOLID, now()
    if t - G.at < G.EVERY then return end
    G.at = t
    local places, busy = {}, {}
    local function add(c)
        if not alive.of(c) then return end
        busy[c:GetAddress()] = true
        local l = c:K2_GetComponentLocation()
        places[#places + 1] = { X = l.X, Y = l.Y, Z = l.Z, near = G.NEAR, for_ = G.LINGER }
    end
    local pawn = localPC().Pawn
    if pawn and pawn:IsValid() and M.boatAt(pawn:K2_GetActorLocation()) then pcall(add, heldNow()) end
    -- What comes to rest in this game, wherever its own player is: a guest's box on a guest's
    -- table falls in the game that moves the boat, whose player may be ashore.
    for _, w in pairs(watching) do pcall(add, w.comp) end
    for _, w in pairs(awaiting) do pcall(add, w.comp) end
    -- The outlets once a second: with a full one this goes on for as long as it is full.
    if t - (G.outletsAt or -100) >= 1 and native.any(IX.fastened) then
        G.outletsAt = t
        for _, l in ipairs(require("machines").outlets()) do
            places[#places + 1] = { X = l.X, Y = l.Y, Z = l.Z, near = G.OUTLET, for_ = 1 + 2 * G.EVERY }
        end
    end
    if #places == 0 and not next(G.on) then return end
    for addr, c in pairs(IX.fastened) do
        local untilT = G.on[addr]
        local l, near = c:K2_GetComponentLocation(), nil
        for _, p in ipairs(places) do
            if (l.X - p.X) ^ 2 + (l.Y - p.Y) ^ 2 + (l.Z - p.Z) ^ 2 < p.near ^ 2 then near = math.max(near or 0, p.for_) end
        end
        -- (Asked for those alone that are near or solid: with 200 pieces on deck the rest is most.)
        if near or untilT then
            if busy[addr] or not alive.of(c:GetAttachParent()) or IX.lib(CFG.MISC):IsPrimitiveWelded(c) then
                -- Taken up, let go by the game or joined to the hull: no longer this one's matter.
                if untilT then c.BodyInstance.bAutoWeld = true end
                IX.fastened[addr], G.on[addr] = nil, nil
            else
                if near then
                    -- Said again too: fastened anew meanwhile it is query only again.
                    if not untilT or c:GetCollisionEnabled() == 1 then IX.setSolid(c, true) end
                    untilT = math.max(untilT or 0, t + near)
                    G.on[addr] = untilT
                end
                if t >= untilT then
                    IX.setSolid(c, false)
                    G.on[addr] = nil
                end
            end
        end
    end
    for addr in pairs(G.on) do if not IX.fastened[addr] then G.on[addr] = nil end end
end
CFG.AWAIT_WELD_SECONDS = 30

-- Anything within SUPPORT_DEPTH under the piece (the piece itself ignored). A trace
-- that fails counts as supported, so the old behaviour stays.
CFG.SUPPORT_DEPTH = 120
local function supported(comp)
    local ok, hit = pcall(function()
        local l = comp:K2_GetComponentLocation()
        local col = { R = 0, G = 0, B = 0, A = 0 }
        return StaticFindObject("/Script/Engine.Default__KismetSystemLibrary"):LineTraceSingle(comp:GetOwner(), l,
            { X = l.X, Y = l.Y, Z = l.Z - CFG.SUPPORT_DEPTH }, 0, false, {}, 0, {}, true, col, col, 0)
    end)
    return not ok or hit == true
end

-- A watched crate came over a boat another game moves: let go on the quay and
-- thrown or dropped onto the deck, or the boat changed hands. Here it would
-- land on a boat the mod places every frame (see FREEZE_GRACE above). It is
-- handed to that game the way a release on that boat is: frozen here, a
-- letgo with its speed and the boat, and this copy follows that game's stream.
-- The others take the letgo because this game's watch is the stream they follow.
local function handOver(id, comp, b, key)
    watching[id] = nil
    local root = comp
    pcall(function() root = comp:GetOwner().RootComponent end)
    local okV, v = pcall(function() return comp:GetPhysicsLinearVelocity(FName("None")) end)
    v = okV and v or { X = 0, Y = 0, Z = 0 }
    pcall(M.still.off, root)
    pcall(function() comp:GetOwner():SetActorEnableCollision(false) end)
    if not key then
        local okK, k = pcall(function() return require("boat").keyOf(b) end)
        key = okK and k or nil
    end
    remote[id] = remEntry({ comp = root, path = pathOf(root), lastUpdate = now() + CFG.FREEZE_GRACE, boatKey = key, released = true, waited = true })
    -- The pose watchTick just sent went unreliable: once more, reliably.
    pcall(sendProp, id, comp, nil, true)
    net.send("letgo", id, f1(v.X), f1(v.Y), f1(v.Z), key or "")
    if log.debugOn then log.debug("crate %s came in over a boat another player is driving, handing over: %s", id, where(root)) end
end

-- A crate can still fall through the hull of a boat this game moves; under the sea it
-- was saved there and lost to all (upstream 0.2.82, report 20261220-172346: three large
-- containers). One that leaves its boat downwards is put back where it last lay still on
-- it (or first came onto it), set down there and fastened. Not one that went over the
-- side: nothing of the boat is above that. w.deck = { key, p, r = place and turn in the
-- boat's frame, lay = it lay still there on something, under, top = the uppermost part of
-- the boat it went through, in that frame }.
CFG.FELL_BELOW = 300
-- Still for this many ticks it lies: the top of a throw is three at most (under 60 cm/s
-- for 0.12 s).
CFG.LAY_TICKS = 5
-- A loose piece that goes up or down on the boat faster than this (cm/s) is no place to
-- put one on.
CFG.LOOSE_MAX = 50
-- One on its way down when its watch ends is followed this much longer (s).
CFG.FALL_SECONDS = 5
-- Less the deck's own speed there: in waves that alone may be more. A speed that cannot
-- be read counts as none.
function IX.liesOn(c, b, place)
    local v = 0
    pcall(function() v = c:GetPhysicsLinearVelocity(FName("None")).Z end)
    pcall(function() v = v - hullOf(b):GetPhysicsLinearVelocityAtPoint(place, FName("None")).Z end)
    return math.abs(v) < CFG.LOOSE_MAX
end
-- The first part of the boat on the way from one place in its frame down to another:
-- true and where in the world, false for none, nil when it could not be asked.
-- loose: a loose piece lying over that part counts as well (the uppermost one).
function IX.boatHit(b, tf, a1, a2, ignore, loose)
    local o = {}
    local col = { R = 0, G = 0, B = 0, A = 0 }
    local kml = IX.kml()
    local from, to = kml:TransformLocation(tf, a1), kml:TransformLocation(tf, a2)
    local ba, level = b:GetAddress(), b:GetFName():ToString() .. "LevelInstance"
    local skip = { ignore }
    local onIt
    -- Not partOfBoat: that asks what a piece stands on, so any loose piece counts (one
    -- of two thrown over the side came back for the other above it), and it looks one
    -- step up (a crate on a pallet on deck). What is not the boat is looked through.
    local ok, res, at = pcall(function()
        for _ = 1, 12 do
            if StaticFindObject("/Script/Engine.Default__KismetSystemLibrary"):LineTraceSingle(ignore, from, to,
                0, false, skip, 0, o, true, col, col, 0) ~= true then return false end
            local h = o.OutHit or o
            local c = h.Component:get()
            -- Begun inside it: that is no surface. Not by bStartPenetrating, which reads
            -- true for every hit (measured in the game 2026-12-29, 130 cm of air before it).
            local place = h.Distance > 0 and (h.ImpactPoint or h.Location) or nil
            if c:GetFullName():find(level, 1, true) then return true, onIt or place end
            local hit = c:GetOwner()
            local a = hit
            for _ = 1, 6 do
                if not (a and a:IsValid()) then break end
                if a:GetAddress() == ba then return true, onIt or place end
                a = a:GetAttachParentActor()
            end
            if loose and not onIt and place and c:IsSimulatingPhysics(FName("None"))
                and IX.liesOn(c, b, place) then onIt = place end
            skip[#skip + 1] = hit
        end
        return false
    end)
    if ok then return res, at end
end
-- Back to d.p, turned as it was there. That is all for one that lay there. Else the place
-- may be in the air (first seen falling, or the top of a throw, where it hardly moves),
-- and fastened there it hung over the deck (seen in the game 2026-12-29, 40 cm): it is
-- set down on the highest thing under its middle and half way out to its sides. Nothing
-- there (it came past the side and went in under the hull): on what it went through.
function IX.backOnBoat(b, tf, d, owner)
    local kml = IX.kml()
    local place, to = kml:TransformLocation(tf, d.p), nil
    local ok, err = pcall(function()
        if d.lay then return end
        -- Measured turned as on a level boat, so that the box lies along the boat's axes:
        -- in the world's, a heeling boat's tilt counted twice, in the deck and in the box.
        -- Not from bounds(): those may be a second old, from where it was. Without
        -- collision there are none (all 0): then its origin counts as its lowest point.
        owner:K2_SetActorLocationAndRotation(place, d.r, false, {}, true)
        local o, e = {}, {}
        owner:GetActorBounds(true, o, e, false)
        local c, x = (o.X and o) or o.Origin, (e.X and e) or e.BoxExtent
        local under, spots = 0, { { 0, 0 } }
        if x.Z > 0 then
            under = place.Z - (c.Z - x.Z)
            local dx, dy = x.X / 2, x.Y / 2
            spots = { { 0, 0 }, { dx, 0 }, { -dx, 0 }, { 0, dy }, { 0, -dy } }
        end
        local top, asked
        for _, s in ipairs(spots) do
            local qx, qy = d.p.X + s[1], d.p.Y + s[2]
            local hit, at = IX.boatHit(b, tf, { X = qx, Y = qy, Z = d.p.Z + stack.ABOVE },
                { X = qx, Y = qy, Z = CFG.DECK_MIN_Z }, owner, true)
            asked = asked or hit ~= nil
            local z = at and kml:InverseTransformLocation(tf, at).Z
            if z and (not top or z > top) then top = z end
        end
        if top then
            to = kml:TransformLocation(tf, { X = d.p.X, Y = d.p.Y, Z = top + under + 1 })
        elseif asked and d.top then
            to = kml:TransformLocation(tf, { X = d.top.X, Y = d.top.Y, Z = d.top.Z + under + 1 })
        end
    end)
    if not ok then log.error("put back on the boat, not set down: %s", tostring(err)) end
    owner:K2_SetActorLocationAndRotation(to or place, kml:TransformRotation(tf, d.r), false, {}, true)
end
function IX.fellThrough(id, w, comp, l)
    local d = w.deck
    local b = require("boat").find(d.key)
    if not (b and b:IsValid()) then w.deck = nil return false end
    local tf = b:GetTransform()
    local rel = IX.kml():InverseTransformLocation(tf, l)
    if rel.Z >= d.p.Z then return false end
    -- Asked once, as it leaves: the boat sails on over what it lost.
    if d.under == nil then
        local under, at = IX.boatHit(b, tf, { X = rel.X, Y = rel.Y, Z = d.p.Z + 50 }, rel, comp:GetOwner())
        -- Not known: a crate too many on deck is better than one lost.
        d.under = under ~= false
        d.top = at and IX.kml():InverseTransformLocation(tf, at)
    end
    if not d.under then w.deck = nil return false end
    if rel.Z > d.p.Z - CFG.FELL_BELOW then return false end
    local hull = hullOf(b)
    if not hull then return false end
    pcall(M.still.off, comp)
    IX.backOnBoat(b, tf, d, comp:GetOwner())
    log("crate %s fell through the boat (%.0f cm), put back on it: %s", id, d.p.Z - rel.Z, where(comp))
    -- The boat changed hands meanwhile: its game goes on with it.
    if not ownsBoatPhysics(b, d.key) then handOver(id, comp, b, d.key) return true end
    fastenWithoutWeld(comp, hull)
    watching[id] = nil
    sendProp(id, comp, nil, true)
    net.send("rest", id)
    M.noteRested(id, comp)
    return true
end

local function watchTick(id, w)
    local comp = w.comp
    -- Destroyed by the game (recycled, picked up): nothing is called through it.
    if not stillHere(comp, w.path) then watching[id] = nil return end
    local okO, gone = pcall(function()
        local o = comp:GetOwner()
        return not comp:IsValid() or comp:IsBeingDestroyed() or not (o and o:IsValid())
    end)
    if not okO or gone then watching[id] = nil return end
    if IX.lib(CFG.MISC):IsPrimitiveWelded(comp) then
        watching[id] = nil
        pcall(function() M.noteWeld(comp:GetAttachParent():GetAddress()) end)
        sendWeld(comp, id)
        log.debug("crate %s welded by the game while being watched", id)
        return
    end
    -- The place, the boat and the place on it as the pose just sent had them:
    -- read again here they were the same, for eleven game calls more.
    local l, b, key, p, r = sendProp(id, comp, w.load and "load" or nil)
    if log.debugOn and (not w.logAt or now() - w.logAt >= 1) then
        w.logAt = now()
        log.debug("crate %s watched: %s, %s", id, where(comp), physState(comp))
    end
    -- On this player's fork (forkload.lua): no rest and no other game's boat
    -- until the fork is done with it, then a watch like any other.
    if w.load then
        if now() <= w.load then return end
        w.load, w.last, w.still, w.untilT = nil, nil, 0, now() + CFG.WATCH_SECONDS
    end
    -- The pose just sent was this game's last for it (see handOver).
    if b and not ownsBoatPhysics(b, key) then handOver(id, comp, b, key) return end
    if not b and w.deck and IX.fellThrough(id, w, comp, l) then return end
    local moved = 1e9
    if w.last then
        local dx, dy, dz = p.X - w.last.X, p.Y - w.last.Y, p.Z - w.last.Z
        moved = math.sqrt(dx * dx + dy * dy + dz * dz)
    end
    w.last = { X = p.X, Y = p.Y, Z = p.Z }
    local lies = false
    if b then
        -- Not by the way it moved alone: the game shows a falling piece in the same place
        -- for two ticks and more, at 16 m/s (2026-12-29; put back 270 cm under the deck).
        lies = moved < CFG.REST_MOVE and IX.liesOn(comp, b, l)
        if not w.deck or w.deck.key ~= key or lies then
            w.deck = { key = key, p = w.last, r = Rot(RotP(r), r.Yaw, r.Roll) }
        end
        w.deck.under, w.deck.top = nil, nil
    end
    if moved < CFG.REST_MOVE then w.still = w.still + 1 else w.still = 0 end
    -- Asleep in the air is still, too.
    if lies and w.still >= CFG.LAY_TICKS and supported(comp) then w.deck.lay = true end
    -- A crate that landed askew on others may keep trembling; at the end of
    -- the watch it is welded where it is.
    if w.still < CFG.REST_TICKS and now() <= w.untilT then return end
    -- Given up between the deck and FELL_BELOW it was lost after all.
    if w.still == 0 and w.deck and now() <= w.untilT + CFG.FALL_SECONDS
        and (b and p.Z < w.deck.p.Z - 50 or not b and w.deck.under) then return end
    -- Still with nothing under it is not at rest: thrown things were welded 8 m above
    -- the deck (2026-11-19). It gets woken and watched on; at the end it is left loose.
    local floating = not supported(comp)
    if floating and now() <= w.untilT then
        w.still = 0
        if not w.floatLogged then
            w.floatLogged = true
            if log.debugOn then log.debug("crate %s is still in the air, woken and watched further: %s, %s", id, where(comp), physState(comp)) end
        end
        pcall(function() comp:SetSimulatePhysics(true) end)
        pcall(function() comp:WakeAllRigidBodies() end)
        return
    end
    watching[id] = nil
    if floating then
        if log.debugOn then log.debug("crate %s is still in the air after watching, not welded: %s", id, where(comp)) end
        sendProp(id, comp, nil, true)
        net.send("rest", id)
        M.noteRested(id, comp)
        return
    end
    if log.debugOn then log.debug("crate %s stops being watched after %s: %s", id, w.still >= CFG.REST_TICKS and "still" or "time", where(comp)) end
    -- This game's own drop or crate: the game welds it itself when it does (43 of
    -- 75 piles of a thrown-out inventory while still watched, 2026-12-04); welded
    -- here as well, the other 32 went into the hull a second way and the boat
    -- rolled over. Its last pose is sent and the game's weld, if it comes, after.
    if w.own then
        pcall(IX.noteRest, comp)
        sendProp(id, comp, nil, true)
        net.send("rest", id)
        awaiting[id] = watchEntry({ comp = comp, path = w.path, untilT = now() + CFG.AWAIT_WELD_SECONDS })
        -- The game does not weld every one (a crate lying on other crates):
        -- that one stays loose here and fastened where it lay in the other
        -- games. Moved later by physics here (the crates under it taken
        -- away), it hung in the air there (report 20261219-213146).
        M.noteRested(id, comp)
        log.debug("own crate %s at rest, the game welds it itself", id)
        return
    end
    -- To the pallet it stands on, on land too: there the others were only told
    -- that it rests, and their pallet was lifted without it.
    local hull = stack.under(comp, CFG.SUPPORT_DEPTH) or b and deckBoat(l, comp:GetOwner()) and hullOf(b)
    -- Attached with welding, like the game's own welded crates. WeldPrimitive
    -- welded its second argument into the first: the boat into the crate.
    if hull and weldInto(comp, hull) then
        sendWeld(comp, id)
        log.debug("the other's crate %s is at rest and welded", id)
    else
        sendProp(id, comp, nil, true)
        net.send("rest", id)
        M.noteRested(id, comp)
        log.debug("the other's crate %s is at rest %s", id, hull and "but was not welded" or "outside the boat")
    end
end

-- drops.lua: whether a place is on a boat, and (host) streaming a copy of the
-- guest's frozen drop until it rests and is welded.
function M.onBoat(l) return boatAt(l) ~= nil end
M.boatAt = boatAt
-- The speed of the boat a place is on, by its hull's body; nil off a boat or where it has none.
function M.hullSpeedAt(l)
    local ok, u = pcall(function()
        local b = boatAt(l)
        local hull = b and hullOf(b)
        return hull and hull:GetPhysicsLinearVelocityAtPoint(l, FName("None"))
    end)
    if ok and u and type(u.X) == "number" and u.X * u.X + u.Y * u.Y + u.Z * u.Z > 400 then return { X = u.X, Y = u.Y, Z = u.Z } end
end
-- own: this game's own drop (the game welds it itself), not another player's copy.
function M.watch(id, comp, own)
    watching[id] = watchEntry({ comp = comp, path = pathOf(comp), untilT = now() + CFG.WATCH_SECONDS, still = 0, own = own or nil })
    IX.SOLID.at = -100          -- let go of a hand's breadth over a table it is on it within the 0.2 s
end

-- This game's own piece after its watch: only the game's weld is looked for,
-- and passed on like one seen while watched.
-- Looked at on its first tick and then every REST_TICKS-th: every tick it was
-- about 11 game calls per resting piece for AWAIT_WELD_SECONDS, and a
-- thrown-out inventory leaves 75 piles here at once. The rest itself took
-- REST_TICKS still ticks to tell, so the others get the weld no later after
-- the rest than they got the rest after the landing; their copies lie where
-- the rest put them meanwhile (fastened to the hull on a boat, M.settle).
-- A piece that creeps over the deck is never welded by the game: its autoweld wants
-- AutoweldTimer (0.5 s) within AutoweldThreshold (1 cm) of the same place on what it
-- touches and starts anew each time (user 2026-12-15, a pallet slid on and on).
-- So one that has crept more than that between two looks (0.5 s apart), twice in
-- a row, on a part the game welds to (WeldBase), gets the game's own weld from here.
-- One that lies still and is not welded is the game's decision and stays (the
-- piles of 2026-12-04); one that goes faster than CREEP_MAX was pushed.
CFG.CREEP, CFG.CREEP_MAX = 1, 20
function IX.creeps(id, a)
    local comp = a.comp
    local b, key, _, p = boatAt(comp:K2_GetComponentLocation())
    if not b then a.p = nil return false end
    local o = a.p
    a.p = { X = p.X, Y = p.Y, Z = p.Z }
    local d = o and math.sqrt((p.X - o.X) ^ 2 + (p.Y - o.Y) ^ 2 + (p.Z - o.Z) ^ 2) or 0
    a.crept = d > CFG.CREEP and d < CFG.CREEP_MAX and (a.crept or 0) + 1 or 0
    if a.crept < 2 or not ownsBoatPhysics(b, key) or alive.of(comp:GetAttachParent()) then return false end
    local part = stack.touching(comp, CFG.SUPPORT_DEPTH)
    if not (part and stack.isBase(part)) then return false end
    local hull = hullOf(b)
    if underway(hull) or M.weldBurst(hull:GetAddress()) then return false end
    -- Into the hull, as the game's own welds on deck are: the deck's part under it
    -- may have a name only this game knows, and the others would not find it.
    if not IX.gameWeld(comp, hull) then return false end
    log.debug("own crate %s kept sliding on the deck (%.1f cm in the last look), welded: %s", id, d, where(comp))
    return true
end

local function awaitTick(id, a)
    if now() > a.untilT then awaiting[id] = nil return end
    a.n = (a.n or 0) + 1
    if (a.n - 1) % CFG.REST_TICKS ~= 0 then return end
    if not stillHere(a.comp, a.path) then awaiting[id] = nil return end
    local okO, gone = pcall(function()
        local o = a.comp:GetOwner()
        return not a.comp:IsValid() or a.comp:IsBeingDestroyed() or not (o and o:IsValid())
    end)
    if not okO or gone then awaiting[id] = nil return end
    if not IX.lib(CFG.MISC):IsPrimitiveWelded(a.comp) then
        local okC, errC = pcall(IX.creeps, id, a)
        if not okC then log.error("creeping piece %s: %s", id, tostring(errC)) end
        if not (okC and errC) then return end
    end
    awaiting[id] = nil
    pcall(function() M.noteWeld(a.comp:GetAttachParent():GetAddress()) end)
    if IX.toldThere(id, a.comp) then return end
    sendWeld(a.comp, id)
    log.debug("own crate %s welded by the game after the watch", id)
end
M.awaitTick = awaitTick
M.watchTick = function(id) if watching[id] then return watchTick(id, watching[id]) end end   -- tests
M.awaiting = function(id) return awaiting[id] ~= nil end            -- tests
M.watching = function(id) return watching[id] ~= nil end            -- tests
M.remoteOf = function(id) return remote[id] ~= nil end              -- piecekeep.lua, drops.lua, tests
-- In a hand, let go and watched here, or moved by another player: its poses, its weld and
-- its rest go out from here or come in.
function M.taken(id) return IX.inMyHands(id) or watching[id] ~= nil or remote[id] ~= nil end

-- Has one of the game's snap sockets taken this piece in here (the piece
-- hangs on a part of another actor that holds a snap socket)? Returns that
-- actor's name. Such a piece is the game's: the Lazarus rack fastens a pod its
-- socket took (AttachActor) and then moves it for one second to its place on
-- the rack, a place relative to the rack (MoveComponentTo, read in the rack's
-- blueprint). Physics switched on in that second takes the pod off the rack
-- again (Unreal detaches a part that starts simulating), and the move goes on
-- with the same numbers, now as a place in the world: the pod ends at the
-- world's origin, seven kilometres off, where the game unloads it. So it went
-- at the host with a pod a guest set into a rack: the copy was taken in while
-- its poses still came, the rest message followed in the same second, and pod
-- and seed were gone from the host's game, its rack empty with the guests'
-- racks full (user 2026-12-18, 23:23:25: the origin's checker volume touched
-- twice, both saved and unloaded, in the host's game calls).
--
-- Or the piece is the plug itself: its own snap socket sits in another's and
-- it hangs on nothing. A continuity token on its pedestal locks itself so
-- (tag NoGrab, collision off) and lowers itself 77 cm by a timeline that sets
-- its place. The mod took it for a loose piece three times in one minute
-- (user 2026-12-19, 01:18, all three logs): the rest message switched its
-- physics on in the guests' games and it came up out of the pedestal again;
-- the host's game "put it down" for a rest that never came, and then replaced
-- it as a frozen piece from the save, a new token for the locked one. Read
-- in the running game: of 22 plugged sockets the plug's side says
-- IsPlugSocket (the token, the engines' cylinders), the holder's does not.
-- How far the plug is from the hole the game has it down for, in cm.
function IX.holeApart(s, snap)
    local h = s.AttachedToSocket:Get()
    local c = h.Owner
    local function world(k, o)
        local r = o.RelativeLocation
        return IX.kml():TransformLocation(k:K2_GetComponentToWorld(), { X = r.X, Y = r.Y, Z = r.Z })
    end
    local ok, a, b = pcall(function() return world(c, h), world(snap, s) end)
    if not (ok and a and b) then a, b = c:K2_GetComponentLocation(), snap:K2_GetComponentLocation() end
    return type(a.X) == "number" and math.sqrt((a.X - b.X) ^ 2 + (a.Y - b.Y) ^ 2 + (a.Z - b.Z) ^ 2) or nil
end
-- -> what it is plugged into, or nil and what this game still has it down for though it is far
-- from there; its snap component; how far apart the two are.
CFG.PLUG_FAR = 250          -- cm
function IX.plugOf(owner)
    local snap = owner:GetComponentByClass(StaticFindObject(CFG.SNAP))
    if not (snap and snap:IsValid()) then return nil end
    local name, apart
    snap.Sockets:ForEach(function(_, v)
        local s = v:get()
        if name or not (s and s:IsValid()) then return end
        if s:IsPlugSocket() == true and s:IsPlugged() == true then
            local okN, holder = pcall(function()
                local o = s.AttachedToSocket:Get().Owner:GetOwner()
                local okA, d = pcall(IX.holeApart, s, snap)
                apart = okA and d or nil
                return o and o:IsValid() and o:GetFName():ToString() or nil
            end)
            name = okN and holder or "another piece"
        end
    end)
    if apart and apart > CFG.PLUG_FAR then return nil, name, snap end
    return name, nil, snap, apart
end

-- A plug another player has pulled out and carried off (a pod from its rack, an engine's
-- cylinder) stayed plugged in here, however far it went: this copy is put in its places, and only
-- physics tears a plug out. So a cylinder let go of again was "in a snap socket here: left to the
-- game" and went overboard on a boat under way; and a pod set down on deck was "in the rack" for
-- the host, left standing there as a part of the world, and the boat ran into it from within and
-- stood. The game lets a plug go by itself, both ends, once its snap component is switched off:
-- done as it has been pulled PLUG_PULLED cm from where it sat, and on again once it is let go of.
CFG.PLUG_PULLED, CFG.PLUG_SECONDS, CFG.PLUG_SITS = 60, 2, 20
IX.pulled = {}              -- id -> { a, snap = holds, at }
function IX.pullPlug(owner, id)
    local near, far, snap = IX.plugOf(owner)
    if IX.pulled[id] or not (near or far) then return end
    snap.bEnabled = false
    IX.pulled[id] = { a = native.hold(owner), snap = native.hold(snap), at = now() }
    if log.debugOn then log.debug("piece %s was pulled out of %s by another player: unplugged here", id, tostring(near or far)) end
end
function IX.plugTick()
    for id, rem in pairs(remote) do
        if rem.plug ~= false then
            pcall(function()
                local owner = rem.comp:GetOwner()
                local near, far, _, apart = IX.plugOf(owner)
                if rem.plug == nil then rem.plug = near and (apart or 0) or far and -CFG.PLUG_PULLED or false end
                if rem.plug and (far or apart and apart > rem.plug + CFG.PLUG_PULLED) then
                    IX.pullPlug(owner, id)
                    rem.plug = false
                end
            end)
        end
    end
    for id, e in pairs(IX.pulled) do
        local owner, snap = native.held(e.a), native.held(e.snap)
        local ok, done = pcall(function()
            if not (owner and snap) then return true end
            local near, far = IX.plugOf(owner)
            if (near or far) and now() - e.at < CFG.PLUG_SECONDS then return false end
            -- Unplugged, the game gives the piece physics: not to one that follows another's hand.
            if remote[id] then
                if not e.still then e.still = true M.still.off(owner.RootComponent) end
                return false
            end
            snap.bEnabled = true
            return true
        end)
        if not ok or done then
            native.unhold(e.a) native.unhold(e.snap)
            IX.pulled[id] = nil
        end
    end
end

function IX.heldBySocket(comp)
    local ok, name = pcall(function()
        local owner = comp:GetOwner()
        local pa = comp:GetAttachParent()
        if not (pa and pa:IsValid()) then return owner and owner:IsValid() and IX.plugOf(owner) or nil end
        local po = pa:GetOwner()
        if not (po and po:IsValid()) then return nil end
        if owner and owner:IsValid() and po:GetAddress() == owner:GetAddress() then return nil end
        local snap = po:GetComponentByClass(StaticFindObject(CFG.SNAP))
        if not (snap and snap:IsValid()) then return nil end
        return po:GetFName():ToString()
    end)
    return ok and name or nil
end
M.heldBySocket = IX.heldBySocket

-- The other player stopped carrying. On the host, a crate the guest let go
-- of is set down; otherwise physics comes back on.
-- asOwner: the caller knows whether this game simulates it (the letgo names
-- the boat it was let go on); without it the last pose's boat decides.
CFG.THROWN_SPEED = 150     -- cm/s; slower is set down, not thrown
function M.takeOver(id, asOwner)
    local rem = remote[id]
    if not rem then return end
    remote[id] = nil
    if not stillHere(rem.comp, rem.path) then log.debug("crate %s no longer exists here, not taking over", id) return end
    if asOwner == nil then asOwner = ownsPhysicsForKey(rem.boatKey) end
    -- The game merges piles of the same material; the merged-away one stays
    -- valid without an owner at the origin and was welded into the hull.
    -- It also keeps a null component, on which IsValid itself threw into the
    -- log (upstream 0.2.48).
    local owner = alive.of(rem.comp) and rem.comp:GetOwner()
    if not (alive.of(owner) and not rem.comp:IsBeingDestroyed()) then
        log.debug("crate %s no longer exists here, not taking over", id)
        return
    end
    -- In one of the game's snap sockets here: the game's (IX.heldBySocket). Not one let go of
    -- beside the hole it is still down for here: that falls, or is drawn in, like any other.
    local socket = IX.heldBySocket(rem.comp)
    pcall(function()
        if not socket or alive.of(rem.comp:GetAttachParent()) or owner:ActorHasTag(FName("NoGrab")) then return end
        local near, _, _, apart = IX.plugOf(owner)
        if near and apart and apart > CFG.PLUG_SITS then
            IX.pullPlug(owner, id)
            socket = nil
        end
    end)
    if socket then
        pcall(function() owner:SetActorEnableCollision(true) end)
        pcall(stack.quiet, owner, false)
        log.debug("crate %s let go by the other, in a snap socket of %s here: left to the game", id, socket)
        return
    end
    -- Shown a little late (rt.lua); physics takes over from the newest pose.
    if rem.to then pcall(function() rem.buf, rem.prev, rem.placed = nil, nil, nil place(rem, now(), true) end) end
    pcall(collideWithBoats, rem.comp)
    -- Before loosen: a component's collision set while its actor's is off makes the
    -- engine drop the body, and what is welded into it.
    pcall(function() owner:SetActorEnableCollision(true) end)
    if asOwner then
        -- A moored hull has no physics and the mooring pull teleports it: a
        -- 200 kg crate set down on it with physics fell through the deck to
        -- the sea floor while the boat was turned in to the quay (upstream
        -- 0.2.54). Set down on the deck (not thrown), it is welded where the
        -- other player let go.
        local tv = rem.throw
        local thrown = tv and (tv.X * tv.X + tv.Y * tv.Y + tv.Z * tv.Z) > CFG.THROWN_SPEED * CFG.THROWN_SPEED
        local mb = rem.boatKey and not thrown and require("boat").find(rem.boatKey)
        local mhull = mb and hullOf(mb)
        local okS, hullStill = pcall(function() return mhull and not mhull:IsSimulatingPhysics(FName("None")) end)
        if okS and hullStill and supported(rem.comp) then
            loosen(rem.comp)
            local pallet = stack.under(rem.comp, CFG.SUPPORT_DEPTH)
            local attached, welded = weldInto(rem.comp, pallet or mhull)
            -- On a pallet the others must fasten it there, welded or only attached.
            if welded or pallet and attached then
                sendWeld(rem.comp, id)
            else
                sendProp(id, rem.comp, nil, true)
                net.send("rest", id)
                M.noteRested(id, rem.comp)
            end
            if log.debugOn then
                log.debug("the other's crate %s set down on a moored boat, welded at once (attached %s, welded %s), %s", id,
                    tostring(attached), tostring(welded), physState(rem.comp))
            end
            return
        end
        loosen(rem.comp)
        pcall(stack.quiet, owner, false)
        pcall(function() rem.comp:SetSimulatePhysics(true) end)
        pcall(function() rem.comp:WakeAllRigidBodies() end)
        if rem.throw then pcall(function() rem.comp:SetPhysicsLinearVelocity(rem.throw, false, FName("None")) end) end
        watching[id] = watchEntry({ comp = rem.comp, path = rem.path, untilT = now() + CFG.WATCH_SECONDS, still = 0 })
        IX.SOLID.at = -100
        if log.debugOn then log.debug("taking over the other's crate %s: %s (last %s), %s", id, where(rem.comp), rem.boatKey and "relative to the boat" or "in the world", physState(rem.comp)) end
        return
    end
    -- On the guest's boat, which the mod places every frame, physics never
    -- settles (measured: crates kept bouncing and sliding metres while the
    -- host's came to rest in a second). The crate stays where the host's
    -- copy ended, fixed to the hull; on land it gets physics back.
    local b = rem.boatKey and require("boat").find(rem.boatKey)
    local hull = b and hullOf(b)
    pcall(stack.quiet, owner, false)
    if hull then
        local attached, welded = weldInto(rem.comp, stack.under(rem.comp, CFG.SUPPORT_DEPTH) or hull)
        if log.debugOn then log.debug("crate %s: welded where the host left it (attached %s, welded %s), %s", id, tostring(attached), tostring(welded), physState(rem.comp)) end
        return
    end
    loosen(rem.comp)
    pcall(function()
        local l = rem.comp:K2_GetComponentLocation()
        rem.comp:K2_SetWorldLocation({ X = l.X, Y = l.Y, Z = l.Z + CFG.LIFT_ON_RELEASE }, false, {}, true)
    end)
    pcall(function() rem.comp:SetSimulatePhysics(true) end)
end

-- The owner's copy came to rest (rest message after its last pose): this copy
-- is put exactly there and stays without physics, welded when on a boat. With
-- physics back on it fell again on its own and ended elsewhere, and on the
-- boat the mod moves every frame it bounced (2026-11-16).
function M.settle(id)
    local rem = remote[id]
    if not rem then return end
    remote[id] = nil
    -- Our copy is often gone by the time the owner's rest message arrives (the
    -- crate was merged away or taken here); calls on the null component threw
    -- (upstream 0.2.48).
    local comp = rem.comp
    if not alive.of(comp) then return end
    local owner = comp:GetOwner()
    -- In one of the game's snap sockets here: the game's (IX.heldBySocket).
    -- Not placed, not loosened, no physics.
    local socket = IX.heldBySocket(comp)
    if socket then
        if alive.of(owner) then
            pcall(function() owner:SetActorEnableCollision(true) end)
            pcall(stack.quiet, owner, false)
        end
        log.debug("prop %s rests with the owner, in a snap socket of %s here: left to the game", id, socket)
        revealOutput(owner, "rests at the other player")
        return
    end
    pcall(function() boxQuiet[comp:GetAddress()] = now() + 2 end)
    pcall(function() rem.buf, rem.prev, rem.placed = nil, nil, nil place(rem, now(), true) end)
    if alive.of(owner) then
        pcall(function() owner:SetActorEnableCollision(true) end)
        pcall(stack.quiet, owner, false)
    end
    local b = rem.boatKey and require("boat").find(rem.boatKey)
    if b then
        -- The arguments are read before pcall runs the function, so they belong inside.
        local okD, d = pcall(function() return deckBoat(comp:K2_GetComponentLocation(), owner) end)
        if okD and not d then b = nil end
    end
    local hull = b and hullOf(b)
    -- At a machine's outlet a piece welded into the hull pushed against the
    -- machine: the guest's boat bounced, threw the guest off and tore the
    -- recycler loose (2026-11-18). Fastened without physics and without
    -- collision against the hull, it follows the boat but cannot push it.
    local atMachine = false
    pcall(function() atMachine = require("machines").nearMachine(rem.comp:K2_GetComponentLocation(), 400) ~= nil end)
    if hull and atMachine then
        fastenWithoutWeld(rem.comp, hull)
        if log.debugOn then log.debug("prop %s rests with the owner at a machine, attached without welding: %s", id, physState(rem.comp)) end
        revealOutput(owner, "rests at the other player")
        return
    end
    if hull then
        local attached, welded = weldInto(rem.comp, stack.under(rem.comp, CFG.SUPPORT_DEPTH) or hull)
        log.debug("prop %s rests with the owner, welded here (attached %s, welded %s)", id, tostring(attached), tostring(welded))
        revealOutput(owner, "rests at the other player")
        return
    end
    -- On land the copy keeps physics: frozen, the game's grab could not lift it
    -- (2026-11-17). Only the guest's boat is too unsteady for physics.
    -- Loosened in full, as the game's grab leaves a piece it lifted (type 5,
    -- weld tags gone): a quest tube fastened at the fabricator and then carried
    -- off by the host kept the welded type and tags here, and the guest could
    -- not pick it up where the host could (user 2026-12-18, both logs).
    loosen(rem.comp)
    pcall(function() rem.comp:SetSimulatePhysics(true) end)
    pcall(IX.noteRest, rem.comp)
    if log.debugOn then
        local okB, apart = pcall(M.still.apart, rem.comp)
        log.debug("prop %s rests with the owner, lies here with physics: %s%s", id, where(rem.comp),
            okB and apart and string.format(", its body %.0f cm from it", apart) or "")
    end
    revealOutput(owner, "rests at the other player")
end

local lastReweld = {}   -- id -> time
CFG.REWELD_GAP = 5

CFG.PICKUP_GRACE_MS = 4000
-- By the boat's own account: a followed hull is placed and has no speed for the game.
function IX.sailing(hull)
    local v = require("boat").speedOf(hull:GetOwner())
    return math.sqrt(v.X * v.X + v.Y * v.Y) > M.underwaySpeed
end
local function reweld(d, grabbedNow)
    local actor, parent = IX.detachedObjects(d)
    if not (alive.of(actor) and alive.of(parent)) then return end
    -- A built-in module the game detaches is being dismantled or moved; welded
    -- back, the recycler being dismantled shook the guest's boat (2026-11-16).
    if IX.fixedPiece(actor) then return end
    local root = actor.RootComponent
    if not alive.of(root) then return end
    if actor:ActorHasTag(FName(CFG.COLLECTING)) then return end     -- IX.pullTaken
    local grabbedOwner = alive.of(grabbedNow) and grabbedNow:GetOwner()
    if alive.of(grabbedOwner) and grabbedOwner:GetAddress() == actor:GetAddress() then return end
    local pc = actor:GetComponentByClass(StaticFindObject(CFG.PERSIST_CLASS))
    local id = alive.of(pc) and idOf(pc)
    if not id or remote[wire(id)] then return end
    local pa = root:GetAttachParent()
    if alive.of(pa) then return end
    -- Where it stood: the boat has sailed on since, without it.
    local was = type(d.was) == "table" and d.was or nil
    -- Off the boat this game moves. One the player is moving (F) has physics without collision.
    if d.mine and not d.built then
        local w = wire(id)
        if watching[w] or awaiting[w] or not root:IsSimulatingPhysics(FName("None")) or root:GetCollisionEnabled() ~= 3 then return end
        M.watch(w, root, true)
        log.debug("piece %s came off the boat with nobody lifting it: watched to its rest", id)
        return
    end
    if d.mine then
        if not was or not root:IsSimulatingPhysics(FName("None")) or root:GetCollisionEnabled() ~= 3 then return end
        IX.placeBack(root, parent, was)
        fastenWithoutWeld(root, parent)
        log.debug("built piece %s was knocked off the boat, fastened where it stood", id)
        return
    end
    -- Welded into the hull right where the guest stood picking it up, a
    -- material threw the guest hundreds of metres (2026-11-15). Things next
    -- to the own player are left loose.
    local near = false
    pcall(function()
        local p, l = localPC().Pawn:K2_GetActorLocation(), actor:K2_GetActorLocation()
        near = (p.X - l.X) ^ 2 + (p.Y - l.Y) ^ 2 + (p.Z - l.Z) ^ 2 < 250 ^ 2
    end)
    -- Picking a piece up detaches it first; fastened back at once, the pickup
    -- stalled until the game gave up and took it anyway, 3.2 s after each
    -- press on the guest (2026-11-20). A piece still here and loose after
    -- PICKUP_GRACE was knocked loose, not picked up.
    -- Under way it would be far astern after the grace: back at once. One being
    -- picked up wears the game's own tag (above).
    if near and was and IX.sailing(parent) then
        IX.placeBack(root, parent, was)
        fastenWithoutWeld(root, parent)
        log.debug("crate %s was knocked loose next to me under way, fastened where it stood", id)
        return
    end
    if near then
        -- Looked at again after the grace: by handle where the DLL keeps
        -- one (a piece picked up is gone by then, the usual case, and a path
        -- that is gone is the slow lookup), else by path.
        local later = { child = root:GetFullName():match("%S+%s+(%S+)"), parent = d.parent,
            ch = native.keep(root), ph = native.keep(parent) }
        ExecuteInGameThreadWithDelay(CFG.PICKUP_GRACE_MS, function()
            pcall(function()
                local r, pa2 = IX.detachedObjects(later)
                if not (alive.of(r) and alive.of(pa2)) then return end
                local cur = r:GetAttachParent()
                if cur and cur:IsValid() then return end
                -- Taken into the hand, or let go by it, since.
                if IX.inMyHands(wire(id)) or remote[wire(id)] or watching[wire(id)] then return end
                if was then IX.placeBack(r, pa2, was) end
                fastenWithoutWeld(r, pa2)
                log.debug("crate %s was knocked loose next to me, attached without welding", id)
            end)
        end)
        return
    end
    -- Knocked loose again right after a weld: something overlaps it, and each
    -- weld shoved the boat (five in a second, 2026-11-16).
    if was then IX.placeBack(root, parent, was) end
    if lastReweld[id] and now() - lastReweld[id] < CFG.REWELD_GAP then
        fastenWithoutWeld(root, parent)
        log.debug("crate %s was knocked loose again within %d s, attached without welding", id, CFG.REWELD_GAP)
        return
    end
    lastReweld[id] = now()
    pcall(M.still.off, root)
    local attached, welded = weldInto(root, parent)
    log.debug("crate %s was knocked loose, welded back (attached %s, welded %s)", id, tostring(attached), tostring(welded))
end

-- A crate put on the back (V while carrying) is let go by the grab and
-- fastened to the character a moment later. Handled as a drop it was welded
-- into the hull behind the player (2026-11-20). Release is judged after
-- RELEASE_WAIT, and a crate on the own body is only reported: the other game
-- hides its copy, the puppet shows it (gear.lua).
CFG.RELEASE_WAIT = 0.25
local releasedAt
local onBack = {}   -- wired id -> local id while it hangs on the own body

-- The own character, also while it steers or flies something: the pawn is the boat, the gyro
-- or the drone then, and what is on the character's back is there still. It counted as taken
-- off: streamed for 15 s and told to rest, it lay in the others' games where the boat had got to.
function IX.myBody()
    local pawn = localPC().Pawn
    if not (pawn and pawn:IsValid()) then return nil end
    local okC, char = pcall(function() return pawn:IsA(IX.cls("/Script/Engine.Character")) end)
    if not (okC and char) then return native.held(IX.body) or pawn end
    if not native.held(IX.body) or IX.bodyAt ~= pawn:GetAddress() then
        if IX.body then native.unhold(IX.body) end
        IX.bodyAt, IX.body = pawn:GetAddress(), native.hold(pawn)
    end
    return pawn
end
local function onMyBody(comp)
    local owner = comp:GetOwner()
    local att = owner and owner:IsValid() and owner:GetAttachParentActor()
    local pawn = IX.myBody()
    return att and att:IsValid() and pawn and pawn:IsValid() and att:GetAddress() == pawn:GetAddress()
end

-- In the own hand or on the own back: what another game says about its place
-- (a pose, a rest, a weld, "on my back") is old news or a grab at the same
-- moment, and applied it took the crate out of the hand with collision off.
local function inMyHands(id)
    return (heldId ~= nil and wire(heldId) == id) or onBack[id] ~= nil
end
IX.inMyHands = inMyHands

-- forkload.lua: this player's fork moves the piece. Streamed as a load until
-- LOAD_HOLD s after the last call (the fork is looked at four times a second; a
-- hitch must not end the load in mid air). False when it is someone else's now.
CFG.LOAD_HOLD = 1
function M.load(comp, t)
    local pc = comp:GetOwner():GetComponentByClass(IX.cls(CFG.PERSIST_CLASS))
    local lid = alive.of(pc) and idOf(pc) or M.adoptLoose(comp)
    if not lid then return false end
    local id = wire(lid)
    if inMyHands(id) or remote[id] then return false end
    local w = watching[id]
    if not (w and w.load) then
        awaiting[id], IX.rs.list[id] = nil, nil
        w = { comp = comp, path = pathOf(comp), untilT = 0, still = 0, own = true }
        watching[id] = w
        if log.debugOn then log.debug("crate %s is on my fork, streamed as its load: %s", id, where(comp)) end
    end
    w.load = t + CFG.LOAD_HOLD
    return true
end

-- Two players grabbed the same crate before either saw the other's first
-- pose: the lower slot keeps it, in every game. The other lets go (the
-- game's own release, as death.lua does) and follows; done in the tick, not
-- in the frame hook where the pose arrives.
local yieldId
local function yieldGrab()
    local pawn = localPC().Pawn
    local g = pawn and pawn:IsValid() and pawn:GetComponentByClass(StaticFindObject(CFG.GRAB_CLASS))
    if g and g:IsValid() and g:IsGrabbing() then g:GrabRelease() end
end

-- A word about an object's place from a player whose stream is no longer the
-- one followed: prop is handled in the frame hook and rest, weld and letgo
-- wait for the tick, so the last carrier's rest often comes after the next
-- carrier's first poses, and welded the crate while it was being carried.
-- Only while the followed stream is live: once it has stopped, the word is
-- from the game that took the crate over.
local function staleWord(rem, from)
    return rem ~= nil and rem.src ~= nil and from ~= nil and rem.src ~= from and not rem.released
        and now() - rem.lastUpdate < CFG.SRC_LIVE
end

-- Taken off the back and put down, a crate is never in the hand, and the
-- other game's copy stayed hidden (2026-11-20). Off the body it is sent where
-- it is and then let go like a crate from the hand.
local function checkBack()
    for w, localId in pairs(onBack) do
        local pc = findById(w)
        local owner = alive.of(pc) and pc:GetOwner()
        local root = alive.of(owner) and owner.RootComponent
        if not alive.of(root) then
            onBack[w] = nil
        elseif not onMyBody(root) then
            onBack[w] = nil
            sendProp(w, root, nil, true)
            held, heldId, weldSent = root, localId, false
            heldK = native.hold(root)
            heldPath = pathOf(root)
            releasedAt = now()
            log.debug("crate %s off the back", tostring(localId))
            return
        end
    end
end

-- A guest plays in a copy of the host's save, and the character in that save
-- is the host's: a crate the host carried in the game's back slot hangs on the
-- guest's character too (user 2026-12-12: the host's battery on the guest's
-- back). Reported as the guest's own (onback), it also made this game ignore
-- the host's onback for it (inMyHands). Once per world, before the back slot is
-- read: let go with the game's own DropStowed, and hidden as on the host's back
-- (as the host's onback does); the host's puppet shows it. Nothing is sent.
-- IX.inherited: its wired id and a hold on its actor, until it is shown again.
-- The host's first pose for it can come before this game's list of the
-- world's pieces is made (the first second in the world): looked for by its
-- id alone it was not found, the mark was taken off all the same, and a
-- human pod the host carried in the hand stayed invisible for that guest
-- for the whole session (report 20261219-222533: "let go here and hidden",
-- a second later "attempt to index a nil value" and "copy visible again").
local inheritedDone = false
local function dropInherited()
    local pawn = localPC().Pawn
    if not (pawn and pawn:IsValid()) then return end
    local grab = pawn:GetComponentByClass(IX.cls(CFG.GRAB_CLASS))
    if not (grab and grab:IsValid()) then return end
    inheritedDone = true
    local okS, comp, id = pcall(stowed)
    if not (okS and comp and onMyBody(comp)) then return end
    local owner = comp:GetOwner()
    local ok, err = pcall(function() grab:DropStowed() end)
    pcall(function() M.still.off(owner.RootComponent) end)
    pcall(function() owner:SetActorEnableCollision(false) end)
    pcall(IX.hide, owner, true)
    if id then
        hiddenOnBack[wire(id)] = net.HOST
        IX.inherited = { id = wire(id), k = native.hold(owner) }
    end
    log("crate %s: on the back of the host's character in the host's save, let go here and hidden: %s",
        tostring(id), ok and "ok" or tostring(err))
end
M.dropInherited = dropInherited

-- F moves a placed player box as a blueprint and E twice puts it there, with no
-- grab, so nothing was sent (2026-11-24). The other game's box stayed put, and
-- on the guest's boat the copy, fastened without collision, got physics from the
-- placement and fell through the deck. The game offers F only on boxes tagged
-- Fabricated; boxes that came through the mod lacked the tags a built one has.
CFG.BOX_CLASSES = { "BP_Inventory_PlayerBox_Small_C", "BP_Inventory_PlayerBox_C", "BP_Inventory_PlayerBox_Large_C" }
-- One class name read: build.lua asks it once per built module.
function M.isPlayerBox(a)
    local cls = a:GetClass():GetFName():ToString()
    for _, c in ipairs(CFG.BOX_CLASSES) do
        if c == cls then return true end
    end
    return false
end
CFG.FAB_TAGS = { "Fabricated", "ExcludeFromModuleGroups" }
CFG.BOX_POLL, CFG.BOX_LIST, CFG.BOX_MOVE = 0.5, 5, 10
local boxes, boxListAt, boxPollAt = {}, -100, -100
-- A box entry's actor and root are holds: polled every 0.5 s, kept 5 s.
local boxEntryOf = native.heldFields("actor", "root")
local boxByAddr = {} -- root address -> entry of boxes

-- One box of the list into the new one (refreshBoxes).
-- sure: the class's list is the one of the last refresh (native.all's
-- version: no box of the class was made or destroyed since), so an actor
-- whose entry is kept is that same actor and its class needs no asking again
-- (its full name and its class's name, four game calls per box every
-- BOX_LIST s). Any other time the entry counts for nothing here: a freed
-- address may be another box's or a subclass's. The tags are asked every
-- time: the game writes an actor's tags anew at its own moments (its grab
-- takes the weld tags off, CFG.WELD_TAGS).
-- The place last seen (e.seen, pollBoxes) goes along while root and actor are
-- at the addresses they were at: a box moved with F in the very poll after
-- another box was built is still noticed. A new box at both freed addresses
-- within BOX_LIST s is compared with the old one's place once; that sends
-- the pose and rest of a box that lies still, nothing more.
function IX.boxEntry(a, cls, sure, old, list, byAddr)
    if not a:IsValid() or a.bHidden then return end
    local aAddr = a:GetAddress()
    local was = old[aAddr]
    if not (sure and was) then
        if a:GetFullName():find("Default__", 1, true) then return end
        if a:GetClass():GetFName():ToString() ~= cls then return end
    end
    for _, t in ipairs(CFG.FAB_TAGS) do
        if not a:ActorHasTag(FName(t)) then a.Tags[a.Tags:GetArrayNum() + 1] = FName(t) end
    end
    local e = boxEntryOf({ actor = a, root = a.RootComponent })
    list[#list + 1] = e
    local addr = e.root:GetAddress()
    byAddr[addr] = e
    list.byActor[aAddr] = e
    local wasRoot = was and was.root
    if wasRoot and wasRoot:GetAddress() == addr then e.seen = was.seen end
    -- The watch set's safety net: query only by any way at all.
    if e.root:GetCollisionEnabled() == 1 then queryOnly[addr] = e.root end
end

local function refreshBoxes()
    -- byActor: actor address -> entry, for the next refresh; versions: class
    -- -> the version of its list. Both are dropped with the list (M.reset).
    local list, byAddr = { byActor = {}, versions = {} }, {}
    local old, oldVersions = boxes.byActor or {}, boxes.versions or {}
    for _, cls in ipairs(CFG.BOX_CLASSES) do
        local all, version = native.all(cls, 0x30)
        list.versions[cls] = version
        local sure = version ~= nil and oldVersions[cls] == version
        for _, a in ipairs(all or {}) do pcall(IX.boxEntry, a, cls, sure, old, list, byAddr) end
    end
    boxes, boxByAddr, queryOnlyBox = list, byAddr, {}
    -- What no longer exists leaves the watch set.
    for addr, c in pairs(queryOnly) do
        if not alive.of(c) then queryOnly[addr] = nil end
    end
end

local function boxPlace(root)
    -- A crate root that went null: say so with nil instead of throwing (0.2.44).
    if not alive.of(root) then return nil end
    local pa = root:GetAttachParent()
    local l = root:K2_GetComponentLocation()
    local b, _, _, rel = boatAt(l)
    return alive.of(pa) and pa:GetAddress() or 0, b and rel or l
end

-- Addresses only: a kept component may have been destroyed by the game, and
-- even IsValid through it read freed memory (audit #40).
local function boxBusy(root)
    local addr = root:GetAddress()
    if held and held:GetAddress() == addr then return true end
    for _, r in pairs(remote) do
        if r.comp and r.comp:GetAddress() == addr then return true end
    end
    for _, w in pairs(watching) do
        if w.comp and w.comp:GetAddress() == addr then return true end
    end
    return false
end

M.boxBusy = boxBusy      -- liftload.lua

-- For npc.lua, which hands a dead creature to the game whose player carries
-- its body (see M.decideTowed there). The addresses of the actors this game
-- moves by hand: the one in the player's hand and those watched here to their
-- rest; nil when there is none (no game call then).
function M.movedHere()
    if held == nil and next(watching) == nil then return nil end
    local out = {}
    local function add(comp)
        local ok, addr = pcall(function() return comp:GetOwner():GetAddress() end)
        if ok and addr then out[#out + 1] = addr end
    end
    local h = heldNow()
    if alive.of(h) then add(h) end
    for _, w in pairs(watching) do
        local c = w.comp
        if alive.of(c) then add(c) end
    end
    return out
end
-- Actor address -> the slot of the player whose hand moves that actor in this
-- game (the pose stream of a carried piece, until it rests); nil for none.
function M.streamed()
    if next(remote) == nil then return nil end
    local out
    for _, rem in pairs(remote) do
        local src, comp = rem.src, rem.comp
        if src and alive.of(comp) then
            local ok, addr = pcall(function() return comp:GetOwner():GetAddress() end)
            if ok and addr then
                out = out or {}
                out[addr] = src
            end
        end
    end
    return out
end

-- A piece this game put to rest (it sent the rest) and that physics moved later
-- (walked into, slid with the boat) moved only here: the guests saw recycler output
-- stacked in the air where it lay scattered on the host's floor (user 2026-12-10).
-- Such a piece is looked at every EVERY s for KEEP s; at rest MOVE cm or more from
-- where it was sent, its pose and a rest go out again. Fastened or welded, or taken
-- by another player's stream, it is no longer this game's to send.
-- Never a creature's body (or a vehicle): where that lies comes from the game
-- that runs it (npc.lua). A dead shark a guest had carried lay on this list;
-- its copy went with the host's, each move went back to the host as a new
-- rest, and in the end the place sent was the world's origin (report
-- 20261219-212202, "moved after its rest, sent again: world -156 -116 -149").
IX.rs = { list = {}, EVERY = 2, MOVE = 30, STILL = 2, KEEP = 600, at = -100 }
function M.noteRested(id, comp)
    local root = comp
    local okC, creature = pcall(function() return comp:GetOwner():IsA(IX.cls("/Script/Engine.Pawn")) == true end)
    if okC and creature then return end
    pcall(function() root = comp:GetOwner().RootComponent end)
    local okP, key, p = pcall(boxPlace, root)
    if not okP or key ~= 0 then return end
    IX.rs.list[id] = { comp = root, path = pathOf(root), p = p, untilT = now() + IX.rs.KEEP }
end
local function resendMoved()
    local rs = IX.rs
    if now() - rs.at < rs.EVERY then return end
    rs.at = now()
    for id, e in pairs(rs.list) do
        if now() > e.untilT or not stillHere(e.comp, e.path) then
            rs.list[id] = nil
        elseif not require("liftload").rides(e.comp) then       -- told where it is once the ride is over
            local okP, key, p = pcall(boxPlace, e.comp)
            if not okP or key ~= 0 then
                rs.list[id] = nil
            else
                local function d(a, b) return math.sqrt((a.X - b.X) ^ 2 + (a.Y - b.Y) ^ 2 + (a.Z - b.Z) ^ 2) end
                local moving = e.last and d(p, e.last) > rs.STILL
                e.last = p
                local okB, busy = pcall(boxBusy, e.comp)
                if d(p, e.p) >= rs.MOVE and not moving and not (okB and busy) then
                    -- Picked up or merged into another pile, it is still found for a
                    -- while, at the world's origin: not a place to send (2026-12-15).
                    local okO, here = pcall(function()
                        local o = e.comp:GetOwner()
                        return alive.of(o) and not o:IsActorBeingDestroyed()
                    end)
                    if not (okO and here) then rs.list[id] = nil goto next end
                    e.p = p
                    sendProp(id, e.comp, nil, true)
                    net.send("rest", id)
                    if log.debugOn then log.debug("prop %s moved after its rest, sent again: %s", id, where(e.comp)) end
                end
            end
        end
        ::next::
    end
end

M.resendMoved = function() return resendMoved() end   -- tests

-- One box of the poll. Its place is kept on its entry (e.seen): the parent's
-- address and the place as numbers, written over each time (it was a new
-- table per box per poll).
-- A box fastened to something is compared by its place on that parent
-- (RelativeLocation, a field of USceneComponent: one read). Every box was
-- asked for its place in the world, the boat there and its place on that boat,
-- about 20 game calls for each box on a boat every BOX_POLL s, all in one
-- tick; nearly all of them are fastened and lie still. An F move puts the box
-- elsewhere on its parent or on another one, or leaves it loose: each shows
-- here. A loose box goes by its place on the boat or in the world, as before.
function IX.pollBox(e)
    local root = e.root
    -- A crate root that went null: nothing to compare (0.2.44).
    if not alive.of(root) or require("liftload").rides(root) then return end
    local pa = root:GetAttachParent()
    local key = alive.of(pa) and pa:GetAddress() or 0
    local rl = key ~= 0 and root.RelativeLocation or nil
    local onParent = rl ~= nil and rl.X ~= nil
    local x, y, z
    if onParent then
        x, y, z = rl.X, rl.Y, rl.Z
    else
        local l = root:K2_GetComponentLocation()
        local b, _, _, rel = boatAt(l)
        local p = b and rel or l
        x, y, z = p.X, p.Y, p.Z
    end
    local o = e.seen
    if not o then
        e.seen = { key = key, onParent = onParent, x = x, y = y, z = z }
        return
    end
    -- Not moved, the case of nearly every box: decided in Lua first.
    -- The checks below only return, but boxBusy went through every
    -- crate followed or watched, for each box (audit #65).
    -- d: how far, where the two places are in one frame (the same parent).
    local d = o.key == key and o.onParent == onParent and math.sqrt((x - o.x) ^ 2 + (y - o.y) ^ 2 + (z - o.z) ^ 2) or nil
    local wasOn = o.key ~= 0
    o.key, o.onParent, o.x, o.y, o.z = key, onParent, x, y, z
    if d and d < CFG.BOX_MOVE then return end
    local addr = root:GetAddress()
    if boxBusy(root) or (boxQuiet[addr] or 0) > now() then return end
    -- Stowed on a back it moves with the character: not an F move.
    -- The parent can be a null object (picked up, 2026-12-14 log), not nil.
    if key ~= 0 and onPlayerBody(pa:GetOwner()) then return end
    -- A loose box that fell or was knocked is physics; F places it still.
    -- Asked of a loose one only: a fastened box answers for the body it is
    -- welded into, and on a boat this game drives that is the simulated hull.
    -- So in the driver's game no fastened box was ever looked at further; one
    -- that came off the hull is told by that (IX.movedTick), but a loose one
    -- the player set on the ceiling with F came off nothing and went
    -- unnoticed: it hung in the air in the other games, where it had lain
    -- (report 20261219-213146, read live: on the ceiling at the host,
    -- "physics true", and not a line about it in the host's log).
    if key == 0 and root:IsSimulatingPhysics(FName("None")) then
        -- Fastened at the last look and loose now, in nobody's hand (boxBusy
        -- above): a box that came off by itself. The game's own word of it
        -- (CFG.DETACH_HOOK) comes for what the game takes off; of a crate
        -- that fell from the ceiling below deck in a fight no game's log had
        -- a line (user 2026-12-21, report 20261221-221004). Said here, with
        -- where it lies and whether it still collides.
        if wasOn and log.debugOn then
            local okS, errS = pcall(function()
                log.debug("crate %s was fastened and lies loose with physics now, in nobody's hand: %s, collision %s",
                    e.actor and e.actor:GetFName():ToString() or "?", where(root), tostring(root:GetCollisionEnabled()))
            end)
            if not okS then require("faults").fold("box-loose", "crate came loose: line failed", errS) end
        end
        return
    end
    local act = e.actor
    if not act then return end
    local pc = act:GetComponentByClass(IX.cls(CFG.PERSIST_CLASS))
    local id = pc and pc:IsValid() and idOf(pc)
    if not id then return end
    -- Told already by the way that noticed it first (IX.toldThere).
    if key ~= 0 and IX.toldThere(id, root) then return end
    sendProp(wire(id), root, nil, true)
    if key ~= 0 then sendWeld(root, id) else net.send("rest", wire(id)) end
    if log.debugOn then
        log.debug("crate %s moved with F (%s), sent: %s", id, d and string.format("%.0f cm", d) or "another parent", where(root))
    end
end

local function pollBoxes()
    if now() - boxListAt > CFG.BOX_LIST then boxListAt = now() refreshBoxes() end
    if now() - boxPollAt < CFG.BOX_POLL then return end
    boxPollAt = now()
    for _, e in ipairs(boxes) do pcall(IX.pollBox, e) end
end

-- The placement turns physics on; a copy fastened query-only (fastenWithoutWeld)
-- then falls through the boat at once, so it is caught in the same frame.
-- Only player boxes the mod made query only are looked at (P20): the check
-- was three game calls and a closure per box per frame, for a rare F move.
local NONE
local function checkBox(addr, root)
    if not root:IsValid() then queryOnly[addr] = nil return end
    if root:GetCollisionEnabled() ~= 1 then queryOnly[addr] = nil return end
    NONE = NONE or FName("None")
    if not root:IsSimulatingPhysics(NONE) then return end
    local b = boatAt(root:K2_GetComponentLocation())
    local hull = b and hullOf(b)
    if hull then
        -- Fastened again: stays query only, and watched.
        fastenWithoutWeld(root, hull)
    else
        root:SetCollisionEnabled(3)
        queryOnly[addr] = nil
    end
    if log.debugOn then
        local e = boxByAddr[addr]
        local owner = e and e.actor or root:GetOwner()
        log.debug("crate %s got physics without collision (moved with F), %s", owner:GetFName():ToString(), hull and "attached to the boat again" or "collision on")
    end
end

local function catchFallingBoxes()
    if not native.any(queryOnly) then return end
    for addr, root in pairs(queryOnly) do
        -- Player boxes only, as before: a crate fastened query only and then
        -- grabbed has physics in the hand until the tick gives it collision.
        if boxByAddr[addr] or queryOnlyBox[addr] then pcall(checkBox, addr, root) end
    end
end

local housekeeping

-- Loose loot the game spawns on its own (scraps, trash, tyres, crates lying
-- about) often has no save id (0) until the game saves it: each game has its
-- own, and carried by a player it was seen by nobody else (user 2026-12-04).
-- Grabbed, it gets an id from a range the game does not hand out (its own are
-- a few billion over the lowest int64; both games count the same way, so a
-- made-up id there could meet a real one) and goes to the others as a drop
-- (drops.adopt): they make their copy, and the hand's poses move it.
CFG.ADOPT_BASE = math.mininteger + 0x100000000000
-- A made-up save id for a loose piece without one; also drops.linkLoose, for
-- this game's own piece taken for another player's. Nil when it has one.
function M.giveId(owner)
    local pc = owner and owner:IsValid() and owner:GetComponentByClass(StaticFindObject(CFG.PERSIST_CLASS))
    if not (pc and pc:IsValid()) or pc.PersistentUniqueId ~= 0 then return nil end
    local want = CFG.ADOPT_BASE + math.random(0, 0xFFFFFFFFFF)
    pc.PersistentUniqueId = want
    if pc.PersistentUniqueId ~= want then return nil end
    local id = idOf(pc)
    remember(pc, id)
    return id, pc
end
local function adoptLoose(comp)
    local owner = comp:GetOwner()
    local drops = package.loaded.drops
    if not (drops and drops.adopt) then return nil end
    local id, pc = M.giveId(owner)
    if not id then return nil end
    if not drops.adopt(owner) then
        pc.PersistentUniqueId = 0
        log.debug("item without save id: %s was not sent, id cleared again", owner:GetFName():ToString())
        return nil
    end
    log.debug("item without save id: %s got id %s, sent as a drop", owner:GetFName():ToString(), tostring(id))
    return id
end
M.adoptLoose = adoptLoose

-- A loose piece left frozen inside the boat (no physics, collision on, fastened to
-- nothing) is a fixed wall the hull runs into: fifteen pieces of scrap in the hold
-- held a player's boat still at full throttle, saved that way, even without the mod
-- (2026-12-05). The mod freezes pieces while it waits for the other game (a copy
-- being carried, a drop on the boat it only follows); a word that never came left
-- them so. One found frozen at the same place twice, ST.SECONDS apart, gets
-- physics back where this game moves the boat, else is fastened to the hull.
--
--
-- On land the same happened to drops and copies, and the game saved them so:
-- after loading, a robot lay in front of the recycler that neither player
-- could grab, take apart or walk into, only seen (user 2026-12-08). Physics
-- switched on afterwards did not help (the robot stayed a shell; a bag given
-- the actor's flag too flew about). Removed and spawned anew it could be
-- used at once. So the host replaces such a piece: loaded from the save
-- (tag Restored) after being spawned while playing (PersistentRuntimeSpawned:
-- drops and copies, never the level's own props), frozen, unfastened, not on
-- a boat, at one place near a player for LAND_SECONDS (longer than any wait
-- of the mod for the other game, drops.lua WAIT_FOR_REST 25 s). Its removal
-- goes out by its save id, the new piece as a drop (drops.replaceFrozen).
local ST = { SECONDS = 10, PER_TICK = 100, NEAR = 3000, ABOARD = 4500, LAND_SECONDS = 30,
    TAGS = { "PersistentRuntimeSpawned", "Restored" }, seen = {}, pass = nil, last = -100, looseAt = {}, told = {} }

function ST.restored(a)
    local has = {}
    local tags = a.Tags
    for i = 1, #tags do has[tags[i]:ToString()] = true end
    return has[ST.TAGS[1]] and has[ST.TAGS[2]] or false
end

-- A piece that lies loose with physics on a boat: not every one is fastened by the
-- game (M.watch), and the save keeps it so. In the games that only follow the boat
-- it slid off her: a magazine on the gyro platform lay 2 m further aft at one guest,
-- and was gone into the sea at both after the next load (rig 2027-01-02). So the
-- game that moves the boat tells where each one lies, to a guest that has loaded
-- (ST.told emptied) and again once it lies elsewhere; the others put it there and
-- fasten it (M.settle). The helm gone to another player (M.helmGone), no word comes
-- of what is fastened over there: what this game told of is fastened at once where it
-- told it was (in the 7 s until then both slid 2 m, same rig), the rest at the second look.
function ST.loose(a, root, pass)
    if alive.of(root:GetAttachParent()) or a:IsActorBeingDestroyed() or a:IsA(IX.cls("/Script/Engine.Pawn")) then return end
    local b, bkey, tf, p = boatAt(a:K2_GetActorLocation())
    if not b or boxBusy(root) then return end
    local function off(o) return math.sqrt((o.X - p.X) ^ 2 + (o.Y - p.Y) ^ 2 + (o.Z - p.Z) ^ 2) end
    local key = a:GetAddress()
    local was = ST.looseAt[key]
    pass.looseAt[key] = p
    local mine, told = ownsBoatPhysics(b, bkey), ST.told[key]
    if not (was or told and not mine) then return end
    if not mine then
        -- In a vehicle it may be this player's load.
        if not pass.onFoot then return end
        if told then
            ST.told[key] = nil
            a:K2_SetActorLocationAndRotation(IX.kml():TransformLocation(tf, told), a:K2_GetActorRotation(), false, {}, true)
        end
        if weldInto(root, stack.under(root, CFG.SUPPORT_DEPTH) or hullOf(b)) then pass.fastened = pass.fastened + 1 end
        return
    end
    if off(was) > IX.rs.STILL or told and off(told) < IX.rs.MOVE or others() <= 1 then return end
    local id = idOf(a:GetComponentByClass(IX.cls(CFG.PERSIST_CLASS)))
    if not id then return end
    ST.told[key] = p
    sendProp(wire(id), root, nil, true)
    net.send("rest", wire(id))
    if log.debugOn then log.debug("prop %s lies loose, told: %s", wire(id), where(root)) end
end

-- boat.lua: another player steers what this game steered.
function M.helmGone() ST.last, ST.pass = -100, nil end

function ST.check(a, pass)
    local l = a:K2_GetActorLocation()
    local near = false
    for _, c in ipairs(pass.boats) do
        if (c.X - l.X) ^ 2 + (c.Y - l.Y) ^ 2 < ST.ABOARD ^ 2 then near = true break end
    end
    local onLand = false
    if not near then
        for _, c in ipairs(pass.players) do
            if (c.X - l.X) ^ 2 + (c.Y - l.Y) ^ 2 + (c.Z - l.Z) ^ 2 < ST.NEAR ^ 2 then onLand = true break end
        end
        if not onLand then return end
    end
    local root = a.RootComponent
    if not alive.of(root) or pass.busy[root:GetAddress()] then return end
    if root:IsSimulatingPhysics(FName("None")) then return near and ST.loose(a, root, pass) end
    local pa = root:GetAttachParent()
    if alive.of(pa) or not a:GetActorEnableCollision() then return end
    -- A piece picked up or removed is still found until the next garbage
    -- collection, without physics and fastened to nothing: it was "given
    -- physics" over and over (host logs 2026-12-14/15).
    if a:IsActorBeingDestroyed() then return end
    -- The plug in one of the game's snap sockets stands so on purpose
    -- (IX.heldBySocket): the game's.
    if IX.heldBySocket(root) then return end
    local b, bkey = boatAt(l)
    if not b and not (onLand or near) then return end
    local key = a:GetAddress()
    local was = ST.seen[key]
    if not (was and (was.X - l.X) ^ 2 + (was.Y - l.Y) ^ 2 + (was.Z - l.Z) ^ 2 < 25) then
        pass.seen[key] = { X = l.X, Y = l.Y, Z = l.Z, since = now() }
        return
    end
    if not b then
        if not (M.isHost and ST.restored(a)) then return end
        if now() - (was.since or now()) < ST.LAND_SECONDS then
            pass.seen[key] = was
            return
        end
        local drops = package.loaded.drops
        if drops and drops.replaceFrozen and drops.replaceFrozen(a) then pass.land = pass.land + 1 end
        return
    end
    if ownsBoatPhysics(b, bkey) then
        root:SetSimulatePhysics(true)
        root:WakeAllRigidBodies()
        pass.freed = pass.freed + 1
        pass.names[#pass.names + 1] = a:GetFName():ToString() .. " " .. where(root)
    else
        local hull = hullOf(b)
        if hull then fastenWithoutWeld(root, hull) pass.fastened = pass.fastened + 1 end
    end
end

-- Spread over ticks: the whole list at once took 45 ms in a built-up world.
local function freeStuckOnBoat()
    if not ST.pass then
        if now() - ST.last < ST.SECONDS then return end
        ST.last = now()
        local boats = {}
        for _, b in pairs(require("boat").list()) do
            pcall(function() boats[#boats + 1] = b:K2_GetActorLocation() end)
        end
        -- Every player: this one and the puppets of the others.
        local players = {}
        pcall(function() players[#players + 1] = localPC().Pawn:K2_GetActorLocation() end)
        pcall(function()
            for _, pup in pairs(require("peers").puppets()) do
                pcall(function() if pup:IsValid() then players[#players + 1] = pup:K2_GetActorLocation() end end)
            end
        end)
        if #boats == 0 and #players == 0 then return end
        local busy = {}
        for _, rem in pairs(remote) do pcall(function() busy[rem.comp:GetAddress()] = true end) end
        local grabbedComp = grabbed()
        if grabbedComp then busy[grabbedComp:GetAddress()] = true end
        local list = native.all("BP_DynamicMeshActor_C") or {}
        for _, a in ipairs(native.all("BP_DynamicSkeletalMeshActor_C") or {}) do list[#list + 1] = a end
        ST.pass = { list = list, i = 1, boats = boats, players = players, busy = busy, seen = {}, looseAt = {}, names = {}, freed = 0, fastened = 0, land = 0 }
        pcall(function() ST.pass.onFoot = localPC().Pawn:IsA(IX.cls("/Script/Engine.Character")) end)
        return
    end
    local pass = ST.pass
    local last = math.min(pass.i + ST.PER_TICK - 1, #pass.list)
    -- Walked over several ticks: freed ones are skipped by the DLL's live lists.
    local liveM, liveS = native.liveSet("BP_DynamicMeshActor_C"), native.liveSet("BP_DynamicSkeletalMeshActor_C")
    for i = pass.i, last do
        local a = pass.list[i]
        local addr = a:GetAddress()
        local gone = liveM and liveS and not (liveM[addr] or liveS[addr])
        local okV, valid = false, false
        if not gone then okV, valid = pcall(function() return a:IsValid() end) end
        if okV and valid then
            pcall(ST.check, a, pass)
        end
    end
    pass.i = last + 1
    if pass.i <= #pass.list then return end
    ST.seen, ST.looseAt, ST.pass = pass.seen, pass.looseAt, nil
    if pass.freed + pass.fastened > 0 then
        log("frozen pieces in the boat: %d got physics, %d fastened to the hull%s", pass.freed, pass.fastened,
            #pass.names > 0 and " (" .. table.concat(pass.names, "; ", 1, math.min(#pass.names, 5)) .. ")" or "")
    end
    if pass.land > 0 then log("frozen pieces on land: %d replaced", pass.land) end
end

IX.part = require("parts").new("props")

-- With the boats read once for the whole tick (IX.bt).
function M.tick() return IX.withBoats(false, IX.tick) end
function IX.sweepPallets() return stack.sweep(now()) end
function IX.sweepSeeds() return require("seeds").sweep(now()) end
function IX.tick()
    IX.part.log()
    local okSt, errSt = IX.part("frozen", freeStuckOnBoat)
    if not okSt then log.error("frozen pieces: %s", tostring(errSt)) end
    local okSw, errSw = IX.part("pallets", IX.sweepPallets)
    if not okSw then log.error("pallets: %s", tostring(errSw)) end
    local okSe, errSe = IX.part("seeds", IX.sweepSeeds)
    if not okSe then log.error("seeds: %s", tostring(errSe)) end
    local okHo, errHo = IX.part("machine output", revealLateOutput)
    if not okHo then log.error("hidden output: %s", tostring(errHo)) end
    local okG, errG = IX.part("gone", flushGone)
    if not okG then log.error("gone error: %s", tostring(errG)) end
    -- A piece let go last tick for another player's inventory goes now.
    if #IX.dropNext > 0 then
        local q = IX.dropNext
        IX.dropNext = {}
        for _, e in ipairs(q) do
            local okD, errD = pcall(IX.handleGone, e.id, e.from, true)
            if not okD then log.error("gone error: %s", tostring(errD)) end
        end
    end
    local okIx, errIx = IX.part("index", indexStep)
    if not okIx then
        log.error("prop index error: %s", tostring(errIx))
        IX.arr, IX.replaying = nil, false
    end
    local okHk, errHk = IX.part("housekeeping", housekeeping)
    if not okHk then log.error("props cleanup error: %s", tostring(errHk)) end
    local okBx, errBx = IX.part("crates", pollBoxes)
    if not okBx then log.error("crate error: %s", tostring(errBx)) end
    local okRs, errRs = IX.part("resting", resendMoved)
    if not okRs then log.error("rest error: %s", tostring(errRs)) end
    local okSo, errSo = IX.part("solid tables", M.solidTick)
    if not okSo then log.error("solid tables: %s", tostring(errSo)) end
    local okT, errT = IX.part("hand and followed", IX.handTick)
    if not okT then error(errT, 0) end
end

-- What this player holds and lets go, and the pieces followed or watched.
-- Two parts: the own hand's part leaves early while it waits to judge a
-- release (RELEASE_WAIT) and after a crate went onto the back, and it used to
-- be one function with what follows, so every piece this game streams for
-- the others (watched to its rest at 20 a second) stood still for 0.25 s each
-- time this player let go of anything, longer than the others extrapolate
-- (MAX_EXTRAPOLATE 0.2 s); the re-welds, the streams that ran out and the
-- game's welds waited too. An error in the hand's part is passed on after
-- the others had their tick.
function IX.handTick()
    local okH, comp = pcall(IX.ownHand)
    IX.followedTick(okH and comp or nil)
    if not okH then error(comp, 0) end
end

-- The own hand. Returns the component held now, or nil.
function IX.ownHand()
    -- Gone since the last tick (recycled, removed, streamed out): let go here.
    if held and not heldNow() then
        log.debug("released id %s: no longer there (recycled or removed)", tostring(heldId))
        held, heldId, releasedAt, weldSent, heldPath = nil, nil, nil, false, nil
    end
    local comp, id = grabbed()
    -- A container's door leaf is no prop: it went out as a pose of the whole
    -- container, which stands still (cdoors.lua shares the doors).
    local cdoors = package.loaded.cdoors
    if cdoors then
        local okL, leaf = pcall(function() return comp ~= nil and cdoors.isLeaf(comp) end)
        leaf = okL and leaf
        cdoors.hold(leaf and comp or nil)
        if leaf then comp, id = nil, nil end
    end
    -- The game renames a piece when it gives it a save id, often while it is
    -- held: looked up by the old path at release it counted as gone and the
    -- first throw went out to nobody (user 2026-12-08, "only from the second
    -- throw on"). The path is taken again while it is in the hand.
    if held and comp and comp:GetAddress() == held:GetAddress() then
        heldPath = pathOf(comp) or heldPath
    end
    pcall(IX.restTick)
    -- Still in the hand is still there; only a let-go one is looked up.
    if held and not (comp and comp:GetAddress() == held:GetAddress()) and not stillHere(held, heldPath) then
        log.debug("released id %s: no longer there (recycled or removed)", tostring(heldId))
        held, heldId, releasedAt, weldSent, heldPath = nil, nil, nil, false, nil
    end
    if yieldId then
        local y = yieldId
        yieldId = nil
        if comp and id and wire(id) == y then
            local okY, errY = pcall(yieldGrab)
            if okY then
                log.debug("crate %s: a player with a lower slot took it at the same time, I release (%s)", tostring(id), "ok")
            else
                log("crate %s: a player with a lower slot took it at the same time, I release (%s)", tostring(id), tostring(errY))
            end
            -- Not a release of mine: nothing is sent, the next pose makes it theirs.
            held, heldId, releasedAt, weldSent = nil, nil, nil, false
            comp, id = nil, nil
        end
    end
    if comp then releasedAt = nil end
    -- Stowed straight from the ground it was never in the hand, and the other
    -- game's copy stayed where it lay. The game's own stowed slot is read.
    if M.isGuest and not inheritedDone then
        local okI, errI = pcall(dropInherited)
        if not okI then
            inheritedDone = true
            log.error("inherited crate error: %s", tostring(errI))
        end
    end
    local okS, sComp, sId = pcall(stowed)
    if okS and sComp and sId and not onBack[wire(sId)]
        and not (comp and comp:GetAddress() == sComp:GetAddress()) and onMyBody(sComp) then
        onBack[wire(sId)] = sId
        net.send("onback", wire(sId))
        log.debug("crate %s on the back (game's back slot)", tostring(sId))
        if heldId == sId then held, heldId, releasedAt = nil, nil, nil end
    end
    if not comp and not held and next(onBack) then
        local okB, errB = pcall(checkBack)
        if not okB then log.error("back error: %s", tostring(errB)) end
    end
    if not comp and held then
        releasedAt = releasedAt or now()
        if now() - releasedAt < CFG.RELEASE_WAIT then return comp end
        releasedAt = nil
        local okB, back = pcall(onMyBody, held)
        if okB and back and heldId then
            if not onBack[wire(heldId)] then
                onBack[wire(heldId)] = heldId
                net.send("onback", wire(heldId))
                log.debug("crate %s on the back", tostring(heldId))
            end
            held, heldId = nil, nil
            return comp
        end
    end
    if comp then
        if not held or held:GetAddress() ~= comp:GetAddress() then
            if id and onBack[wire(id)] then
                onBack[wire(id)] = nil
                log.debug("crate %s taken from the back to the hand", tostring(id))
            end
            -- Held by this player: its removal may go out by item and place
            -- (onEndPlay). The game removes loose loot by itself too, many
            -- pieces a second (guest report 2026-12-08); sent by place, those
            -- removed the host's real pieces.
            pcall(function() IX.touched[comp:GetOwner():GetAddress()] = now() end)
            if not id then
                local okA, aid = pcall(adoptLoose, comp)
                if okA then id = aid else log("item without save id: %s", tostring(aid)) end
            elseif wire(id) == id and not M.sentDrops[id] and not IX.announced[id] then
                -- A bare id: the others may know this piece by another id or
                -- not at all (drops.announce).
                IX.announced[id] = true
                local drops = package.loaded.drops
                local okN, sent = false, false
                if drops and drops.announce then
                    okN, sent = pcall(drops.announce, comp:GetOwner(), id)
                    if not okN then log.error("lift error: %s", tostring(sent)) end
                end
                if not (okN and sent) then pcall(IX.sendSame, comp, id) end
            end
            held, heldId, weldSent = comp, id, false
            heldK = native.hold(comp)
            heldPath = pathOf(comp)
            -- In the hand it is nobody else's: a watch of it here (let go a
            -- moment ago, or taken over from another player) welded it into
            -- the hull while carried, and a copy still following someone was
            -- taken over in the hand when their stream ran out.
            if id then
                local w = wire(id)
                watching[w], awaiting[w] = nil, nil
                if remote[w] then
                    remote[w] = nil
                    pcall(function() comp:GetOwner():SetActorEnableCollision(true) end)
                    pcall(function() stack.quiet(comp:GetOwner(), false) end)
                end
            end
            -- A crate the mod welded keeps the welded collision when grabbed
            -- (the game's grab restores what it saw at its own weld) and
            -- would pass through the hull in the hand.
            local okT, t = pcall(function() return comp:GetCollisionObjectType() end)
            if okT and t == CFG.WELDED_TYPE then setWelded(comp, false) end
            -- A piece fastened query-only (fastenWithoutWeld) gets full collision in the hand.
            pcall(function() comp:SetCollisionEnabled(3) end)
            unwatch(comp)
            if log.debugOn then
                local holder = alive.of(comp) and comp:GetOwner()
                log.debug("holding %s (id %s), %s", alive.of(holder) and holder:GetFullName() or "no owner", tostring(id), physState(comp))
            end
        end
    elseif held and not (function()
        local ok, mine = pcall(function() return simulatesRelease(held:K2_GetComponentLocation()) end)
        return ok and mine
    end)() then
        -- Only on a boat another game moves (see simulatesRelease).
        -- Hung on a wall: the game welded it to what it touched when let go.
        -- Handed over loose, it fell in the other game and only the small box
        -- seemed to stay on a wall (2026-11-24); the weld is sent instead.
        local okF, fixed = pcall(function()
            local pa = held:GetAttachParent()
            return StaticFindObject(CFG.MISC):IsPrimitiveWelded(held) or (pa ~= nil and pa:IsValid())
        end)
        if heldId and held:IsValid() and okF and fixed then
            pcall(collideWithBoats, held)
            -- The game's weld keeps the loose collision of the hand (type 5); welded
            -- crates here are type 22, which ignores the hull (bench 2026-12-06).
            local okW, w = pcall(function() return StaticFindObject(CFG.MISC):IsPrimitiveWelded(held) end)
            if okW and w then setWelded(held, true) end
            sendProp(wire(heldId), held, nil, true)
            local okS, errS = pcall(sendWeld, held, heldId)
            if not okS then log.error("weld error: %s", tostring(errS)) end
            if log.debugOn then log.debug("released id %s, stays with me (%s), weld is sent", tostring(heldId), where(held)) end
        elseif heldId and alive.of(held) then
            pcall(collideWithBoats, held)
            -- Owner or root can be gone right here (a crate merged away this
            -- instant); the null root used to go into remote and every later call
            -- on it threw (upstream 0.2.48). The others are told either way.
            local owner = held:GetOwner()
            local root = alive.of(owner) and owner.RootComponent
            -- A throw: the speed goes along so the host's copy flies the same.
            local okV, v = pcall(function() return held:GetPhysicsLinearVelocity(FName("None")) end)
            v = okV and v or { X = 0, Y = 0, Z = 0 }
            if alive.of(root) then
                pcall(M.still.off, root)
                pcall(function() owner:SetActorEnableCollision(false) end)
            end
            -- The boat it was let go on goes along and stays with the frozen
            -- copy: every game, also one that never got a pose, knows whose
            -- crate this is now, and without an answer this copy is fastened
            -- to that boat instead of getting physics on it.
            local okK, key = pcall(function()
                local _, k = boatAt(held:K2_GetComponentLocation())
                return k
            end)
            key = okK and key or nil
            if alive.of(root) then
                remote[wire(heldId)] = remEntry({ comp = root, path = pathOf(root), lastUpdate = now() + CFG.FREEZE_GRACE, boatKey = key, released = true, waited = true })
            end
            -- The carry stream's last pose, reliably: the others take the
            -- throw from where their copy is (props were unreliable).
            pcall(sendProp, wire(heldId), held, true, true)
            net.send("letgo", wire(heldId), f1(v.X), f1(v.Y), f1(v.Z), key or "")
            sendLevels(held, wire(heldId))
            if log.debugOn then log.debug("releasing id %s: %s, %s", tostring(heldId), where(root), M.letGoText(held, owner)) end
        end
        log.debug("released id %s, the other takes over physics", tostring(heldId))
        held, heldId = nil, nil
    elseif held then
        -- The host's own crate is streamed until it rests or the game welds
        -- it, so the guest's copy ends exactly where it lies here.
        if held:IsValid() then
            local okC, n = pcall(collideWithBoats, held)
            if log.debugOn and okC and n > 0 then log.debug("released id %s: collision with the boat back on (%d)", tostring(heldId), n) end
        end
        if heldId and held:IsValid() and not weldSent then
            watching[wire(heldId)] = watchEntry({ comp = held, path = heldPath, untilT = now() + CFG.WATCH_SECONDS, still = 0, own = true })
        end
        if heldId and held:IsValid() then sendLevels(held, wire(heldId)) end
        log.debug("released id %s, welded %s", tostring(heldId), tostring(weldSent))
        held, heldId = nil, nil
    end
    if held and not comp and heldId and not weldSent and held:IsValid() then
        local okW, welded = pcall(function() return StaticFindObject(CFG.MISC):IsPrimitiveWelded(held) end)
        if okW and welded then
            weldSent = true
            local okS, errS = pcall(sendWeld, held, heldId)
            if not okS then log.error("weld error: %s", tostring(errS)) end
        end
    end
    -- Sent from the frame hook (M.frame); here only when that has stopped.
    if held and heldId and held:IsValid() and now() - lastHeldSent > math.max(0.1, 2 * CFG.HELD_INTERVAL * M.heldStep()) then
        lastHeldSent = now()
        sendProp(wire(heldId), held, true)
    end
    return comp
end

-- (IX.moved above.)
function IX.movedTick(held)
    local keep = {}
    for _, m in ipairs(IX.moved) do
        if now() - m.at < IX.MOVED_WAIT then
            keep[#keep + 1] = m
        else
            local a = native.get(m.h)
            native.release(m.h)
            local was, on = m.was, m.ph and native.get(m.ph)
            if m.ph then native.release(m.ph) end
            local root = alive.of(a) and a.RootComponent
            local pc = alive.of(root) and a:GetComponentByClass(IX.cls(CFG.PERSIST_CLASS))
            local id = alive.of(pc) and idOf(pc)
            local parent = id and root:GetAttachParent()
            local isHeld = alive.of(held) and held:GetOwner():GetAddress() == a:GetAddress()
            if m.tell and alive.of(parent) and not isHeld and not remote[id] and not watching[id] then
                if not IX.toldThere(id, root) then
                    sendWeld(root, id)
                    if log.debugOn then log.debug("module %s moved by the game onto %s, sent", id, parent:GetFName():ToString()) end
                end
            elseif was and alive.of(root) and alive.of(on) and not isHeld and not alive.of(root:GetAttachParent()) then
                local okP, errP = pcall(IX.putBack, a, root, on, was)
                if not okP then log.error("built-in module put back: %s", tostring(errP)) end
            end
        end
    end
    IX.moved = keep
end
M.movedTick = IX.movedTick
M.followedTick = function(comp) return IX.followedTick(comp) end     -- tests
-- jumphand.lua: what the own player has let go of and this game is still waiting out (RELEASE_WAIT).
function M.letGoing() return releasedAt and heldId and heldNow() or nil end
M.pollBox = function(e) return IX.pollBox(e) end     -- tests
M.toldThere = IX.toldThere

-- Put somewhere on a boat under way with physics of its own, a piece needs the boat's speed.
-- Without it an engine's cylinder another player had plugged in stood still while the boat went
-- on, missed its socket and lay on the floor here: the engine had one cylinder less.
function IX.goWith(root, on)
    pcall(function()
        local boat, b = require("boat"), on:GetOwner()
        for _ = 1, 5 do
            if not alive.of(b) or boat.isBoat(b) then break end
            b = b:GetAttachParentActor()
        end
        local hull = alive.of(b) and boat.isBoat(b) and hullOf(b)
        if not hull or not root:IsSimulatingPhysics(FName("None")) or IX.lib(CFG.MISC):IsPrimitiveWelded(root) then return end
        local v, w = hull:GetPhysicsLinearVelocityAtPoint(root:K2_GetComponentLocation(), FName("None")), hull:GetPhysicsAngularVelocityInDegrees(FName("None"))
        root:SetPhysicsLinearVelocity({ X = v.X, Y = v.Y, Z = v.Z }, false, FName("None"))
        root:SetPhysicsAngularVelocityInDegrees({ X = w.X, Y = w.Y, Z = w.Z }, false, FName("None"))
    end)
end
-- What is on its way into a socket (handleWeld): looked at every INTO s until the socket has it,
-- put before it again where it has not, and after INTO_TRIES fastened in its place.
IX.into = {}                -- id -> { h, p = holds of it and of what it goes into, loc, rot, at, n }
CFG.INTO, CFG.INTO_TRIES = 0.25, 12
function IX.intoTick(mineHeld)
    for id, e in pairs(IX.into) do
        local root, parent = native.held(e.h), native.held(e.p)
        local done = not (alive.of(root) and alive.of(parent)) or alive.of(root:GetAttachParent()) or remote[id] ~= nil
            or alive.of(mineHeld) and mineHeld:GetAddress() == root:GetAddress()
        if not done and now() - e.at >= CFG.INTO then
            local kml = IX.kml()
            root:K2_SetWorldLocationAndRotation(kml:TransformLocation(parent:K2_GetComponentToWorld(), e.loc),
                kml:ComposeRotators(e.rot, parent:K2_GetComponentRotation()), false, {}, true)
            if e.n >= CFG.INTO_TRIES then
                fastenWithoutWeld(root, parent)
                log.debug("weld %s: its socket did not take it in, fastened there", id)
                done = true
            else
                IX.goWith(root, parent)
                e.at, e.n = now(), e.n + 1
            end
        end
        if done then
            native.unhold(e.h) native.unhold(e.p)
            IX.into[id] = nil
        end
    end
end

-- Everything else of the tick: crates knocked loose, streams that ran out,
-- the pieces watched to their rest and those awaiting the game's weld.
-- comp: what the own player holds now (reweld leaves that one alone).
function IX.followedTick(comp)
    if live and not IX.undressed then
        IX.undressed = true
        local okU, errU = pcall(IX.undressAll)
        if not okU then log.error("crate marks on modules: %s", tostring(errU)) end
    end
    if next(remote) or next(IX.pulled) then IX.plugTick() end
    if next(IX.into) then
        local okI, errI = pcall(IX.intoTick, comp)
        if not okI then IX.into = {} log.error("into a socket: %s", tostring(errI)) end
    end
    if next(IX.lost) then
        local okA, errA = pcall(IX.askLost)
        if not okA then IX.lost = {} log.error("lost modules: %s", tostring(errA)) end
    end
    if #IX.moved > 0 then
        local okM, errM = pcall(IX.movedTick, comp)
        if not okM then IX.moved = {} log.error("moved module: %s", tostring(errM)) end
    end
    if #detached > 0 then
        local list = detached
        detached = {}
        for _, d in ipairs(list) do
            local okR, errR = pcall(reweld, d, comp)
            if not okR then log.error("re-weld: %s", tostring(errR)) end
        end
    end

    for id, rem in pairs(remote) do
        if now() - rem.lastUpdate > CFG.REMOTE_TIMEOUT and now() > (rem.waitUntil or 0) then
            -- The stream ran out without a word (a hitch at the carrier, or it
            -- left). Every game notices at the same moment: the one that
            -- simulates the place takes over and streams; the others give it
            -- FREEZE_GRACE first, or each set the crate down on its own just
            -- before that stream arrived. With one other player nobody else
            -- can take over, as before.
            if rem.waited or others() <= 1 or ownsPhysicsForKey(rem.boatKey) then
                M.takeOver(id)
            else
                rem.waited, rem.released, rem.waitUntil = true, true, now() + CFG.FREEZE_GRACE
            end
        end
    end
    for id, w in pairs(watching) do
        local okW, err = pcall(watchTick, id, w)
        if not okW then watching[id] = nil log("watch %s: %s", id, tostring(err)) end
    end
    for id, a in pairs(awaiting) do
        local okA = pcall(awaitTick, id, a)
        if not okA then awaiting[id] = nil end
    end
end

-- Test bench helper: the item shown by some loaded dynamic mesh actor.
-- A pose that arrives after the item went at its owner found another item
-- with the same new save id here (both games hand out the same ones) and
-- moved that (2026-11-16).
local goneAt = {}

local goneFrom = {}         -- id -> slot that said it was gone (for a replay later)
IX.gonePlace = {}           -- id -> { class, x, y, z, item } of a gone line by item and place

function IX.nearestByPlace(className, x, y, z)
    local best, bestD = nil, math.huge
    for _, a in ipairs(FindAllOf(className) or {}) do
        if a:IsValid() then
            local l = a:K2_GetActorLocation()
            local d = (l.X - x) ^ 2 + (l.Y - y) ^ 2 + (l.Z - z) ^ 2
            if d < bestD then best, bestD = a, d end
        end
    end
    return best, math.sqrt(bestD)
end

-- A station's single-use batteries load with a save id of their own in every
-- game: one a guest picked up and set down was "missing here" for the others,
-- the cable plugged into it never came across, and the guest stood on a battery
-- nobody else saw (user 2026-12-10). A piece grabbed under a bare id that is no
-- drop goes out with its class and place, and every game that does not know the
-- id links its own piece of that class there (IX.SAME_RADIUS) to it.
IX.SAME_RADIUS = 150
function IX.sendSame(comp, id)
    local owner = comp:GetOwner()
    local l = owner:K2_GetActorLocation()
    net.send("same", id, owner:GetClass():GetFName():ToString(), f1(l.X), f1(l.Y), f1(l.Z))
end
-- Whether pc already stands for another peer's id.
function IX.aliasedTo(pc)
    local addr = pc:GetAddress()
    for _, v in pairs(aliased) do
        if v:IsValid() and v:GetAddress() == addr then return true end
    end
    return false
end
function IX.handleSame(msg)
    local id, className = msg[3], msg[4]
    local x, y, z = tonumber(msg[5]), tonumber(msg[6]), tonumber(msg[7])
    if not (id and className and x and y and z) or findById(id) then return end
    local a, d = IX.nearestByPlace(className, x, y, z)
    if not a or d > IX.SAME_RADIUS then
        if a then log.debug("same %s: no %s at the place, nearest %.0f cm away", id, className, d)
        else log.debug("same %s: no %s here", id, className) end
        return
    end
    local pc = a:GetComponentByClass(IX.cls(CFG.PERSIST_CLASS))
    local localId = pc and pc:IsValid() and idOf(pc)
    if not localId or IX.aliasedTo(pc) then return end
    M.alias(id, localId, pc)
    log("same %s: own %s %.0f cm away (id %s here) is the same", id, className, d, localId)
end

-- An own unshared piece out of this world for another player's word; the
-- removal is not sent back.
function M.removeQuiet(a)
    local apc = a:GetComponentByClass(IX.cls(CFG.PERSIST_CLASS))
    local aid = apc and apc:IsValid() and idOf(apc)
    if aid then removedByPeer[aid] = true end
    IX.quiet[a:GetAddress()] = true
    require("persist").destroy(a)
end

-- The boat's own cable sockets are actors that hang on modules built into it.
-- Gone with such a module, or left on nothing, they stayed behind when the boat
-- sailed and the cables in them were drawn across the world (upstream 0.2.96).
-- So they go over to what the module hangs on, where they are.
function IX.keepSockets(owner)
    local parent = owner:GetAttachParentActor()
    if not alive.of(parent) then return end
    local list = {}
    owner:GetAttachedActors(list, true, false)
    for _, e in ipairs(list) do
        local okG, a = pcall(function() return e:get() end)
        a = okG and a or e
        if (alive.class(a) or ""):find("AttachmentVirtualSocketActor", 1, true) then
            a:K2_AttachToActor(parent, FName("None"), 1, 1, 1, false)
            log("the cable socket %s now hangs on %s, its module goes", a:GetFName():ToString(), parent:GetFName():ToString())
        end
    end
end
function IX.destroyModule(owner)
    local ok, err = pcall(IX.keepSockets, owner)
    if not ok then log.error("cable sockets of a removed module: %s", tostring(err)) end
    return require("persist").destroy(owner)
end

-- Unshared loose loot gone elsewhere (place: class, x, y, z and its item):
-- this game's own unshared piece of that item at the place (drops.nearLoose),
-- which has a save id of its own or none. True when it went.
function IX.goneByPlace(id, place)
    local x, y, z = tonumber(place and place[2]), tonumber(place and place[3]), tonumber(place and place[4])
    local itemPath = place and place[5]
    if not (itemPath and itemPath ~= "" and x and y and z) then return false end
    local drops = package.loaded.drops
    if not (drops and drops.nearLoose) then return false end
    local a, d = drops.nearLoose(itemPath, { X = x, Y = y, Z = z }, drops.LOOSE.GONE)
    if not a then
        log.debug("gone %s: no own %s at the place", id, itemPath:match("([^.]+)$") or itemPath)
        return false
    end
    log("removing own %s at the place (%.0f cm, %s there)", a:GetFullName(), d, id)
    M.removeQuiet(a)
    return true
end

-- Whether owner, found here under a bare number, is another thing than the one gone
-- over there: both games hand out the same new save ids, and the removal took whatever
-- had that number here (upstream 0.2.60). Then what it is here, else nil. A thing
-- linked to that id on purpose (a copy, the host's id map) is not asked about.
function IX.otherThing(id, owner, place)
    local class = place and place[1]
    if not class or class == "" or aliased[id] or saved[id] then return nil end
    return IX.otherKind(owner, class, place[5])
end
function IX.otherKind(owner, class, item)
    local here = owner:GetClass():GetFName():ToString()
    if here ~= class then return here end
    local own = item and item ~= "" and IX.looseItem(owner)
    return own and own ~= item and own or nil
end
-- The same for a removal that is kept (pending.lua): "l" or "", then class and item.
function IX.kindText(how, id, place)
    local class = place and place[1] or ""
    if class == "" or aliased[id] or saved[id] then return how end
    return (how or "") .. "@" .. class .. "@" .. (place[5] or "")
        .. (tonumber(place[2]) and string.format("@%s@%s@%s", place[2], place[3], place[4]) or "")
end

-- Loose loot known by item and place only, not loaded here (placegone.lua).
IX.placeGone = require("placegone")
-- Host: what others took while it was not loaded here is still in the save a joiner
-- gets, and only this game knows of it. Kept as the lines to send, from when the save
-- is made: one done here before the joiner is ready is in its save all the same, and a
-- later one the joiner hears itself (inbox.lua); told twice, it took a second piece.
-- Kept until the next save: a joiner whose world loads again is ready again.
IX.waitedAt = {}        -- slot -> list of fields
function IX.noteWaited(slot)
    local w = {}
    IX.waitedAt[slot] = w
    require("pending").each(function(kind, key, data)
        if kind == "gonp" then
            w[#w + 1] = IX.placeGone.fields(key, data)
        elseif kind == "gone" then
            local how, class, item = (data or ""):match("^([^@]*)@([^@]*)@([^@]*)")
            how = how or data
            w[#w + 1] = { how == "l" and wire(key) or key, class, item }
        elseif kind == "rep" then
            -- Still broken in that save, repaired for everybody else (repair.lua).
            local how, target = (data or ""):match("^(l?)([%d%.]+)$")
            if target then w[#w + 1] = { how == "l" and wire(key) or key, target, kind = "rep" } end
        end
    end)
end
IX.placeGone.pawn = function() return localPC().Pawn end

-- again: the second try after this game let go of it (IX.dropNext). place:
-- class, place and item of unshared loose loot (msg[4..8]); class and item only
-- ([1], [5]) of anything else with a bare id; or nil.
local function handleGone(id, from, again, place)
    -- Loose loot without a save id over there: only its place names it.
    if id == "0" then
        if IX.placeGone.isOld(place) then IX.placeGone.keep(place, from) return end
        local okP, gone = pcall(IX.goneByPlace, id, place)
        if not okP then log.error("gone error: %s", tostring(gone)) end
        if not (okP and gone) then IX.placeGone.keep(place, from) end
        return
    end
    goneAt[id], goneFrom[id], IX.gonePlace[id] = now(), from, place
    -- Its removal is newer than anything still waiting for it.
    clearParked(id)
    require("pending").clear("rep", id)
    if M.localIdOf(id) then require("pending").clear("rep", M.localIdOf(id)) end
    -- Not here just now, perhaps back in a moment: done then.
    local waits = IX.reloadOf(id)
    if waits then waits.theirs = { from = from, place = place } return end
    if IX.crossedGone(id, from) then return end
    local pc = findById(id)
    local owner = pc and pc:GetOwner()
    if owner and owner:IsValid() then
        local okO, other = pcall(IX.otherThing, id, owner, place)
        if okO and other then
            local okP, gone = pcall(IX.goneByPlace, id, place)
            if not (okP and gone) then IX.placeGone.keep(place, from) end
            log("gone message for %s: a %s there, a %s here; mine stays%s", id, place[1], other,
                okP and gone and ", my piece at the place went" or "")
            return
        end
    end
    -- By place first: such a piece is never found by its id here, and would
    -- only be parked.
    if not (owner and owner:IsValid()) and place then
        local okP, gone = pcall(IX.goneByPlace, id, place)
        if not okP then log.error("gone error: %s", tostring(gone)) end
        if okP and gone then return end
    end
    if not pc and M.parkIfUnsure("gone", id, function() handleGone(id, from, nil, place) end) then return end
    if not (owner and owner:IsValid()) then
        if M.missingGoneHook then pcall(M.missingGoneHook, id) end
        log.debug("gone message for %s, not found here", id)
        -- Something the level makes (levelmade.lua) that this game has not
        -- made yet, its place never loaded here: this game's own comes with
        -- the place, and goes then (M.levelName).
        if IX.levelMade.isName(id) and not IX.localOf[id] then IX.levelGone[id] = from or false end
        -- Taken in a guest's own zone, an area not loaded here: kept to be
        -- removed once it is (pending.lua); else it is back after load.
        if M.keepGone(id, place) then
            log.debug("gone message for %s: in this world, not loaded now; removed when it is", id)
        elseif IX.placeGone.keep(place, from) then
            log.debug("gone message for %s: kept by its place", id)
        elseif IX.fromFarZone(from) and not splitTag(id) then
            require("pending").add("gone", id, IX.kindText(nil, id, place))
        end
        return
    end
    local okH, heldNow = pcall(function()
        local comp = IX.heldComp()
        local holder = comp and comp:GetOwner()
        return holder ~= nil and holder:IsValid() and holder:GetAddress() == owner:GetAddress()
    end)
    if okH and heldNow then
        -- A cable stays in the hand (power.lua takes it over). Anything else
        -- was taken into an inventory over there, and the inventory wins: the
        -- hand lets go (the game's own release) and the piece goes on the
        -- next tick like any removed piece, not destroyed while still grabbed
        -- (audit #41). An error in the hook keeps it in the hand as before.
        local okHk, cable = true, false
        if M.heldGoneHook then okHk, cable = pcall(M.heldGoneHook, owner) end
        if not okHk or cable ~= false or again then
            log.debug("gone message for %s ignored, I am holding it", id)
            return
        end
        held, heldId, releasedAt, weldSent, heldPath = nil, nil, nil, false, nil
        local okY, errY = pcall(yieldGrab)
        IX.dropNext[#IX.dropNext + 1] = { id = id, from = from }
        log("gone message for %s: I was holding it, another player took it into their inventory, I let go (%s)",
            id, okY and "ok" or tostring(errY))
        return
    end
    -- The sender too: a cable's refund goes to the player who removed it.
    if M.goneHook and M.goneHook(owner, id, from) then return end
    -- The bench world lost its boat on 2026-11-15 without a known cause.
    if M.isBoat(owner) then
        log.warn("gone message for boat %s (id %s) ignored", owner:GetFullName(), id)
        return
    end
    -- A vehicle someone sits in stays. A guest's copy of the gyrocopter went
    -- into the deck recycler as the guest got in; its gone message removed
    -- the real one under the seated player here, and this game crashed
    -- (user 2026-12-13). IsPossessed: this player drives it, or vehicles.lua
    -- marked the copy taken for another player.
    if M.isOccupiedVehicle(owner) then
        log.warn("gone message for %s (id %s) ignored, someone sits in it", owner:GetFullName(), id)
        return
    end
    removedByPeer[idOf(pc) or id] = true
    remote[id], watching[id], hiddenOnBack[id], awaiting[id] = nil, nil, nil, nil
    HO.list[owner:GetAddress()] = nil
    if log.debugOn then log.debug("removing %s (id %s)", owner:GetFullName(), id) end
    -- An egg sack another player broke goes through the game's own full
    -- destruction: taken away with K2_DestroyActor the save never knew, and
    -- after loading every broken sack hung there again (user 2026-12-10).
    if IX.destroyEgg(owner) then return end
    IX.destroyModule(owner)
end
IX.handleGone = handleGone

-- Whether a message comes from a guest leading a zone of its own (the host
-- runs nothing there; what it changes is not loaded here). Host only.
function IX.fromFarZone(from)
    if not M.isHost or from == nil then return false end
    local z = package.loaded.zone
    return z ~= nil and z.leaderOf ~= nil and z.leaderOf(from) == from and from ~= 1
end

-- repair.lua: is id a thing a guest leading a zone of its own can mean, for the
-- host to keep? One made in this session is not, as with what such a guest takes.
function M.farZone(id, from) return IX.fromFarZone(from) and not splitTag(id) end

-- Something the level made here (levelmade.lua): this game's save id of it
-- and the name it has in every game, its builder's. Sent and found by that
-- name from now on (wire, findById through IX.localOf); every game has its
-- own, so it is nobody's copy to hand over or to take away with its maker.
-- The bare id still finds it: where both games loaded one save it is the same
-- in both, and what was kept under it before this name existed still holds.
-- Taken away by another player before it was made here: gone now.
IX.levelMade = require("levelmade")
IX.levelNamed, IX.levelGone = {}, {}    -- our id -> name; name -> who took it (false: not known)
function M.levelName(localId, name)
    localId = tostring(localId)
    forgetSaved(localId)
    if toPeer[localId] ~= name then M.version = M.version + 1 end
    toPeer[localId], IX.localOf[name], IX.levelNamed[localId] = name, localId, name
    local from = IX.levelGone[name]
    if from ~= nil then
        IX.levelGone[name] = nil
        log.debug("item %s was taken by another player before the level made it here: removed", name)
        handleGone(name, from or nil)
    end
end
function M.levelMade(id) return id ~= nil and IX.levelNamed[tostring(id)] ~= nil end

-- pending.lua: an item a guest took far away, now that its area is loaded.
-- True when removed, or when it is no longer to be (held here).
-- how "l": id is this game's own save id (M.keepGone).
require("pending").register("gone", function(id, how)
    local pc
    local class, item, at = (how or ""):match("@([^@]*)@([^@]*)@?(.*)$")
    how = (how or ""):match("^[^@]*")
    if how == "l" then pc = findLocal(id) else pc = findById(id) end
    local owner = pc and pc:GetOwner()
    if not (owner and owner:IsValid()) then return false end
    local other = class and IX.otherKind(owner, class, item)
    if other then
        log("item %s taken while it was not loaded here: a %s there, a %s here; mine stays", id, class, other)
        local x, y, z = at:match("^([^@]+)@([^@]+)@([^@]+)$")
        if x then IX.placeGone.keep({ class, x, y, z, item }) end
        return true
    end
    removedByPeer[idOf(pc) or id] = true
    remote[id], watching[id], hiddenOnBack[id], awaiting[id] = nil, nil, nil, nil
    HO.list[owner:GetAddress()] = nil
    log("item %s taken while it was not loaded here, removed now that it is (%s)", id, IX.destroyModule(owner))
    return true
end)

CFG.VEHICLE_CLASS = "/Script/Voyage.VoyageVehiclePawn"
-- A boat itself, not what is built for one: by "Boat" in the name a boat
-- stabilizer, phone, rotor or helipad a player took away stayed in every other
-- game (build test over all items, 2026-12-19).
CFG.BOAT_CLASS = "/Script/Voyage.VoyageBoatPawn"
function M.isBoat(actor)
    local cls = IX.cls(CFG.BOAT_CLASS)
    if cls and cls:IsValid() then return actor:IsA(cls) == true end
    return actor:GetClass():GetFName():ToString():find("^BP_Boat_") ~= nil
end

function M.isOccupiedVehicle(actor)
    local ok, res = pcall(function()
        local cls = StaticFindObject(CFG.VEHICLE_CLASS)
        if not (cls and cls:IsValid() and actor:IsA(cls)) then return false end
        return actor.IsPossessed == true
    end)
    return ok and res == true
end

-- True when root hangs on parent already, within 50 cm of where (world).
function IX.alreadyOn(root, parent, where)
    local pa = root:GetAttachParent()
    if not (pa and pa:IsValid() and pa:GetAddress() == parent:GetAddress()) then return false end
    local l = root:K2_GetComponentLocation()
    return (l.X - where.X) ^ 2 + (l.Y - where.Y) ^ 2 + (l.Z - where.Z) ^ 2 < 50 * 50
end

-- True when owner is an egg sack and the game's DestroyEgg took it.
function IX.destroyEgg(owner)
    local okN, egg = pcall(function() return owner:GetClass():GetFName():ToString():find("EggSack", 1, true) ~= nil end)
    if not (okN and egg) then return false end
    local okD, done = pcall(function() return owner.EggSackInfo.bDestroyed end)
    -- bDestroyed is set by a burst too, and a burst sack grows again: only one
    -- fully destroyed here (swarms.lua fullDone) goes as before. A burst sack
    -- taken away by DestroyActor alone was left out of the save's list of
    -- destroyed sacks and could hang there again after loading.
    local okP, path = pcall(function() return owner:GetFullName():match("%S+%s+(%S+)") end)
    local swarms = package.loaded.swarms
    local full = swarms and swarms.fullDone and okP and path and swarms.fullDone[path]
    if okD and done == true and (full or not (swarms and swarms.fullDone)) then return false end
    if okP and path and swarms and swarms.fullDone then swarms.fullDone[path] = true end
    local ok, err = pcall(function() owner:DestroyEgg(true) end)
    log("egg sack %s destroyed as in the game: %s", owner:GetFName():ToString(), ok and "ok" or tostring(err))
    return ok
end

local function componentNamed(actor, name)
    local comps = actor:K2_GetComponentsByClass(StaticFindObject("/Script/Engine.PrimitiveComponent"))
    for _, e in ipairs(comps or {}) do
        local c = e
        pcall(function() c = e:get() end)
        local ok, n = pcall(function() return c:GetFName():ToString() end)
        if ok and n == name then return c end
    end
end

local function handleWeld(msg)
    local id, pid, compName = msg[3], msg[4], msg[5]
    if inMyHands(id) then log.debug("weld %s ignored, I am carrying it", id) return end
    if staleWord(remote[id], msg.from) then
        log.debug("weld %s from player %s ignored, player %s is carrying it now", id, tostring(msg.from), tostring(remote[id].src))
        return
    end
    -- The others have it where that game says now, found here or not.
    IX.told[id] = nil
    local pc = findById(id)
    local unsure = not pc and M.missUnsure(id)
    local owner = pc and pc:GetOwner()
    local root = owner and owner:IsValid() and owner.RootComponent
    local powner
    if pid:sub(1, 2) == "p/" then
        powner = StaticFindObject(pid:sub(2))
    else
        local ppc = findById(pid)
        unsure = unsure or (not ppc and M.missUnsure(pid))
        powner = ppc and ppc:GetOwner()
    end
    -- The crate or what it is welded to may be here and not indexed yet.
    if unsure then
        IX.unsure, IX.asked = true, id
        if M.parkIfUnsure("weld", id, function() handleWeld(msg) end) then return end
    end
    if onPlayerBody(powner) then log.debug("weld %s on a player, ignored", id) return end
    local parent = powner and powner:IsValid() and componentNamed(powner, compName)
    -- The crate not here is the normal case with players spread out (one
    -- far away welds it): a debug line. Here without what it is welded to
    -- is not (audit #66).
    if not alive.of(root) then
        if not alive.of(root) then noteEarly(id, "weld", msg) end
        log.debug("weld %s on %s/%s: cannot find %s", id, pid, compName, "the item")
        return
    end
    if not parent and not powner and splitTag(pid) then
        IX.hung[id] = { pid = pid, msg = msg, t = now() }
        log.debug("weld %s on %s: that is not here yet, waiting for it", id, pid)
        return
    end
    if not parent then
        log.warn("weld %s on %s/%s: cannot find %s", id, pid, compName, "the parent")
        return
    end
    -- Onto itself (an older version sent the pod's weld to its own screen).
    local okSelf, onSelf = pcall(function() return powner:GetAddress() == root:GetOwner():GetAddress() end)
    if okSelf and onSelf then log.debug("weld %s onto itself, ignored", id) return end
    -- A watch still running here would see the weld and send it once more.
    local frozen = remote[id] ~= nil
    remote[id], watching[id], awaiting[id] = nil, nil, nil
    local kml = IX.kml()
    local loc = { X = tonumber(msg[6]), Y = tonumber(msg[7]), Z = tonumber(msg[8]) }
    -- Already fastened to that part here, where the other game has it: left as it is.
    -- Each joiner's game sent its welds of the boat's 20 player boxes, the host
    -- welded them into the hull once more, and the boat leaned to starboard at
    -- half its speed until the next load (user 2026-12-10, 17 instead of 32 km/h).
    if IX.alreadyOn(root, parent, kml:TransformLocation(parent:K2_GetComponentToWorld(), loc)) then
        -- Let go here and frozen for the other game's answer, which this is: left so, it
        -- had no collision and nobody here could lift it (a pod on the boat, user 2027-01-01).
        if frozen and not owner:GetActorEnableCollision() then
            if IX.heldBySocket(root) then owner:SetActorEnableCollision(true) else weldInto(root, parent) end
            log.debug("weld %s: already fastened to %s here, its collision back on", id, compName)
            return
        end
        log.debug("weld %s: already fastened to %s here, left as it is", id, compName)
        return
    end
    local rot = Rot(tonumber(msg[9]), tonumber(msg[10]), tonumber(msg[11]))
    -- A part with a snap socket (the human pod takes its seed so): the game's
    -- socket must take the item itself, or the part never knows it holds it.
    -- Fastened by the mod, a pod in the other games said "no seed" with the
    -- seed in it; a player there put another seed in, and the two pushed one
    -- out of the pod (user 2026-12-12). So the item is put where the other
    -- game has it, with its physics on, and the socket here pulls it in and
    -- welds it as it did there.
    local okS, snap = pcall(function() return powner:GetComponentByClass(StaticFindObject(CFG.SNAP)) end)
    if okS and snap and snap:IsValid() then
        root:K2_SetWorldLocationAndRotation(kml:TransformLocation(parent:K2_GetComponentToWorld(), loc),
            kml:ComposeRotators(rot, parent:K2_GetComponentRotation()), false, {}, true)
        pcall(function() owner:SetActorHiddenInGame(false) end)
        pcall(function() owner:SetActorEnableCollision(true) end)
        pcall(function() root:SetCollisionEnabled(3) end)
        pcall(function() root:SetSimulatePhysics(true) end)
        IX.goWith(root, parent)
        IX.into[id] = { h = native.hold(root), p = native.hold(parent), loc = loc, rot = rot, at = now(), n = 1 }
        boxQuiet[root:GetAddress()] = now() + 2
        log("weld %s on %s: a snap socket, put there with physics on for the game to take in", id, powner:GetFName():ToString())
        return
    end
    -- Never WeldPrimitive(crate, hull): it welded the boat into the crate and
    -- the guest fell through the whole boat.
    pcall(M.still.off, root)
    root:K2_SetWorldLocationAndRotation(kml:TransformLocation(parent:K2_GetComponentToWorld(), loc),
        kml:ComposeRotators(rot, parent:K2_GetComponentRotation()), false, {}, true)
    boxQuiet[root:GetAddress()] = now() + 2
    local attached, welded = weldInto(root, parent)
    IX.partsToo(root:GetOwner())
    if log.debugOn then log.debug("welding %s on %s/%s: attached %s, welded %s, %s", id, powner:GetFullName(), compName, tostring(attached), tostring(welded), physState(root)) end
    revealOutput(owner, "welded at the other player")
end

local function lerp(a, b, k) return a + (b - a) * k end
local function lerpAngle(a, b, k) return a + ((b - a + 180) % 360 - 180) * k end

-- The pose to show at time t, in the boat's frame when it is on one.
current = function(rem, t)
    local to, from = rem.to, rem.prev
    if not from then return to end
    local k = math.max(math.min((t - rem.lastUpdate) / rem.span, 1), 0)
    return {
        loc = { X = lerp(from.loc.X, to.loc.X, k), Y = lerp(from.loc.Y, to.loc.Y, k), Z = lerp(from.loc.Z, to.loc.Z, k) },
        rot = Rot(lerpAngle(RotP(from.rot), RotP(to.rot), k), lerpAngle(from.rot.Yaw, to.rot.Yaw, k), lerpAngle(from.rot.Roll, to.rot.Roll, k)),
    }
end

-- Poses stamped with the sender's clock are played back late, between the two
-- around that time, on the clock and with the delay of everything else that
-- sender moves (rt.lua): a carried crate stays in the hands that carry it.
-- Messages without a stamp (tests, drops.lua) use the eased pose above.
local RT = require("rt")
CFG.MAX_EXTRAPOLATE = 0.2

local function stamped(rem, t)
    local buf = rem.buf
    local n = buf and #buf or 0
    local lag = n > 0 and RT.lag(rem.src or 0, t)
    if not lag then return nil end
    local renderT = t - lag
    for i = n - 1, 1, -1 do
        local a, b = buf[i], buf[i + 1]
        if a.st <= renderT and renderT <= b.st then
            local k = (renderT - a.st) / math.max(b.st - a.st, 0.001)
            return {
                loc = { X = lerp(a.loc.X, b.loc.X, k), Y = lerp(a.loc.Y, b.loc.Y, k), Z = lerp(a.loc.Z, b.loc.Z, k) },
                rot = Rot(lerpAngle(RotP(a.rot), RotP(b.rot), k), lerpAngle(a.rot.Yaw, b.rot.Yaw, k), lerpAngle(a.rot.Roll, b.rot.Roll, k)),
            }
        end
    end
    local last = buf[n]
    if n >= 2 and renderT > last.st then
        local prev = buf[n - 1]
        local k = 1 + math.min(renderT - last.st, CFG.MAX_EXTRAPOLATE) / math.max(last.st - prev.st, 0.001)
        return { loc = { X = lerp(prev.loc.X, last.loc.X, k), Y = lerp(prev.loc.Y, last.loc.Y, k), Z = lerp(prev.loc.Z, last.loc.Z, k) },
            rot = last.rot }
    end
    return renderT < buf[1].st and buf[1] or last
end

-- Moved by teleport through the boat it shoved the boat: no collision while the
-- other player carries it. A load on a fork is stood on: query only, which holds a
-- walking character and pushes nothing (as what is fastened on a boat).
function IX.carriedCollision(root, load)
    local owner = root:GetOwner()
    if not load then
        owner:SetActorEnableCollision(false)
        stack.quiet(owner, true)
        return
    end
    stack.quiet(owner, false)
    owner:SetActorEnableCollision(true)
    root:SetCollisionEnabled(1)
end

-- A pose the same as the last one placed (within boat.lua's SKIP limits) on
-- a boat that did not move is not placed again (P19); every PLACE_FORCE s it
-- is, whatever happened to the crate in between.
CFG.PLACE_SKIP, CFG.PLACE_SKIP_ANGLE, CFG.PLACE_FORCE = 0.02, 0.002, 0.5

local function samePlaced(q, loc, rot)
    return math.abs(q.x - loc.X) < CFG.PLACE_SKIP and math.abs(q.y - loc.Y) < CFG.PLACE_SKIP and math.abs(q.z - loc.Z) < CFG.PLACE_SKIP
        and math.abs(lerpAngle(0, (rot.Yaw or 0) - q.yaw, 1)) < CFG.PLACE_SKIP_ANGLE
        and math.abs(lerpAngle(0, (RotP(rot) or 0) - q.pitch, 1)) < CFG.PLACE_SKIP_ANGLE
        and math.abs(lerpAngle(0, (rot.Roll or 0) - q.roll, 1)) < CFG.PLACE_SKIP_ANGLE
end

-- live: a one-off placement outside the frame path (settle, takeOver), which
-- reads the boat's pose now instead of the one cached for this frame.
place = function(rem, t, live)
    local p = stamped(rem, M.frameNow()) or current(rem, t)
    local boat = require("boat")
    local loc, rot = p.loc, p.rot
    local b, tf, brot, stamp
    if rem.boatKey then b, tf, brot, stamp = boat.poseNow(rem.boatKey, live) end
    local q = rem.placed
    local now0 = now()
    if q and q.boatKey == rem.boatKey and q.stamp == stamp and now0 - q.at < CFG.PLACE_FORCE and samePlaced(q, loc, rot) then
        return
    end
    if not q then
        q = {}
        rem.placed = q
    end
    q.x, q.y, q.z, q.pitch, q.yaw, q.roll = loc.X, loc.Y, loc.Z, RotP(rot) or 0, rot.Yaw or 0, rot.Roll or 0
    q.boatKey, q.stamp, q.at = rem.boatKey, stamp, now0
    if b then
        local kml = IX.kml()
        -- Location and rotation only: a whole transform built from Lua may
        -- carry a broken scale, and a crate scaled to nothing fell through.
        loc, rot = kml:TransformLocation(tf, p.loc), kml:ComposeRotators(p.rot, brot)
    end
    -- The comp is the crate's root, so moving the actor moves it (without the
    -- hit result out parameter that leaks in UE4SS, see boat.moveActor).
    rem.owner = rem.owner or rem.comp:GetOwner()
    boat.moveActor(rem.owner, loc, rot)
end

-- What a player carries went out 30 times a second also when nobody was
-- near enough to see it. With the nearest other player past tiers.lua's
-- first tier (40 m) the interval grows with the distance, to HELD_FAR_STEP
-- times at most: 0.13 s, under half of SRC_LIVE (0.3 s, after which another
-- game's stream for the crate may take over) and far from REMOTE_TIMEOUT.
-- The crate is at the own body: no place is read for this. The last pose
-- before it is let go is sent as before, reliably.
CFG.HELD_FAR_STEP = 4
local heldTiers = require("tiers")
function M.heldStep()
    local p = M.peers
    if not (p and p.selfNearest2) then return 1 end
    return heldTiers.step(p.selfNearest2(), CFG.HELD_FAR_STEP)
end

-- A named function, not a closure per crate per frame.
local function placeOne(id, rem, t)
    if rem.comp then place(rem, t) else remote[id] = nil end
end

-- Every frame (from boat.lua, after the boat has been placed), so a crate
-- moves with the boat between updates instead of being left behind.
-- With the boats' poses of this frame (IX.bt).
function M.frame() return IX.withBoats(true, IX.frame) end
function IX.frame()
    local t = now()
    catchFallingBoxes()
    IX.keepPlaces()
    pcall(IX.pullTaken)
    if heldNow() and heldId and t - lastHeldSent >= CFG.HELD_INTERVAL * M.heldStep() then
        lastHeldSent = t
        pcall(function() sendProp(wire(heldId), held, true, nil, M.prevFrameNow()) end)
    end
    for id, rem in pairs(remote) do
        if rem.to and t >= (rem.lastUpdate or 0) then
            local ok = pcall(placeOne, id, rem, t)
            if not ok then remote[id] = nil end
        end
    end
end

-- drops.lua (P27): when a gone for this id came, if one did; a queued copy
-- of a drop picked up since it was received is not made.
function M.goneSince(id) return goneAt[id] end

-- drops.lua: what it is fastened to was told before the copy was here.
function M.weldWaits(id)
    local e = early[id]
    return e ~= nil and e.weld ~= nil and now() - e.t <= CFG.EARLY_SECONDS
end

-- drops.lua: the copy of the peer's drop is linked; what came before it is applied.
function M.claimed(id)
    -- A copy linked to it: the item exists again, nothing to remove later.
    require("pending").clear("gone", id)
    local e = early[id]
    early[id], missing[id] = nil, nil
    local onIt = {}
    for item, h in pairs(IX.hung) do
        if h.pid == id then
            IX.hung[item] = nil
            if now() - h.t <= CFG.EARLY_SECONDS then onIt[#onIt + 1] = h.msg end
        end
    end
    -- Gone before the copy existed: scraps from the guest's grinder were picked
    -- up in its game within a second, and the copies stayed here and came back
    -- to it as new loot (2026-11-24).
    if goneAt[id] and now() - goneAt[id] < 10 then
        local pc = findById(id)
        local owner = pc and pc:GetOwner()
        if owner and owner:IsValid() then
            removedByPeer[idOf(pc) or id] = true
            log.debug("prop %s: gone on the other side before the copy existed, removing", id)
            require("persist").destroy(owner)
        end
        return
    end
    if not e or now() - e.t > CFG.EARLY_SECONDS then
        for _, m in ipairs(onIt) do handleWeld(m) end
        return
    end
    log.debug("prop %s: applying what came before the copy (%s%s%s)", id, e.pose and "state " or "",
        e.rest and "rest " or "", e.weld and "welding" or "")
    if e.pose then M.handle(e.pose) end
    if e.weld then handleWeld(e.weld) elseif e.rest then M.settle(id) end
    for _, m in ipairs(onIt) do handleWeld(m) end
end

-- Host: the names of what was made this session and is in the save a player
-- is loading (see saved above), and what hangs on somebody's back and so lies
-- hidden here. Only what was made before that player's save: the host and the
-- joiner hand out the same ids after it, and a later id of the host's names
-- something else at the joiner. Sent a few lines a tick.
local function queueForJoiner(slot)
    local cutoff = saveAt[slot] or firstSeen[slot]
    -- No names to give, but the joiner still waits for the end of the map.
    if not cutoff then net.sendTo(slot, "idmap", "end") return end
    for i = #sendQueue, 1, -1 do
        if sendQueue[i].slot == slot then table.remove(sendQueue, i) end
    end
    local line, pairsSent = {}, 0
    local function add(w, l)
        w, l = tostring(w), tostring(l)
        if w == l or w:find("|", 1, true) or l:find("|", 1, true) then return end
        line[#line + 1], line[#line + 2] = w, l
        pairsSent = pairsSent + 1
        if #line >= 2 * CFG.IDMAP_PAIRS then
            sendQueue[#sendQueue + 1] = { slot = slot, kind = "idmap", f = line }
            line = {}
        end
    end
    -- In the save the joiner loads: made before it and not destroyed before
    -- it. A copy that is made anew when its placer's thing changes (a mounted
    -- cable built further, placed.lua) leaves its old id behind under the
    -- same name, and all of them went out: three ids for one hose, of which
    -- the joiner keeps the first it is told. With one that no longer exists
    -- the hose in its world had no name; taken away by its placer it stayed
    -- there, in its socket, and the game removed every new hose plugged into
    -- that socket in that game, which went out as taken away, for everyone
    -- (reports 20261219-204010, three hoses; the three ids read in the host's
    -- running game).
    local function inSave(l)
        return (madeAt[l] or math.huge) < cutoff and not ((IX.endedAt[l] or math.huge) < cutoff)
    end
    for id in pairs(ownNew) do
        if not toPeer[id] and inSave(id) then add(myTag() .. id, id) end
    end
    for l, w in pairs(toPeer) do
        if inSave(l) then add(w, l) end
    end
    -- An own new id goes by its own name above, never by another.
    for l, w in pairs(IX.joinNames) do
        if not toPeer[l] and not ownNew[l] and inSave(l) then add(w, l) end
    end
    if #line > 0 then sendQueue[#sendQueue + 1] = { slot = slot, kind = "idmap", f = line } end
    -- The end of the map (one field; a line of names has pairs): see M.idsReady.
    sendQueue[#sendQueue + 1] = { slot = slot, kind = "idmap", f = { "end" } }
    -- What waited here when the joiner's save was made (IX.noteWaited).
    for _, f in ipairs(IX.waitedAt[slot] or {}) do
        sendQueue[#sendQueue + 1] = { slot = slot, kind = f.kind or "gone", f = f }
    end
    -- After the names, so the joiner can find them. The carrier's slot goes
    -- along: the line comes from the host, not from the carrier.
    local backs = 0
    for id, who in pairs(hiddenOnBack) do
        if who ~= slot then
            sendQueue[#sendQueue + 1] = { slot = slot, kind = "onback", f = { id, tostring(who) } }
            backs = backs + 1
        end
    end
    for w in pairs(onBack) do
        sendQueue[#sendQueue + 1] = { slot = slot, kind = "onback", f = { w } }
        backs = backs + 1
    end
    log("player %d is ready: %d names of session props and %d on backs sent", slot, pairsSent, backs)
end

-- Guest: one name from the host's id map.
local function importId(w, l)
    if not w or not l or w == "" or l == "" or w == l then return end
    local a = aliased[w]
    -- Made or linked here since the world loaded: the live link is right.
    if (a and a:IsValid()) or toPeer[l] or ownNew[l] or saved[w] then return end
    saved[w], savedLocal[l] = l, w
    toPeer[l] = w
    M.version = M.version + 1
    pairedLocal[l] = true
    -- What was said about it before its name was known here.
    if goneAt[w] then
        handleGone(w, goneFrom[w], nil, IX.gonePlace[w])
    elseif early[w] then
        M.claimed(w)
    end
    missing[w] = nil
end

local GONE_KEEP, lastPrune = 120, 0
housekeeping = function()
    local peers = M.peers
    if peers then
        for slot in pairs(peers.list) do
            if not firstSeen[slot] then firstSeen[slot] = now() end
        end
    end
    for _ = 1, CFG.QUEUE_PER_TICK do
        local e = table.remove(sendQueue, 1)
        if not e then break end
        net.sendTo(e.slot, e.kind, table.unpack(e.f))
    end
    if os.time() - lastPrune >= 30 then
        lastPrune = os.time()
        for id, t in pairs(goneAt) do
            if now() - t > GONE_KEEP then goneAt[id], goneFrom[id], IX.gonePlace[id] = nil, nil, nil end
        end
        -- What came for something never loaded here: no reader takes a note
        -- older than EARLY_SECONDS, and missing goes with it (audit #66).
        for id, e in pairs(early) do
            if now() - e.t > CFG.EARLY_SECONDS then early[id] = nil end
        end
        for id in pairs(missing) do
            if not early[id] then missing[id] = nil end
        end
        for id, h in pairs(IX.hung) do
            if now() - h.t > CFG.EARLY_SECONDS then IX.hung[id] = nil end
        end
        for id, e in pairs(IX.ownGone) do
            if now() - e.at > IX.RACE_SECONDS then IX.ownGone[id] = nil end
        end
    end
end

-- Lay on the back of a player who left: the copy is shown again where it
-- lies, and the game that simulates that place lets it fall and streams it;
-- the others follow that, or set it down themselves if no stream comes.
local function offLeaversBack(id)
    local pc = findById(id)
    local owner = pc and pc:GetOwner()
    local root = owner and owner:IsValid() and owner.RootComponent
    if not (root and root:IsValid()) then return end
    pcall(IX.hide, owner, false)
    local key
    pcall(function()
        local b = boatAt(root:K2_GetComponentLocation())
        key = b and require("boat").keyOf(b) or nil
    end)
    remote[id] = remEntry({ comp = root, path = pathOf(root), lastUpdate = now(), boatKey = key, released = true, waited = true })
    if ownsPhysicsForKey(key) then M.takeOver(id, true) end
    log.debug("crate %s was on the back of a player who left, copy visible again", id)
end

-- peers.onLeave: what is kept per player goes; the slot may be the next player's.
playerLeft = function(slot)
    firstSeen[slot], saveAt[slot], IX.waitedAt[slot] = nil, nil, nil
    for i = #sendQueue, 1, -1 do
        if sendQueue[i].slot == slot then table.remove(sendQueue, i) end
    end
    -- What it carried: its stream is over, so the next word about the crate
    -- is anyone's, and the timeout in the tick hands it on.
    for _, rem in pairs(remote) do
        if rem.src == slot then rem.src, rem.hand, rem.released = nil, nil, true end
    end
    local back = {}
    for id, who in pairs(hiddenOnBack) do
        if who == slot then back[#back + 1] = id end
    end
    for _, id in ipairs(back) do
        hiddenOnBack[id] = nil
        local ok, err = pcall(offLeaversBack, id)
        if not ok then log.error("crate %s from the back: %s", id, tostring(err)) end
    end
end

-- Whether wire() gives the names it will keep for what was in the world when
-- it loaded. Always on the host; on a guest once the host's id map has come
-- (see idsDone). For modules that key what they remember by wire id: taken
-- before that, a host-made cable from the save changed its key under
-- power.lua's poll and looked newly laid.
function M.idsReady()
    if M.isHost or idsDone then return true end
    return idsFrom ~= nil and os.time() - idsFrom > CFG.IDS_WAIT
end

-- lobby.lua may call this when it asks for the save a joining player gets:
-- the exact moment for the id map. Without it the moment the player came counts.
function M.noteSave(slot)
    slot = tonumber(slot)
    if slot and now then saveAt[slot] = now() end
    if slot then IX.noteWaited(slot) end
end

function M.handle(msg)
    if msg[1] == "gone" then
        handleGone(msg[3], msg.from, nil, msg[7] and { msg[4], msg[5], msg[6], msg[7], msg[8] }
            or msg[4] and { [1] = msg[4], [5] = msg[5] } or nil)
        return true
    end
    if msg[1] == "weld" then IX.lost[msg[3]] = nil handleWeld(msg) return true end
    if msg[1] == "weldask" then
        local okA, errA = pcall(IX.answerLost, msg)
        if not okA then log.error("weldask error: %s", tostring(errA)) end
        return true
    end
    if msg[1] == "same" then
        local okS, errS = pcall(IX.handleSame, msg)
        if not okS then log.error("same error: %s", tostring(errS)) end
        return true
    end
    if msg[1] == "ready" then
        -- A guest's world has settled (power.lua sends it, others read it too).
        ST.told, ST.last = {}, -100
        if M.isHost and msg.from and msg.from ~= net.HOST then
            local ok, err = pcall(queueForJoiner, msg.from)
            if not ok then log.error("id map: %s", tostring(err)) end
        end
        return false
    end
    if msg[1] == "idmap" then
        -- Only the host's word, and only for a guest.
        if not M.isHost and msg.from == net.HOST then
            if msg[3] == "end" and msg[4] == nil then
                idsDone = true
                log("id map from host: done")
                return true
            end
            local n = 0
            for i = 3, #msg - 1, 2 do
                local ok, err = pcall(importId, msg[i], msg[i + 1])
                if not ok then log.error("id map %s: %s", tostring(msg[i]), tostring(err)) end
                n = n + 1
            end
            log.debug("id map from host: %d names", n)
        end
        return true
    end
    if msg[1] == "rest" then
        local id = msg[3]
        if inMyHands(id) then return true end
        local rem = remote[id]
        if staleWord(rem, msg.from) then return true end
        -- Two watches of one object: as for their poses (see prop below) the
        -- lower slot's goes on, and its rest is the one that counts. Dropped
        -- here, this game's crate kept physics that nobody streamed.
        if watching[id] and msg.from and net.me and msg.from > net.me then return true end
        IX.hung[id] = nil
        if not rem and not findById(id) then
            noteEarly(id, "rest", true)
            if M.parkIfUnsure("rest", id, function() M.handle(msg) end) then return true end
        end
        -- Its poses missed it (not indexed yet) and were only noted: found
        -- now, the last one is applied first, or settle had no remote entry
        -- and the copy stayed where it was before it was carried.
        local e = early[id]
        if not rem and e and e.pose and now() - e.t <= CFG.EARLY_SECONDS and findById(id) then
            early[id], missing[id] = nil, nil
            M.handle(e.pose)
        end
        watching[id], awaiting[id] = nil, nil
        M.settle(id)
        return true
    end
    if msg[1] == "letgo" then
        local id = msg[3]
        local rem = remote[id]
        if not rem or staleWord(rem, msg.from) then return true end
        -- msg[7]: the boat it was let go on ("" off a boat); older lines
        -- lack it and the last pose's boat decides.
        local key = msg[7]
        if key == nil then key = rem.boatKey elseif key == "" then key = nil end
        local owner = ownsPhysicsForKey(key)
        if owner or others() <= 1 then
            rem.throw = { X = tonumber(msg[4]) or 0, Y = tonumber(msg[5]) or 0, Z = tonumber(msg[6]) or 0 }
            if owner then M.takeOver(id, true) else M.takeOver(id) end
        else
            -- Everyone gets the letgo, but only the game that simulates the
            -- boat sets the crate down. A third game keeps its copy where it
            -- is, as the one who let go does, and follows that game's stream.
            rem.src, rem.hand, rem.released = nil, nil, true
            rem.waited, rem.waitUntil = true, now() + CFG.FREEZE_GRACE + CFG.REMOTE_TIMEOUT
        end
        return true
    end
    if msg[1] == "lvl" then
        local pc = findById(msg[3])
        if not pc and M.parkIfUnsure("lvl", msg[3], function() M.handle(msg) end) then return true end
        local owner = pc and pc:GetOwner()
        local m = owner and owner:IsValid() and owner:GetComponentByClass(StaticFindObject(CFG.MODULE_CLASS))
        if not (m and m:IsValid()) then
            -- Not loaded here is no error (audit #66); here without a module is.
            if owner and owner:IsValid() then log("level for %s: no module here", msg[3]) else log.debug("level for %s: no module here", msg[3]) end
            return true
        end
        local done = {}
        for ts, ws in (msg[4] or ""):gmatch("(%d+)=([%-%d%.]+)") do
            local t, want = tonumber(ts), tonumber(ws)
            local cur = m:GetTotalResourcesAmountForType(t)
            -- AddResource takes a negative amount exactly (RemoveResource lagged, arkiv).
            if math.abs(want - cur) > 0.01 then m:AddResource(t, want - cur) end
            if log.debugOn then done[#done + 1] = string.format("%d: %.1f -> %.1f", t, cur, m:GetTotalResourcesAmountForType(t)) end
        end
        if log.debugOn then log.debug("level for %s set (%s)", msg[3], table.concat(done, ", ")) end
        return true
    end
    if msg[1] == "onback" then
        local id = msg[3]
        if inMyHands(id) then return true end
        -- Whose back: the sender's, or the one the host names for a player
        -- who joined while it hung there (queueForJoiner).
        local who = msg.from
        if msg[4] and msg.from == net.HOST then who = tonumber(msg[4]) or who end
        if who ~= nil and who == net.me then return true end
        local pc = findById(id)
        if not pc and M.parkIfUnsure("onback", id, function() M.handle(msg) end) then return true end
        local owner = pc and pc:GetOwner()
        if owner and owner:IsValid() then
            -- A watch here would keep streaming it off that player's back.
            remote[id], watching[id], awaiting[id] = nil, nil, nil
            pcall(function() M.still.off(owner.RootComponent) end)
            pcall(function() owner:SetActorEnableCollision(false) end)
            pcall(IX.hide, owner, true)
            hiddenOnBack[id] = who or true
            log.debug("crate %s on the back of player %s, copy hidden", id, tostring(who))
        end
        return true
    end
    if msg[1] ~= "prop" then return false end
    local id, from = msg[3], msg.from
    local hand = msg[12] == "1"
    local load = msg[12] == "2"
    if inMyHands(id) then
        -- I carry it. Another carrier's pose (not a leftover watch) from a
        -- lower slot means that player keeps it; the tick lets go.
        if hand and from and net.me and from < net.me and heldId and wire(heldId) == id then yieldId = id end
        return true
    end
    local key = msg[10] ~= "" and msg[10] or nil
    -- On a boat not known here (yet) the pose means nothing: placed as a
    -- world position it put the copy near the world's origin.
    if key and not require("boat").find(key) then return true end
    local carrier = hiddenOnBack[id]
    if carrier then
        -- Shown again by its carrier's own pose (taken off the back), not by
        -- another game's leftover stream; unless the carrier is no longer here.
        if carrier ~= true and from and from ~= carrier and M.peers and M.peers.find(carrier) then return true end
        -- Shown, and only then no longer marked: one not found here yet stays
        -- marked, and the carrier's next pose shows it (see IX.inherited).
        local pc = findById(id)
        local owner = alive.of(pc) and pc:GetOwner()
        local inh = IX.inherited
        if not alive.of(owner) and inh and inh.id == id then owner = native.held(inh.k) end
        if alive.of(owner) then
            hiddenOnBack[id] = nil
            if inh and inh.id == id then IX.inherited = nil end
            pcall(IX.hide, owner, false)
            log.debug("crate %s off the back of player %s, copy visible again", id, tostring(carrier))
        end
    end
    if watching[id] and from then
        -- Someone else streams what this game is watching to its rest. A
        -- carrier always takes it; of two watches the lower slot goes on.
        -- What lies on a player's fork is carried too (of two forks the lower slot's).
        if not (hand or load and not watching[id].load) and net.me and from > net.me then return true end
        watching[id], awaiting[id] = nil, nil
    end
    -- Another game moves this game's resting piece now: its weld is theirs to send.
    if awaiting[id] and from then awaiting[id] = nil end
    if from then IX.rs.list[id] = nil end
    local rem = remote[id]
    if rem and from and rem.src ~= from then
        -- Two streams for one object (see SRC_LIVE).
        if rem.src and now() - rem.lastUpdate < CFG.SRC_LIVE and ((rem.hand and not hand) or (rem.hand == hand and from > rem.src)) then
            return true
        end
        -- Another sender's samples are stamped with another game's clock. Also
        -- when nobody was followed (after a letgo, or the carrier left): kept,
        -- the old carrier's samples sat under the new sender's offset and the
        -- copy jumped back to where the old carrier held it.
        rem.buf, rem.prev, rem.to = nil, nil, nil
    end
    -- One kept while the world loaded and handed over now, after newer ones.
    if rem and from and rem.src == from and not RT.newer(rem, msg) then return true end
    if not rem and goneAt[id] and now() - goneAt[id] < 10 then return true end
    if not rem then
        local pc = findById(id)
        local owner = alive.of(pc) and pc:GetOwner()
        local root = alive.of(owner) and owner.RootComponent
        if not alive.of(root) then
            noteEarly(id, "pose", msg)
            -- A debug line: with players spread out most poses are for
            -- something far away (audit #66).
            if not missing[id] then missing[id] = true log.debug("prop %s missing here", id) end
            return true
        end
        -- A welded crate is attached to what it sat on; lifting it unwelds.
        -- The game's own detach, so its save lets go of the parent too
        -- (IX.takeOff); it may turn physics on, which goes off right here.
        pcall(IX.takeOff, root)
        pcall(M.still.off, root)
        rem = remEntry({ comp = root, path = pathOf(root) })
        remote[id] = rem
        IX.told[id] = nil
        if log.debugOn then log.debug("receiving prop %s: %s", id, owner:GetFullName()) end
    end
    if rem.load ~= load then
        rem.load = load
        local okC, errC = pcall(IX.carriedCollision, rem.comp, load)
        if not okC then log.error("collision of carried %s: %s", id, tostring(errC)) end
    end
    -- Whose stream this is now; a word about it from anyone else is stale.
    -- A pose taken means nothing is let go or waited for any more: left set
    -- after a carrier's hitch, a late rest or weld from someone else was
    -- applied while that carrier walked on, and the next stall got no wait.
    rem.released, rem.waited, rem.waitUntil = nil, nil, nil
    rem.src, rem.hand, rem.seq, rem.run = from, hand, msg.seq, msg.run
    -- A rest, weld or back that waited for this object is older than this pose.
    IX.hung[id] = nil
    if IX.pending[id] then clearParked(id, "rest", "weld", "onback") end
    local t = now()
    local loc = { X = tonumber(msg[4]), Y = tonumber(msg[5]), Z = tonumber(msg[6]) }
    local rot = Rot(tonumber(msg[7]), tonumber(msg[8]), tonumber(msg[9]))
    local st = tonumber(msg[11])
    if st then
        RT.heard(from or 0, st, msg.at or t)
        if not rem.buf or rem.boatKey ~= key then rem.buf = {} end
        RT.keep(rem.buf, { st = st, loc = loc, rot = rot }, 20)
    else
        rem.buf = nil
    end
    -- Eased from where it is shown now towards the new pose over the time
    -- between the last two updates.
    rem.prev = rem.to and rem.boatKey == key and current(rem, t) or nil
    rem.span = math.min(math.max(t - (rem.lastUpdate or t), 0.02), 0.2)
    rem.to, rem.boatKey, rem.lastUpdate = { loc = loc, rot = rot }, key, t
    place(rem, t)
    if next(HO.list) and rem.owner then revealOutput(rem.owner, "falls at the other player") end
    return true
end

-- The host sends its world to a guest that joins (again): the guest's world is the
-- save just made, where every thing carries its plain save id. Marks of things made
-- here and pairings with the guest's ids from before the save named nothing in the
-- guest's new world: after the guest restarted, moved and scrapped things no longer
-- reached the other game in either direction (issue #4 point 5, 2026-12-05).
function M.peerJoined()
    local n = 0
    for _ in pairs(ownNew) do n = n + 1 end
    for _ in pairs(toPeer) do n = n + 1 end
    aliased, pairedLocal, ownNew, toPeer, removedByPeer = native.heldMap(), {}, {}, {}, {}
    IX.localOf, IX.compNames = {}, {}
    -- What the level made keeps its name: the joiner reads the same builders
    -- out of the same save and names it alike (levelmade.lua).
    for l, name in pairs(IX.levelNamed) do toPeer[l], IX.localOf[name] = name, l end
    remote, missing, early = {}, {}, {}
    log("items: the guest gets the world, %d own marks and pairings forgotten", n)
end

-- A new world in the same game run (the guest following the host to another
-- world, a rejoin): ids, pairings and indexed components of the old world
-- must not carry over. A freed address with the same save id kept pointing at
-- the old, invalid component, and old pairings sent our ids as the peer's.
function M.reset()
    IX.undressed = false
    IX.CUT.held, IX.CUT.done, IX.RELOAD.list, IX.RELOAD.dead, IX.RELOAD.seen = {}, {}, {}, {}, {}
    held, heldId, releasedAt, weldSent, lastHeldSent, yieldId = nil, nil, nil, false, -100, nil
    heldPath = nil
    stack.reset()
    require("seeds").reset()
    IX.levelMade.reset()
    IX.levelNamed, IX.levelGone = {}, {}
    weldTimes, awaiting = {}, {}
    hiddenOnBack, remote, missing, early = {}, {}, {}, {}
    -- A guest loads a world anew: its things get a new tag (see myTag).
    guestTag, saved, savedLocal, madeAt, firstSeen, saveAt, sendQueue = nil, {}, {}, {}, {}, {}, {}
    M.sentDrops, M.claimedPaths = {}, {}
    M.worldIds, M.worldLoot = {}, {}
    byId, indexed = native.heldMap(), {}
    -- A seed pass for the new world on its first tick; nothing parked carries over.
    IX.reset()
    -- A stuck-piece pass of the old world ends here: its list holds the old
    -- world's actors and its addresses mean nothing in the next (audit #38).
    ST.seen, ST.looseAt, ST.told, ST.pass, ST.last = {}, {}, {}, nil, -100
    aliased, pairedLocal, ownNew, toPeer, removedByPeer = native.heldMap(), {}, {}, {}, {}
    IX.localOf, IX.compNames = {}, {}
    known, renamed = {}, native.heldMap()
    -- The handles of what was still queued go back to the DLL.
    for _, d in ipairs(detached) do pcall(IX.detachedObjects, d) end
    for _, m in ipairs(IX.moved) do
        native.release(m.h)
        if m.ph then native.release(m.ph) end
    end
    IX.moved = {}
    IX.lost, IX.lostFor = {}, 0
    IX.taken = {}
    IX.fastened, IX.SOLID.on, IX.KEEP.list = native.heldMap(), {}, {}
    IX.body, IX.bodyAt, IX.into, IX.pulled = nil, nil, {}, {}
    detached, boundsCache, watching, lastReweld, onBack, goneAt = {}, {}, {}, {}, {}, {}
    goneFrom, IX.gonePlace, IX.hung = {}, {}, {}
    HO.list = {}
    muteUntil, goneQueue = 0, {}
    IX.PLAYED.at, IX.PLAYED.took = {}, {}
    boxes, boxListAt, boxPollAt, boxQuiet = {}, -100, -100, {}
    boxByAddr, queryOnly, queryOnlyBox, IX.libs = {}, native.heldMap(), {}, {}
    IX.bt.open, IX.bt.list, IX.bt.keys = false, nil, nil
    live, paused = false, false
    idsDone, idsFrom = false, nil
    inheritedDone = false
    IX.inherited = nil
end

return M
