-- Power: generic switches (levers that turn rooms and machines on and off) and
-- cable connections. Switches are synced as on/off state with TurnON/TurnOFF.
-- Cables are experimental: the sender watches every cable's connection state,
-- the receiver tries to reproduce it with TryEstablishConnection.
local M = {}

-- This file's settings, in one table: each one a local, the chunk would
-- pass Lua's limit of 200 locals.
local CFG = {}
CFG.SWITCH_FN = "/Game/Blueprints/Modules/Utility/Switches/BP_Module_Generic_Switch.BP_Module_Generic_Switch_C:StateUpdated"
CFG.PERSIST_CLASS = "/Script/Voyage.VoyagePersistentActorComponent"
CFG.SOCKET_CLASS = "/Script/Voyage.ModuleSocketComponent"

local log = require("log")
local native = require("native")
local assets = require("assets")
local net, localPC, now, props, console
local isHost = false
local puppetOf
local switchHooked = false
local quietSwitch = {}      -- key -> until time: changes there are the peer's echo

local function pathOf(obj)
    return obj:GetFullName():match("%S+%s+(%S+)")
end

-- Static level actors have the same path in both games; runtime actors (built
-- modules, dropped items) only share the save id.
-- The boat is a level instance whose number grows when the world is loaded
-- again in the same run: after the guest died, every boat socket looked
-- changed and the host unplugged all cables, mooring too (2026-11-21).
local function stablePath(path)
    return (path:gsub("_LevelInstance_%d+%.", "_LevelInstance_#."))
end

local function keyOf(actor)
    -- A guest's copy of a creature: the host's key (npc.hostKeyOf).
    local npc = package.loaded.npc
    local hk = npc and npc.hostKeyOf and npc.hostKeyOf(actor)
    if hk then return "i" .. hk:sub(3) end
    -- Placed in the level: the same name in both games, while the save id can
    -- be shared (three quay solar panels had one id, 2026-11-16).
    local path = pathOf(actor)
    if path and path:find("_UAID_", 1, true) then return "p" .. stablePath(path) end
    local pc = actor:GetComponentByClass(StaticFindObject(CFG.PERSIST_CLASS))
    if pc and pc:IsValid() then
        local id = pc.PersistentUniqueId
        if id and id ~= 0 then return "i" .. props.wire(tostring(id)) end
    end
    return "p" .. stablePath(pathOf(actor))
end

-- A boat that is not loaded here (another player sailed it away) made every
-- try of a wish for a cable on it look up all twenty numbers, for every
-- socket, several times: a missing path costs about 8 ms (timed live), 190 ms
-- a cable, and four such cables, tried on every index pass, stuttered the
-- game of the player left in the dock worse and worse (user 2026-12-08). Now
-- a path not found is not looked up again for STABLE.MISS_EVERY s, and each
-- look tries the last good number and STABLE.STEP more in turn.
local STABLE = { n = 1, MISS_EVERY = 10, STEP = 2, MAX = 20, missAt = {}, cursor = {} }
local function findStable(path)
    if not path:find("_LevelInstance_#.", 1, true) then return StaticFindObject(path) end
    local t = now()
    if t - (STABLE.missAt[path] or -1e9) < STABLE.MISS_EVERY then return nil end
    local function try(n)
        local a = StaticFindObject((path:gsub("_LevelInstance_#%.", "_LevelInstance_" .. n .. ".", 1)))
        if a and a:IsValid() then return a end
    end
    local a = try(STABLE.n)
    if a then STABLE.missAt[path] = nil return a end
    local c = STABLE.cursor[path] or 0
    for _ = 1, STABLE.STEP do
        c = c % STABLE.MAX + 1
        if c ~= STABLE.n then
            a = try(c)
            if a then STABLE.n, STABLE.missAt[path], STABLE.cursor[path] = c, nil, nil return a end
        end
    end
    STABLE.cursor[path], STABLE.missAt[path] = c, t
end

-- Player bodies have the same save id in every game, so a cable end in a body
-- is named by whose it is. In this game: "@jag" is the own body, "@du<slot>"
-- the socket on that player's puppet (peerpower.lua). On the wire both are
-- "@b<slot>" (the own slot for the own body), and each receiver turns that
-- into its own form (NP.fromWire); here they resolve to the local actors.
-- With one other player "@jag"/"@du" were simply swapped by the receiver; a
-- third player would have taken "@du" for its own body.
CFG.BODY_SOCKET = "ElectricSocket"
CFG.PUPPET_SOCKET = "VoyageModuleSocketView"
-- fn(slot) -> path of the socket actor on that player's puppet, or nil.
local puppetSocketPath = function() return nil end
-- While the pause menu is open the game hands out no save ids: the guest's copies got id 0,
-- were not found at the next state and were made again every second, a fan of stiff
-- cables from the socket (Zanek31 2026-12-07, 39 copies while the menu was open). Such a
-- copy is found by its path instead: key -> path. A field: the main chunk is at Lua's
-- limit of 200 locals.
M.unsaved = {}

-- What the module needs to know about the other players (M.peers, set by
-- main.lua before init). Kept in one table: the file is close to Lua's limit
-- of 200 locals.
local NP = { sockAt = -100, sockByPath = {}, sockN = 0, shapeKeys = {}, hooked = false }
NP.STABLE, NP.findStable = STABLE, findStable
-- key -> path: a switch that changed inside its quiet window, looked at again
-- when the window is over (NP.switchTick).
NP.switchRecheck = {}

-- The cable snapshot (P7): one walk over the world's cables per poll pass,
-- kept as paths (never UObjects, see the crash note at the cable section),
-- shared by the poll, the flow, the shapes and the host's join snapshot. In
-- one table for the same reason as NP. See pollCables for the rest.
--   list, at      the paths of the last walk and when it was taken
--   memoOn        socketKey may use ownerKey (inside the poll only)
--   ownerKey      socket owner address -> what socketKey made of it this pass
--   pawn, pawnAddr, pawnIsChar   the own pawn, read once per poll tick
--   fp, last      path -> fingerprint / { key, a, b, pass } of the last full read
--   GATE          the fingerprint gate on (false: every cable read in full)
--   RR            every cable is read in full at least every RR passes
--   BUDGET        seconds of cable work per tick
--   set, doubt    the paths of the last walk as a set; a path of it was not
--                 found since (CS.get): nothing more is asked by path until
--                 a new walk
--   flow          path -> { s, d, x, y, z, key } of the cables with flow, as
--                 the last finished pass read them (FLOW.send); nil before one
local CS = { list = {}, at = -100, memoOn = false, ownerKey = {}, fp = {}, last = {}, scratch = {}, passNo = 0,
    GATE = true, RR = 10, BUDGET = 0.002, stats = { full = 0, gated = 0, missed = 0, at = -100 }, set = {}, doubt = false }
-- Player bodies in cables (P8): path -> { a, b, pass } of every cable with a
-- puppet battery ("@du<slot>") or the own body ("@jag") at an end, filled by
-- the poll; peerpower reads it instead of walking every cable itself.
NP.bodyIdx, NP.bodyAt = {}, -100
-- Ticks of this module, and the last one in which a heavy part ran (a cable
-- poll tick, a charge or machine-state slice, a census slice, a snapshot
-- step): the join snapshot takes a tick without one (P6).
NP.tickNo, NP.heavy = 0, -1
-- Cable key -> true: a cable from the save that this game pulled an end out of
-- or moved while the other end stayed in. The others then swap theirs for a
-- copy, so this game holds the only real one and hands it over like one it
-- laid (NP.laidHere). Cleared when a player joins: it loads the save with the
-- real cable. present: slot -> true for the players whose puppet has come.
NP.keptReal, NP.present = {}, {}
-- At most one heavy scan per tick across the modules (slots.lua): the census
-- slices, the cable poll's walk and a cable shape round that must walk ask
-- for it. In NP: the local limit.
NP.slots = require("slots")

-- A player's puppet; without a slot any one of them.
function NP.puppet(slot)
    local P = M.peers
    if not P then return puppetOf and puppetOf() or nil end
    if slot then return P.puppet(slot) end
    return (P.any())
end

-- Is another player standing in this world?
function NP.together()
    local p = NP.puppet()
    return p ~= nil and p:IsValid()
end

-- Where the players are: the own pawn and every puppet.
function NP.centres()
    local list = {}
    local pawn = localPC().Pawn
    if pawn and pawn:IsValid() then list[#list + 1] = pawn:K2_GetActorLocation() end
    if M.peers then
        M.peers.each(function(_, actor) list[#list + 1] = actor:K2_GetActorLocation() end)
    else
        local p = NP.puppet()
        if p and p:IsValid() then list[#list + 1] = p:K2_GetActorLocation() end
    end
    return list
end

-- path -> slot of the body sockets on the puppets, and how many there are.
-- Asked for twice per cable in the sweep, so it is looked up a few times a
-- second and not per cable.
function NP.sockets()
    local t = now()
    if t >= NP.sockAt and t - NP.sockAt < 0.2 then return NP.sockByPath, NP.sockN end
    local byPath, n = {}, 0
    for _, slot in ipairs(M.peers and M.peers.ids() or {}) do
        local okP, path = pcall(puppetSocketPath, slot)
        if okP and path and not byPath[path] then byPath[path] = slot n = n + 1 end
    end
    NP.sockAt, NP.sockByPath, NP.sockN = t, byPath, n
    return byPath, n
end

-- A socket key of this game as it goes out: body ends by slot.
function NP.toWire(sockKey)
    if sockKey == "@jag#" .. CFG.BODY_SOCKET then
        -- Without a slot yet it stays "@jag", which the receiver reads as the sender.
        return net.me and ("@b" .. net.me .. "#" .. CFG.BODY_SOCKET) or sockKey
    end
    local slot = sockKey:match("^@du(%d+)#")
    if slot then return "@b" .. slot .. "#" .. CFG.BODY_SOCKET end
    return sockKey
end

-- A received socket key in this game's form; from is the sender's slot.
function NP.fromWire(sockKey, from)
    if not sockKey or sockKey:sub(1, 1) ~= "@" then return sockKey end
    local slot = tonumber(sockKey:match("^@b(%d+)#"))
    if not slot and sockKey:sub(1, 5) == "@jag#" then slot = from end
    if not slot then return sockKey end
    if slot == net.me then return "@jag#" .. CFG.BODY_SOCKET end
    return "@du" .. slot .. "#" .. CFG.PUPPET_SOCKET
end

-- The one other player when there is exactly one: who "the other" is for a
-- message that does not say who sent it.
function NP.soleOther()
    local ids = M.peers and M.peers.ids() or {}
    if #ids == 1 then return ids[1] end
    return nil
end

local function resolve(key)
    if key == "@jag" then
        local pawn = localPC().Pawn
        return (pawn and pawn:IsValid()) and pawn or nil
    elseif key:sub(1, 3) == "@du" then
        local path = puppetSocketPath(tonumber(key:sub(4)) or NP.soleOther())
        local a = path and StaticFindObject(path)
        return (a and a:IsValid()) and a or nil
    end
    local kind, rest = key:sub(1, 1), key:sub(2)
    if kind == "p" then
        local a = findStable(rest)
        if a and a:IsValid() then return a end
        return nil
    end
    -- A creature: the one this game shows for it, a guest's copy too (npc.shownFor).
    local npc = package.loaded.npc
    local na = npc and npc.shownFor and npc.shownFor("id" .. rest)
    if na then return na end
    local pc = props.findById(rest)
    local owner = pc and pc:GetOwner()
    if owner and owner:IsValid() then return owner end
    local path = M.unsaved[key]
    local a = path and StaticFindObject(path)
    if a and a:IsValid() then return a end
    M.unsaved[key] = nil
end

-- Switches ----------------------------------------------------------------

-- A switch inside a built module (a standing light's button) is a child actor
-- with its own save id, different in the two games (the switch was reported as
-- not found here, user 2026-11-30); it is keyed by the module's shared key and the
-- child component's name instead: c<module key>/<component>.
CFG.CHILD_CLASS = "/Script/Engine.ChildActorComponent"

local function switchKey(sw)
    local key = keyOf(sw)
    if key:sub(1, 1) ~= "i" then return key end
    local comp = sw.RootComponent:GetAttachParent()
    if not (comp and comp:IsValid() and comp:IsA(StaticFindObject(CFG.CHILD_CLASS))) then return key end
    local parent = comp:GetOwner()
    if not (parent and parent:IsValid()) then return key end
    return "c" .. keyOf(parent) .. "/" .. comp:GetFName():ToString()
end

local function resolveSwitch(key)
    if key:sub(1, 1) ~= "c" then return resolve(key) end
    local pkey, name = key:sub(2):match("^(.*)/([^/]+)$")
    local parent = pkey and resolve(pkey)
    if not parent then return nil end
    for _, e in ipairs(parent:K2_GetComponentsByClass(StaticFindObject(CFG.CHILD_CLASS)) or {}) do
        local c = e
        pcall(function() c = e:get() end)
        if c:GetFName():ToString() == name then
            local a = c.ChildActor
            if a and a:IsValid() then return a end
        end
    end
end

local switchQueue = {}

-- Buttons of one module whose names differ only in a trailing number.
function NP.groupOf(key)
    if key:sub(1, 1) ~= "c" then return nil end
    return "group " .. (key:gsub("%d+$", ""))
end

-- The hook only queues the path; all work happens on the mod tick. A UObject
-- kept from a hook until a later tick crashed UE4SS when Lua collected it.
local function onSwitch(ctx)
    switchQueue[#switchQueue + 1] = pathOf(ctx:get())
end

local function processSwitch(path)
    local sw = StaticFindObject(path)
    if not (sw and sw:IsValid()) then return end
    -- The boat's throttle and wheel are levers too; boat.lua syncs their value.
    -- Known by name (…BP_Throttle_C_0BP_Module_Generic_Switch_CSwitch): after
    -- the boat's main switch was flipped under UE4SS 4 the guest crashed inside
    -- UE4SS, and GetParentActor was the call to avoid (2026-11-15).
    local name = sw:GetFName():ToString()
    if name:find("BP_Throttle_C", 1, true) or name:find("BP_Steering_C", 1, true) then return end
    local on = sw:IsOn()
    local key = switchKey(sw)
    -- IsOn lags the lever, so a quick on-off from the peer looked like local
    -- changes and the two games bounced the switch between them. Not dropped
    -- for good: a press of our own in the window was never sent (audit #62),
    -- so the switch is looked at again when the window is over.
    if (quietSwitch[key] or 0) > now() then NP.switchRecheck[key] = path return end
    -- A wish just applied (audit #5): this is the game setting its loaded
    -- state over it, which the wish's check undoes; not a change to send.
    local w = NP.wishOf("switch", key)
    if w and w.applied then return end
    -- An engine's two buttons (SwitchEngine, SwitchEngine1) move together: one press
    -- is sent once, or the peer toggled the engine twice (bench 2026-12-05).
    local g = NP.groupOf(key)
    if g then
        for _, k in ipairs({ "sent " .. g, "got " .. g }) do
            local q = quietSwitch[k]
            if q and q.untilT > now() and q.on == on then
                -- The other button of our own press: wished too, or the 3 s
                -- check of a received line turned it back.
                if k == "sent " .. g then quietSwitch["want " .. key] = on end
                return
            end
        end
        quietSwitch["sent " .. g] = { untilT = now() + 0.5, on = on }
        for k in pairs(quietSwitch["members " .. g] or {}) do quietSwitch["want " .. k] = on end
    end
    -- Our press is what is wished now: the 3 s check of an earlier received
    -- line must not turn it back.
    quietSwitch["want " .. key] = on
    NP.wishDrop("switch", key)
    net.send("switch", key, on and 1 or 0)
    log.debug("switch %s -> %s", key, on and "on" or "off")
end

-- The switches the hook queued, and those that changed inside their quiet
-- window: when it is over, one that is not what was wished was pressed here
-- (an echo shows the wished state) and is sent now.
function NP.switchTick()
    local q = switchQueue
    switchQueue = {}
    for _, sw in ipairs(q) do
        local okS, errS = pcall(processSwitch, sw)
        if not okS then log.error("switch error: %s", tostring(errS)) end
    end
    for key, path in pairs(NP.switchRecheck) do
        if (quietSwitch[key] or 0) <= now() then
            NP.switchRecheck[key] = nil
            local want = quietSwitch["want " .. key]
            local s = StaticFindObject(path)
            if want ~= nil and s and s:IsValid() and s:IsOn() ~= want then
                local okS, errS = pcall(processSwitch, path)
                if not okS then log.error("switch error: %s", tostring(errS)) end
            end
        end
    end
end

local function tryHookSwitch()
    if switchHooked then return end
    local fn = StaticFindObject(CFG.SWITCH_FN)
    if not (fn and fn:IsValid()) then return end
    -- Post hooks never fire for blueprint functions in UE4SS 3.0.1; the state
    -- is read on the next tick instead, after the switch has changed.
    local ok, err = pcall(RegisterHook, CFG.SWITCH_FN, function(ctx)
        pcall(onSwitch, ctx)
    end)
    switchHooked = true
    if ok then log.debug("switch sync: %s", "ok") else log.error("switch sync: %s", tostring(err)) end
end

-- Once per world: after the host changed world the guest never asked again, so the
-- host's snapshot (cables missing from the guest's copy of the save) never came
-- (user 2026-11-30).
local readySent = false
local function sendReady()
    if isHost or readySent or not switchHooked then return end
    readySent = true
    -- To everyone: the host answers with its snapshot (to this game alone),
    -- and every game's gear, lamp and weapon effects are sent to us again on
    -- it. Their puppet of us is not made anew when only our world loads again.
    net.send("ready")
end

local function handleSwitch(msg)
    local key, on = msg[3], msg[4] == "1"
    -- A newer word replaces a wish for it (audit #5).
    NP.wishDrop("switch", key)
    local sw = resolveSwitch(key)
    -- Here but not indexed yet: flipped once props' next index pass is done (P18).
    -- Parked under the id findById actually missed: for a switch inside a module
    -- ("c<parentKey>/<component>") that is the parent module's, not the key's.
    local lookedUp = key:sub(1, 1) == "c" and key:sub(2):match("^(.*)/[^/]+$") or key
    if not sw and not NP.wishing and props.parkIfUnsure
        and props.parkIfUnsure("switch", lookedUp:sub(2), function() handleSwitch(msg) end) then return end
    if not sw then
        if not NP.wishing then log.warn("switch %s does not exist here", key) end
        NP.wishMiss("switch", key, msg)
        return
    end
    -- The boat's levers are boat.lua's (see processSwitch); never set from here.
    local name = sw:GetFName():ToString()
    if name:find("BP_Throttle_C", 1, true) or name:find("BP_Steering_C", 1, true) then return end
    -- A push button (elevator Up/Stop) sends on and off within a second; the off
    -- found IsOn still lagging and was dropped, so Stop stayed on here (bench
    -- 2026-12-05). The latest wish is checked again below.
    quietSwitch["want " .. key] = on
    if sw:IsOn() == on then return end
    quietSwitch[key] = now() + 1.5
    local g = NP.groupOf(key)
    local path = pathOf(sw)
    if g then
        local m = quietSwitch["members " .. g] or {}
        m[key] = true
        quietSwitch["members " .. g] = m
    end
    -- The engine's second button arriving 30-60 ms after the first found IsOn still
    -- lagging and toggled the engine back off: engines on in one game, off in the
    -- other until both players flipped them (issue #3, bench 2026-12-05).
    local got = g and quietSwitch["got " .. g]
    if got and got.untilT > now() and got.on == on then
        log.debug("switch %s: the button beside it already set %s", key, on and "on" or "off")
    else
        if g then quietSwitch["got " .. g] = { untilT = now() + 1.5, on = on } end
        -- TurnON/TurnOFF alone left the lever unchanged; ToggleSwitch is what the
        -- player's interaction calls.
        local ok, err = pcall(function() sw:ToggleSwitch() end)
        if not ok then
            log("switch %s: ToggleSwitch %s, trying TurnON/OFF", key, tostring(err))
            if on then sw:TurnON() else sw:TurnOFF() end
        end
        log.debug("switch %s set %s (direct %s)", key, on and "on" or "off", tostring(sw:IsOn()))
    end
    ExecuteInGameThreadWithDelay(3000, function()
        local s = StaticFindObject(path)
        if not (s and s:IsValid()) then return end
        local isOn = s:IsOn()
        local want = quietSwitch["want " .. key]
        log.debug("switch %s after 3 s: %s", key, tostring(isOn))
        if isOn and want == false then
            quietSwitch[key] = now() + 1.5
            -- TurnOFF, not ToggleSwitch: toggling a push button presses it again.
            pcall(function() s:TurnOFF() end)
            log.debug("switch %s stayed on although the other let go, switched off: %s", key, tostring(s:IsOn()))
        elseif g and want ~= nil and isOn ~= want and (quietSwitch["healed " .. g] or 0) < now()
            and quietSwitch["members " .. g] and next(quietSwitch["members " .. g], next(quietSwitch["members " .. g])) then
            -- Only buttons that come in pairs: a lone push button springs back by design.
            quietSwitch["healed " .. g] = now() + 2
            quietSwitch[key] = now() + 1.5
            quietSwitch["got " .. g] = { untilT = now() + 1.5, on = want }
            pcall(function() s:ToggleSwitch() end)
            log.debug("switch %s became %s although the other has %s, toggled again", key, isOn and "on" or "off", want and "on" or "off")
        end
    end)
end

-- Cables ------------------------------------------------------------------
-- A placed cable is a runtime actor that exists only in the game where it was
-- placed. Every second all cables are looked up afresh (holding UObject
-- references across ticks crashed UE4SS once the game freed them) and each
-- new cable or change in what its plugs are connected to is sent as
-- cable|key|class|socketA|socketB. The other game summons a cable of that
-- class if it has none with that key, maps the ids (props.alias), moves the
-- end spheres to the sockets and calls TryEstablishConnection.

CFG.CABLE_POLL_SECONDS = 1
local copies = {}           -- local save ids of cables summoned as copies -> slot of the player whose cable it is (true if unknown)
local shapeLast = {}        -- key -> the other game's last cable shape, given again to a remade copy
local lastPoll = 0
local cableStates               -- key -> state, nil until the first scan
local applyingCable = {}        -- key -> until time (echo guard)
local pendingCables = {}        -- summoned for the peer, waiting to be found

function CS.getSocket(cable, connector) return cable:GetSocket(connector) end

local function socketKey(cable, connector)
    local ok, sock = pcall(CS.getSocket, cable, connector)
    if not ok or not (sock and sock:IsValid()) then return "-" end
    local owner = sock:GetOwner()
    if not (owner and owner:IsValid()) then return "-" end
    local name = sock:GetFName():ToString()
    -- Inside the poll the pawn is read once per tick and what an owner is
    -- (puppet body, worn, or its key) once per pass: a module with several
    -- sockets, and every cable end in it, asked the same ten calls again (P7).
    local memo = CS.memoOn and CS.ownerKey
    local pawn, pawnAddr, pawnIsChar
    if memo then
        pawn, pawnAddr, pawnIsChar = CS.pawn, CS.pawnAddr, CS.pawnIsChar
    else
        pawn = localPC().Pawn
        if pawn and pawn:IsValid() then pawnAddr = pawn:GetAddress() else pawn = nil end
    end
    local ownerAddr = owner:GetAddress()
    if name == CFG.BODY_SOCKET and pawnAddr and ownerAddr == pawnAddr then return "@jag#" .. CFG.BODY_SOCKET end
    local e = memo and memo[ownerAddr]
    if not e then
        e = {}
        -- The socket on a puppet: that player's body.
        local byPath, n = NP.sockets()
        if n > 0 then e.du = byPath[pathOf(owner)] end
        -- Worn equipment (the backpack tank) is an actor only in the wearer's
        -- game; the other game found no socket and made no copy of a fuel cable
        -- to it (2026-11-20). Sent as "@rygg", a loose end at the puppet's back.
        -- Only while the own pawn is the character: at the wheel the pawn is the boat,
        -- every module on it hangs on the pawn, and all the boat's cables went out as
        -- loose ends at the back (2026-11-21).
        if not e.du and pawnAddr and ownerAddr ~= pawnAddr then
            if pawnIsChar == nil then pawnIsChar = pawn:GetClass():GetFName():ToString():find("FirstPersonCharacter", 1, true) ~= nil end
            if pawnIsChar then
                local att = owner:GetAttachParentActor()
                if att and att:IsValid() and att:GetAddress() == pawnAddr
                    and not owner.RootComponent:GetAttachSocketName():ToString():find("hand", 1, true) then
                    e.rygg = true
                end
            end
        end
        if not e.du and not e.rygg then e.key = keyOf(owner) end
        if memo then memo[ownerAddr] = e end
    end
    if e.du then return "@du" .. e.du .. "#" .. CFG.PUPPET_SOCKET end
    if e.rygg then return "@rygg#" .. name end
    return e.key .. "#" .. name
end

-- With one end loose, GetSocket reports the plugged end's socket for both
-- connectors; the end closer to that socket is the plugged one.
local CABLE_LIB = "/Script/Voyage.Default__VoyageMiscBlueprintFunctionLibrary"
local findSocket             -- defined below

local function plugsOf(cable)
    local a, b = socketKey(cable, cable.ConnectorMeshA), socketKey(cable, cable.ConnectorMeshB)
    if a ~= "-" and a == b then
        local sock = cable:GetSocket(cable.ConnectorMeshA)
        local s = sock:K2_GetComponentLocation()
        local function d(c)
            local l = c:K2_GetComponentLocation()
            return (l.X - s.X) ^ 2 + (l.Y - s.Y) ^ 2 + (l.Z - s.Z) ^ 2
        end
        if d(cable.SphereA) <= d(cable.SphereB) then b = "-" else a = "-" end
    end
    return a, b
end

-- The game's ConnectCable writes past its own memory for a cable that has
-- more segments than the way between the two sockets (read in the game's code
-- and in two crash dumps, 2026-12-16, 21:32 and 21:44): it counts one segment
-- per 20 cm of that way, sets the cable to that count, makes room for twice
-- the count, and then moves the old points up by the count. Old points that do
-- not fit land in whatever lies behind: a crash at once for a long cable, and
-- for a short one broken memory that may crash the game anywhere later.
-- So: only for a cable whose points fit. A fresh one has 9 (it fits from
-- 1.6 m on); below two segments nothing is moved, and any cable fits.
NP.PLUG_SEGMENTS_PER_CM = 0.05
function NP.plugFits(cable, dist)
    local need = math.floor(dist * NP.PLUG_SEGMENTS_PER_CM)
    if need <= 1 then return true, 0, need end
    local ok, n = pcall(function() return math.max(#cable.Cable.Particles, (cable.Cable.NumSegments or 0) + 1) end)
    if not ok then return false, -1, need end
    return n <= need + 1, n, need
end

-- The way between two sockets in cm, nil when one is not here.
function NP.span(sockA, sockB)
    local sa, sb = findSocket(sockA), findSocket(sockB)
    if not (sa and sb) then return nil end
    local ok, d = pcall(function()
        local a, b = sa:K2_GetComponentLocation(), sb:K2_GetComponentLocation()
        return math.sqrt((a.X - b.X) ^ 2 + (a.Y - b.Y) ^ 2 + (a.Z - b.Z) ^ 2)
    end)
    return ok and d or nil
end

-- Is a socket not at its place yet? In the second its zone loaded, one end of
-- a 12 m cable was 13.9 km from the other (2026-12-16, 21:31:44): the game
-- made the cable that long, and that length went out to the others. Far more
-- than the sender's cable reaches is no real way; a cable stretches a little
-- and a module may stand somewhat off here, hence twice the length and 10 m.
function NP.apart(dist, len)
    if not dist then return false end
    if len and len > 0 then return dist > 2 * len + 1000 end
    return dist > CFG.MAX_CABLE_CM
end

-- Plugs both ends through the game. True when the cable then sits as wanted.
function M.plugBoth(cable, sockA, sockB)
    if sockA == "-" or sockB == "-" then return false end
    local a0, b0 = plugsOf(cable)
    if a0 == sockA and b0 == sockB then return true end
    local sa, sb = findSocket(sockA), findSocket(sockB)
    if not (sa and sb) then return false end
    local lib = StaticFindObject(CABLE_LIB)
    if not (lib and lib:IsValid()) then return false end
    local dist = NP.span(sockA, sockB)
    if not dist then return false end
    local fits, n, need = NP.plugFits(cable, dist)
    if not fits then
        if log.debugOn then log.debug("cable: %d points do not fit a way of %d segments (%.0f cm), not plugged through ConnectCable", n, need, dist) end
        return false
    end
    local crumb = require("crumb")
    local crumbed = crumb.at(string.format("cable plug: %d points, %d segments", n, need))
    local okC = pcall(function() lib:ConnectCable(cable, sa, sb) end)
    if crumbed then crumb.close("cable plug") end
    if not okC then return false end
    local a, b = plugsOf(cable)
    return a == sockA and b == sockB
end

-- Unplugs through the game every end that is in here but wanted out ("-").
-- True when the cable then sits as wanted (sockA, sockB).
function M.unplugEnds(cable, sockA, sockB, hereA, hereB)
    local lib = StaticFindObject(CABLE_LIB)
    if not (lib and lib:IsValid()) then return false end
    local any = false
    for i, conn in ipairs({ cable.ConnectorMeshA, cable.ConnectorMeshB }) do
        local want, here = i == 1 and sockA or sockB, i == 1 and hereA or hereB
        if want == "-" and here ~= "-" then
            local sock = cable:GetSocket(conn)
            if sock and sock:IsValid() and pcall(function() lib:DisconnectCableFromSocket(sock, false) end) then any = true end
        end
    end
    if not any then return false end
    local a, b = plugsOf(cable)
    return a == sockA and b == sockB
end

local function stateOf(cable)
    local a, b = plugsOf(cable)
    return string.format("%s|%s|%s", tostring(cable:IsConnected()), a, b)
end

local function allCables()
    -- 0x30: no class defaults or templates (see boxes.scan).
    local ok, found = pcall(native.all, "ModulesConnectCable", 0x30)
    local list = {}
    for _, c in ipairs((ok and found) or {}) do
        local okV, valid = pcall(function() return c:IsValid() and not c:GetFullName():find("Default__", 1, true) end)
        if okV and valid then list[#list + 1] = c end
    end
    return list
end

function CS.cablePath(c)
    if not c:IsValid() then return nil end
    local full = c:GetFullName()
    if full:find("Default__", 1, true) then return nil end
    return full:match("%S+%s+(%S+)")
end

-- One walk: the paths of every cable. 0x30 as in allCables.
function CS.snapshot()
    local ok, found = pcall(native.all, "ModulesConnectCable", 0x30)
    local list, set = {}, {}
    for _, c in ipairs((ok and found) or {}) do
        local okP, path = pcall(CS.cablePath, c)
        if okP and path then list[#list + 1] = path set[path] = true end
    end
    CS.list, CS.set, CS.at, CS.doubt = list, set, now(), false
    return list
end

-- A cable of a walk's list by its path: every pass over such a list asks
-- here. nil when the cable is gone; nil and true when that cannot be said
-- before the next walk (the caller keeps its place and comes again).
-- The host sailed off at full throttle, a base unloaded, and the flow round
-- asked for every cable path of the last walk one by one: 182 paths not found
-- in one tick, 2476 ms, the host stood for 1.3 s and every guest saw it
-- (reports 20261214; the sweep and the shapes asked for the same paths over
-- the next ticks). A path that is not there is the dearest lookup there is
-- (13-19 ms each in that session), and one missing path says the walk is out
-- of date: after the first, nothing is asked by path until a new walk has been
-- taken (CS.heal, at most one walk a tick through slots.lua), and what that
-- walk no longer has is gone without being asked for. So one walk costs at
-- most one path that is not found, however much of the world has unloaded.
function CS.get(path)
    if not CS.set[path] then return nil end
    if CS.doubt then return nil, true end
    local c = StaticFindObject(path)
    if c and c:IsValid() then return c end
    CS.set[path], CS.doubt = nil, true
    CS.stats.missed = CS.stats.missed + 1
    return nil
end

-- The latest walk when it is at most maxAge s old (the poll takes one every
-- second), else a new one: the poll waits while copies are summoned.
function CS.paths(maxAge)
    if not CS.stale(maxAge) then return CS.list end
    return CS.snapshot()
end

-- Would CS.paths(maxAge) walk? (A new world's clock may start below CS.at.)
function CS.stale(maxAge)
    local t = now()
    return not (CS.at <= t and t - CS.at <= maxAge)
end

-- fn(cable, path) for every cable of the latest walk that is still there.
-- Cut short at the first path that is not found (CS.get): for a count in a
-- log line (M.cablesNear), not for anything that must see every cable.
function CS.each(maxAge, fn)
    for _, path in ipairs(CS.paths(maxAge)) do
        local c, wait = CS.get(path)
        if wait then return end
        if c then fn(c, path) end
    end
end

local function className(obj) return obj:GetClass():GetFName():ToString() end

-- A summoned cable has the class defaults for its length; the length of the
-- original comes from the cable item and is sent along, otherwise the copy is
-- too short and snaps (and the game destroys it) when an end is pulled.
local function lengthOf(c)
    return string.format("%.1f", c.MaxLength or 0), string.format("%.1f", c.Cable.CableLength or 0)
end

-- A loose end is only in the player's hand when it is close to them; a cable
-- pulled out by the boat sailing off lies where it fell.
CFG.HELD_RADIUS = 400
-- HELD_AFTER: seconds in the world before proximity counts as held (see looseEnd).
-- FOLLOW_MAX: cm between a followed end's puppet and the plugged end (see FZ.followEnds).
NP.HELD_AFTER, NP.FOLLOW_MAX = 30, 15000
function NP.tooFar(a, b)
    return (a.X - b.X) ^ 2 + (a.Y - b.Y) ^ 2 + (a.Z - b.Z) ^ 2 > NP.FOLLOW_MAX ^ 2
end

-- In the hand is what the player's grab component holds: an end dropped next
-- to the player was within the radius and stayed in the puppet's hand at the
-- other (user 2026-11-30). The radius is the fallback if the grab cannot be read.
local function grabbing(c)
    local pawn = localPC().Pawn
    local g = pawn:GetComponentByClass(StaticFindObject("/Script/Voyage.PhysicsGrabComponent"))
    if not (g and g:IsValid()) then return nil end
    if not g:IsGrabbing() then return false end
    local comp = g.GrabbedComponent:Get()
    local o = comp and comp:IsValid() and comp:GetOwner()
    return o and o:IsValid() and o:GetAddress() == c:GetAddress() or false
end

NP.grabbing = grabbing

local function looseEnd(c, a, b)
    if (a == "-") == (b == "-") then return "0", "", "", "" end
    local sphere = a == "-" and c.SphereA or c.SphereB
    local l = sphere:K2_GetComponentLocation()
    local held = "0"
    local okG, g = pcall(grabbing, c)
    if okG and g ~= nil then
        held = g and "1" or "0"
    elseif NP.worldSince and now() - NP.worldSince >= NP.HELD_AFTER then
        -- Not in the first seconds in the world: a joiner standing among the
        -- cables of blueprints its game had just built sent 15 ends as held,
        -- and the host's copies followed its puppet out to sea (user 2026-12-10).
        pcall(function()
            local p = localPC().Pawn:K2_GetActorLocation()
            if (p.X - l.X) ^ 2 + (p.Y - l.Y) ^ 2 + (p.Z - l.Z) ^ 2 < CFG.HELD_RADIUS ^ 2 then held = "1" end
        end)
    end
    return held, string.format("%.0f", l.X), string.format("%.0f", l.Y), string.format("%.0f", l.Z)
end

local heldSent = {}          -- key -> held as last sent for an own cable with a loose end

-- A gyro's anchor: the hook end of its line (BP_ModuleCable_Hook_C) is fastened
-- to a small anchor piece, BP_Hook_Attachment_C, an actor of its own that the
-- game places on the surface (the boat's deck) and fastens to it; the line's
-- end sphere hangs on its StaticMesh (read live 2026-12-14). The mod sent the
-- line with a loose end only, so the others saw the line into the deck without
-- the piece, and the gyro was moored in the owner's game only: moored by the
-- guest, the host flew off (user 2026-12-14). Sent as the line's last field,
-- "boatKey;x;y;z;pitch;yaw;roll;ex;ey;ez;ep;eyaw;er", "" without one: the piece's
-- pose on the boat (in the world, boatKey "", when it is on none), and the
-- line's end on the piece's mesh. On the boat, not in the world: the boat is
-- never at the same place in two games while it moves.
-- The line's own note of the piece (SpawnedAttachments) is left alone: the
-- header calls it a soft pointer, but it is 0x50 bytes, the size of a set, not
-- the 0x28 of one; writing a pointer there would write over the game's memory.
NP.HOOK_CLASS = "BP_Hook_Attachment_C"
NP.HOOK_PATH = "/Game/Blueprints/Cables/BP_Hook_Attachment.BP_Hook_Attachment_C"
NP.hookSent = {}             -- key -> the piece (NP.pieceId) as last sent for an own line
function NP.kml() return StaticFindObject("/Script/Engine.Default__KismetMathLibrary") end
-- The anchor piece a line's loose end hangs on, the part it hangs on and the end.
function NP.pieceOf(c, a, b)
    if (a == "-") == (b == "-") then return nil end
    local sphere = a == "-" and c.SphereA or c.SphereB
    local parent = sphere:GetAttachParent()
    local piece = parent and parent:IsValid() and parent:GetOwner()
    if not (piece and piece:IsValid() and piece:GetClass():GetFName():ToString() == NP.HOOK_CLASS) then return nil end
    return piece, parent, sphere
end
-- The boat the piece is fastened to and its key, or nil.
function NP.pieceBoat(piece)
    local ok, on, key = pcall(function()
        local on = piece:GetAttachParentActor()
        local bt = require("boat")
        if on and on:IsValid() and bt.isBoat(on) then return on, bt.keyOf(on) end
    end)
    if ok and on and key then return on, key end
    return nil
end
-- Which piece a line hangs on, for "has it changed since it was sent".
function NP.pieceId(c, a, b)
    local piece = NP.pieceOf(c, a, b)
    if not piece then return "" end
    local _, key = NP.pieceBoat(piece)
    return pathOf(piece) .. "@" .. (key or "")
end
function NP.hookOf(c, a, b)
    local piece, part, sphere = NP.pieceOf(c, a, b)
    if not piece then return "" end
    local kml = NP.kml()
    local l, r = piece:K2_GetActorLocation(), piece:K2_GetActorRotation()
    local boat, boatKey = NP.pieceBoat(piece)
    if boat then
        local tf = boat:GetTransform()
        l, r = kml:InverseTransformLocation(tf, l), kml:InverseTransformRotation(tf, r)
    end
    local pt = part:K2_GetComponentToWorld()
    local el = kml:InverseTransformLocation(pt, sphere:K2_GetComponentLocation())
    local er = kml:InverseTransformRotation(pt, sphere:K2_GetComponentRotation())
    return string.format("%s;%.1f;%.1f;%.1f;%.1f;%.1f;%.1f;%.1f;%.1f;%.1f;%.1f;%.1f;%.1f", boatKey or "",
        l.X, l.Y, l.Z, RotP(r), r.Yaw, r.Roll, el.X, el.Y, el.Z, RotP(er), er.Yaw, er.Roll)
end

-- A weapon is an actor only in its owner's game; at the other the end went to
-- the body socket too and the cable looped into it twice (electric pistol,
-- 2026-11-18). It is sent as a loose end in the hand, which the other game
-- keeps at the puppet's hand.
local function weaponSocket(sk) return sk ~= "-" and sk:find("DA_Weapon_", 1, true) ~= nil end

-- to: the one player it is for (the host's snapshot); without it, everyone.
-- Only a send to everyone (a change made here) marks the cable for shapes:
-- the snapshot repeats the state for a newcomer whose save has the cable real.
-- The last field says who holds the loose end when that is not the sender: a
-- copy end that follows another player's puppet here (the host's snapshot is
-- all a newcomer hears about a cable some other guest is holding).
local function sendCable(key, c, a, b, to)
    -- As read here, before the weapon and back sockets are written as "-".
    NP.plugsSent[key] = a .. "|" .. b
    local weapon = weaponSocket(a) or weaponSocket(b)
    if weaponSocket(a) then a = "-" end
    if weaponSocket(b) then b = "-" end
    local back = false
    if a:sub(1, 6) == "@rygg#" then a, back = "-", true end
    if b:sub(1, 6) == "@rygg#" then b, back = "-", true end
    local maxLen, len = lengthOf(c)
    local okL, held, x, y, z = pcall(looseEnd, c, a, b)
    if not okL then held, x, y, z = "1", "", "", "" end
    if weapon then held = "1" end
    if back then held = "2" end
    heldSent[key] = held
    local holder = ""
    local f = NP.follow[key]
    if f and f.from and (a == "-") ~= (b == "-") then
        held, holder = f.back and "2" or "1", tostring(f.from)
    end
    -- Shapes are only sent for cables this game has told the others about:
    -- nobody else can have a copy of one it never sent (see sendShapes).
    -- Not for the join snapshot (to set): the newcomer loaded a save made
    -- for its join and has the cable real, no copy; marked there, the host
    -- read and sent every save cable's shape to everyone (audit #36).
    if not to then NP.shapeKeys[key] = true end
    local okC, consumed = pcall(function() return c.ItemsConsumed end)
    local okK, hook = pcall(NP.hookOf, c, a, b)
    if not okK then log.debug("cable %s: anchor piece not read: %s", key, tostring(hook)) end
    hook = okK and hook or ""
    if not to then
        local okP, piece = pcall(NP.pieceId, c, a, b)
        NP.hookSent[key] = okP and piece or ""
    end
    local class = pathOf(c:GetClass())
    a, b = NP.toWire(a), NP.toWire(b)
    consumed = okC and tostring(consumed) or ""
    if type(to) == "table" then
        -- The join snapshot for several waiting players: read once, sent to each.
        for _, slot in ipairs(to) do net.sendTo(slot, "cable", key, class, a, b, maxLen, len, held, x, y, z, consumed, holder, hook) end
    elseif to then
        net.sendTo(to, "cable", key, class, a, b, maxLen, len, held, x, y, z, consumed, holder, hook)
    else
        -- A change made here: a wish for the cable is older (audit #5).
        NP.wishDrop("cable", key)
        net.send("cable", key, class, a, b, maxLen, len, held, x, y, z, consumed, holder, hook)
    end
end

-- A copy of a mooring line in the game that only follows the boat pulled
-- that game's boat, and the mod put the boat back every frame: the boat
-- bounced at the quay for whoever had not moored (14-28 cm per frame,
-- 2026-11-16). There the copy hangs slack; in the game that moves the boat it
-- has the owner's length.
-- Set every frame (NP.taut, M.frame) after the boat and the creature are
-- placed, so 20 cm is enough to never pull. Set every 0.5 s with 1 m of
-- slack, the line to the moving whale was over-stretched and then given
-- metres of slack in one jump, and it whipped about in the follower's game
-- while it was taut in the owner's (2026-12-17).
CFG.MOORING_SLACK = 20
NP.taut = {}                -- cable path -> { c = copy, len } plugged at both ends here
-- .c is a hold (native.heldFields): read every frame, and a copy freed between
-- two frames (removed, streamed out) answers nil instead of IsValid in freed memory.
NP.tautEntry = native.heldFields("c")
local mooringCopies = {}    -- cable path -> the owner's length
local mooringPlugged = {}   -- cable path -> true once seen in at both ends here
-- When the mod removes a mooring line, the boat brings back its own built-in
-- line at once, already plugged into the quay. Taken for the player's doing
-- it was sent, the other game's copy clashed with its own returned line, was
-- removed, and the lines went round in a loop (2026-11-18). A line appearing
-- where the mod just emptied a socket is the game's own and is never sent.
local emptiedAt = {}        -- socket key -> time the mod emptied it
CFG.RETURN_SECONDS = 5
local returned = {}         -- cable key -> time until its changes are not sent
local function noteEmptied(a, b)
    if a and a ~= "-" then emptiedAt[a] = now() end
    if b and b ~= "-" then emptiedAt[b] = now() end
end

local function weMoveBoat()
    local ok, res = pcall(function()
        local boat = require("boat")
        for key in pairs(boat.list()) do return not boat.peerControls(key) end
        return isHost
    end)
    if ok then return res end
    return isHost
end

local function mooringLength(c, len)
    if weMoveBoat() then c.Cable.CableLength = len return end
    local a, b = c.SphereA:K2_GetComponentLocation(), c.SphereB:K2_GetComponentLocation()
    local span = math.sqrt((a.X - b.X) ^ 2 + (a.Y - b.Y) ^ 2 + (a.Z - b.Z) ^ 2)
    c.Cable.CableLength = math.max(len, span + CFG.MOORING_SLACK)
end

CFG.SEGMENT_CM = 12
NP.longer = {}     -- path of a copy given more segments than it was made with
-- The longest a copy is made. Nothing of the game's: a cable state of 13.9 km
-- came from a guest (2026-12-16, see NP.apart), and a copy that long is
-- 115,000 segments the game would simulate. 1 km is ten times the longest
-- cable a player has reported (90 m).
CFG.MAX_CABLE_CM = 100000
local function setLength(c, maxLen, len)
    local ok, err = pcall(function()
        c.bCanSnapFromStretching = false
        if maxLen and maxLen > 0 then c.MaxLength = maxLen c.MaxLengthBase = maxLen end
        if not (len and len > 0) then return end
        if len > CFG.MAX_CABLE_CM then
            log.warn("cable %s: length %.0f cm from another player is impossible, made %d cm long",
                tostring(c:GetFName():ToString()), len, CFG.MAX_CABLE_CM)
            len = CFG.MAX_CABLE_CM
        end
        if c.bMooringCable then
            mooringCopies[c:GetFullName():match("%S+%s+(%S+)")] = len
            mooringLength(c, len)
        else
            -- The game saves the segments, not CableLength: copies given only
            -- the length came back 96 cm long after loading (2026-11-17).
            -- One segment is 12 cm; a negative count removes.
            local steps = math.floor((len - (c.Cable.CableLength or 0)) / CFG.SEGMENT_CM + 0.5)
            if steps ~= 0 then
                c:AddSegments(0, steps)
                if steps > 0 then NP.longer[pathOf(c)] = true end
            end
        end
    end)
    if not ok then log.error("cable length: %s", tostring(err)) end
end

NP.anchorIn = {}             -- cable path -> the vehicle socket a copy of an anchor line was seen in
-- Was a copy that is out of its vehicle's socket taken out by this player? The
-- socket is still here (the vehicle has not unloaded) and the line is in hand.
-- Taken out means in this player's hand (the grab component holds the line):
-- an end within reach was not enough. The game here cannot plug a single end,
-- so the copy of the host's gyro line hung loose at the gyro's socket, and the
-- guest standing by on deck counted as having taken it off; its removal went
-- out, and the host's real line was taken away 1-3 s after each laying while
-- the boat and gyro jumped (user 2026-12-18, 01:57-01:58).
function NP.takenHere(c, sock)
    local ok, res = pcall(function()
        local s = findSocket(sock)
        return s ~= nil and s:IsValid() and NP.grabbing(c) == true
    end)
    return ok and res == true
end

local lastMooringCheck = 0
local function keepMooringCopies()
    if now() - lastMooringCheck < 0.5 then return end
    lastMooringCheck = now()
    for path, len in pairs(mooringCopies) do
        local c = StaticFindObject(path)
        local okP, a, b = false, nil, nil
        if c and c:IsValid() then okP, a, b = pcall(plugsOf, c) end
        -- Our copy of their mooring line, unplugged here: it stood stiff at
        -- full length (2026-11-18). It is removed; the removal reaches the
        -- owner, who removes the line too, and both boats get their own
        -- built-in line back.
        if okP and a ~= "-" and b ~= "-" then mooringPlugged[path] = true end
        -- A gyro's anchor line: one end in the gyro, the hook end loose by
        -- design. It was taken for a line that never got into both sockets
        -- and removed 5 s later, so the others never saw it (2026-12-14).
        local okV, gyro = false, nil
        if okP then okV, gyro = pcall(function() return require("vehicles").anchorOf(a, b) end) end
        local anchorLine = okV and gyro
        -- One that never got into both: here a line of this game's own holds the
        -- boat's socket, laid at the same moment (host and guest moored with the
        -- same boat socket within a second, 2026-12-10). It stayed plugged into
        -- the quay beside that line, two lines in one socket. Removed without
        -- telling anyone: the other's line is theirs to keep.
        local since = NP.moorSince[path] or now()
        NP.moorSince[path] = since
        if anchorLine then
            NP.anchorIn[path] = a ~= "-" and a or b
            pcall(function() c.Cable.CableLength = math.min(len, CFG.MAX_CABLE_CM) end)
        elseif okP and a == "-" and b == "-" and NP.anchorIn[path] and NP.takenHere(c, NP.anchorIn[path]) then
            -- Taken off the gyro by this player. It was removed here as a line
            -- that never got in, and nobody was told: in the other games it
            -- stayed, held the gyro's socket, and every later line into that
            -- socket failed there (logs 2026-12-14, 23:09-23:24). Its removal
            -- now goes out as any other's, and the owner removes the line.
            mooringCopies[path], mooringPlugged[path], NP.moorSince[path], NP.anchorIn[path] = nil, nil, nil, nil
            require("persist").destroy(c)
            log.debug("mooring %s: taken off the vehicle here, copy removed", path:match("[^.]+$"))
        elseif okP and (a == "-" or b == "-") and not mooringPlugged[path] and now() - since > NP.MOOR_HALF then
            mooringCopies[path], NP.moorSince[path], NP.anchorIn[path] = nil, nil, nil
            pcall(function()
                local pc = c:GetComponentByClass(StaticFindObject(CFG.PERSIST_CLASS))
                local id = pc and pc:IsValid() and pc.PersistentUniqueId
                if id and id ~= 0 then props.suppressGone(tostring(id)) end
            end)
            require("persist").destroy(c)
            log("mooring %s: the copy never got into both sockets (%s|%s), removed", path:match("[^.]+$"), tostring(a), tostring(b))
        elseif okP and (a == "-" or b == "-") and mooringPlugged[path] then
            mooringCopies[path], mooringPlugged[path], NP.moorSince[path] = nil, nil, nil
            noteEmptied(a, b)
            require("persist").destroy(c)
            log.debug("mooring %s: unplugged here, copy removed", path:match("[^.]+$"))
        elseif c and c:IsValid() then
            pcall(mooringLength, c, len)
            NP.taut[path] = (okP and a ~= "-" and b ~= "-" and not weMoveBoat()) and NP.tautEntry({ c = c, len = len }) or nil
        else
            mooringCopies[path], NP.moorSince[path], NP.anchorIn[path] = nil, nil, nil
        end
    end
end

NP.copies, NP.setLength, NP.keepMooringCopies = copies, setLength, keepMooringCopies

NP.plugsSent = {}   -- cable key -> "a|b" as last sent to the others
NP.wanted = {}      -- cable key -> "a|b" the other player has, until this game has them too
NP.notFollowed = {} -- cable key -> the state last logged as not followed (one log line each)

-- Is an end of this state ("a|b|len") in a socket on a creature another game
-- runs (npc.lua's owner)? Known by the socket's save id being an npc's key.
function NP.othersNpc(st)
    local ok, res = pcall(function()
        local npc = require("npc")
        if not (npc.ownerOf and npc.known) then return false end
        for sk in (st or ""):gmatch("[^|]+") do
            local id = sk:match("^i(%-?%d+)#")
            local o = id and npc.known("id" .. id) and npc.ownerOf("id" .. id)
            if o and o ~= net.me then return true end
        end
        return false
    end)
    return ok and res == true
end

-- Does the game still have ModulesConnectCable:TryEstablishConnection? Asked
-- of the game once, by the function's own object, not by its version: Update 8
-- removed it, and every call failed with "attempt to call a TrivialObject".
function NP.hasTry()
    if NP.tryKnown == nil then
        local ok, f = pcall(StaticFindObject, "/Script/Voyage.ModulesConnectCable:TryEstablishConnection")
        NP.tryKnown = (ok and f and f:IsValid()) and true or false
        log.info("cable: the game %s TryEstablishConnection", NP.tryKnown and "has" or "has no")
    end
    return NP.tryKnown
end

-- A mooring line pulls the boat only in the game that moves it; in the other
-- the line reels in without the boat coming, and its length yanked the boat
-- (2026-11-16). Whoever handles a mooring line therefore takes the boat over,
-- unless the other player is driving it.
-- The plug text before a change ("a|b|n"): was it a vehicle's anchor line?
function NP.anchorWas(prev)
    local a, b = tostring(prev or ""):match("^([^|]*)|([^|]*)")
    if not a then return nil end
    local ok, key = pcall(function() return require("vehicles").anchorOf(a, b) end)
    return ok and key or nil
end

local function claimBoatForMooring(c, key, prev)
    local ok, moor = pcall(function() return c.bMooringCable end)
    if not (ok and moor) then return end
    -- A gyro's anchor line moors no boat: laying one took the boat over. Taken
    -- out, its plugs are "-|-" and no longer tell, so the ones before count too:
    -- a gyro line out at a guest's join handed the boat to that guest
    -- (user 2026-12-18).
    local okA, gyro = pcall(function() return require("vehicles").anchorOf(plugsOf(c)) end)
    if (okA and gyro) or NP.anchorWas(prev) then return end
    local okB, err = pcall(function() require("boat").claim("mooring " .. key) end)
    if not okB then log.error("cable %s: boat could not be taken over: %s", key, tostring(err)) end
end

-- Cables also appear when a part of the world streams in (the boat is its own
-- level instance and loads after the first scan). Such a cable is not one a
-- player just laid out: it is taken as it is, and given a few seconds to plug
-- into its sockets before changes count. Only a cable that appears close to
-- the local player once the world has settled is sent as new.
CFG.SETTLE_SECONDS, CFG.NEW_CABLE_RADIUS, CFG.LOAD_GRACE = 5, 1500, 60
local baselineAt, settling = nil, {}

local function nearPlayer(c)
    local pawn = localPC().Pawn
    if not (pawn and pawn:IsValid()) then return false end
    local p, l = pawn:K2_GetActorLocation(), c:K2_GetActorLocation()
    return (p.X - l.X) ^ 2 + (p.Y - l.Y) ^ 2 + (p.Z - l.Z) ^ 2 < CFG.NEW_CABLE_RADIUS ^ 2
end

-- A cable end plugged in by the local player is within reach of them. Loaded
-- cables also plug themselves in when a module streams in (the guest's two
-- cables, 15.6 m, went into a guest-only module and stood up through the
-- host's deck, 2026-11-16); those are not sent.
CFG.PLUG_REACH = 600

local function endNearPlayer(c)
    local pawn = localPC().Pawn
    if not (pawn and pawn:IsValid()) then return false end
    local p = pawn:K2_GetActorLocation()
    for _, sphere in ipairs({ c.SphereA, c.SphereB }) do
        local l = sphere:K2_GetComponentLocation()
        if (p.X - l.X) ^ 2 + (p.Y - l.Y) ^ 2 + (p.Z - l.Z) ^ 2 < CFG.PLUG_REACH ^ 2 then return true end
    end
    return false
end

NP.endNear = endNearPlayer

-- Neither end within UNPLUG_REACH of the own player. A player lets go of an
-- end in hand (0 m); a mooring line let go reels into its socket, at most its
-- length off (MOOR_MAX_SPAN, 21 m), and the player may have stepped back a few
-- metres meanwhile. The world unloads things hundreds of metres away. False
-- when the own player is not there (loading): then nothing is decided here.
CFG.UNPLUG_REACH = 5000
function NP.farFromPlayer(c)
    local pawn = localPC().Pawn
    if not (pawn and pawn:IsValid()) then return false end
    local p = pawn:K2_GetActorLocation()
    for _, sphere in ipairs({ c.SphereA, c.SphereB }) do
        local l = sphere:K2_GetComponentLocation()
        if (p.X - l.X) ^ 2 + (p.Y - l.Y) ^ 2 + (p.Z - l.Z) ^ 2 < CFG.UNPLUG_REACH ^ 2 then return false end
    end
    return true
end

local function plugCount(st)
    local a, b = st:match("^(.-)|(.-)|")
    if not a then return 0 end
    return (a ~= "-" and 1 or 0) + (b ~= "-" and 1 or 0)
end

-- The boat's built-in line comes back plugged into the bollard it started at. Once
-- the boat had slid 15 m along the quay that line was stretched past its length:
-- given physics at the release the boat was yanked about and threw the player off,
-- and the other game's copy could not be plugged in and was made again every
-- second (user 2026-11-22). A line plugged at both ends farther apart than it can
-- reach (2000 cm at most) is let go at the quay end, as when a player lets go of it.
CFG.MOOR_MAX_SPAN = 2100
local function stretchedOff(c, key, a, b)
    local pa, pb = c.SphereA:K2_GetComponentLocation(), c.SphereB:K2_GetComponentLocation()
    local span = math.sqrt((pa.X - pb.X) ^ 2 + (pa.Y - pb.Y) ^ 2 + (pa.Z - pb.Z) ^ 2)
    if span <= CFG.MOOR_MAX_SPAN then return false end
    local quay = a:find("Socket_Female", 1, true) and a or b:find("Socket_Female", 1, true) and b
    local sock = quay and M.findSocket(quay)
    if not (sock and sock:IsValid()) then return false end
    local ok = pcall(function() sock:ReleaseSocketCable(localPC().Pawn) end)
    log("cable %s: mooring line stretched %.0f cm, dropped at the quay: %s", tostring(key), span, ok and "ok" or "error")
    return ok
end

-- F on a socket (a tank's in/out/balance) is VoyageModuleComponent:
-- SocketInteractAction, and the mode lives inside the module, not in the
-- cable: each game pumped diesel its own way (2026-11-23). What goes out is
-- the mode the socket has after the press (sockst: ModuleSocketComponent.Port.Type,
-- 0 both ways, 1 in, 2 out), never "switch": one press lost or crossed left the
-- games apart for good. Only a press that does not show there is repeated in
-- the other game as before (sockact).
CFG.SOCKET_ACT_FN = "/Script/Voyage.VoyageModuleComponent:SocketInteractAction"
CFG.MODULE_CLASS = "/Script/Voyage.VoyageModuleComponent"
local socketActHooked, applyingSocketAct = false, false

-- Actors with more than one module component. The Exodus rocket
-- (BP_Rocket_Functional_C) has three: VoyageModule_Methane, _Oxygen and
-- _Electricity, each with its own sockets and store. GetComponentByClass gave
-- every message the same one: levels, machine states and socket presses of the
-- other two went to the wrong module, and in the registry all three shared one
-- key (and its cached resource types). The key of such a module is the actor's
-- key, "~" and the component's name; an actor with one module keeps the plain
-- actor key, so nothing changes on the wire for those.
-- NP.multiMod: actor class name -> whether it has several (fixed per class,
-- so one component list per class, not per module or message).
NP.MOD_SEP, NP.multiMod = "~", {}

function NP.modulesOf(actor)
    local out = {}
    local ok, list = pcall(function() return actor:K2_GetComponentsByClass(StaticFindObject(CFG.MODULE_CLASS)) end)
    if not (ok and type(list) == "table") then return out end
    for _, e in ipairs(list) do
        local c = e
        pcall(function() c = e:get() end)
        if c and c:IsValid() then out[#out + 1] = c end
    end
    return out
end

-- The wire key of module mod (its component, or the component's name) on
-- actor (akey: the actor's key, cls: its class name for the cache, nil to
-- look every time). The name is read only for an actor with several.
function NP.moduleKey(actor, mod, akey, cls)
    local multi = cls and NP.multiMod[cls]
    if multi == nil then
        multi = #NP.modulesOf(actor) > 1
        if cls then NP.multiMod[cls] = multi end
    end
    if not multi or not mod then return akey end
    local name = type(mod) == "string" and mod or mod:GetFName():ToString()
    return akey .. NP.MOD_SEP .. name
end

-- actor, module, actor key of a module key. The module is nil when the actor
-- is not here or has no module of that name.
function NP.moduleOf(key)
    local base, name = key:match("^(.-)~([^~#|]+)$")
    base = base or key
    local a = resolve(base)
    if not a then return nil, nil, base end
    if not name then return a, a:GetComponentByClass(StaticFindObject(CFG.MODULE_CLASS)), base end
    for _, c in ipairs(NP.modulesOf(a)) do
        if c:GetFName():ToString() == name then return a, c, base end
    end
    return a, nil, base
end

-- The module a socket belongs to (m: the actor's first one). Only asked for
-- an actor with several: the module whose Sockets list holds it, else the one
-- its OwningModule names (component or ModuleName), else m.
function NP.socketModule(actor, sock, m)
    local list = NP.modulesOf(actor)
    if #list < 2 then return m end
    local addr = sock:GetAddress()
    for _, c in ipairs(list) do
        local hit = false
        pcall(function()
            c.Sockets:ForEach(function(_, v)
                local s = v:get()
                if s and s:IsValid() and s:GetAddress() == addr then hit = true end
            end)
        end)
        if hit then return c end
    end
    local okN, own = pcall(function() return sock.OwningModule:ToString() end)
    if okN and own and own ~= "" and own ~= "None" then
        for _, c in ipairs(list) do
            local okM, mn = pcall(function() return c.ModuleName:ToString() end)
            if c:GetFName():ToString() == own or (okM and mn == own) then return c end
        end
    end
    return m
end

-- F on a fuel or power cable sets its DirectionA/DirectionB (0 balance, 1 in,
-- 2 out per end) through ModuleSocketComponent:SetSocketDirectionType, natively
-- (no hookable function runs); unsynced, diesel flowed the other way in the other game and
-- the two fought over the tank levels (2026-11-24). Sent with the socket at A,
-- since a copy may have its ends the other way round.
local dirStates = {}            -- key -> "A,B" as last read, sent or applied

local function readDir(c)
    return tostring(c.DirectionA) .. "," .. tostring(c.DirectionB)
end

local function onBody(a, b) return a:sub(1, 1) == "@" or b:sub(1, 1) == "@" end

local function pollDir(c, key, a, b, first)
    -- A cable in a player is peerpower's (pwrmode, its ends turn round).
    if onBody(a, b) then return end
    local okD, d = pcall(readDir, c)
    if not okD then return end
    local prev = dirStates[key]
    dirStates[key] = d
    if first or not prev or prev == d then return end
    -- The game sets some cables itself in the first seconds after loading;
    -- sent, that overwrote the other game's own state.
    if not baselineAt or now() - baselineAt < CFG.LOAD_GRACE then return end
    -- A wish just applied: the game setting its own over it (see processSwitch).
    local w = NP.wishOf("cdir", key)
    if w and w.applied then return end
    local da, db = d:match("^(%d+),(%d+)$")
    if not da then return end
    NP.wishDrop("cdir", key)
    net.send("cdir", key, a, da, db)
    log.debug("cable %s: direction %s -> %s, sending", key, prev, d)
end

-- For the host's snapshot: to the one player that asked.
local function sendDir(c, key, a, b, to)
    if onBody(a, b) then return end
    local okD, d = pcall(readDir, c)
    if not okD then return end
    local da, db = d:match("^(%d+),(%d+)$")
    if not da then return end
    if type(to) == "table" then
        for _, slot in ipairs(to) do net.sendTo(slot, "cdir", key, a, da, db) end
    elseif to then
        net.sendTo(to, "cdir", key, a, da, db)
    else
        net.send("cdir", key, a, da, db)
    end
end

function NP.socketMode(sock)
    local ok, t = pcall(function() return sock.Port.Type end)
    return ok and tonumber(t) or nil
end

-- The hook runs before the game has switched: read again on the next tick.
NP.pressed = {}         -- "key#socket" -> { path, key, name, was }
NP.sockLast = {}        -- "key#socket" -> the newest sockst line
local function onSocketAct(ctx, sockParam, charParam)
    if applyingSocketAct then return end
    local char = charParam:get()
    local pawn = localPC().Pawn
    if not (char and char:IsValid() and pawn and pawn:IsValid() and char:GetAddress() == pawn:GetAddress()) then return end
    local sock = sockParam:get()
    if not (sock and sock:IsValid()) then return end
    local key, name = keyOf(ctx:get():GetOwner()), sock:GetFName():ToString()
    local id = key .. "#" .. name
    local p = NP.pressed[id]
    if p then
        p.times = p.times + 1
    else
        NP.pressed[id] = { path = pathOf(sock), key = key, name = name, was = NP.socketMode(sock), times = 1 }
    end
end

function NP.pressedTick()
    if not next(NP.pressed) then return end
    local list = NP.pressed
    NP.pressed = {}
    for id, p in pairs(list) do
        local sock = StaticFindObject(p.path)
        local mode = sock and sock:IsValid() and NP.socketMode(sock)
        NP.sockLast[id] = nil           -- older than this press, if one is still parked
        if mode and (mode ~= p.was or p.times > 1) then
            NP.wishDrop("sockst", id)
            net.send("sockst", p.key, p.name, mode)
            log.debug("socket %s: mode %d after F, sent", id, mode)
        else
            NP.wishDrop("sockact", p.key)
            for _ = 1, p.times do net.send("sockact", p.key, p.name) end
            log.debug("socket %s: mode switched with F", id)
        end
    end
end

local function hookSocketAct()
    if socketActHooked then return end
    socketActHooked = true
    local ok, err = pcall(RegisterHook, CFG.SOCKET_ACT_FN, function(ctx, s, c)
        local okA, errA = pcall(onSocketAct, ctx, s, c)
        if not okA then log.error("socket mode error: %s", tostring(errA)) end
    end)
    if ok then log.debug("socket mode (F): %s", "ok") else log.error("socket mode (F): %s", tostring(err)) end
end

function NP.socketNamed(actor, name)
    for _, e in ipairs(actor:K2_GetComponentsByClass(StaticFindObject(CFG.SOCKET_CLASS)) or {}) do
        local c = e
        pcall(function() c = e:get() end)
        if c:GetFName():ToString() == name then return c end
    end
end

local function handleSocketAct(msg)
    local key, name = msg[3], msg[4]
    -- Presses still waiting as a wish go first: the mode steps in order (audit #5).
    local w = not NP.wishing and NP.wishOf("sockact", key)
    if w then
        NP.wishMiss("sockact", key, msg)
        NP.wishRun(w)
        return
    end
    local actor = resolve(key)
    -- Here but not indexed yet: pressed once props' next index pass is done (P18).
    if not actor and not NP.wishing and props.parkIfUnsure
        and props.parkIfUnsure(nil, key:sub(2), function() handleSocketAct(msg) end) then return end
    local m = actor and actor:GetComponentByClass(StaticFindObject(CFG.MODULE_CLASS))
    local pawn = localPC().Pawn
    if not (m and m:IsValid() and pawn and pawn:IsValid()) then
        if not NP.wishing then log.warn("socket %s: does not exist here", tostring(key)) end
        NP.wishMiss("sockact", key, msg)
        return
    end
    local c = NP.socketNamed(actor, name)
    if c then
        m = NP.socketModule(actor, c, m)
        applyingSocketAct = true
        local ok, err = pcall(function() m:SocketInteractAction(c, pawn) end)
        applyingSocketAct = false
        if ok then log.debug("socket %s#%s: mode switched by the other: %s", key, name, "ok")
        else log("socket %s#%s: mode switched by the other: %s", key, name, tostring(err)) end
        return
    end
    log.warn("socket %s#%s: socket does not exist here", key, name)
end

-- The mode a socket has now in the other game. Through the game's own press as
-- long as that brings it nearer (sound and arrows with it), else set outright.
function NP.handleSocketState(msg)
    local key, name, want = msg[3], msg[4], tonumber(msg[5])
    if not (key and name and want and want >= 0 and want <= 2) then return end
    local id = key .. "#" .. name
    -- This player's own press of this tick goes out next, as the newer word.
    if NP.pressed[id] then return end
    NP.sockLast[id] = msg
    NP.wishDrop("sockst", id)
    local actor = resolve(key)
    if not actor and not NP.wishing and props.parkIfUnsure
        and props.parkIfUnsure("sockst#" .. name, key:sub(2), function()
            -- Parked until the index pass is done: a newer word may have come since.
            if NP.sockLast[id] == msg then NP.handleSocketState(msg) end
        end) then return end
    local m = actor and actor:GetComponentByClass(StaticFindObject(CFG.MODULE_CLASS))
    if not (m and m:IsValid()) then
        if not NP.wishing then log.warn("socket %s: does not exist here", tostring(key)) end
        NP.wishMiss("sockst", id, msg)
        return
    end
    local c = NP.socketNamed(actor, name)
    if not c then log.warn("socket %s#%s: socket does not exist here", key, name) return end
    m = NP.socketModule(actor, c, m)
    local pawn = localPC().Pawn
    local was = NP.socketMode(c)
    local mode = was
    applyingSocketAct = true
    if pawn and pawn:IsValid() then
        for _ = 1, 2 do
            if mode == want then break end
            local before = mode
            pcall(function() m:SocketInteractAction(c, pawn) end)
            mode = NP.socketMode(c)
            if mode == before then break end
        end
    end
    if mode ~= want then pcall(function() c:SetSocketDirectionType(want) end) end
    applyingSocketAct = false
    log.debug("socket %s: mode %s -> %s as at player %s", id, tostring(was), tostring(NP.socketMode(c)), tostring(msg.from))
end

-- One poll pass takes one walk over the cables (CS.snapshot) and reads them
-- from that list over the next ticks, CS.BUDGET s of it per tick: all ~270
-- cables (530 plugged ends) in one tick was a 40-60 ms stall every second
-- (bench 2026-11-24, no single call dominated), and the seven address slices
-- that followed each walked the whole object array again with a GetAddress
-- per cable, seven walks a second (P7). The states of a pass are swapped in
-- when its last cable is done.
-- peerpower depends on this pass: it publishes NP.bodyIdx (the cables with a
-- player's body at an end), which peerpower reads instead of walking every
-- cable itself (P8). A rewrite of the poll must keep publishing it.
local pass

-- Fingerprint gate (P7, CS.GATE): a cable whose sockets, their owners'
-- attachment, length (in 50 cm steps), directions and mooring flag read as at
-- its last full read keeps that read's state, for about 20 calls instead of
-- the 40-60 of keyOf/plugsOf. Read in full anyway: the first pass, a new
-- path, after the own pawn, the puppets' sockets or the names ids go by
-- (props.version) changed, a cable with a loose end, a mooring line, one in
-- its settling, echo, return or follow window, and every cable at least every
-- CS.RR passes, so a change the fingerprint cannot see is late by at most
-- CS.RR s, never lost.
function CS.endPrint(c, conn)
    local ok, s = pcall(CS.getSocket, c, conn)
    if not (ok and s and s:IsValid()) then return 0, 0 end
    local att = 0
    local o = s:GetOwner()
    if o and o:IsValid() then
        local pa = o:GetAttachParentActor()
        if pa and pa:IsValid() then att = pa:GetAddress() end
    end
    return s:GetAddress(), att
end

-- Numbers, compared field by field: a formatted string per cable cost nine
-- times as long and was all garbage (bench).
function CS.fingerprint(c, fp)
    fp.sa, fp.aa = CS.endPrint(c, c.ConnectorMeshA)
    fp.sb, fp.ab = CS.endPrint(c, c.ConnectorMeshB)
    fp.len = math.floor((c.Cable.CableLength or 0) / 50)
    fp.da, fp.db = c.DirectionA, c.DirectionB
    fp.moor = c.bMooringCable == true
    return fp
end

function CS.samePrint(a, b)
    return a ~= nil and a.sa == b.sa and a.aa == b.aa and a.sb == b.sb and a.ab == b.ab and a.len == b.len
        and a.da == b.da and a.db == b.db and a.moor == b.moor
end

-- Nothing about this cable is in a window where the full read decides more
-- than its state.
function CS.quiet(last)
    local k = last.key
    if last.a == "-" or last.b == "-" then return false end
    if k:sub(1, 1) == "i" and not (cableStates and cableStates[k] == last.st) then return false end
    if settling[k] or returned[k] or NP.follow[k] or (applyingCable[k] or 0) > now() then return false end
    return true
end

-- What every key of a pass depends on besides the cable: the own pawn, the
-- puppets' body sockets and the names ids go by.
function CS.context()
    local pawn = localPC().Pawn
    local addr, isChar
    if pawn and pawn:IsValid() then
        addr = pawn:GetAddress()
        isChar = pawn:GetClass():GetFName():ToString():find("FirstPersonCharacter", 1, true) ~= nil
    else
        pawn = nil
    end
    local byPath = NP.sockets()
    if byPath ~= CS.sockTab then
        local paths = {}
        for p, slot in pairs(byPath) do paths[#paths + 1] = p .. "=" .. slot end
        table.sort(paths)
        CS.sockTab, CS.sockNow = byPath, table.concat(paths, ";")
    end
    return pawn, addr, isChar, CS.sockNow, props.version or 0
end

-- The cable's own key and raw save id (keyOf, with the id kept for the copy
-- test instead of reading it a second time).
function CS.cableKey(c)
    local path = pathOf(c)
    if path and path:find("_UAID_", 1, true) then return "p" .. stablePath(path), nil end
    local pc = c:GetComponentByClass(StaticFindObject(CFG.PERSIST_CLASS))
    if pc and pc:IsValid() then
        local id = pc.PersistentUniqueId
        if id and id ~= 0 then
            local raw = tostring(id)
            return "i" .. props.wire(raw), raw
        end
    end
    return "p" .. stablePath(pathOf(c)), nil
end

-- A player's body at this end ("@jag", "@du<slot>"; not the worn "@rygg").
function CS.bodyEnd(k) return k:byte(1) == 64 and k:sub(1, 5) ~= "@rygg" end

-- One cable read in full: what the poll did for every cable before the gate.
function CS.readCable(c, path, p, last)
    local first, states = p.first, p.states
    local okK, key, rawId = pcall(CS.cableKey, c)
    local okA, a, b = pcall(plugsOf, c)
    -- The body index (P8), before the save-id filter below, so a copy
    -- between two other players' puppets is in it too.
    if okA and (CS.bodyEnd(a) or CS.bodyEnd(b)) then
        local e = NP.bodyIdx[path] or {}
        e.a, e.b, e.pass = a, b, p.no
        NP.bodyIdx[path] = e
    else
        NP.bodyIdx[path] = nil
    end
    if okK and okA then
        last = last or {}
        last.key, last.a, last.b, last.st, last.pass, last.fullAt = key, a, b, nil, p.no, p.no
        CS.last[path] = last
    else
        CS.last[path] = nil
    end
    if okA and a ~= "-" and b ~= "-" then
        local okM, isMoor = pcall(function() return c.bMooringCable end)
        local okS, off = false, false
        if okM and isMoor then okS, off = pcall(stretchedOff, c, key, a, b) end
        if okS and off then
            isMoor = false
        end
        if okM and isMoor then
            -- Lines the mod spawned lack bIntegratedCable, which makes the game reel
            -- a let-go line into its socket: they stood stiff (2026-11-30). Saved
            -- worlds already hold such lines, so every one is checked.
            pcall(function()
                if not c.bIntegratedCable then
                    c.bIntegratedCable = true
                    log.debug("cable %s: mooring line made built-in (reels in when dropped)", tostring(key))
                end
            end)
            p.moored = true
            local okL, len = pcall(function() return c.Cable.CableLength end)
            p.moorLines[#p.moorLines + 1] = a .. "|" .. b .. "|" .. (okL and math.floor((len or 0) / 50) or 0)
            p.moorPaths[#p.moorPaths + 1] = path
        end
    end
    -- Cables without a save id are the game's temporary previews while a
    -- cable is being placed.
    if not (okK and okA and key:sub(1, 1) == "i") then return end
    -- The length (in 50 cm steps) is part of the state so that a copy
    -- shortens while the owner reels the cable in.
    local okL, len = pcall(function() return c.Cable.CableLength end)
    local st = a .. "|" .. b .. "|" .. (okL and math.floor((len or 0) / 50) or 0)
    states[key] = st
    pollDir(c, key, a, b, first)
    local prev = not first and cableStates[key]
    if not first and not prev and ((emptiedAt[a] and now() - emptiedAt[a] < CFG.RETURN_SECONDS)
        or (emptiedAt[b] and now() - emptiedAt[b] < CFG.RETURN_SECONDS)) then
        returned[key] = now() + CFG.RETURN_SECONDS
        log.debug("cable %s: boat's own line back in empty socket, not sending", key)
    end
    if returned[key] then
        if returned[key] > now() then prev = st else returned[key] = nil prev = prev or st end
    end
    if not first and not prev then
        local okN, near = pcall(nearPlayer, c)
        -- A cable in our own body was just plugged in by us: the
        -- host's charging cable laid in the first minute was taken
        -- for a loaded one and never reached the guest (2026-11-15).
        -- The body's own socket reads as "@jag#…" (socketKey), never as the
        -- pawn's key: since body ends are named by whose they are, the
        -- test by the pawn's key alone could not be true for it, and such
        -- a cable went to "loaded in, not sending" again. The pawn's key
        -- is still asked for an end in another socket of the pawn.
        local inBody = a:sub(1, 5) == "@jag#" or b:sub(1, 5) == "@jag#"
        if not inBody then
            local okB, body = pcall(function() return keyOf(localPC().Pawn) .. "#" end)
            inBody = okB and (a:sub(1, #body) == body or b:sub(1, #body) == body)
        end
        -- Plugged at both ends near us at first sight: laid by us
        -- between two polls (the second mooring line, 2026-11-16).
        -- A saved one has the same id in the other game, which then
        -- only finds it there.
        local okE, nearEnd = pcall(endNearPlayer, c)
        local laidByUs = plugCount(st) == 2 and okE and nearEnd
        if not inBody and not laidByUs and (now() - baselineAt < CFG.LOAD_GRACE or not (okN and near)) then
            settling[key] = { untilT = now() + CFG.SETTLE_SECONDS, from = st }
            log.debug("cable %s: loaded in (%s), not sending", key, st)
        else
            -- Laid by us: sent as ours ("h"/"g" + id, props.markOwn).
            if rawId and not copies[rawId] then
                props.markOwn(rawId)
                local okK2, key2 = pcall(keyOf, c)
                if okK2 and key2 ~= key then
                    states[key] = nil
                    key = key2
                    states[key] = st
                end
            end
        end
    end
    -- The boat's mooring sockets bring back a built-in line when they
    -- are emptied; it looks loaded, and the player plugging it into
    -- the quay within the settling seconds was swallowed: the other
    -- game never saw the line (2026-11-16). A plug-in within reach of
    -- the own player ends the settling.
    local s = settling[key]
    if s and s.untilT > now() then
        local okE, near = pcall(endNearPlayer, c)
        if plugCount(st) > plugCount(s.from) and okE and near then
            settling[key] = nil
            prev = s.from
            log.debug("cable %s: loaded in but plugged in by me (%s -> %s)", key, s.from, st)
        else
            prev = st
        end
    elseif s then
        settling[key] = nil
    end
    local plugsChanged = not prev or prev:match("^(.*)|[^|]*$") ~= a .. "|" .. b
    -- The plugs the others were last told of: a change read while the mod was
    -- plugging the cable (applyingCable) was taken into prev unsent, and went
    -- out later with the next change of length alone, past every check below.
    -- The guest's line to the whale came out at the boat that way, and the
    -- host removed the line in every game (2026-12-17, 01:41:34).
    -- A cable seen for the first time is as the others have it (from the save,
    -- or about to be sent as laid by us).
    if (first or not cableStates[key]) and not NP.plugsSent[key] then NP.plugsSent[key] = a .. "|" .. b end
    local told = NP.plugsSent[key]
    if not first and prev and not plugsChanged and told and told ~= a .. "|" .. b then
        plugsChanged, prev = true, told .. "|0"
    end
    local isCopy = rawId and copies[rawId]
    -- Plugs the other player has that this game could not take, or that came
    -- out here again by themselves, are not this player's doing. The host
    -- moved data cables on the whale between two sockets of a chip; a guest's
    -- game unplugged them to follow, could not plug them in again (the whale's
    -- modules stood elsewhere there), and after a while sent its unplugged
    -- cables as the guest's own: the host's game took them for removed by
    -- that guest, and they were gone in every game (2026-12-17, 20:40:13).
    -- Only ends out here that the other has in count, and not one this
    -- player holds in hand. Copies too: one the game could not plug (two
    -- sensors 81 cm apart, kept drawn at the sockets) read "-|-" and went
    -- out as unplugged here, and the owner's game took its cable away (user
    -- 2026-12-17, 21:23). Once this game has the other's plugs (read here,
    -- or plugged by applyCable), it ends: an end out after that is a change
    -- here. (Not by the plugs read before: the host moved the ends between
    -- two sockets and back within seconds, and the old plugs were the new.)
    local want = NP.wanted[key]
    if want and want == a .. "|" .. b then NP.wanted[key], NP.notFollowed[key], want = nil, nil, nil end
    if want and not first and prev and plugsChanged and plugCount(st) < plugCount(prev) then
        local wa, wb = want:match("^(.-)|(.*)$")
        local okH, held = pcall(looseEnd, c, a, b)
        if (a == "-" or a == wa) and (b == "-" or b == wb) and not (okH and held == "1") then
            if NP.notFollowed[key] ~= a .. "|" .. b then
                NP.notFollowed[key] = a .. "|" .. b
                log.debug("cable %s: the other's plugs %s not taken here (%s), not sending", key, want, st)
            end
            prev = st
            plugsChanged = false
        end
    end
    -- Copies only report plug changes; their length follows the owner's.
    if not first and prev and plugsChanged and not isCopy and plugCount(st) > plugCount(prev)
        and (applyingCable[key] or 0) <= now() then
        local okE, near = pcall(endNearPlayer, c)
        if okE and not near then
            log.debug("cable %s: plugged in far from the player (%s -> %s), not sending", key, prev, st)
            prev = st
            plugsChanged = false
        end
    end
    -- An end that came out with no player near is the world unloading the
    -- actor its socket was on, not a hand. A guest who joined was set down at
    -- its own place 2.3 km away; there the moored jet ski at the host's quay
    -- unloaded, the line's end went out, and that went to everyone as the
    -- guest letting go: the boat was handed to that guest, every cable on it
    -- unplugged or removed in every game, and the boat followed the guest's
    -- game, where it was unloading, out to sea (2026-12-16, 23:23).
    if not first and prev and plugsChanged and not isCopy and plugCount(st) < plugCount(prev)
        and (applyingCable[key] or 0) <= now() then
        local okF, far = pcall(NP.farFromPlayer, c)
        if okF and far then
            log.debug("cable %s: came out far from the player (%s -> %s), the world unloading, not sending", key, prev, st)
            prev = st
            plugsChanged = false
        elseif NP.othersNpc(prev) then
            -- An end on a creature another game runs: here it is a copy put in
            -- place each frame, and the line came out of it by itself.
            log.debug("cable %s: came out at a creature another game runs (%s -> %s), not sending", key, prev, st)
            prev = st
            plugsChanged = false
        elseif NP.anchorWas(prev) and select(2, pcall(grabbing, c)) ~= true then
            -- A vehicle's anchor line out of its socket with no hand on it: the
            -- game let go of a line with one end only. 3 s after a guest's
            -- join both gyro lines came out in its game; sent, they were removed
            -- in every game and the boat went to that guest (user 2026-12-18,
            -- report 024525).
            log.debug("cable %s: a vehicle's anchor line came out with no hand on it (%s -> %s), not sending", key, prev, st)
            prev = st
            plugsChanged = false
        end
    end
    if not first and prev ~= st and (applyingCable[key] or 0) <= now() and (plugsChanged or not isCopy) then
        if plugsChanged then
            if log.debugOn then log.debug("cable %s (%s): %s -> %s", key, className(c), tostring(prev), st) end
            if not isCopy then
                claimBoatForMooring(c, key, prev)
                pcall(NP.keepReal, c, key, rawId, prev, a, b)
            end
        end
        sendCable(key, c, a, b)
    elseif not first and not isCopy and heldSent[key] and heldSent[key] ~= "2" and (a == "-") ~= (b == "-")
        and (applyingCable[key] or 0) <= now() then
        -- Let go or picked up without a plug change.
        local okH, held = pcall(looseEnd, c, a, b)
        if okH and held ~= heldSent[key] then
            log.debug("cable %s: loose end %s", key, held == "1" and "picked up" or "released")
            sendCable(key, c, a, b)
        elseif okH and c.bMooringCable == true then
            -- The game sets the anchor piece after the line: sent before it
            -- stood there, the line stayed without one at the others.
            local okP, piece = pcall(NP.pieceId, c, a, b)
            if okP and piece ~= (NP.hookSent[key] or "") then
                log.debug("cable %s: anchor piece %s", key, piece == "" and "gone" or "set")
                sendCable(key, c, a, b)
            end
        end
    end
    if not isCopy and (a == "-") ~= (b == "-") and c.bMooringCable == true then pcall(NP.adoptPiece, key, c, a, b) end
    last.key, last.st = key, st
end

-- One cable of the pass: through the gate, or read in full. True when the
-- cable must wait for a new walk (CS.get).
function CS.pollOne(path, i)
    local c, wait = CS.get(path)
    if wait then return true end
    if not c then return end
    local p = pass
    -- The flow, with the cable in hand (FLOW.send): one read, three more for
    -- a cable with flow.
    pcall(CS.readFlow, c, path, p)
    local last = CS.last[path]
    -- A fingerprint that throws (c.Cable not there, say) must not take the full
    -- read with it: that cable would drop out of the pass's states every time.
    local okF, fp = false, nil
    if CS.GATE then okF, fp = pcall(CS.fingerprint, c, CS.scratch) end
    if not okF then CS.fp[path] = nil end
    if okF then
        local old = CS.fp[path]
        CS.fp[path], CS.scratch = fp, old or {}
        if not p.full and last and (p.no + i) % CS.RR ~= 0 and p.no - (last.fullAt or 0) < CS.RR
            and not fp.moor and CS.samePrint(old, fp) and CS.quiet(last) then
            -- Unchanged: the state of the last full read stands.
            last.pass = p.no
            if last.st then p.states[last.key] = last.st end
            local e = NP.bodyIdx[path]
            if e then e.pass = p.no end
            CS.stats.gated = CS.stats.gated + 1
            return
        end
    end
    CS.stats.full = CS.stats.full + 1
    CS.readCable(c, path, p, last)
end

-- A path of the walk was not found (CS.get): a new walk, and a pass under way
-- goes on over what the new walk still has of its list. A cable that came
-- since the pass began is read by the next pass, as before.
function CS.heal()
    if not CS.doubt then return end
    if not NP.slots.take("cables") then return end
    NP.heavy = NP.tickNo
    CS.snapshot()
    if not pass then return end
    local rest = {}
    for i = pass.i, #pass.list do
        local path = pass.list[i]
        if CS.set[path] then rest[#rest + 1] = path end
    end
    pass.list, pass.i = rest, 1
end

local function pollCables()
    CS.heal()
    if #pendingCables > 0 then return end
    if not pass then
        if cableStates == nil and props.idsReady and not props.idsReady() then return end
        if now() - lastPoll < CFG.CABLE_POLL_SECONDS then return end
        -- The pass's start walks every cable (CS.snapshot: a FindObjects and
        -- a name read per cable), the heaviest walk of this module: it asks
        -- for the tick's heavy-scan slot (slots.lua). The pass's slices after
        -- it read only their own budget and do not ask, as the census's.
        if not NP.slots.take("cables") then return end
        lastPoll = now()
        CS.passNo = CS.passNo + 1
        pass = { i = 1, list = CS.snapshot(), no = CS.passNo, first = cableStates == nil, states = {},
            moored = false, moorLines = {}, moorPaths = {}, errors = 0, flow = {} }
        pass.full = pass.first or not CS.GATE or CS.forceNext
        CS.forceNext = false
        if pass.first then baselineAt = now() end
        CS.ownerKey = {}
        if CS.stats.at < 0 then CS.stats.at = now() end
    end
    -- Waiting for a new walk (the slot went to another scan this tick).
    if CS.doubt then return end
    NP.heavy = NP.tickNo
    -- Read each tick, as a pass runs over several: the pawn, the puppets'
    -- sockets or the names changed, and what was learnt about socket owners
    -- goes; the rest of this pass and the next are read in full.
    local pawn, addr, isChar, sockSig, version = CS.context()
    if addr ~= CS.pawnAddr or sockSig ~= CS.sockSig or version ~= CS.version then
        CS.ownerKey = {}
        if pass.i > 1 then CS.forceNext = true end
        pass.full = true
    end
    CS.pawn, CS.pawnAddr, CS.pawnIsChar, CS.sockSig, CS.version = pawn, addr, isChar, sockSig, version
    CS.memoOn = true
    local t0 = os.clock()
    local list = pass.list
    while pass.i <= #list do
        local i = pass.i
        -- Advanced first: an error in a cable must not hold the poll on it.
        pass.i = i + 1
        local ok, err = pcall(CS.pollOne, list[i], i)
        if not ok then
            pass.errors = pass.errors + 1
            pass.err = pass.err or tostring(err)
        elseif err == true then
            -- Not asked: again from this cable after the new walk (CS.heal).
            pass.i = i
            break
        end
        if os.clock() - t0 >= CS.BUDGET then break end
    end
    CS.memoOn, CS.pawn = false, nil
    NP.bodyAt = now()
    if CS.doubt or pass.i <= #list then return end
    local done = pass
    pass = nil
    if done.errors > 0 then log.error("cable error: %d cables, first: %s", done.errors, done.err) end
    -- Gone from the world: what was kept for their paths goes too.
    for path, e in pairs(NP.bodyIdx) do
        if e.pass ~= done.no then NP.bodyIdx[path] = nil end
    end
    for path, e in pairs(CS.last) do
        if e.pass ~= done.no then CS.last[path] = nil end
    end
    for path in pairs(CS.fp) do
        if not CS.last[path] then CS.fp[path] = nil end
    end
    local st = CS.stats
    if now() - st.at >= 60 then
        log.debug("cable sweep: %d read in full, %d unchanged, %d not found in %.0f s", st.full, st.gated, st.missed, now() - st.at)
        st.full, st.gated, st.missed, st.at = 0, 0, 0, now()
    end
    -- The cables with flow, by the key the pass has for each.
    for path, f in pairs(done.flow) do
        local last = CS.last[path]
        f.key = last and last.key or f.key
    end
    CS.flow = done.flow
    if done.first and log.debugOn then
        local n = 0
        for _ in pairs(done.states) do n = n + 1 end
        log.debug("cables: %d", n)
    end
    cableStates = done.states
    table.sort(done.moorLines)
    pcall(function()
        local boat = require("boat")
        boat.moored = done.moored
        boat.mooringLines = table.concat(done.moorLines, ";")
        boat.mooringCables = done.moorPaths
    end)
end

function findSocket(sockKey)
    if sockKey == "-" then return nil end
    local ownerKey, name = sockKey:match("^(.*)#([^#]+)$")
    local owner = ownerKey and resolve(ownerKey)
    if not owner then return nil end
    local comps = owner:K2_GetComponentsByClass(StaticFindObject(CFG.SOCKET_CLASS))
    for _, elem in ipairs(comps) do
        local okG, obj = pcall(function() return elem:get() end)
        if not okG or obj == nil then obj = elem end
        local ok, n = pcall(function() return obj:GetFName():ToString() end)
        if ok and n == name then return obj end
    end
end

-- A summoned cable has no CableItem, and TryEstablishConnection then drops
-- every socket it finds (disassembly 2026-11-16); it is the main reason only
-- 8 of 35 copies plugged in. Taken from a cable of the same class in the world.
local cableItems = {}       -- class name -> item path
CFG.CABLE_ITEM_FALLBACK = {
    BP_ModuleCable_Electric_C = "/Game/Data/Assets/Cable/DA_Cable_Electricity.DA_Cable_Electricity",
}
local function giveCableItem(cable)
    local cur = cable.CableItem
    if cur and cur:IsValid() then return end
    local cls = cable:GetClass()
    local name = cls:GetFName():ToString()
    local path = cableItems[name]
    if not path then
        for _, c in ipairs(FindObjects(0, name, "", 0, 0, false) or {}) do
            local ok, p = pcall(function()
                local item = c.CableItem
                return item and item:IsValid() and item:GetFullName():match("%S+%s+(%S+)")
            end)
            if ok and p then path = p break end
        end
        path = path or CFG.CABLE_ITEM_FALLBACK[name]
        cableItems[name] = path
        log.debug("cable: CableItem for %s = %s", name, tostring(path))
    end
    local item = path and StaticFindObject(path)
    if item and item:IsValid() then cable.CableItem = item end
end

-- A loose end lying somewhere is put on the surface under where the other
-- game has it. Put at the sent point, a gyro's anchor hook lay 20 cm inside
-- the deck in the copies (Z 367 and 375 with the deck at about 390, read
-- live 2026-12-14): the others saw only the line going into the floor, not
-- its end piece. Traced down from LIFT above, bisected as drops.lua does
-- (the hit itself is not read: an out struct), the end LIFT_END above it.
M.CFG_SURFACE = { LIFT = 60, DEPTH = 150, STEPS = 7, LIFT_END = 18 }
function M.onSurface(cable, pos)
    if not pos then return pos end
    local C = M.CFG_SURFACE
    local ksl = StaticFindObject("/Script/Engine.Default__KismetSystemLibrary")
    local col = { R = 0, G = 0, B = 0, A = 0 }
    local from = { X = pos.X, Y = pos.Y, Z = pos.Z + C.LIFT }
    local function hits(depth)
        local ok, hit = pcall(function()
            return ksl:LineTraceSingle(cable, from, { X = from.X, Y = from.Y, Z = from.Z - depth }, 0, false, { cable }, 0, {}, true, col, col, 0)
        end)
        return ok and hit == true
    end
    if not hits(C.DEPTH) then return pos end
    local lo, hi = 0, C.DEPTH
    for _ = 1, C.STEPS do
        local mid = (lo + hi) / 2
        if hits(mid) then hi = mid else lo = mid end
    end
    local z = from.Z - hi + C.LIFT_END
    if math.abs(z - pos.Z) > 1 then
        log.debug("cable: loose end put on the surface, %.0f cm %s the sent point", math.abs(z - pos.Z), z > pos.Z and "above" or "below")
    end
    return { X = pos.X, Y = pos.Y, Z = z }
end

-- The field of NP.hookOf -> { boat, l, r, el, er, at } or nil.
function NP.parseHook(txt)
    if type(txt) ~= "string" or txt == "" then return nil end
    local bk, rest = txt:match("^([^;]*);(.*)$")
    local n = {}
    for v in (rest or ""):gmatch("[^;]+") do n[#n + 1] = tonumber(v) end
    if #n ~= 12 then return nil end
    return { boat = bk ~= "" and bk or nil, at = txt,
        l = { X = n[1], Y = n[2], Z = n[3] }, r = Rot(n[4], n[5], n[6]),
        el = { X = n[7], Y = n[8], Z = n[9] }, er = Rot(n[10], n[11], n[12]) }
end

-- The copy's anchor piece: made once per line, placed and fastened to the boat
-- when the owner's moved, the copy's loose end hung on it. Gone with the
-- owner's (no field) or the line.
NP.hookCopies = {}           -- cable key -> { path, cable, at, home }
function NP.dropHook(key, sphere)
    local e = NP.hookCopies[key]
    NP.hookCopies[key] = nil
    if sphere then
        pcall(function()
            sphere:K2_DetachFromComponent(1, 1, 1, false)
            -- Back on the part of the line it hung on before.
            local home = e and e.home and StaticFindObject(e.home)
            if home and home:IsValid() then sphere:K2_AttachToComponent(home, FName("None"), 1, 1, 1, false) end
        end)
    end
    local a = e and StaticFindObject(e.path)
    if a and a:IsValid() then
        -- The mod's doing, no message: the others have pieces of their own.
        pcall(function()
            local pc = a:GetComponentByClass(StaticFindObject(CFG.PERSIST_CLASS))
            local id = pc and pc:IsValid() and pc.PersistentUniqueId
            if id and id ~= 0 then props.suppressGone(tostring(id)) end
        end)
        pcall(function() require("persist").destroy(a) end)
    end
end
-- Host: the game's own runtime spawn, or the piece is not in the save (as the
-- line's copy, see spawnCopy). A guest's world is not saved.
function NP.spawnPiece(cable, cls, l, r)
    if isHost then
        local ok, made = pcall(function()
            return StaticFindObject(CABLE_LIB):SpawnRuntimeActorFromClass(cable:GetWorld(), cls,
                { Translation = l, Rotation = { X = 0, Y = 0, Z = 0, W = 1 }, Scale3D = { X = 1, Y = 1, Z = 1 } }, { Value = 0 }, nil, nil)
        end)
        if ok and made and made:IsValid() then return made end
        log("anchor piece: runtime creation failed (%s), plain spawn instead", tostring(made))
    end
    return cable:GetWorld():SpawnActor(cls, l, r)
end
-- The line's end on the piece, where the owner has it. True when it hangs there.
function NP.hangEnd(e, a, sphere, hk)
    local mesh = a.StaticMesh
    if not (mesh and mesh:IsValid()) then return false end
    local parent = sphere:GetAttachParent()
    local on = parent and parent:IsValid() and parent:GetAddress() == mesh:GetAddress()
    if on and e.hung == hk.at then return true end
    if not on and not e.home and parent and parent:IsValid() then e.home = pathOf(parent) end
    local kml, tf = NP.kml(), mesh:K2_GetComponentToWorld()
    sphere:K2_SetWorldLocationAndRotation(kml:TransformLocation(tf, hk.el), kml:TransformRotation(tf, hk.er), false, {}, true)
    if not on then sphere:K2_AttachToComponent(mesh, FName("None"), 1, 1, 1, false) end
    parent = sphere:GetAttachParent()
    local ok = parent ~= nil and parent:IsValid() and parent:GetAddress() == mesh:GetAddress()
    e.hung = ok and hk.at or nil
    return ok
end
-- True when the copy's end hangs on its piece; false: the caller puts the end
-- where the owner has it, without one.
function NP.placeHook(key, cable, sphere, hk)
    if not hk then
        if NP.hookCopies[key] then NP.dropHook(key, sphere) end
        return false
    end
    local boat = hk.boat and require("boat").find(hk.boat)
    if hk.boat and not (boat and boat:IsValid()) then
        log.debug("cable %s: the anchor piece's boat %s is not here", key, hk.boat)
        return false
    end
    local l, r = hk.l, hk.r
    if boat then
        local kml, tf = NP.kml(), boat:GetTransform()
        l, r = kml:TransformLocation(tf, l), kml:TransformRotation(tf, r)
    end
    local e = NP.hookCopies[key]
    local a = e and StaticFindObject(e.path)
    -- The line was made anew (another copy): so is its piece.
    if e and e.cable ~= pathOf(cable) then
        NP.dropHook(key)
        e, a = nil, nil
    end
    if not (a and a:IsValid()) then
        -- The class as read live (2026-12-14), loaded if no piece is in this world yet.
        local cls = StaticFindObject(NP.HOOK_PATH)
        if not (cls and cls:IsValid()) then
            pcall(LoadAsset, (NP.HOOK_PATH:gsub("%.[^.]*$", "")))
            cls = StaticFindObject(NP.HOOK_PATH)
        end
        if not (cls and cls:IsValid()) then
            log("cable %s: anchor piece class not loaded here", key)
            return false
        end
        local okS, made = pcall(NP.spawnPiece, cable, cls, l, r)
        if not (okS and made and made:IsValid()) then
            log("cable %s: anchor piece not made: %s", key, tostring(made))
            return false
        end
        a, e = made, { path = pathOf(made), cable = pathOf(cable) }
        NP.hookCopies[key] = e
        log.debug("cable %s: anchor piece made on %s", key, tostring(hk.boat))
    end
    if e.at ~= hk.at then
        pcall(function() a:K2_DetachFromActor(1, 1, 1) end)
        a:K2_SetActorLocationAndRotation(l, r, false, {}, true)
        if boat then
            -- Through the game's persistent subsystem, so the save has the boat
            -- as its parent; Unreal's attach where it did not end up there.
            require("persist").attach(a, boat.RootComponent)
            local on = a:GetAttachParentActor()
            if not (on and on:IsValid() and on:GetAddress() == boat:GetAddress()) then
                a:K2_AttachToActor(boat, FName("None"), 1, 1, 1, false)
            end
        end
        e.at = hk.at
    end
    e.side, e.hk = sphere:GetFName():ToString(), hk
    local hung = NP.hangEnd(e, a, sphere, hk)
    if not hung then log("cable %s: the line's end does not hang on its anchor piece", key) end
    return hung
end

-- A copy of an anchor line from an earlier session is a line of the save: the
-- game has both it and its piece, but no note that they belong together. Its
-- end is hung on the piece it lies at again, and the piece goes with the line.
-- Looked for every ADOPT s while such a line has an end lying without a piece.
NP.ADOPT, NP.ADOPT_RANGE = 10, 100
NP.adoptAt = {}              -- cable key -> when its piece was last looked for
function NP.adoptPiece(key, c, a, b)
    if now() - (NP.adoptAt[key] or -100) < NP.ADOPT then return false end
    NP.adoptAt[key] = now()
    if not require("vehicles").anchorOf(a, b) or NP.pieceOf(c, a, b) or grabbing(c) then return false end
    local sphere = a == "-" and c.SphereA or c.SphereB
    local l = sphere:K2_GetComponentLocation()
    local best, bestD = nil, NP.ADOPT_RANGE ^ 2
    for _, piece in ipairs(native.all(NP.HOOK_CLASS, 0x30) or {}) do
        pcall(function()
            local q = piece:K2_GetActorLocation()
            local d = (q.X - l.X) ^ 2 + (q.Y - l.Y) ^ 2 + (q.Z - l.Z) ^ 2
            if d < bestD then best, bestD = piece, d end
        end)
    end
    if not best then return false end
    local path = pathOf(best)
    for _, e in pairs(NP.hookCopies) do if e.path == path then return false end end
    sphere:K2_AttachToComponent(best.StaticMesh, FName("None"), 1, 1, 1, false)
    NP.hookCopies[key] = { path = path, cable = pathOf(c) }
    log.debug("cable %s: end hung on the anchor piece it lies at", key)
    return true
end

-- Anchor pieces whose line copy is gone (unplugged, removed): every 2 s.
NP.hookSweptAt = -100
function NP.sweepHooks()
    if next(NP.hookCopies) == nil or now() - NP.hookSweptAt < 2 then return end
    NP.hookSweptAt = now()
    for key, e in pairs(NP.hookCopies) do
        local c = e.cable and StaticFindObject(e.cable)
        if not (c and c:IsValid()) then
            NP.dropHook(key)
            log.debug("cable %s: line gone, anchor piece removed", key)
        elseif e.hk and e.side then
            -- Taken off the piece here (the game, or this player's hand).
            pcall(function()
                local sphere, a = c[e.side], StaticFindObject(e.path)
                local p = sphere:GetAttachParent()
                local on = p and p:IsValid() and a and a:IsValid() and p:GetAddress() == a.StaticMesh:GetAddress()
                if not on and a and a:IsValid() and grabbing(c) ~= true then
                    e.hung = nil
                    local ok = NP.hangEnd(e, a, sphere, e.hk)
                    if not e.told then
                        e.told = true
                        log.debug("cable %s: the end had come off its anchor piece, hung on again: %s", key, tostring(ok))
                    end
                end
            end)
        end
    end
end

M.hookOf, M.parseHook, M.placeHook = NP.hookOf, NP.parseHook, NP.placeHook
local spawnCopy
local props_goneHook
-- key -> { path, side, back, from }: copy ends held by another player (from:
-- its slot), kept at that player's puppet. Also reached as NP.follow.
NP.follow = {}
local follow = NP.follow

local givenAway = {}        -- key -> until time; late messages about it are ignored

CFG.INV_CLASS = "/Script/Voyage.VoyageBaseInventoryComponent"

-- Stored resources: each game ran its own power, and the guest's boat
-- battery stood empty while the host's had 272 (2026-11-15), so nothing on the
-- guest's boat had power. The host sends what the modules near either player
-- hold and the guest's modules are topped up or drained to it. Electricity
-- (type 0) only; diesel, water, oxygen and the rest were never sent, and a
-- half-full tank showed different levels (user 2026-11-22).
-- Both games burn fuel alike (bench: 22 diesel in 30 s in both), so for the
-- other types the side that changed a tank more since the last agreed level
-- (pumping, filling) wins; the guest sends its level back to the host then.
CFG.MODULE_CLASS = "/Script/Voyage.VoyageModuleComponent"
CFG.CHARGE_SECONDS, CFG.CHARGE_RADIUS = 2, 6000
local lastCharge, chargeSent = -100, {}
local typesOf = {}   -- module key -> resource types with a capacity (fixed per module)
local agreed = {}    -- guest: "key|type" -> level both games last had
-- When agreed was last set. The host sends a module only while it is within
-- CHARGE_RADIUS of this player: no line means away, and a baseline from
-- before then may be minutes old. Older than AGREED_SECONDS (five charge
-- rounds) it is not trusted and the host's level counts: away from the tank
-- this player cannot have changed it, while the host (or another guest) may
-- have filled it in, which a returning guest sent back over (audit #33).
NP.agreedAt, NP.AGREED_SECONDS = {}, 10

-- Custom1-3 are a machine's own working state, not a store: the recycler's
-- Custom2 ran to 0 in the guest's copy and stayed 30 at the host, and the two
-- were set back and forth every 4 s for an hour (player report 29/11).
CFG.CUSTOM_TYPES = { [7] = true, [8] = true, [9] = true }

local function resourceTypes(key, m)
    local t = typesOf[key]
    if t then return t end
    t = {}
    for i = 0, 31 do
        local okM, max = pcall(function() return m:GetMaxResourceAmount(i) end)
        if okM and max and max > 0 and not CFG.CUSTOM_TYPES[i] then t[#t + 1] = i end
    end
    typesOf[key] = t
    return t
end

local function setLevel(m, t, want)
    local d = want - m:GetTotalResourcesAmountForType(t)
    if math.abs(d) < math.max(1, want * 0.02) then return end
    if t == 0 then
        if d > 0 then m:ForceAddResource(0, d) else m:RemoveResource(0, -d, 2) end
    elseif d > 0 then
        m:ForceAddResource(t, d)
    else
        -- AddResource takes a negative amount exactly (RemoveResource lagged, arkiv).
        m:AddResource(t, d)
        -- Not on a VoyageCustomModuleComponent (the gyro's fuel): the guest flew,
        -- the host stayed at 284 and the two sent their levels every 4 s (2026-12-01).
        local now2 = m:GetTotalResourcesAmountForType(t)
        if math.abs(now2 - want) > math.max(1, want * 0.02) and now2 > want then m:RemoveResource(t, now2 - want, 2) end
    end
end

-- Module registry (P17). sendCharges and listModuleStates each walked every
-- module of the world (about 757) with several game calls per module, in
-- every slice: 22-29 ms per slice tick. Now a census every CENSUS_EVERY s,
-- spread over SLICES ticks, keeps per module path its owner's path, place
-- and whether it rides on something (mobile: a boat's modules move with it);
-- a module already known costs one call (its name). Key, resource types and
-- class are read only once a module is wanted near a player, at most
-- LAZY_PER_TICK new ones per tick, so the first census after a load does not
-- stall the game. Index slicing (every SLICES-th entry) instead of
-- inSlice's GetAddress per module. In NP: the file is near 200 locals.
NP.REG = { CENSUS_EVERY = 10, SLICES = 5, LAZY_PER_TICK = 20, FULL_EVERY = 6 }
-- Host: slot -> { "key|type" -> level last sent to that guest } (the drop to
-- 0 goes once to each guest that had a level above it or was never sent one).
NP.chargeTo = {}
NP.noStick = {}            -- "key|type" -> true: logged once that a set did not take
-- Host: the same for what goes to a guest further than CHARGE_RADIUS away.
NP.farTo = {}

function NP.REG.reset()
    local R = NP.REG
    R.byPath, R.list, R.census, R.at, R.round, R.lazyLeft, R.moved = {}, {}, nil, -100, 0, R.LAZY_PER_TICK, false
    -- byOwner: stable owner path -> an entry, the "p" key of a level-placed
    -- module without the "p" (NP.wishHere). doneAt: when a census last
    -- finished. doubtRound: see NP.objOf.
    R.byOwner, R.doneAt, R.doubtRound, R.hurriedAt = {}, nil, 0, nil
    R.stats = { at = now and now() or 0, cand = 0, lines = 0, rounds = 0 }
end
NP.REG.reset()

-- One census tick. Every census reads a known module's place again (two
-- calls: owner and its location); every FULL_EVERY-th one its mobility too.
-- With the place read only every FULL_EVERY-th census, a portable module a
-- player carried off (a lamp, a generator, onto the boat) stayed at its old
-- place for up to a minute: out of the machine-state list, so switching it
-- there was never sent, and its charge went to the guests at the old place.
-- One that moved since the last census counts as mobile from then on (REG.place
-- reads it live) until a full census finds it attached to nothing.
-- Squared distance (units) a known module must move to count as moved.
NP.REG.MOVED2 = 50 ^ 2
function NP.REG.step()
    local R = NP.REG
    if not R.census then
        if now() - R.at < R.CENSUS_EVERY then return end
        R.at = now()
        R.round = R.round + 1
        R.census = { slice = 0, full = #R.list == 0 or R.round % R.FULL_EVERY == 0 }
    end
    -- Each slice is a walk over every module: a slice refused its slot waits
    -- for the next tick (the census is then a tick or two longer).
    if not NP.slots.take("census") then return end
    local cs = R.census
    NP.heavy = NP.tickNo
    local ok, found = pcall(native.all, "VoyageModuleComponent", 0x30)
    local character = StaticFindObject("/Script/Engine.Character")
    found = (ok and found) or {}
    for i = cs.slice + 1, #found, R.SLICES do
        local m = found[i]
        pcall(function()
            -- Valid before anything is asked of it, and its owner too: a module
            -- being taken apart had none ("the UObject instance is nullptr",
            -- 2026-12-18 00:23:48, a moment before a crash).
            if not m:IsValid() then return end
            local path = pathOf(m)
            if not path or path:find("Default__", 1, true) then return end
            local e = R.byPath[path]
            if e and not cs.full then
                e.seen = R.round
                -- Already mobile: REG.place reads it live when it is wanted.
                if e.mobile then return end
                local o = m:GetOwner()
                if not (o and o:IsValid()) then return end
                local l = o:K2_GetActorLocation()
                if (l.X - e.x) ^ 2 + (l.Y - e.y) ^ 2 + (l.Z - e.z) ^ 2 > R.MOVED2 then
                    e.x, e.y, e.z, e.mobile = l.X, l.Y, l.Z, true
                    R.moved = true
                end
                return
            end
            if not m:IsValid() then return end
            local a = m:GetOwner()
            if not (a and a:IsValid()) then return end
            local l = a:K2_GetActorLocation()
            local mobile = false
            pcall(function()
                local p = a.RootComponent:GetAttachParent()
                mobile = p ~= nil and p:IsValid()
            end)
            if not e then
                e = { path = path, owner = pathOf(a), char = character ~= nil and a:IsA(character) or false }
                e.okey = stablePath(e.owner)
                R.byPath[path], R.byOwner[e.okey] = e, e
                R.list[#R.list + 1] = e
            end
            e.x, e.y, e.z, e.mobile, e.seen = l.X, l.Y, l.Z, mobile, R.round
        end)
    end
    cs.slice = cs.slice + 1
    if cs.slice < R.SLICES then return end
    R.census = nil
    -- Gone: not seen in this census nor the last (one missed by a shifted
    -- object array is kept).
    local keep, byOwner, t = {}, {}, now()
    for _, e in ipairs(R.list) do
        if R.round - (e.seen or 0) <= 1 then
            keep[#keep + 1] = e
            -- Only what this census saw is loaded for a wish (NP.wishHere).
            if e.seen == R.round then byOwner[e.okey] = e end
        else
            R.byPath[e.path] = nil
            -- Known gone: not asked for by a machine-state list that still
            -- names it, and that list is made anew now.
            NP.objs[e.path], NP.objs[e.owner] = t + NP.MISS_SECONDS, nil
            R.moved = true
        end
    end
    R.list, R.byOwner, R.doneAt = keep, byOwner, t
    -- Misses whose time is over go: nothing else took them out before a
    -- world change.
    for path, v in pairs(NP.objs) do
        if type(v) == "number" and (t >= v or v - t > NP.MISS_SECONDS) then NP.objs[path] = nil end
    end
end

-- A mobile module's place now (it rides on a boat); false when it is gone.
function NP.REG.place(e)
    if not e.mobile then return true end
    local a = NP.objOf(e.owner, e)
    if not a then return false end
    local l = a:K2_GetActorLocation()
    e.x, e.y, e.z = l.X, l.Y, l.Z
    return true
end

-- Key and class (and with types, the resource types) of a module wanted near
-- a player, read the first time within the tick's budget. nil: not yet.
function NP.REG.info(e, types)
    local R = NP.REG
    -- The wire key changes when ids do (the host's id map on a guest, an
    -- alias, markOwn: props.version), so it is read again then; kept for
    -- good, a guest's machine kept the key it had before the id map and the
    -- host never found it. Without budget left the old key serves a tick more.
    local ver = props.version or 0
    if not e.key or (e.ver ~= ver and R.lazyLeft > 0) then
        if R.lazyLeft <= 0 then return nil end
        R.lazyLeft = R.lazyLeft - 1
        -- Through NP.objOf (kept, and one not found is not asked for again
        -- at once): asked of the game each time, up to LAZY_PER_TICK paths
        -- of an unloaded place were looked up in one tick whenever the names
        -- changed (props.version).
        local a = NP.objOf(e.owner, e)
        if not a then return nil end
        e.cls = e.cls or a:GetClass():GetFName():ToString()
        -- The component's name is the last part of its path (no game call).
        e.key, e.ver = NP.moduleKey(a, e.path:match("[%.:]([^%.:]+)$"), keyOf(a), e.cls), ver
    end
    if types and not e.types then
        if R.lazyLeft <= 0 then return nil end
        R.lazyLeft = R.lazyLeft - 1
        local m = NP.objOf(e.path, e)
        if not m then return nil end
        e.types = resourceTypes(e.key, m)
        -- Nothing to store: never a charge candidate again.
        e.noStore = #e.types == 0
    end
    return e
end

-- Spread like the cable poll: 757 modules in one tick were 29 ms every 2 s.
CFG.CHARGE_SLICES = 5
-- A charge line stays under this (a line over coopnet's MAX_FRAME goes as
-- one large datagram; 25 entries with level paths were 2.5 KB).
CFG.CHARGE_BYTES = 900
local chargeSlice

-- Within CHARGE_RADIUS of its own puppet a guest gets every level each round
-- (P17): a lost line costs one round, and receiveCharges corrects drift and
-- finds the guest's own changes only when a line comes. One near every guest
-- goes in one line to all (net.send), else to each (net.sendTo).
-- Everything farther away it gets too, but looked at only every FAR_EVERY-th
-- round, only what changed since, and reliably, since it is not repeated. With
-- nothing sent from there, a base 200 m up or down the same station ran on the
-- guest's own levels: a battery empty in one game fed a machine in the other.
-- A far line (third field "f") is the host's word alone: nobody has changed the
-- tank by hand from there.
NP.FAR_EVERY, NP.chargeRound = 5, 0

-- A module's object by path, kept while it is valid: charging and machine
-- states looked each one up by path every round. In a storm at sea both
-- took the host's game up to 160 ms a tick (user 2026-12-12), one machine
-- read up to 26 ms; which call is slow the machine-state line now says.
-- One not found is not looked for again for MISS_SECONDS: at sea, with the
-- world streaming in, a lookup took 20-25 ms, and modules not loaded were
-- looked for on every round (charging and machine states 300 ms a second,
-- user 2026-12-13).
-- A place that unloads takes all its modules at once (the host sailing off,
-- reports 20261214: "power.lua:1817" and ":1764", this lookup and REG.info's,
-- among the slow lookups, 13-19 ms for each path not found). Each of them
-- was then asked for once per MISS_SECONDS, one a tick, until the census
-- dropped it two rounds later. Now the first path not found says the registry
-- is out of date (REG.doubtRound: the next census to start, due at once), and
-- until a census that began after it has seen a module again (e.seen), that
-- module is not asked for by path; one whose object is still kept and valid
-- is served as before. e: the module's registry entry when the caller has it
-- (else found by the module's path); a path the registry does not know is
-- asked for as before.
-- The kept objects are holds (native.hold): a module dismantled, or a base
-- left behind while sailing, is freed by the game, and IsValid on a kept
-- pointer to it was an access violation past every pcall. One whose module
-- the census drops is let go there.
NP.objs, NP.MISS_SECONDS = {}, 10
function NP.objOf(path, e)
    local m = NP.objs[path]
    if type(m) == "number" then
        if now() < m then return nil end
        m = nil
    end
    if m then
        local o = native.held(m)
        if o then return o end
    end
    local R = NP.REG
    e = e or R.byPath[path]
    if e and (e.seen or 0) < R.doubtRound then
        NP.objs[path] = nil
        return nil
    end
    m = StaticFindObject(path)
    if not (m and m:IsValid()) then
        NP.objs[path] = now() + NP.MISS_SECONDS
        if e then
            R.doubtRound = R.round + 1
            -- Out of turn at most once per CENSUS_EVERY: paths that keep
            -- failing must not keep the census running.
            local t = now()
            if t - (R.hurriedAt or -100) >= R.CENSUS_EVERY or t < (R.hurriedAt or -100) then R.hurriedAt, R.at = t, -100 end
        end
        return nil
    end
    NP.objs[path] = native.hold(m)
    return m
end

-- A slice of the charge round looks at modules for at most CH.BUDGET ms and
-- goes on where it stopped in the next tick (CH.resume), as machine states do.
local CH = { BUDGET = 3, resume = nil }
NP.CH = CH
local function sendCharges()
    local R = NP.REG
    if not chargeSlice then
        if now() - lastCharge < CFG.CHARGE_SECONDS then return end
        lastCharge = now()
        chargeSlice = 0
        NP.chargeRound = NP.chargeRound + 1
    end
    local slice = chargeSlice
    NP.heavy = NP.tickNo
    -- The guests where they stand; the host's own pawn is no centre (its own
    -- modules are its own). A guest without a puppet (respawning) gets nothing
    -- until it stands again.
    local guests = {}
    if M.peers then
        M.peers.each(function(slot, actor)
            local okL, l = pcall(function() return actor:K2_GetActorLocation() end)
            if okL and l then guests[#guests + 1] = { slot = slot, x = l.X, y = l.Y, z = l.Z } end
        end)
    end
    if #guests == 0 then chargeSlice, CH.resume = nil, nil return end
    local bodies, bodyN = NP.sockets()
    local r2 = CFG.CHARGE_RADIUS ^ 2
    -- dest ("*", a slot, or "f" and a slot: far) -> { parts, size, sure }. A batch with a level of 0
    -- goes reliably: charge goes unreliable and repeats while a level is above
    -- 0, but the drop to 0 is sent once, and a lost one left a guest's
    -- battery charged for good.
    local batches = {}
    local lines = 0
    local function flush(dest, b)
        if #b.parts == 0 then return end
        local line = table.concat(b.parts, ";")
        local far = type(dest) == "string" and dest:match("^f(%d+)$")
        if far then
            net.sendToSure(tonumber(far), "charge", line, "f")
        elseif dest == "*" then
            (b.sure and net.sendSure or net.send)("charge", line)
        else
            (b.sure and net.sendToSure or net.sendTo)(dest, "charge", line)
        end
        lines = lines + 1
        b.parts, b.size, b.sure = {}, 0, false
    end
    local function add(dest, entry, sure)
        local b = batches[dest]
        if not b then
            b = { parts = {}, size = 0, sure = false }
            batches[dest] = b
        end
        if b.size > 0 and b.size + #entry + 1 > CFG.CHARGE_BYTES then flush(dest, b) end
        b.parts[#b.parts + 1] = entry
        b.size = b.size + #entry + 1
        b.sure = b.sure or sure
    end
    local cand = 0
    local t0, cutAt = os.clock(), nil
    for i = CH.resume or (slice + 1), #R.list, CFG.CHARGE_SLICES do
        if (os.clock() - t0) * 1000 >= CH.BUDGET then cutAt = i break end
        local e = R.list[i]
        -- The battery on a puppet (peerpower's body socket) is no module of
        -- the world: each game has its own, one per player, made in its own
        -- order, and its name here can be another player's there.
        if not e.char and not e.noStore and not (bodyN > 0 and bodies[e.owner]) then pcall(function()
            if not R.place(e) then return end
            local wanted, far = {}, {}
            local farTurn = (i // CFG.CHARGE_SLICES + NP.chargeRound) % NP.FAR_EVERY == 0
            for _, g in ipairs(guests) do
                if (g.x - e.x) ^ 2 + (g.y - e.y) ^ 2 + (g.z - e.z) ^ 2 < r2 then
                    wanted[#wanted + 1] = g.slot
                elseif farTurn then
                    far[#far + 1] = g.slot
                end
            end
            if #wanted == 0 and #far == 0 then return end
            -- What is near goes first when keys are still to be read.
            if #wanted == 0 and not (e.key and e.types) and R.lazyLeft <= R.LAZY_PER_TICK / 2 then return end
            if not R.info(e, true) or e.noStore then return end
            local m = NP.objOf(e.path, e)
            if not m then return end
            cand = cand + 1
            local parts, sure = {}, false
            local farParts = {}
            for _, t in ipairs(e.types) do
                local amount = m:GetTotalResourcesAmountForType(t)
                local k = e.key .. "|" .. t
                for _, s in ipairs(far) do
                    local to = NP.farTo[s] or {}
                    NP.farTo[s] = to
                    local last = to[k]
                    -- 2 % as in setLevel: less is not put in over there either.
                    if not last or (amount <= 0 and last > 0) or math.abs(amount - last) >= math.max(1, amount * 0.02) then
                        to[k], chargeSent[k] = amount, amount
                        -- Once close, that guest hears it again, a 0 too.
                        if NP.chargeTo[s] then NP.chargeTo[s][k] = nil end
                        farParts[s] = farParts[s] or {}
                        table.insert(farParts[s], string.format("%d:%.1f", t, amount))
                    end
                end
                -- A level never sent to that guest counts as had: it may have
                -- fallen to 0 while the guest was away (the host draining a
                -- battery 60 m from it), and the guest still shows the old one.
                -- Its 0 then goes once; to[k] = 0 stops the repeats.
                local had = false
                for _, s in ipairs(wanted) do
                    local to = NP.chargeTo[s]
                    if not to or to[k] == nil or to[k] > 0 then had = true break end
                end
                if #wanted > 0 and (amount > 0 or had) then
                    if amount <= 0 then sure = true end
                    chargeSent[k] = amount
                    parts[#parts + 1] = string.format("%d:%.1f", t, amount)
                    for _, s in ipairs(wanted) do
                        local to = NP.chargeTo[s]
                        if not to then
                            to = {}
                            NP.chargeTo[s] = to
                        end
                        to[k] = amount
                        if NP.farTo[s] then NP.farTo[s][k] = nil end
                    end
                end
            end
            for s, fp in pairs(farParts) do add("f" .. s, e.key .. "=" .. table.concat(fp, ","), true) end
            if #parts == 0 then return end
            local entry = e.key .. "=" .. table.concat(parts, ",")
            if #wanted == #guests then
                add("*", entry, sure)
            else
                for _, s in ipairs(wanted) do add(s, entry, sure) end
            end
        end) end
    end
    for dest, b in pairs(batches) do flush(dest, b) end
    if cutAt then
        CH.resume = cutAt
    else
        CH.resume = nil
        chargeSlice = slice + 1 < CFG.CHARGE_SLICES and slice + 1 or nil
    end
    -- What a round costs, for the in-game sessions (with "laddning" in power-delar).
    local st = R.stats
    st.cand, st.lines = st.cand + cand, st.lines + lines
    if not chargeSlice then st.rounds = st.rounds + 1 end
    if now() - st.at >= 60 then
        log.debug("loading: %d modules in registry, %d candidates and %d rows in %d passes", #R.list, st.cand, st.lines, st.rounds)
        st.at, st.cand, st.lines, st.rounds = now(), 0, 0, 0
    end
end

-- Machine on/off ----------------------------------------------------------
-- A machine's on/off is the module's desired state (0 off, 2 on). Its button
-- is a Generic_Switch child, but SetDesiredModuleState turns the machine on
-- without the button moving or StateUpdated firing (bench 2026-12-01), and
-- machines were not synced for the user although every button flipped from a
-- script was (user 2026-12-01). So the desired state of modules near the
-- players is read once a second and a change is sent as mstate.
-- Each game reads only the modules near its own player (P17): a machine is
-- switched by a player standing at it, and every game looked around every
-- player before. The list comes from NP.REG; the reads are spread over SLICES
-- ticks, a full pass once a second.
-- seen: module key -> desired state last seen or set here
-- wire: module key -> desired state last sent or received
-- Both walks have a time budget per tick (BUDGET ms) and go on where they
-- stopped: sliced by count, a station with hundreds of modules cost both games
-- up to a second per tick for half a minute (user 2026-12-12, "massive lags").
local MS = { RADIUS = 6000, SECONDS = 1, LIST_SECONDS = 10, BUDGET = 2, SLOW_MS = 5, LOG_EVERY = 10 }
-- A module removed here (another player's removal, props' gone) is still read
-- for a moment: its desired state falls to 0 as it goes, the poll took that for
-- a switch-off and sent it, and every game that had removed the module already
-- warned "does not exist here" and kept the state as a wish for a module that
-- will never come (124-130 warnings per game in one session, each a second
-- after "removing …", reports 20261214). NP.goneAt: actor key -> when it was
-- removed here. For GONE_SECONDS after that no state of it is sent, and a
-- state that comes for it is dropped without a warning or a wish. 30 s as
-- goneEarly allows the same race the other way round (the late line is read
-- within MS.SECONDS plus the pass and then crosses the net; a second in the
-- logs); a runtime actor's id is not given to another module, so a longer
-- time would cost only memory.
MS.GONE_SECONDS = 30
NP.goneAt, NP.goneSwept = {}, -100
function NP.noteGone(key)
    local t = now()
    -- What is past its time goes, at most once per GONE_SECONDS.
    if t - NP.goneSwept > MS.GONE_SECONDS or t < NP.goneSwept then
        NP.goneSwept = t
        for k, at in pairs(NP.goneAt) do
            if t - at > MS.GONE_SECONDS or t < at then NP.goneAt[k] = nil end
        end
    end
    NP.goneAt[key] = t
end
-- Was the module's actor (the module key without "~<component>") removed
-- here within GONE_SECONDS?
function NP.goneLately(moduleKey)
    if next(NP.goneAt) == nil then return false end
    local at = NP.goneAt[moduleKey:match("^(.-)~[^~#|]+$") or moduleKey]
    return at ~= nil and now() - at <= MS.GONE_SECONDS and now() >= at
end
local function resetModuleStates()
    MS.list, MS.building, MS.li, MS.lastList, MS.lastPoll, MS.seen, MS.pi = {}, nil, nil, -100, -100, {}, nil
    MS.wire, MS.inBuild = {}, {}
    MS.stat = { n = 0, ticks = 0, slow = 0, slowWhat = nil, at = -100 }
end
resetModuleStates()

local function listModuleStates()
    local R = NP.REG
    if not MS.li then
        -- A module the census found moved (carried here) is listed now, not
        -- up to LIST_SECONDS later.
        if now() - MS.lastList < MS.LIST_SECONDS and not R.moved then return end
        R.moved = false
        MS.lastList = now()
        MS.li, MS.building, MS.inBuild, MS.short = 1, {}, {}, false
    end
    NP.heavy = NP.tickNo
    local me
    pcall(function()
        local pawn = localPC().Pawn
        if pawn and pawn:IsValid() then me = pawn:K2_GetActorLocation() end
    end)
    local t0 = os.clock()
    if me then
        local bodies, bodyN = NP.sockets()
        local r2 = MS.RADIUS ^ 2
        while MS.li <= #R.list do
            local e = R.list[MS.li]
            MS.li = MS.li + 1
            if not e.char and not (bodyN > 0 and bodies[e.owner]) then pcall(function()   -- a puppet's body battery (see sendCharges)
                if not R.place(e) then return end
                if (me.X - e.x) ^ 2 + (me.Y - e.y) ^ 2 + (me.Z - e.z) ^ 2 >= r2 then return end
                -- Levers, throttle and wheel have their own sync (switch, boat.lua);
                -- known from an earlier pass, they are not looked up again.
                local function skipped(cls)
                    return cls:find("Generic_Switch", 1, true) or cls:find("BP_Throttle", 1, true) or cls:find("BP_Steering", 1, true)
                end
                if e.cls and skipped(e.cls) then return end
                if not R.info(e, false) then
                    MS.short = true
                    return
                end
                if skipped(e.cls or "") or MS.inBuild[e.key] then return end
                MS.inBuild[e.key] = true
                MS.building[#MS.building + 1] = { path = e.path, key = e.key }
            end) end
            if (os.clock() - t0) * 1000 >= MS.BUDGET then break end
        end
    else
        MS.li = #R.list + 1
    end
    if MS.li > #R.list then
        MS.list, MS.building, MS.li = MS.building, nil, nil
        -- Some were left for the next tick's budget (a fresh census): again in a second.
        if MS.short then MS.lastList = now() - MS.LIST_SECONDS + 1 end
    end
end

local function pollModuleStates()
    local S = MS.stat
    if not MS.pi then
        if now() - MS.lastPoll < MS.SECONDS then return end
        MS.lastPoll = now()
        MS.pi = 1
        S.n, S.ticks = 0, 0
    end
    NP.heavy = NP.tickNo
    S.ticks = S.ticks + 1
    local list = MS.list
    local t0 = os.clock()
    while MS.pi <= #list do
        local e = list[MS.pi]
        MS.pi = MS.pi + 1
        local c0 = os.clock()
        local findMs
        pcall(function()
            local m = NP.objOf(e.path)
            findMs = (os.clock() - c0) * 1000
            if not m then return end
            local st = m:GetDesiredModuleState()
            local was = MS.seen[e.key]
            MS.seen[e.key] = st
            -- A wish for it (audit #5): just applied, a change is the game
            -- setting its loaded state over it (the wish's check undoes it);
            -- still waiting, the first read is only the baseline.
            local w = NP.wishOf("mstate", e.key)
            if w and w.applied then return end
            -- First read here: the baseline, unless the state last on the
            -- wire for it differs (switched while it was out of the list,
            -- e.g. carried off; the other games still have the wire state).
            if was == nil and not w then was = MS.wire[e.key] end
            if was == nil or was == st then return end
            -- Being removed (see MS.GONE_SECONDS): by another player's word,
            -- or by this player (the actor is on its way out; two calls,
            -- only for a state that changed).
            local going = NP.goneLately(e.key)
            if not going then
                local okD, dying = pcall(function() return m:GetOwner():IsActorBeingDestroyed() end)
                going = okD and dying == true
            end
            if going then
                log.debug("machine %s: being removed, mode %d not sent", e.key, st)
                return
            end
            MS.wire[e.key] = st
            NP.wishDrop("mstate", e.key)
            net.send("mstate", e.key, st)
            log.debug("machine %s -> mode %d", e.key, st)
        end)
        local ms = (os.clock() - c0) * 1000
        S.n = S.n + 1
        if ms > S.slow then S.slow, S.slowWhat, S.slowFind = ms, e.path, findMs end
        if (os.clock() - t0) * 1000 >= MS.BUDGET then break end
    end
    if MS.pi > #list then
        MS.pi = nil
        -- What one pass cost: how many, in how many ticks, the slowest single read.
        if S.slow >= MS.SLOW_MS and now() - S.at >= MS.LOG_EVERY then
            log.debug("machine states: %d modules in %d ticks, slowest %.1f ms, %.1f of it finding the object (%s)", S.n, S.ticks, S.slow,
                S.slowFind or 0, tostring(S.slowWhat))
            S.at = now()
        end
        S.slow, S.slowWhat = 0, nil
    end
end

local function handleModuleState(msg)
    local key, st = msg[3], tonumber(msg[4])
    if not st then return end
    NP.wishDrop("mstate", key)
    local a, m, base = NP.moduleOf(key)
    -- Removed here a moment ago: the sender's last read of it as it went
    -- (see MS.GONE_SECONDS). No warning and no wish.
    if not (m and m:IsValid()) and NP.goneLately(key) then
        log.debug("machine %s: mode %d for a module removed here, dropped", key, st)
        return
    end
    -- Here but not indexed yet: set once props' next index pass is done (P18).
    if not a and not NP.wishing and props.parkIfUnsure
        and props.parkIfUnsure("mstate", base:sub(2), function() handleModuleState(msg) end) then return end
    if not (m and m:IsValid()) then
        if not NP.wishing then log.warn("machine %s does not exist here", key) end
        NP.wishMiss("mstate", key, msg)
        return
    end
    MS.seen[key], MS.wire[key] = st, st
    if m:GetDesiredModuleState() == st then return end
    m:SetDesiredModuleState(st)
    log.debug("machine %s set to mode %d (now %s)", key, st, tostring(m:GetDesiredModuleState()))
end

-- A module with a cable to this player's own body. The guest charging itself
-- from a battery drained only its copy; the host's cable goes to the puppet's
-- battery, which is closed to the game's flow, so the host's battery stayed
-- full and topped the guest's up again every 2 s (user 2026-11-30). For such
-- a module electricity goes back to the host like the other types.
local function feedsMe(key)
    local mark = "|" .. key .. "#"
    for _, st in pairs(cableStates or {}) do
        if st:find("@jag#", 1, true) and ("|" .. st):find(mark, 1, true) then return true end
    end
    return false
end

-- One module's levels from the host. msg: { "charge", _, key, levels = { type ->
-- amount }, far = true }. A module not here (not streamed in) leaves them as a
-- wish: looked up again every 2 s it made a scan of every saved object each
-- time (75 ms, 2026-11-24).
function NP.levels(msg)
    local key, far = msg[3], msg.far
    local _, m, base = NP.moduleOf(key)
    if not (m and m:IsValid()) then
        NP.wishMiss("charge", key, msg)
        return
    end
    NP.wishDrop("charge", key)
    local back = {}
    for t, host in pairs(msg.levels) do
        if not CFG.CUSTOM_TYPES[t] then
            local k = key .. "|" .. t
            local mine, was = m:GetTotalResourcesAmountForType(t), not far and agreed[k] or nil
            local tol = math.max(1, host * 0.02)
            local age = now() - (NP.agreedAt[k] or now())
            if was and age > NP.AGREED_SECONDS then
                if math.abs(mine - host) > tol then
                    log.debug("level %s type %d: last shared level is %.0f s old, the host's %.1f counts (here %.1f)", key, t, age, host, mine)
                end
                was = nil
            end
            -- A far level is no baseline for what this player does here later.
            NP.agreedAt[k] = far and -100 or now()
            if (t ~= 0 or feedsMe(base)) and was and math.abs(mine - was) > math.abs(host - was) + tol then
                agreed[k] = mine
                back[#back + 1] = string.format("%d:%.1f", t, mine)
                log.debug("level %s type %d changed here: %.1f -> %.1f (host %.1f), sending", key, t, was, mine, host)
            else
                setLevel(m, t, host)
                -- What the tank holds after the set, not what was asked: a set
                -- that did not take (the gyro's fuel at a guest) read as a
                -- change made here next round and went back as the guest's
                -- own, so every litre the host filled in was taken out again
                -- and the empty tank saved (user 2026-12-18).
                local after = m:GetTotalResourcesAmountForType(t)
                if math.abs(after - host) > math.max(1, host * 0.02) then
                    if not NP.noStick[k] then
                        NP.noStick[k] = true
                        log("level %s type %d: set to the host's %.1f, holds %.1f here (not sent back)", key, t, host, after)
                    end
                end
                agreed[k] = after
            end
        end
    end
    -- For the host alone: its next charge round spreads the level to everyone.
    if #back > 0 then net.sendHost("chargeback", key .. "=" .. table.concat(back, ",")) end
end

-- Near levels are set at once. Far ones, and those of a module that is missing
-- here so far, wait in the wish list, the newest of each type: it looks up a
-- few a tick, and one that is missing less and less often. A far line names
-- 10-20 modules, and a lookup of one that is not there takes about 8 ms.
local function receiveCharges(msg)
    local far = msg[4] == "f"
    for key, list in (msg[3] or ""):gmatch("([^;=]+)=([^;]+)") do
        local open = NP.wishOf("charge", key)
        local levels = open and open.msgs[1].levels or {}
        for ts, v in list:gmatch("(%d+):([%d%.%-]+)") do levels[tonumber(ts)] = tonumber(v) end
        local one = { "charge", msg[2], key, levels = levels, far = far, from = msg.from }
        if far or open then
            NP.wishMiss("charge", key, one)
            local e = NP.wishOf("charge", key)
            if open then e.tryAt = open.tryAt elseif e.misses == 0 then e.tryAt = -100 end
            -- This player is close to it: no longer than 16 s between two looks.
            if not far then e.misses = math.min(e.misses, 4) end
        else
            local ok, err = pcall(NP.levels, one)
            if not ok then log.error("level %s: %s", key, tostring(err)) end
        end
    end
end

-- Host: levels a guest changed itself. Two guests changing the same tank in
-- one round are applied in the order they arrive: the last one counts.
local function receiveChargeBack(msg)
    for key, list in (msg[3] or ""):gmatch("([^;=]+)=([^;]+)") do
        pcall(function()
            local _, m = NP.moduleOf(key)
            if not (m and m:IsValid()) then return end
            for ts, v in list:gmatch("(%d+):([%d%.%-]+)") do
                local t, want = tonumber(ts), tonumber(v)
                local cur = m:GetTotalResourcesAmountForType(t)
                setLevel(m, t, want)
                if log.debugOn then
                    log.debug("level %s type %d from player %s: %.1f -> %.1f", key, t, tostring(msg.from), cur, m:GetTotalResourcesAmountForType(t))
                end
            end
        end)
    end
end

local function inventories()
    local list, seen = {}, {}
    -- The controller first: a nil pawn ends ipairs, and the controller's
    -- inventories were left out with it.
    for _, owner in ipairs({ localPC(), localPC().Pawn }) do
        local ok, comps = pcall(function() return owner:K2_GetComponentsByClass(StaticFindObject(CFG.INV_CLASS)) end)
        for _, c in ipairs((ok and comps) or {}) do
            local okG, obj = pcall(function() return c:get() end)
            local inv = (okG and obj) or c
            local addr = inv:GetAddress()
            if not seen[addr] then
                seen[addr] = true
                list[#list + 1] = inv
            end
        end
    end
    return list
end

local function counts(item)
    local t = {}
    for _, inv in ipairs(inventories()) do
        local ok, k = pcall(function() return inv:GetNumItems(item) end)
        t[inv:GetAddress()] = { inv = inv, n = (ok and k) or 0 }
    end
    return t
end

local function describe(t)
    local parts = {}
    for _, e in pairs(t) do parts[#parts + 1] = e.inv:GetFName():ToString() .. "=" .. e.n end
    return table.concat(parts, " ")
end

-- Our own cable, removed by the other player through their copy: the player
-- who removed it (to: that player's slot, the sender of the message that said
-- so) gets the cable's own ItemsConsumed, and the cable here is destroyed
-- (its removal goes out as gone where the caller lets it). Not a mooring
-- line: it belongs to the boat (below).
-- Before (audit #34) the cable was always unplugged with our own pawn, which
-- reels it into our inventory with its full length (destroying the actor or
-- StartCableReelIn refunded nothing), and whatever the inventory grew by in
-- 3 s went to the remover: two removers within 3 s got both refunds in one
-- give, and a cable this player reeled in meanwhile went too. That stays
-- for a cable without a readable amount or nobody known to give it to.
local function giveAway(cable, key, to)
    to = to or NP.soleOther()
    givenAway[key] = now() + 5
    local utils = StaticFindObject("/Script/Voyage.Default__VoyageInventoryUtils")
    local okI, item = pcall(function() return utils:FindItemForActor(cable) end)
    local itemPath = okI and item and item:IsValid() and pathOf(item)
    local okM, moor = pcall(function() return cable.bMooringCable end)
    local okC, consumed = pcall(function() return cable.ItemsConsumed end)
    consumed = okC and tonumber(consumed) or nil
    if not (okM and moor) and itemPath and consumed and consumed >= 1
            and to and M.peers and M.peers.find and M.peers.find(to) then
        local n = math.floor(consumed)
        if cable:IsValid() then require("persist").destroy(cable) end
        net.sendTo(to, "give", itemPath, n)
        log.debug("cable %s: removed by player %d, %d of %s sent", key, to, n, itemPath)
        return
    end
    local before = itemPath and counts(item) or {}
    -- Without a pawn now its inventories are not in before, and 3 s later
    -- their whole stock looked like growth: not measured, the length is sent.
    local pawnBefore = localPC().Pawn
    local measured = pawnBefore and pawnBefore:IsValid()
    -- What the cable is worth: the length it still carries. The game's own
    -- unplug put 0-33 m of a 90 m cable back and StartCableReelIn returned
    -- false every time, so the remover got a stub and the rest of the cable was
    -- gone (user report 2026-12-07). The rest is refunded below.
    local okL, _, cableLen = pcall(lengthOf, cable)
    -- CableLength is in cm (one segment is 12 cm), the inventory counts metres.
    local expected = ((okL and tonumber(cableLen)) or 0) / 100
    local pawn = localPC().Pawn
    local a, b = plugsOf(cable)
    local okPc, piece = pcall(NP.pieceOf, cable, a, b)
    if not okPc then piece = nil end
    for _, sk in ipairs({ a, b }) do
        if sk ~= "-" and cable:IsValid() then
            local sock = findSocket(sk)
            local ok, err = pcall(function() sock:ReleaseSocketCable(pawn) end)
            if ok then log.debug("cable %s: removed by the other, dropping %s: %s", key, sk, "ok")
            else log("cable %s: removed by the other, dropping %s: %s", key, sk, tostring(err)) end
        end
    end
    -- A mooring line belongs to the boat, not the inventory: unplugged it
    -- stood stiff at full length (2026-11-18). Removed, the boat's socket
    -- brings back its built-in line, folded up, as when the owner removes it.
    if okM and moor then
        noteEmptied(a, b)
        -- A vehicle's anchor piece goes with the line, where the game left it.
        if piece and piece:IsValid() then pcall(function() require("persist").destroy(piece) end) end
        if cable:IsValid() then require("persist").destroy(cable) end
        log.debug("cable %s: mooring line removed by the other, boat's own line back", key)
        return
    end
    if cable:IsValid() then
        local ok, res = pcall(function() return cable:StartCableReelIn() end)
        if ok then log.debug("cable %s: remains after unplugging, StartCableReelIn -> %s", key, tostring(res))
        else log("cable %s: remains after unplugging, StartCableReelIn -> %s", key, tostring(res)) end
    end
    if not itemPath then log.warn("cable %s: cannot find the cable's item, stays here", key) return end
    ExecuteInGameThreadWithDelay(3000, function()
        local it = StaticFindObject(itemPath)
        local after = counts(it)
        -- With ItemsConsumed: whether it matches what came into the inventory
        -- (the amount sent when it can be read, see above).
        if log.debugOn then log.debug("cable %s: before %s | after %s (ItemsConsumed %s)", key, describe(before), describe(after), tostring(consumed)) end
        -- Nobody to give it to (that player has left, or it is not known who
        -- of several it was): the cable stays in this inventory.
        if not (to and M.peers and M.peers.find(to)) then
            log("cable %s: no receiver (player %s), cable stays here", key, tostring(to))
            return
        end
        local sent = 0
        for addr, e in pairs(measured and after or {}) do
            local grew = e.n - ((before[addr] and before[addr].n) or 0)
            if grew > 0 then
                local ok, removed = pcall(function() return e.inv:RemoveItem(it, grew, -1, true) end)
                if not ok then
                    log("cable %s: takes %d from %s -> %s, now %s", key, grew, e.inv:GetFName():ToString(),
                        tostring(removed), tostring(e.inv:GetNumItems(it)))
                elseif log.debugOn then
                    log.debug("cable %s: takes %d from %s -> %s, now %s", key, grew, e.inv:GetFName():ToString(),
                        tostring(removed), tostring(e.inv:GetNumItems(it)))
                end
                if ok and removed and removed > 0 then sent = sent + removed end
            end
        end
        -- To that player only: sent to all, everyone else got the cable too.
        if sent > 0 then net.sendTo(to, "give", itemPath, sent) end
        -- The rest of the cable's length (upstream 0.2.45), to the same player.
        local missing = math.floor(expected - sent + 0.5)
        if missing > 0 then
            net.sendTo(to, "give", itemPath, missing)
            log("cable %s: gave %d of %d to player %d (the game gave %d, the rest is refunded)", key, sent + missing,
                math.floor(expected + 0.5), to, sent)
        end
    end)
end

-- A cable we laid ourselves this session: its key is our own id with our
-- maker's mark (props.wire), and it is not our copy of somebody else's.
-- Also one from the save we kept real (NP.keepReal): the others have copies.
function NP.laidHere(key, localId)
    if not localId or localId == "0" or copies[localId] or props.isCopy(localId) then return false end
    if NP.keptReal[key] then return true end
    local w = props.wire(localId)
    return w ~= localId and key == "i" .. w
end

-- Our plug change of a real cable is being sent: a plugged end pulled out or
-- moved while the other end stays in makes every other game swap its cable for
-- a copy (applyCable), so ours is the only real one (audit #4: by slot alone
-- nobody handed it over with 3+ players). Not for plugging a loose end in (the
-- others still have theirs real), nor for both ends out, nor a mooring line.
function NP.keepReal(c, key, rawId, prev, a, b)
    if not (prev and rawId) or props.isCopy(rawId) then return end
    local okM, moor = pcall(function() return c.bMooringCable end)
    if not okM or moor then return end
    local pa, pb = prev:match("^(.*)|(.*)|[^|]*$")
    if not pa then return end
    local function moved(was, is, otherWas, otherIs)
        return was ~= "-" and is ~= was and otherWas ~= "-" and otherIs == otherWas
    end
    if moved(pa, a, pb, b) or moved(pb, b, pa, a) then NP.keptReal[key] = true end
end

-- Another player removed a cable that is real here. It is real in every game
-- that has not swapped it for a copy, and each of them giving the cable to the
-- remover handed out one cable per game. So exactly one game does: the one
-- that laid it or kept it real (NP.keepReal); for any other cable (from the save) the lowest slot apart
-- from the remover's, which every game works out alike. The others only
-- remove theirs.
function NP.refunds(laid, from)
    if laid then return true end
    local me = net.me
    if not me then return isHost end
    for _, slot in ipairs(M.peers and M.peers.ids() or {}) do
        if slot ~= from and slot < me then return false end
    end
    return true
end

CFG.PLAYER_INVENTORY = 1   -- EVoyageInventoryType::PlayerInventory

local function receiveGive(msg)
    local path, n = msg[3], tonumber(msg[4])
    local item = StaticFindObject(path)
    if not (item and item:IsValid()) or not n or n <= 0 then log.warn("give: unknown item %s", tostring(path)) return end
    local okP, inv = pcall(function() return localPC():GetInventoryComponent(CFG.PLAYER_INVENTORY) end)
    if not (okP and inv and inv:IsValid()) then log.warn("give: cannot find the player's inventory") return end
    local before = inv:GetNumItems(item)
    local ok, err = pcall(function() inv:AddItems({ [item] = n }, true, true, 0) end)
    if not ok then
        log("give: %d pcs %s to %s: %s (%s -> %s)", n, path, inv:GetFName():ToString(), tostring(err),
            tostring(before), tostring(inv:GetNumItems(item)))
    elseif log.debugOn then
        log.debug("give: %d pcs %s to %s: %s (%s -> %s)", n, path, inv:GetFName():ToString(), "ok",
            tostring(before), tostring(inv:GetNumItems(item)))
    end
end

-- The other player removed their copy of our cable (picked it up, or the
-- game removed it when they unplugged it): the cable goes to them.
-- from: the slot of the player whose game said so, when props.lua passes it
-- on; without it only "the one other player" is known.
props_goneHook = function(owner, id, from)
    -- Gone: no wish for it may bring it back (a copy of a cable that is no more).
    NP.wishGone("i" .. id)
    -- Not what props.lua then leaves standing (a boat, a vehicle someone
    -- sits in): its machine states go on as before.
    local okK, kept = pcall(function()
        return owner:GetClass():GetFName():ToString():find("Boat", 1, true) ~= nil
            or (props.isOccupiedVehicle ~= nil and props.isOccupiedVehicle(owner) == true)
    end)
    if not (okK and kept) then NP.noteGone("i" .. id) end
    local cableClass = StaticFindObject("/Script/Voyage.ModulesConnectCable")
    if not (cableClass and cableClass:IsValid() and owner:IsA(cableClass)) then return false end
    local pc = owner:GetComponentByClass(StaticFindObject(CFG.PERSIST_CLASS))
    local localId = pc and pc:IsValid() and tostring(pc.PersistentUniqueId)
    if localId and copies[localId] then return false end
    from = tonumber(from) or NP.soleOther()
    -- One game hands the cable over (NP.refunds); in the others props.lua
    -- removes it like any other thing that is gone. A mooring line is no
    -- inventory item and is taken away the same in every game.
    local okM, moor = pcall(function() return owner.bMooringCable end)
    -- A cable props.lua knows as another player's (a joiner has it from the
    -- host's save, real but named by the id map) is never handed over here:
    -- the game that laid it does, and by slot alone both could (the joiner
    -- may have got a lower slot than the one who laid it).
    if not (okM and moor) and ((localId and props.isCopy(localId))
            or not NP.refunds(NP.laidHere("i" .. id, localId), from)) then
        -- Late messages about it must not make a copy of a cable that is gone.
        givenAway["i" .. id] = now() + 5
        return false
    end
    if localId then props.suppressGone(localId) end
    giveAway(owner, "i" .. id, from)
    return true
end


local goneEarly = {}         -- key -> time a gone message came for a cable we had no copy of
local consumedOf = {}        -- key -> the sender's ItemsConsumed
local looseInfo = {}         -- key -> { held, back, pos, from } for the loose end; from: slot of the player holding it
local retries = {}           -- key -> { n, at, path, args }: copies not yet plugged in as sent
CFG.RETRY_COUNT, CFG.RETRY_SECONDS = 3, 1.5
CFG.AWAY_COUNT = 20

-- Puts a cable's end sphere at a point. False when the sphere or the point
-- is not there. A cable can go while it is being plugged (the game removes one
-- that snaps, another player's removal lands in the same tick), and its end
-- was then moved unchecked: "wish cable …" failed in K2_SetWorldLocation at
-- the host (reports 20261214).
function NP.putEnd(sphere, loc)
    if not (loc and sphere and sphere:IsValid()) then return false end
    sphere:K2_SetWorldLocation(loc, false, {}, true)
    return true
end

-- Hangs a copy's end on a socket the game could not plug it into, as the game
-- hangs a plugged end: the sphere on the socket, without physics (read from
-- plugged data cables at the host, 2026-12-17: SphereA's parent the socket,
-- not simulated). Only put there, the end of a data cable between two
-- sensors floated off in the host's game (user 2026-12-17, 21:22).
function NP.pinEnd(sphere, sockKey)
    local sock = sockKey ~= "-" and findSocket(sockKey)
    if not (sock and sock:IsValid() and sphere and sphere:IsValid()) then return false end
    pcall(function() sphere:SetSimulatePhysics(false) end)
    sphere:K2_AttachToComponent(sock, FName("None"), 2, 2, 1, false)
    return true
end

-- from: slot of the player whose message this is (nil when it is our own
-- doing: a copy plugged in again after its shape was built).
local function applyCable(cable, key, sockA, sockB, class, maxLen, len, from)
    applyingCable[key] = now() + 3
    -- What the others have now; a change of it here is ours to tell.
    NP.plugsSent[key] = sockA .. "|" .. sockB
    -- And what this game is to follow: until it has those plugs, an end of
    -- them out here is no hand of this player's (pollCable).
    NP.wanted[key] = sockA .. "|" .. sockB
    local pc = cable:GetComponentByClass(StaticFindObject(CFG.PERSIST_CLASS))
    local localId = pc and pc:IsValid() and pc.PersistentUniqueId
    -- Only copies take the sender's length; an original keeps its own, which
    -- decides how much cable is refunded when it is removed.
    local hereA, hereB = plugsOf(cable)
    local isCopy = copies[tostring(localId)] ~= nil
    local bothWanted = sockA ~= "-" and sockB ~= "-" and not (hereA == sockA and hereB == sockB)
    -- A copy still to be plugged in at both ends gets its length after that:
    -- given first, it had more segments than ConnectCable has room for (see
    -- NP.plugFits), in every copy with both ends in.
    local lengthLater = isCopy and bothWanted
    if isCopy then
        if not lengthLater then setLength(cable, maxLen, len) end
        -- The game saves ItemsConsumed and rebuilds the length from it on
        -- load: copies saved with 0 came back 96 cm long (2026-11-17).
        local consumed = consumedOf[key]
        if consumed then pcall(function() cable.ItemsConsumed = consumed end) end
    end
    if hereA == sockA and hereB == sockB then
        -- Same plugs, the loose end let go or picked up: it stopped or starts
        -- following the puppet's hand.
        local loose = looseInfo[key]
        if loose and copies[tostring(localId)] and (sockA == "-") ~= (sockB == "-") then
            local side = sockA == "-" and "SphereA" or "SphereB"
            if loose.held then
                pcall(NP.placeHook, key, cable, cable[side], nil)
                -- Passed from one player's hand to another's: it follows the new one.
                local f = follow[key]
                if not f or f.from ~= loose.from then
                    follow[key] = { path = pathOf(cable), side = side, back = loose.back, from = loose.from }
                end
            elseif follow[key] or loose.pos then
                follow[key] = nil
                -- On its anchor piece, else on the surface (M.onSurface);
                -- traced only when the sent point moved.
                local okH, hung = pcall(NP.placeHook, key, cable, cable[side], loose.hook)
                if not okH then log("cable %s: anchor piece: %s", key, tostring(hung)) end
                local lp = loose.pos
                if lp and not (okH and hung) then
                    local at = string.format("%.0f,%.0f,%.0f", lp.X, lp.Y, lp.Z)
                    if not (loose.placedFor == at and loose.placed) then
                        loose.placedFor, loose.placed = at, M.onSurface(cable, lp)
                    end
                    NP.putEnd(cable[side], loose.placed)
                end
            end
        end
        return
    end
    -- Unplugging through the game (ReleaseSocketCable) reels the cable into
    -- this player's inventory, so it is never used here.
    if (hereA ~= "-" and hereA ~= sockA) or (hereB ~= "-" and hereB ~= sockB) then
        -- A cable from the save is in both games and counts as ours. Unplugged at one end
        -- by the other player, it was taken for removed: reeled in and refunded here,
        -- and when they plugged it in again the late messages were ignored, so it never
        -- came back (bench 2026-11-25, cables missing for the guest). With an end still
        -- in, it is replaced by a copy like any other unplugged cable.
        -- Only for a cable we did not lay: one we laid, unplugged by them through their
        -- copy, is handed over to them as before (that copy is gone in their game).
        -- (Known by our own mark on the key, not by "h"/"g": every guest has "g".)
        local weLaid = NP.laidHere(key, tostring(localId))
        local oneEndIn = not weLaid and (sockA ~= "-" or sockB ~= "-")
        -- A mooring line they let go of is freed at that end, not removed: the game
        -- then reels it into its socket as in singleplayer (2026-11-30).
        local okM, moor = pcall(function() return cable.bMooringCable end)
        if oneEndIn and not copies[tostring(localId)] and okM and moor then
            local freed = false
            for i, conn in ipairs({ cable.ConnectorMeshA, cable.ConnectorMeshB }) do
                local want, here = i == 1 and sockA or sockB, i == 1 and hereA or hereB
                if want == "-" and here ~= "-" then
                    local s = cable:GetSocket(conn)
                    if s and s:IsValid() then s:BreakConnection(nil) freed = true end
                end
            end
            if freed then
                log.debug("cable %s: mooring line dropped at the other, dropped here too", key)
                return
            end
        end
        -- Our own real cable with an end still in: that end stays, the other is
        -- unplugged through the game (DisconnectCableFromSocket), the cable is
        -- kept. Destroyed and made anew it got a new save id, and was gone from
        -- the save when the new one could not be made (stock-take 2026-12-14).
        if oneEndIn and not copies[tostring(localId)] and M.unplugEnds(cable, sockA, sockB, hereA, hereB) then
            log.debug("cable %s: unplugged at the other, unplugged here through the game", key)
            return
        end
        if copies[tostring(localId)] or oneEndIn then
            if localId and localId ~= 0 then props.suppressGone(tostring(localId)) end
            -- Our copy of their cable: they unplugged an end and hold it, so
            -- the copy is re-created with only the end that is still in.
            require("persist").destroy(cable)
            log.debug("cable %s: unplugged at the other, %s removed", key, copies[tostring(localId)] and "the copy" or "our cable")
            if sockA ~= "-" or sockB ~= "-" then spawnCopy(key, class or pathOf(cable:GetClass()), sockA, sockB, maxLen, len, from) end
        elseif (okM and moor) or (not props.isCopy(tostring(localId))
                and NP.refunds(weLaid, from or NP.soleOther())) then
            -- (Not one props.lua knows as another player's: see props_goneHook.)
            -- Our own cable, unplugged by them through their copy (which the
            -- game removes at once). Its removal here is sent: a copy knocked
            -- out of a socket by another cable stayed hanging in their game
            -- (2026-11-24).
            giveAway(cable, key, from)
        else
            -- Real here too, but another game hands it over (NP.refunds).
            givenAway[key] = now() + 5
            if localId and localId ~= 0 then props.suppressGone(tostring(localId)) end
            require("persist").destroy(cable)
            log.debug("cable %s: removed by player %s, our cable removed (another player is handing it over)", key, tostring(from))
        end
        return
    end
    -- A copy already plugged in at one end hardly ever took its second end
    -- (logs 2026-11-15/16: 0 of 10), while a fresh copy given both ends at
    -- once did about half the time; so it is made again with both.
    -- So is one with no end in that already got its length: ConnectCable has no
    -- room for it. (Not without a class: that is a copy just built along its shape.)
    local longer = class and hereA == "-" and hereB == "-" and NP.longer[pathOf(cable)]
    if copies[tostring(localId)] and sockA ~= "-" and sockB ~= "-" and ((hereA == "-") ~= (hereB == "-") or longer) then
        NP.longer[pathOf(cable)] = nil
        if localId and localId ~= 0 then props.suppressGone(tostring(localId)) end
        local cls = class or pathOf(cable:GetClass())
        require("persist").destroy(cable)
        log.debug("cable %s: other end arrived, copy rebuilt with both (length %s)", key, tostring(len))
        spawnCopy(key, cls, sockA, sockB, maxLen, len, from)
        return
    end
    -- A socket here not at its place yet (its zone is just loading): nothing is
    -- moved or plugged in, it is looked at again. Not counted as an attempt;
    -- after AWAY_COUNT looks (30 s, a zone loads in a few) it is one like any other
    -- that did not go in.
    if bothWanted then
        local dist = NP.span(sockA, sockB)
        if NP.apart(dist, isCopy and len or nil) then
            local r = retries[key]
            local away = (r and r.away or 0) + 1
            if away == 1 then log("cable %s: its sockets are %.0f m apart here, the cable is %.0f m: waiting for them to be in place", key, dist / 100, (len or 0) / 100) end
            if away <= CFG.AWAY_COUNT then
                retries[key] = { n = r and r.n or 0, away = away, at = now() + CFG.RETRY_SECONDS, path = pathOf(cable),
                    args = { sockA, sockB, class, maxLen, len, from } }
                return
            end
            retries[key] = nil
            log("cable %s: its sockets stayed %.0f m apart, not plugged in", key, dist / 100)
            if isCopy and hereA == "-" and hereB == "-" then
                follow[key] = nil
                if localId and localId ~= 0 then props.suppressGone(tostring(localId)) end
                pcall(function() require("persist").destroy(cable) end)
            end
            return
        end
    end
    -- A loose end in the other player's hand is put at their puppet (left near
    -- our own pawn it gets plugged into our character); one lying loose is put
    -- where it lies there. Whose hand: the one the message names, else the
    -- sender's.
    local loose = looseInfo[key]
    local held = not loose or loose.held
    local holder = (loose and loose.from) or from
    local puppet = NP.puppet(holder)
    local hand = puppet and puppet:IsValid() and puppet:K2_GetActorLocation()
    if hand then hand.Z = hand.Z + 100 end
    -- (With an anchor piece NP.placeHook hangs it there, below.)
    if not held then hand = M.onSurface(cable, loose.pos) end
    follow[key] = nil
    if held and copies[tostring(localId)] and (sockA == "-") ~= (sockB == "-") then
        follow[key] = { path = pathOf(cable), side = sockA == "-" and "SphereA" or "SphereB", back = loose and loose.back, from = holder }
    end
    for _, side in ipairs({ { sockA, hereA, cable.SphereA }, { sockB, hereB, cable.SphereB } }) do
        local want, have, sphere = side[1], side[2], side[3]
        if want ~= "-" and have ~= want then
            local sock = findSocket(want)
            if sock and sock:IsValid() then
                NP.putEnd(sphere, sock:K2_GetComponentLocation())
            else
                log.warn("cable %s: socket %s missing here", key, want)
            end
        elseif want == "-" and hand then
            -- Out of reach while plugging in: at the hand it lay within 40 cm
            -- of the puppet's chest socket, the game found that socket for
            -- both ends and plugged in neither (2026-11-16).
            NP.putEnd(sphere, { X = hand.X, Y = hand.Y, Z = hand.Z + 200 })
        end
    end
    pcall(giveCableItem, cable)
    -- Both ends wanted: plugged through the game (ConnectCable), as a player's
    -- plug-in is, and saved so. TryEstablishConnection only finds sockets near
    -- the ends (8 of 35 copies plugged in a test) and is left as the fallback.
    local okT, res
    if M.plugBoth(cable, sockA, sockB) then
        okT, res = true, "ConnectCable"
    elseif NP.hasTry() then
        okT, res = pcall(function() return cable:TryEstablishConnection(40) end)
    else
        okT, res = false, "not in this game version"
    end
    -- Gone in the plugging (see NP.putEnd): nothing left to place or try again.
    if not cable:IsValid() then
        retries[key], follow[key] = nil, nil
        log.debug("cable %s: gone while it was plugged in", key)
        return
    end
    if hand then
        for _, side in ipairs({ { sockA, cable.SphereA }, { sockB, cable.SphereB } }) do
            if side[1] == "-" then NP.putEnd(side[2], hand) end
        end
    end
    if loose and not held and (sockA == "-") ~= (sockB == "-") then
        local okH, errH = pcall(NP.placeHook, key, cable, sockA == "-" and cable.SphereA or cable.SphereB, loose.hook)
        if not okH then log("cable %s: anchor piece: %s", key, tostring(errH)) end
    end
    -- Modules built from the other game's blueprint stand a little off, and
    -- the copy then would not plug in at one end (2026-11-15). Joining the two
    -- sockets directly gives the same power link, with the cable only drawn.
    local linked, direct = "", false
    if not (okT and res) and sockA ~= "-" and sockB ~= "-" then
        local sa, sb = findSocket(sockA), findSocket(sockB)
        if sa and sb then
            local okE = pcall(function() sa:EstablishConnection(sb, 1) end)
            direct = okE and sa:IsSocketConnected() == true
            linked = okE and string.format(", sockets connected directly: %s", tostring(direct)) or ", direct connection failed"
        end
    end
    if log.debugOn then
        log.debug("cable %s: should be %s|%s, TryEstablishConnection %s, now %s%s", key, sockA, sockB,
            tostring(res), stateOf(cable), linked)
    end
    -- TryEstablishConnection often misses on the first try; a few more tries.
    local nowA, nowB = plugsOf(cable)
    local r = retries[key]
    -- The length waited for the plugs (above); a copy that has them, or is
    -- left with one in after the last attempt, takes it now.
    local done = nowA == sockA and nowB == sockB
    if lengthLater and (done or (r and r.n >= CFG.RETRY_COUNT and (nowA ~= "-" or nowB ~= "-"))) then
        setLength(cable, maxLen, len)
    end
    -- Without TryEstablishConnection (gone from the game since Update 8,
    -- 2026-12-16) nothing plugs a single end: the copy of a cable with one end
    -- in is kept, its end put at the socket above, drawn as the other has it.
    -- It was removed after four tries, and no such cable or hose was seen by
    -- the others any more (2026-12-17).
    local oneEnd = (sockA == "-") ~= (sockB == "-")
    if done then
        retries[key] = nil
        NP.wanted[key] = nil
    elseif oneEnd and not NP.hasTry() and copies[tostring(localId)] then
        retries[key] = nil
        pcall(NP.pinEnd, sockA == "-" and cable.SphereB or cable.SphereA, sockA == "-" and sockB or sockA)
        if log.debugOn then log.debug("cable %s: one end wanted, the game cannot plug a single end, kept at the socket", key) end
    elseif direct and copies[tostring(localId)] and not NP.plugFits(cable, NP.span(sockA, sockB) or 0) then
        -- A copy too long in points for its way (NP.plugFits: a fresh cable
        -- has 9, which fit from 1.6 m on) can never go in through the game;
        -- with the sockets joined directly it is kept, drawn at the sockets.
        -- Four tries and then removed, a guest's data cable between two
        -- sensors 81 cm apart was seen by nobody else (user 2026-12-17).
        retries[key] = nil
        pcall(NP.pinEnd, cable.SphereA, sockA)
        pcall(NP.pinEnd, cable.SphereB, sockB)
        if log.debugOn then log.debug("cable %s: too short a way for the game to plug the copy, sockets joined, kept drawn at them", key) end
    elseif not r or r.n < CFG.RETRY_COUNT then
        retries[key] = { n = (r and r.n or 0) + 1, at = now() + CFG.RETRY_SECONDS, path = pathOf(cable),
            args = { sockA, sockB, class, maxLen, len, from } }
    else
        retries[key] = nil
        -- A copy plugged in nowhere hangs loose and is pulled around by the
        -- game: the "ghost cables" on land (2026-11-16). Better none.
        local gone = ""
        -- Also one following the puppet: plugged in nowhere, it only hangs
        -- between the players.
        if copies[tostring(localId)] and nowA == "-" and nowB == "-" then
            follow[key] = nil
            if localId and localId ~= 0 then props.suppressGone(tostring(localId)) end
            pcall(function() require("persist").destroy(cable) end)
            gone = ", loose copy removed"
        end
        log("cable %s: not plugged in after %d attempts%s", key, CFG.RETRY_COUNT + 1, gone)
    end
end

local function runRetries()
    for key, r in pairs(retries) do
        if now() >= r.at then
            local cable = StaticFindObject(r.path)
            if cable and cable:IsValid() then
                r.at = math.huge
                local a = r.args
                pcall(applyCable, cable, key, a[1], a[2], a[3], a[4], a[5], a[6])
                if retries[key] == r then retries[key] = nil end
            else
                retries[key] = nil
            end
        end
    end
end

-- A copy that keeps being re-created means the two games disagree about the
-- cable; giving up beats filling the world with cables. Moving a charging cable from
-- one player to the other takes four (one end, both, unplugged, the other body), and
-- with 3 the last one waited 20 s: the cable was missing for the one watching (2026-11-30).
local spawnLog = {}
CFG.SPAWN_LIMIT, CFG.SPAWN_WINDOW = 6, 30
CFG.CLASS_WAIT = 0.2   -- s until a copy whose class is loading is tried again

local skippedMooring = {}
NP.busyLogged, NP.moorSince, NP.MOOR_HALF = {}, {}, 5
-- The key of a cable other than key plugged here into sockA or sockB, if any.
function NP.heldElsewhere(key, sockA, sockB)
    for _, c in ipairs(allCables()) do
        local ok, held = pcall(function()
            local k = keyOf(c)
            if k == key or c:IsActorBeingDestroyed() then return nil end
            local a, b = plugsOf(c)
            for _, w in ipairs({ sockA, sockB }) do
                if w ~= "-" and (a == w or b == w) then return k end
            end
        end)
        if ok and held then return held, c end
    end
    return nil
end
-- The cable whose socket keeps a copy of key out: mooring lines only (see spawnCopy).
function NP.busyFor(key, class, sockA, sockB)
    if not class then return nil end
    if class:find("Mooring", 1, true) then return NP.heldElsewhere(key, sockA, sockB) end
    -- A vehicle's anchor socket takes one line. Where a copy of an older line
    -- still holds it, that line is gone in the game that laid this one: the
    -- copy makes room. Left there, the new line was tried four times, never got
    -- in and was removed, and the old one stayed in view (2026-12-14). A line
    -- of this game's own stays.
    local okV, gyro = pcall(function() return require("vehicles").anchorOf(sockA, sockB) end)
    if not (okV and gyro and class:find("ModuleCable_Hook", 1, true)) then return nil end
    local other, c = NP.heldElsewhere(key, sockA, sockB)
    if not other then return nil end
    local pc = c:GetComponentByClass(StaticFindObject(CFG.PERSIST_CLASS))
    local id = pc and pc:IsValid() and tostring(pc.PersistentUniqueId)
    if not (id and copies[id]) then return other end
    props.suppressGone(id)
    local path = pathOf(c)
    mooringCopies[path], mooringPlugged[path], NP.moorSince[path], NP.anchorIn[path] = nil, nil, nil, nil
    require("persist").destroy(c)
    log.debug("cable %s: old copy %s in the same vehicle socket removed", key, other)
    return nil
end
-- from: slot of the player whose cable it is a copy of. mayWait: the caller
-- comes again at the time returned (a class still loading, too many copies).
spawnCopy = function(key, class, sockA, sockB, maxLen, len, from, mayWait)
    -- A copy with one end never plugs in, and a mooring line's loose end is
    -- reeled in at the owner anyway: made, removed and made again, it stood
    -- 15 m straight up (2026-11-18). Such a line is not copied until both
    -- ends are in.
    if class and class:find("Mooring", 1, true) and (sockA == "-") ~= (sockB == "-") then
        if not skippedMooring[key] then
            skippedMooring[key] = true
            log.debug("cable %s: mooring line with a loose end, no copy", key)
        end
        return
    end
    skippedMooring[key] = nil
    -- A mooring socket here held by another line (one of this game's, laid at the
    -- same time): a copy into it would be a second line in one socket. Mooring
    -- lines only: a distributor's or virtual socket's input takes many cables, and
    -- the copies of a guest's wind turbine cables were refused there, so no power
    -- came through them for the host (user 2026-12-10).
    local busy = NP.busyFor(key, class, sockA, sockB)
    if busy then
        if NP.busyLogged[key] ~= busy then
            NP.busyLogged[key] = busy
            log("cable %s: the socket already has cable %s here, no copy", key, busy)
        end
        return
    end
    NP.busyLogged[key] = nil
    local recent = {}
    for _, t in ipairs(spawnLog[key] or {}) do if now() - t < CFG.SPAWN_WINDOW then recent[#recent + 1] = t end end
    if #recent >= CFG.SPAWN_LIMIT then
        if #recent == CFG.SPAWN_LIMIT then
            log("cable %s: %d copies in %d s, waiting with the next", key, CFG.SPAWN_LIMIT, CFG.SPAWN_WINDOW)
        end
        spawnLog[key] = recent
        return recent[1] + CFG.SPAWN_WINDOW
    end
    -- class is the full class path; a cable type nobody has nearby is not
    -- loaded yet. It is loaded in the background (assets.lua), and the copy is
    -- made when it is in: the caller comes again at the time returned.
    if mayWait and assets.want(class) == nil and assets.pending(class) then return now() + CFG.CLASS_WAIT, true end
    recent[#recent + 1] = now()
    spawnLog[key] = recent
    local before = {}
    for _, c in ipairs(allCables()) do before[c:GetAddress()] = true end
    local entry = { key = key, class = class, sockA = sockA, sockB = sockB, maxLen = maxLen, len = len, before = before, t = now(), from = from }
    pendingCables[#pendingCables + 1] = entry
    -- Summon only finds loaded classes. What the background load did not
    -- bring (or a caller that does not come again) is loaded the old way.
    local cls = StaticFindObject(class)
    if not (cls and cls:IsValid()) then
        local err
        for _, asset in ipairs({ (class:gsub("_C$", "")), class:match("^(.-)%.") or class }) do
            local ok, e = pcall(LoadAsset, asset)
            err = ok and "no class" or tostring(e)
            cls = StaticFindObject(class)
            if cls and cls:IsValid() then break end
        end
        if cls and cls:IsValid() then log.debug("cable %s: loading class %s: %s", key, class, "ok")
        else log("cable %s: loading class %s: %s", key, class, tostring(err)) end
    end
    -- Host: a summoned cable got save id 0 and no RuntimeActorClass, so the
    -- guest's cables were not saved in the host's world. The game's own
    -- runtime spawn gives both (tested 2026-11-15); summon stays as fallback.
    if isHost and cls and cls:IsValid() then
        local okS, made = pcall(function()
            local pawn = localPC().Pawn
            local l = pawn:K2_GetActorLocation()
            return StaticFindObject("/Script/Voyage.Default__VoyageMiscBlueprintFunctionLibrary"):SpawnRuntimeActorFromClass(pawn:GetWorld(), cls,
                { Translation = { X = l.X, Y = l.Y, Z = l.Z + 100 }, Rotation = { X = 0, Y = 0, Z = 0, W = 1 }, Scale3D = { X = 1, Y = 1, Z = 1 } },
                { Value = 0 }, nil, nil)
        end)
        if okS and made and made:IsValid() then
            -- The copy is the actor the spawn returned (audit #35): kept by
            -- path, adopted from it in adoptPending.
            local okP, path = pcall(pathOf, made)
            if okP and path then entry.path, entry.before = path, nil end
            log.debug("cable %s: creating %s as runtime actor", key, class)
            return
        end
        log.error("cable %s: runtime creation failed (%s), summon instead", key, tostring(made))
    end
    console("summon " .. (class:match("%.([^%.]+)$") or class))
    -- summon makes the actor within the call: the new cable of this class
    -- is the copy, taken now, before any other cable can come.
    local okN, path = pcall(NP.newCablePath, before, class)
    if okN and path then entry.path, entry.before = path, nil end
    log.debug("cable %s: creating %s", key, class)
end

-- A cable of the class (nil: any) that is not one of our copies already
-- (copies) nor the one kept for another pending copy.
function NP.copyCandidate(c, class)
    local okC, cpath = pcall(function() return pathOf(c:GetClass()) end)
    if class and not (okC and cpath == class) then return false end
    local pc = c:GetComponentByClass(StaticFindObject(CFG.PERSIST_CLASS))
    local id = pc and pc:IsValid() and pc.PersistentUniqueId
    if id and id ~= 0 and copies[tostring(id)] then return false end
    local path = pathOf(c)
    for _, p in ipairs(pendingCables) do
        if p.path == path then return false end
    end
    return true
end

-- The path of a cable that was not there before (address set) and may be a copy.
function NP.newCablePath(before, class)
    for _, c in ipairs(allCables()) do
        if not before[c:GetAddress()] and select(2, pcall(NP.copyCandidate, c, class)) == true then return pathOf(c) end
    end
end

-- The cable for a pending copy: the one its spawn gave (by path), else the
-- first new one that may be a copy. nil: not there (yet); false: the kept
-- cable is of another class, removed here.
function NP.pendingCable(p)
    if p.path then
        local c = StaticFindObject(p.path)
        if not (c and c:IsValid()) then return nil end
        local okC, cpath = pcall(function() return pathOf(c:GetClass()) end)
        if not p.class or (okC and cpath == p.class) then return c end
        -- Left alone it would be taken for a cable laid here and sent.
        local pc = c:GetComponentByClass(StaticFindObject(CFG.PERSIST_CLASS))
        local id = pc and pc:IsValid() and pc.PersistentUniqueId
        if id and id ~= 0 then props.suppressGone(tostring(id)) end
        pcall(function() require("persist").destroy(c) end)
        log("cable %s: spawned cable %s is of class %s, not %s, removed", p.key, p.path, tostring(cpath), tostring(p.class))
        return false
    end
    for _, c in ipairs(allCables()) do
        if not p.before[c:GetAddress()] and select(2, pcall(NP.copyCandidate, c, p.class)) == true then return c end
    end
end

-- The guest's copies stay out of the save room: powering it there brought
-- up the backup dialog in the guest's game, and the backup belongs to the
-- host's world. The Lazarus modules were kept out as well (upstream,
-- 2026-11-19), and the human growth rack (BP_Module_Lazarus_Rack_C) said
-- "no water" in a guest's game while it grew at the host (user 2026-12-13):
-- its cables are copied like any other now. A room outlet has no link to its
-- room, so the save room's is the one with a save room light close by.
-- 15 m took the outlet of the next room, 12 m from the save room's four
-- ceiling lights (2 m apart): the guest's lights there stayed off and its
-- copy of the host's cable was removed (user 2026-12-04). 7 m is the save
-- room itself.
CFG.SAVE_LIGHT = "LightBP_Scifi_Ceiling_SaveRoom_C"
CFG.SAVE_ROOM_RADIUS = 700

local function nearestSaveLight(actor)
    local ok, found = pcall(native.all, CFG.SAVE_LIGHT, 0)
    local here = actor:K2_GetActorLocation()
    local best
    for _, l in ipairs((ok and found) or {}) do
        pcall(function()
            if not l:IsValid() or l:GetFullName():find("Default__", 1, true) then return end
            local v = l:K2_GetActorLocation()
            local d = math.sqrt((v.X - here.X) ^ 2 + (v.Y - here.Y) ^ 2 + (v.Z - here.Z) ^ 2)
            if not best or d < best then best = d end
        end)
    end
    return best
end

local blockedEnds = {}      -- socket key -> true/false, decided once
local function blockedForGuest(key, sockKey)
    if isHost or sockKey == "-" then return false end
    if blockedEnds[sockKey] == nil then
        local ownerKey = sockKey:match("^(.*)#[^#]+$")
        local owner = ownerKey and resolve(ownerKey)
        if not owner then return false end
        local cls = className(owner)
        local block = false
        local dist
        if cls == "BP_Module_RoomOutlet_C" then
            dist = nearestSaveLight(owner)
            block = dist ~= nil and dist < CFG.SAVE_ROOM_RADIUS
        end
        blockedEnds[sockKey] = block
        if log.debugOn then
            log.debug("cable %s: end in %s (%s%s)%s", key, sockKey, cls,
                dist and string.format(", save room lamp %.0f cm away", dist) or "", block and " does not connect here" or "")
        end
    end
    return blockedEnds[sockKey]
end

-- The guest's own cable there (loaded with the host's save) is removed only in
-- the guest's game; leaving an end loose would read as the guest unplugging
-- the host's cable.
local function dropForGuest(key)
    local cable = resolve(key)
    if not cable then return end
    local pc = cable:GetComponentByClass(StaticFindObject(CFG.PERSIST_CLASS))
    local id = pc and pc:IsValid() and pc.PersistentUniqueId
    if id and id ~= 0 then props.suppressGone(tostring(id)) end
    cable:K2_DestroyActor()
    log.debug("cable %s: goes to the storage room, removed here", key)
end

-- Both games load the same save, so the player character has the same save
-- id in both: a cable the peer plugs into their own body named our body, and
-- charging one player charged the other. That end is in the peer's body, so
-- here it is a loose end at the puppet. Body ends come by slot (NP.fromWire).
local function bodyEnd(sockKey, from)
    sockKey = NP.fromWire(sockKey, from)
    if not sockKey then return "-" end
    if sockKey == "-" or sockKey:sub(1, 1) == "@" then return sockKey end
    local ownerKey = sockKey:match("^(.*)#[^#]+$")
    -- Equipment the other player carries (a charging cable in their pistol:
    -- …BP_FirstPersonCharacter_New_C1-1-DA_Weapon_ElectricPistol) has the
    -- same name as ours here; plugged into ours, the copy stuck (2026-11-15).
    -- That end is in their hand, so it follows the puppet.
    if ownerKey and ownerKey:find("BP_FirstPersonCharacter", 1, true) then return "-" end
    local owner = ownerKey and resolve(ownerKey)
    local pawn = localPC().Pawn
    -- Only the character is the body: flying the gyro the pawn is the gyro, its
    -- mooring sockets read as our body and the host's hook lines never came
    -- (user 2026-12-01).
    if owner and pawn and pawn:IsValid() and owner:GetAddress() == pawn:GetAddress()
        and pawn:IsA(StaticFindObject("/Script/Engine.Character")) then return "-" end
    return sockKey
end

local dirWaiting = {}           -- key -> { msg, untilT }: direction for a cable not here yet

-- Written straight into DirectionA/B, the arrow and the pump animation
-- kept the old way; F sets them through the socket, the other end follows.
-- A loose end reports the plugged end's socket (see plugsOf).
local function setDir(c, key, a, b, da, db)
    local sa, sb = c:GetSocket(c.ConnectorMeshA), c:GetSocket(c.ConnectorMeshB)
    if a == "-" then sa = nil end
    if b == "-" then sb = nil end
    if sa and sa:IsValid() and (da ~= 0 or db == 0 or not (sb and sb:IsValid())) then pcall(function() sa:SetSocketDirectionType(da) end)
    elseif sb and sb:IsValid() then pcall(function() sb:SetSocketDirectionType(db) end) end
    if c.DirectionA ~= da or c.DirectionB ~= db then c.DirectionA, c.DirectionB = da, db end
    dirStates[key] = da .. "," .. db
end

local function handleDir(msg)
    local key, theirA, da, db = msg[3], NP.fromWire(msg[4], msg.from), tonumber(msg[5]), tonumber(msg[6])
    if not (key and da and db) then return end
    NP.wishDrop("cdir", key)
    local c = resolve(key)
    if not (c and c:IsValid()) then
        -- Tried again as a wish (audit #5): it stays one.
        if NP.wishing then NP.wishMiss("cdir", key, msg) return end
        -- The host's snapshot arrives before the guest's world has its cables
        -- (it only answers "ready", sent after this module's reset; a
        -- direction still waiting at a world change goes with M.reset).
        -- The newest one waits: with several players a later direction for the
        -- same cable can come while it is still missing, and the first one
        -- kept was then applied over it. (The tick tries the waiting one again;
        -- that is the same message and keeps its time.)
        local w = dirWaiting[key]
        if not (w and w.msg == msg) then dirWaiting[key] = { msg = msg, untilT = now() + 60 } end
        return
    end
    local okP, a, b = pcall(plugsOf, c)
    -- Its ends are out: the game plugs it in first (NP.gamePlugs) and would
    -- set the direction back.
    if okP and NP.gamePlugs(key, c, a, b) then
        local w = dirWaiting[key]
        if not (w and w.msg == msg) then dirWaiting[key] = { msg = msg, untilT = now() + 60 } end
        return
    end
    dirWaiting[key] = nil
    if okP and onBody(a, b) then dirWaiting[key] = nil return end
    if okP and theirA ~= "-" and b == theirA and a ~= theirA then da, db = db, da end
    setDir(c, key, a, b, da, db)
    log.debug("cable %s: direction %d,%d from the other", key, da, db)
end

local deferred = {}          -- key -> cable message held until the world has loaded
-- key -> { msg, at }: the newest message for a cable whose copies hit the
-- limit. Plugged and unplugged four times in 8 s, the guest's last plug never
-- reached the host and the recycler ran only for the guest (2026-11-17).
local limited = {}
local missingSince = {}      -- key -> when a cable message first named a socket not here yet
CFG.MISSING_WAIT = 6

-- A cable from the save can load with both ends out; the game plugs it in by
-- itself some seconds later (all 44 at the host 4-5 s after the world had
-- settled, 2026-12-15) and lays its points anew. A guest got the host's word
-- for those cables in the same seconds and plugged them in as well: both
-- guests crashed at every join, with a cable's point written into memory that
-- was already given back. Such a cable is left to the game for PLUG_WAIT; one
-- that is still out then is plugged in here, one every PLUG_GAP.
-- A copy made by the mod is never waited for: nobody else plugs it in. The
-- wait is for the first time only: out again later, it was pulled out.
CFG.PLUG_WAIT, CFG.PLUG_GAP = 20, 0.5
NP.looseSince, NP.plugAt = {}, -100     -- key -> when first found out at both ends

function NP.isCopy(c)
    local pc = c:GetComponentByClass(StaticFindObject(CFG.PERSIST_CLASS))
    local id = pc and pc:IsValid() and pc.PersistentUniqueId
    return id ~= nil and id ~= false and copies[tostring(id)] ~= nil
end

-- c: this game's cable for key; a, b: its plugs here. True while it waits.
-- A cable with one end in is left to the game as well, but only in the first
-- PLUG_WAIT s in the world (later one end out is a player's doing): at a
-- guest's rejoin 20 cables were found with one end in, the mod plugged them at
-- once, and all 20 ended with both ends out ("not plugged in after 4
-- attempts"), while the 29 found with both ends out were plugged by the game
-- within 2 s (user 2026-12-18, report 024525).
function NP.gamePlugs(key, c, a, b)
    if (a ~= "-" and b ~= "-") or NP.isCopy(c) then return false end
    local half = a ~= "-" or b ~= "-"
    local t = now()
    if half and not NP.looseSince[key] and not (NP.worldSince and t - NP.worldSince < CFG.PLUG_WAIT) then return false end
    if not NP.looseSince[key] then
        NP.looseSince[key] = t
        log.debug("cable %s: loaded with %s, left to the game", key, half and "one end out" or "both ends out")
    end
    return t - NP.looseSince[key] < CFG.PLUG_WAIT
end

local function handleCable(msg)
    local key, class = msg[3], msg[4]
    limited[key] = nil
    -- A newer word replaces a wish for it; tried again as a wish, the waits
    -- below are skipped and a copy needs every socket here and free (audit #5).
    NP.wishDrop("cable", key)
    local wishing = NP.wishing ~= nil
    local from = msg.from
    local sockA, sockB = bodyEnd(msg[5], from), bodyEnd(msg[6], from)
    local maxLen, len = tonumber(msg[7]), tonumber(msg[8])
    if tonumber(msg[13]) then consumedOf[key] = tonumber(msg[13]) end
    if msg[9] then
        local x, y, z = tonumber(msg[10]), tonumber(msg[11]), tonumber(msg[12])
        -- Held by the sender, unless the message names another player (see sendCable).
        local holder = tonumber(msg[14]) or from
        looseInfo[key] = { held = msg[9] == "1" or msg[9] == "2", back = msg[9] == "2",
            pos = x and y and z and { X = x, Y = y, Z = z } or nil, from = holder, hook = NP.parseHook(msg[15]) }
        if not looseInfo[key].held and not looseInfo[key].pos then looseInfo[key].held = true end
        -- In our own hand, says another game's copy: where it is, is ours to say.
        if holder ~= nil and holder == net.me and looseInfo[key].pos then looseInfo[key].held = false end
    end
    if (givenAway[key] or 0) > now() then return end
    if blockedForGuest(key, sockA) or blockedForGuest(key, sockB) then dropForGuest(key) return end
    -- An end in something the other just built (a cable extender laid on land) comes a
    -- second before the build: the copy was made with one end, made again when the
    -- module came, and hit the copy limit (report 20261124-213026). Held a moment instead.
    for _, sk in ipairs(wishing and {} or { sockA, sockB }) do
        if sk ~= "-" and sk:sub(1, 1) == "i" and not findSocket(sk) then
            if not missingSince[key] or now() - missingSince[key] > 30 then missingSince[key] = now() end
            if now() - missingSince[key] < CFG.MISSING_WAIT then
                limited[key] = { msg = msg, at = now() + 0.5, quiet = true }
                return
            end
        end
    end
    missingSince[key] = nil
    local cable = resolve(key)
    if cable then
        deferred[key] = nil
        if sockA ~= "-" or sockB ~= "-" then
            local hereA, hereB = plugsOf(cable)
            if NP.gamePlugs(key, cable, hereA, hereB) then
                limited[key] = { msg = msg, at = now() + 0.5, quiet = true }
                return
            end
            -- The game has not plugged it in: here, one at a time.
            if hereA == "-" and hereB == "-" and not NP.isCopy(cable) then
                if now() < NP.plugAt then
                    limited[key] = { msg = msg, at = NP.plugAt, quiet = true }
                    return
                end
                NP.plugAt = now() + CFG.PLUG_GAP
            end
        end
        applyCable(cable, key, sockA, sockB, class, maxLen, len, from)
        return
    end
    if key:sub(1, 1) ~= "i" then
        if not wishing then log.warn("cable %s does not exist here", key) end
        NP.wishMiss("cable", key, msg)
        return
    end
    -- Maybe here and not indexed yet (props' index pass runs over ticks,
    -- P18): a copy made now would sit next to the real cable. Asked again
    -- in half a second, until a pass has looked; a wish waits for the pass.
    if wishing and props.missUnsure and props.missUnsure(key:sub(2)) then NP.wishMiss("cable", key, msg) return end
    if props.missUnsure and props.missUnsure(key:sub(2)) then
        limited[key] = { msg = msg, at = now() + 0.5, quiet = true }
        pcall(props.hurry)
        return
    end
    if sockA == "-" and sockB == "-" then return end
    -- Right after loading, the cable may be in a part of the world that has not
    -- streamed in yet; a copy now would sit next to the real one. When every
    -- socket it wants is here and free, it is not waiting to load: a mooring
    -- line laid in the first minute reached the other game only after it
    -- (2026-11-16).
    local ready = true
    for _, sk in ipairs({ sockA, sockB }) do
        if sk ~= "-" then
            local sock = findSocket(sk)
            -- No socket here: not ready, without a pcall error in the log (23:45:31).
            local okC, used = false, nil
            if sock then okC, used = pcall(function() return sock:IsSocketConnected() end) end
            if not sock or not okC or used then ready = false end
        end
    end
    -- A cable that was not here: copied only into sockets that are here and
    -- free, or it would sit next to this game's own cable streamed in with them.
    if wishing and not ready then NP.wishMiss("cable", key, msg) return end
    if (not baselineAt or now() - baselineAt < CFG.LOAD_GRACE) and not ready then
        if not deferred[key] then log.debug("cable %s: not loaded in yet, waiting", key) end
        deferred[key] = msg
        return
    end
    -- A copy needs a socket here to hang from; without one it floats loose.
    local anchored = (sockA ~= "-" and findSocket(sockA)) or (sockB ~= "-" and findSocket(sockB))
    if not anchored then
        log("cable %s: neither of the sockets %s|%s exists here, no copy", key, sockA, sockB)
        NP.wishMiss("cable", key, msg)
        return
    end
    -- A copy already summoned and not yet found takes the newer state: two messages in
    -- one second made two copies, the second could not get the socket the first held,
    -- went into the next one, was taken for unplugged and remade until the limit left
    -- none (bench 2026-11-25, cables gone for the guest).
    for _, p in ipairs(pendingCables) do
        if p.key == key then
            p.class, p.sockA, p.sockB, p.maxLen, p.len, p.from = class, sockA, sockB, maxLen, len, from
            return
        end
    end
    log.debug("cable %s: length max %s, cable %s", key, tostring(maxLen), tostring(len))
    local waitUntil, quiet = spawnCopy(key, class, sockA, sockB, maxLen, len, from, true)
    if waitUntil then limited[key] = { msg = msg, at = waitUntil, quiet = quiet } end
end

local function adoptPending()
    if #pendingCables == 0 then return end
    local p = pendingCables[1]
    if now() - p.t < 0.5 then return end
    local c = NP.pendingCable(p)
    if c == false then table.remove(pendingCables, 1) return end
    if c then
        table.remove(pendingCables, 1)
        local pc = c:GetComponentByClass(StaticFindObject(CFG.PERSIST_CLASS))
        local id = pc and pc:IsValid() and pc.PersistentUniqueId
        if id and id ~= 0 then
            props.alias(p.key:sub(2), tostring(id), pc)
            copies[tostring(id)] = p.from or true
        else
            M.unsaved[p.key] = pathOf(c)
        end
        if log.debugOn then log.debug("cable %s: created as %s (id %s)", p.key, pathOf(c), tostring(id)) end
        if goneEarly[p.key] and now() - goneEarly[p.key] < 30 then
            goneEarly[p.key] = nil
            if id and id ~= 0 then props.suppressGone(tostring(id)) end
            pcall(function() require("persist").destroy(c) end)
            log.debug("cable %s: already gone at the other, copy removed", p.key)
            return
        end
        -- With the length field the sweep stores (its value does not matter
        -- for a copy): without it the two plugs read as changed, and the
        -- new copy reported itself to everyone.
        local st = p.sockA .. "|" .. p.sockB .. "|" .. math.floor((p.len or 0) / 50)
        if cableStates then cableStates[p.key] = st end
        if pass and pass.states[p.key] then pass.states[p.key] = st end
        if log.debugOn then log.debug("cable %s: default length max %s, cable %s", p.key, lengthOf(c)) end
        applyCable(c, p.key, p.sockA, p.sockB, p.class, p.maxLen, p.len, p.from)
        if shapeLast[p.key] then M.wantShape(p.key, shapeLast[p.key]) end
        return
    end
    if now() - p.t > 5 then
        table.remove(pendingCables, 1)
        log("cable %s: summon gave no cable", p.key)
    end
end

-- The host sends its whole cable and switch state when the guest says it is
-- ready, so whatever was done before the sync was armed is mirrored too.
-- Per guest (slot -> true), and the snapshot goes to that guest alone: sent to
-- all, every guest already playing had the host's whole state set over its
-- own each time somebody joined.
local snapshotWanted = {}

-- Sent as one pass spread over ticks (P6): the whole snapshot in one tick
-- was about 120 ms, once per guest on consecutive ticks when the host
-- changed world and every guest said ready together. The players waiting
-- when a pass starts share it (each line is read once and sent to each);
-- one that says ready during a pass waits for the next. Phases: the cables
-- over SNAP.CABLE_SLICES ticks, the switches in one, the machines' paths in
-- one and their states over SNAP.MODULE_SLICES. The lines are read fresh as
-- before, only over about a second. A slice runs only in a tick where no
-- other heavy part of this module ran (NP.heavy), or after SNAP.WAIT ticks.
-- Odd slice counts: see the module registry.
CFG.SNAP = { CABLE_SLICES = 9, MODULE_SLICES = 7, WAIT = 3 }

-- False when the slice must wait for a new walk (CS.get): it goes on at the
-- same cable (P.ci) in a later step, so no cable is left out for the newcomer.
local function snapCables(P)
    local i = P.ci or (P.slice + 1)
    while i <= #P.cables do
        local c, wait = CS.get(P.cables[i])
        if wait then
            P.ci = i
            return false
        end
        if c then
            local okK, key = pcall(keyOf, c)
            local okA, a, b = pcall(plugsOf, c)
            if okK and okA and key:sub(1, 1) == "i" then
                sendCable(key, c, a, b, P.slots)
                sendDir(c, key, a, b, P.slots)
                P.nCables = P.nCables + 1
            end
        end
        i = i + CFG.SNAP.CABLE_SLICES
    end
    P.ci = nil
    return true
end

local function snapSwitches(P)
    local okF, found = pcall(native.all, "VoyageModuleGenericSwitchActor", 0)
    for _, sw in ipairs((okF and found) or {}) do
        local okS, key, on = pcall(function()
            if not sw:IsValid() or sw:GetFullName():find("Default__", 1, true) then return nil end
            -- Not the boat's throttle and wheel (see processSwitch): the live
            -- path never sends them, and from here they were toggled to the
            -- host's value in the joining game.
            local name = sw:GetFName():ToString()
            if name:find("BP_Throttle_C", 1, true) or name:find("BP_Steering_C", 1, true) then return nil end
            return switchKey(sw), sw:IsOn()
        end)
        if okS and key then
            for _, slot in ipairs(P.slots) do net.sendTo(slot, "switch", key, on and 1 or 0) end
            P.nSwitches = P.nSwitches + 1
        end
    end
end

-- The machines' component paths, taken once: index slices over a walk taken
-- again in every slice could miss one when the object array shifted, and a
-- missed machine would stay off for the newcomer.
local function snapModulePaths(P)
    local okM, mods = pcall(native.all, "VoyageModuleComponent", 0x30)
    local list = {}
    for _, m in ipairs((okM and mods) or {}) do
        local okP, path = pcall(CS.cablePath, m)
        if okP and path then list[#list + 1] = path end
    end
    P.modules = list
end

-- Machines too (user 2026-12-01: everything the host turned on before 2an
-- joined should be on for 2an), in batches like the charges.
local function snapModules(P)
    local batch = {}
    local bodies, bodyN = NP.sockets()
    local function flush()
        if #batch == 0 then return end
        local line = table.concat(batch, ";")
        for _, slot in ipairs(P.slots) do net.sendTo(slot, "mstates", line) end
        batch = {}
    end
    for i = P.slice + 1, #P.modules, CFG.SNAP.MODULE_SLICES do
        local path = P.modules[i]
        pcall(function()
            local m = StaticFindObject(path)
            if not (m and m:IsValid()) then return end
            local a = m:GetOwner()
            if not (a and a:IsValid()) then return end
            local cls = a:GetClass():GetFName():ToString()
            if cls:find("Generic_Switch", 1, true) or cls:find("BP_Throttle", 1, true) or cls:find("BP_Steering", 1, true)
                or cls:find("FirstPersonCharacter", 1, true) then return end
            if bodyN > 0 and bodies[pathOf(a)] then return end   -- a puppet's body battery (see sendCharges)
            batch[#batch + 1] = NP.moduleKey(a, m, keyOf(a), cls) .. "=" .. m:GetDesiredModuleState()
            P.nMachines = P.nMachines + 1
            if #batch >= 25 then flush() end
        end)
    end
    flush()
end

-- One step of the snapshot pass; starts one for the players waiting.
function NP.snapStep()
    local P = NP.snap
    if not P then
        if not next(snapshotWanted) then return end
        -- CS.paths(1) walks every cable when the poll's list is older than
        -- a second: then it asks for the tick's heavy-scan slot (slots.lua).
        if CS.stale(1) and not NP.slots.take("snapshot") then return end
        local slots = {}
        for slot in pairs(snapshotWanted) do slots[#slots + 1] = slot end
        table.sort(slots)
        snapshotWanted = {}
        P = { slots = slots, phase = "cable", slice = 0, cables = CS.paths(1), nCables = 0, nSwitches = 0, nMachines = 0,
            waited = 0, steps = 0, maxMs = 0, t0 = now() }
        NP.snap = P
        if log.debugOn then log.debug("state to player %s: %d cables to go through", table.concat(slots, ","), #P.cables) end
    end
    if NP.heavy == NP.tickNo and P.waited < CFG.SNAP.WAIT then
        P.waited = P.waited + 1
        return
    end
    P.waited = 0
    local c0 = os.clock()
    if P.phase == "cable" then
        -- In the first seconds of a world the sweep, which takes the new
        -- walk otherwise, does not run yet.
        CS.heal()
        if snapCables(P) then
            P.slice = P.slice + 1
            if P.slice >= CFG.SNAP.CABLE_SLICES then P.phase = "switch" end
        end
    elseif P.phase == "switch" then
        snapSwitches(P)
        P.phase = "paths"
    elseif P.phase == "paths" then
        snapModulePaths(P)
        P.phase, P.slice = "module", 0
    else
        snapModules(P)
        P.slice = P.slice + 1
        if P.slice >= CFG.SNAP.MODULE_SLICES then P.phase = "done" end
    end
    NP.heavy = NP.tickNo
    local ms = (os.clock() - c0) * 1000
    P.steps = P.steps + 1
    if ms > P.maxMs then P.maxMs = ms end
    if P.phase ~= "done" then return end
    NP.snap = nil
    log("state sent to player %s: %d cables, %d switches, %d machine states (%d steps in %.1f s, longest %.1f ms)",
        table.concat(P.slots, ","), P.nCables, P.nSwitches, P.nMachines, P.steps, now() - P.t0, P.maxMs)
end

-- A player left: off the pass under way (the slot may be the next player's).
function NP.snapDrop(slot)
    local P = NP.snap
    if not P then return end
    for i = #P.slots, 1, -1 do
        if P.slots[i] == slot then table.remove(P.slots, i) end
    end
    if #P.slots == 0 then
        NP.snap = nil
        log.warn("state: nobody is waiting any longer, aborted")
    end
end

-- Wishes (audit #5) ---------------------------------------------------------
-- The power sync goes by changes: a switch, a machine state, an F on a
-- socket, a cable or its direction is sent once. A game where that object
-- was not loaded (its player far off at another base) logged "not here", and
-- when the player got there its game loaded its own old state; nothing evened
-- it out until somebody changed the same object again. The state that could
-- not be applied is kept per kind and key (the newest; F presses all, in
-- order) and tried again: keys props' index finds (i, and c inside an i
-- module) when an index pass has finished (props.passNo) or every I_EVERY s,
-- level objects (p) every P_EVERY s; at most PER_TICK a tick, without the
-- handlers' short holds (parkIfUnsure, the cable's waits). A newer message for
-- the key replaces it, a change made here (sent) drops it, so does the
-- object's removal (props' gone), and after AGE s it goes. Once applied,
-- switches, machines and directions are checked for CHECK s: a game that
-- sets its loaded state over it is undone (at most REAPPLY times), and that
-- is not sent as a change. In memory only: a wish still open at the host is
-- not in the save a joiner loads.
--   wish      kind .. " " .. key -> { kind, key, msgs, at, tryAt, pass, applied, checkAt, re, dir }
--   wishing   the wish being tried: its handler reports a miss to it
--
-- Waiting without asking (reports 20261214): the levels the host sends for
-- far modules are kept as wishes, most of them for level-placed modules ("p"
-- keys) of places not loaded in this game. Trying one is a lookup of a path
-- that is not there, 13-19 ms each: 1225 of them (23.8 s) at one guest, 917
-- and 282 at the others in one session, and they never ended, since a level
-- has no age. BUDGET does not help when a single lookup is five times it.
-- Whether such an object is loaded is known without asking: the module
-- registry's census lists every module by its owner's path (REG.byOwner), the
-- cable walk every cable (CS.hasStable). A wish whose object is in neither
-- waits (e.away), is not tried and costs a table lookup a tick; it is tried
-- in the tick after the census or the walk first lists the object. The ends:
--   a level, machine state or socket wish for a level-placed module, a cable
--   or direction wish for a level-placed cable: while its object is not
--   loaded it has no age (waiting costs nothing, and the word is still the
--   newest there is for that object when the player gets there); it ends
--   when applied, replaced by a newer word, dropped by a change made here,
--   or with the world.
--   every other wish (objects found through props' index, switches, and all
--   of them while no census or walk is current) is tried as before, each try
--   a lookup, and goes after AGE s of that; counted from when its object was
--   last seen loaded. A level never goes by age: the host sends a far level
--   once and only again when it has changed.
NP.wish = {}
NP.W = { AGE = 1200, PER_TICK = 4, I_EVERY = 15, P_EVERY = 3, CHECK = 12, CHECK_EVERY = 4, REAPPLY = 3, PRESSES = 30,
    BACKOFF_MAX = 60, CHARGE_MAX = 120, BUDGET = 0.004, MOVED = 20000 }
-- The kinds whose object is a module (every handler asks for the actor's
-- module component, so the registry lists every object they can find), and
-- those whose object is a cable. A switch is neither for sure.
NP.W.MODULE = { charge = true, mstate = true, sockact = true, sockst = true }
NP.W.CABLE = { cable = true, cdir = true }

-- Is a level-placed cable with this stable path in the latest walk? nil when
-- the walk is too old to say (three poll periods, as the shapes and the flow
-- asked of it before).
function CS.hasStable(path)
    if CS.stale(3 * CFG.CABLE_POLL_SECONDS) then return nil end
    if CS.stableAt ~= CS.at then
        local set = {}
        for p in pairs(CS.set) do
            set[p:find("_LevelInstance_", 1, true) and stablePath(p) or p] = true
        end
        CS.stableSet, CS.stableAt = set, CS.at
    end
    return CS.stableSet[path] == true
end

-- Is the object the wish waits for loaded here? true or false for a
-- level-placed module or cable while the census or the walk is current; nil
-- when it cannot be told without asking (the wish is then tried as before).
function NP.wishHere(e)
    local base = e.base
    if base == nil then
        -- The object's path, once per wish: the key without "p", the module
        -- component ("~name") or the socket ("#name"; a stable path has a "#"
        -- of its own, so the last one).
        local k = e.key
        if e.kind == "sockst" then k = k:match("^(.*)#[^#]+$") or k
        elseif NP.W.MODULE[e.kind] then k = k:match("^(.-)~[^~#|]+$") or k end
        base = (NP.W.MODULE[e.kind] or NP.W.CABLE[e.kind]) and k:sub(1, 1) == "p" and k:sub(2) or false
        e.base = base
    end
    if not base then return nil end
    if NP.W.CABLE[e.kind] then return CS.hasStable(base) end
    local R, t = NP.REG, now()
    -- A census every CENSUS_EVERY s; one that was late or refused its slot is
    -- allowed for, then the registry no longer says what is loaded.
    if not (R.doneAt and t >= R.doneAt and t - R.doneAt <= 3 * R.CENSUS_EVERY) then return nil end
    return R.byOwner[base] ~= nil
end
-- A wish that keeps missing is tried less often: after n misses in a row at
-- the earliest every min(BACKOFF_MAX, 2^n) s, an indexed one too (else every
-- index pass). A miss costs a lookup of a path that is not there, about 8 ms,
-- and a guest whose boat with many cables lay far off spent 370 ms a second on
-- them (report 20261208-200447).
function NP.wishWait(e)
    local n = e.misses or 0
    -- Levels of every module of a far base can be waiting.
    return n == 0 and 0 or math.min(e.kind == "charge" and NP.W.CHARGE_MAX or NP.W.BACKOFF_MAX, 2 ^ n)
end

function NP.passNo() return props.passNo and props.passNo() or 0 end
function NP.wishOf(kind, key) return NP.wish[kind .. " " .. key] end

-- A handler found no object for msg: kept (or, while it is being tried, still open).
function NP.wishMiss(kind, key, msg)
    local w = NP.wishing
    if w and w.kind == kind and w.key == key then
        w.miss = true
        return
    end
    local id = kind .. " " .. key
    local e = NP.wish[id]
    -- A newer word for an object still not here keeps the misses: a far
    -- base whose machines changed state every few seconds started each wish
    -- over at once, and a guest in its own zone spent up to 125 ms a second
    -- looking them up (report 20261208-212056).
    local kept = NP.wishKept[id]
    NP.wishKept[id] = nil
    local misses = (e and e.misses) or (kept and now() - kept.t < 2 * NP.W.BACKOFF_MAX and kept.n) or 0
    if kind == "sockact" and e then
        if #e.msgs < NP.W.PRESSES then e.msgs[#e.msgs + 1] = msg end
    else
        e = { kind = kind, key = key, msgs = { msg } }
        NP.wish[id] = e
    end
    e.at, e.tryAt, e.pass, e.applied, e.re, e.misses = now(), now(), NP.passNo(), nil, 0, misses
    -- Host: from a guest leading a zone of its own, the object is in an area
    -- not loaded here. Kept in the world's file too (pending.lua): a wish in
    -- memory goes after W.AGE or when this game quits, and the change was
    -- never in the save.
    if isHost and NP.fromFarZone(msg and msg.from) then
        local f = {}
        for _, m in ipairs(e.msgs) do f[#f + 1] = { f = { table.unpack(m) }, from = m.from } end
        local okJ, text = pcall(require("json").encode, { kind = kind, key = key, msgs = f })
        if okJ then require("pending").add("pwish", id, text) end
    end
end

function NP.fromFarZone(from)
    if from == nil or from == 1 then return false end
    local z = package.loaded.zone
    return z ~= nil and z.leaderOf ~= nil and z.leaderOf(from) == from
end

-- pending.lua: a power wish kept from an earlier session (or one that aged
-- out of memory), tried again. Not while the same wish is tried in memory.
require("pending").register("pwish", function(id, data)
    if NP.wish[id] then return false end
    local okD, d = pcall(require("json").decode, data)
    if not (okD and type(d) == "table" and NP.WISH_FN[d.kind] and type(d.msgs) == "table") then return true end
    local msgs = {}
    for _, m in ipairs(d.msgs) do
        local x = { table.unpack(m.f or {}) }
        x.from = m.from
        msgs[#msgs + 1] = x
    end
    if #msgs == 0 then return true end
    local e = { kind = d.kind, key = d.key, msgs = msgs }
    NP.wishRun(e)
    if not e.miss then log("wish %s: made from the world's pending file now that it is here", id) end
    return not e.miss
end)

-- Moved MOVED cm since the waits last started over: other things are loaded
-- now, every wish is tried soon again.
function NP.wishMoved()
    local ok, l = pcall(function() return localPC().Pawn:K2_GetActorLocation() end)
    if not (ok and l) then return end
    local m = NP.wishFrom
    if not m then NP.wishFrom = l return end
    if (l.X - m.X) ^ 2 + (l.Y - m.Y) ^ 2 < NP.W.MOVED ^ 2 then return end
    NP.wishFrom = l
    -- Not the levels: the host names those close by again every 2 s.
    for _, e in pairs(NP.wish) do if e.kind ~= "charge" then e.misses = 0 end end
end

-- Newer word about the key (a message, a change made here). Not the wish
-- being tried: its own handler drops it on the way in.
-- What a dropped wish had missed, for a miss right after (NP.wishMiss): a
-- newer word drops the wish before its handler misses again.
NP.wishKept = {}
function NP.wishDrop(kind, key)
    local w = NP.wishing
    if w and w.kind == kind and w.key == key then return end
    local id = kind .. " " .. key
    local e = NP.wish[id]
    if e and (e.misses or 0) > 0 then NP.wishKept[id] = { n = e.misses, t = now() } end
    NP.wish[id] = nil
    -- Newer word, applied here: nothing older is to be made later.
    require("pending").clear("pwish", id)
end

-- The object is gone: its wishes and those of the switches inside it.
function NP.wishGone(key)
    local inside = "c" .. key .. "/"
    for id, e in pairs(NP.wish) do
        local after = e.key:sub(#key + 1, #key + 1)
        if e.key == key or e.key:sub(1, #inside) == inside
            or (e.key:sub(1, #key) == key and (after == "#" or after == NP.MOD_SEP)) then
            NP.wish[id] = nil
            require("pending").clear("pwish", id)
        end
    end
end

NP.WISH_FN = { switch = handleSwitch, mstate = handleModuleState, sockact = handleSocketAct, sockst = NP.handleSocketState, cable = handleCable, cdir = handleDir, charge = NP.levels }

-- Is the applied state still there? nil: the object is not (any more).
NP.WISH_CHECK = {
    switch = function(e)
        local sw = resolveSwitch(e.key)
        if not sw then return nil end
        return sw:IsOn() == (e.msgs[1][4] == "1")
    end,
    mstate = function(e)
        local _, m = NP.moduleOf(e.key)
        if not (m and m:IsValid()) then return nil end
        return m:GetDesiredModuleState() == tonumber(e.msgs[1][4])
    end,
    cdir = function(e)
        local c = resolve(e.key)
        if not (c and c:IsValid()) then return nil end
        return e.dir == nil or readDir(c) == e.dir
    end,
}

-- Tries a wish: its messages through their handler, F presses one after the
-- other until one misses.
function NP.wishRun(e)
    local id, fn = e.kind .. " " .. e.key, NP.WISH_FN[e.kind]
    NP.wishing = e
    while e.msgs[1] do
        e.miss = false
        local ok, err = pcall(fn, e.msgs[1])
        if not ok then log.error("wish %s: %s", id, tostring(err)) end
        if e.miss or e.kind ~= "sockact" then break end
        table.remove(e.msgs, 1)
    end
    NP.wishing = nil
    e.tryAt, e.pass = now(), NP.passNo()
    if NP.wish[id] ~= e then return end
    if e.miss then
        e.applied = nil
        e.misses = (e.misses or 0) + 1
        return
    end
    e.misses = 0
    if not NP.WISH_CHECK[e.kind] then
        NP.wish[id] = nil
        require("pending").clear("pwish", id)
        log.debug("wish %s: applied", id)
        return
    end
    if not e.applied then log.debug("wish %s: applied, checked for %d s", id, NP.W.CHECK) end
    e.applied = e.applied or now()
    e.checkAt = now() + NP.W.CHECK_EVERY
    if e.kind == "cdir" then e.dir = dirStates[e.key] end
end

-- One step from the tick: the due wishes, at most PER_TICK.
function NP.wishStep()
    if not next(NP.wish) then NP.wishReg = false return end
    NP.wishMoved()
    local W, t, passNo = NP.W, now(), NP.passNo()
    local due = {}
    local needReg = false
    for id, e in pairs(NP.wish) do
        local here
        if not e.applied then here = NP.wishHere(e) end
        if e.base and NP.W.MODULE[e.kind] then needReg = true end
        if here ~= false and e.away then
            -- Loaded now (or no longer known): its tries, and its age, begin.
            e.away, e.at = nil, t
            if here then e.misses = 0 end
        end
        if here == false then
            -- Said once: a wish that waits though its object is there (a path
            -- that differs between the games) shows in the log by this line.
            if not e.away and log.debugOn then log.debug("wish %s %s: its object is not loaded here, waiting for it", e.kind, e.key) end
            e.away = true
        elseif t - e.at > W.AGE and e.kind ~= "charge" then
            NP.wish[id] = nil
            log("wish %s: object did not come in %d s, dropped", id, W.AGE)
        elseif e.applied and t - e.applied > W.CHECK then
            NP.wish[id] = nil
            require("pending").clear("pwish", id)
        elseif #due < W.PER_TICK then
            local indexed = (e.key:sub(1, 1) == "c" and e.key:sub(2, 2) or e.key:sub(1, 1)) == "i"
            if e.applied then
                if t >= e.checkAt then due[#due + 1] = e end
            elseif t - e.tryAt >= NP.wishWait(e)
                and ((indexed and e.pass ~= passNo) or t - e.tryAt >= (indexed and W.I_EVERY or W.P_EVERY)) then
                due[#due + 1] = e
            end
        end
    end
    NP.wishReg = needReg
    -- At most BUDGET s of lookups a step; the rest waits for the next.
    local started = os.clock()
    for _, e in ipairs(due) do
        if os.clock() - started > W.BUDGET then break end
        if e.applied then
            local ok, same = pcall(NP.WISH_CHECK[e.kind], e)
            e.checkAt = t + W.CHECK_EVERY
            if ok and same == nil then
                e.applied, e.tryAt = nil, t
            elseif ok and same == false and e.re < W.REAPPLY then
                e.re = e.re + 1
                log.debug("wish %s: changed by the game after it was applied, applied again", e.kind .. " " .. e.key)
                NP.wishRun(e)
            end
        else
            NP.wishRun(e)
        end
    end
end

-- Module interface ----------------------------------------------------------

-- fn(slot) -> path of the body socket actor on that player's puppet (peerpower.lua).
function M.setPuppetSocket(fn) puppetSocketPath = fn end

-- For peerpower (P8): cable path -> { a, b } socket keys of every cable with
-- a player's body at an end, as of the poll, and when the poll last added to
-- it. peerpower checks the ends live before it acts on an entry.
function M.bodyCables() return NP.bodyIdx, NP.bodyAt end

-- They unplugged our cable through their copy while we hold ours (props.lua ignores
-- their removal): the copy here is now the real cable and sends its shape.
-- Returns whether it is a cable: anything else in the hand yields to the
-- inventory it was taken into over there (props.lua, audit #41).
local function heldOver(actor)
    local cableClass = StaticFindObject("/Script/Voyage.ModulesConnectCable")
    if not (cableClass and cableClass:IsValid() and actor:IsA(cableClass)) then return false end
    local pc = actor:GetComponentByClass(StaticFindObject(CFG.PERSIST_CLASS))
    local id = pc and pc:IsValid() and tostring(pc.PersistentUniqueId)
    if id and copies[id] then
        copies[id] = nil
        local key = keyOf(actor)
        NP.shapeKeys[key] = true
        log.debug("cable %s: taken over here, no longer a copy", key)
    end
    return true
end

function M.init(netModule, logFn, localPCFn, nowFn, propsModule, consoleFn, hostRole, puppetFn)
    net, log, localPC, now, props = netModule, log.of(logFn), localPCFn, nowFn, propsModule
    puppetOf = puppetFn
    props.goneHook = props_goneHook
    props.heldGoneHook = heldOver
    -- The cable went before our copy of it existed (the guest unplugged its
    -- charging cable, the game reeled it in at once): the copy then hung at
    -- the puppet in the host's game (2026-11-16).
    props.missingGoneHook = function(id)
        local key = "i" .. id
        -- A copy made while the game handed out no save id (M.unsaved) is
        -- found by its path and goes now.
        local path = M.unsaved[key]
        local c = path and StaticFindObject(path)
        M.unsaved[key] = nil
        if c and c:IsValid() then
            follow[key] = nil
            pcall(function() require("persist").destroy(c) end)
            log("cable %s: gone for the other player, the copy without a save id removed", key)
        else
            goneEarly[key] = now()
        end
        NP.wishGone(key)
        NP.noteGone(key)
    end
    isHost = hostRole
    console = consoleFn
    -- Once: init runs again for every session.
    if not NP.hooked and M.peers then
        NP.hooked = true
        M.peers.onLeave(function(slot) NP.left(slot) end)
        -- A player has come into this world (its puppet stands): it has none
        -- of the shapes sent so far, so they are due again.
        M.peers.onPuppet(function(slot) NP.newcomer(slot) end)
    end
end

local worldSince
local part = require("parts").new("power")   -- time per part of the tick
-- Cable shape. A laid cable is simulated by the engine's cable component with collision, so
-- it rests where it was dragged round corners. A copy started as a straight line between
-- its ends, through the walls, with the slack in loops (user 2026-11-25). Whoever has the
-- real cable sends its points (the engine's GetCableParticleLocations: CableParticles is
-- only filled when the game saves); the other game rebuilds its copy along them with
-- BuildFromSpline, which unplugs both ends, so they are plugged in again at once
-- (applyCable). Bench 2026-11-25.
CFG.SHAPE_EVERY, CFG.SHAPE_MOVE, CFG.SHAPE_PER_TICK, CFG.SHAPE_AGAIN = 3, 20, 4, 30
local lastShapeRound, shapeQueue, shapeSent = -100, {}, {}   -- key -> { pts, at } last sent
local shapeWanted = {}       -- key -> { pts, t }: received, built once the copy is plugged in
local shapeBuilt = {}        -- key -> the points the copy was last built along
local shapeLogged = {}
local shapeErrLogged = false
CFG.SPLINE = "/Script/Engine.SplineComponent"
CFG.IDENTITY = { Translation = { X = 0, Y = 0, Z = 0 }, Rotation = { X = 0, Y = 0, Z = 0, W = 1 }, Scale3D = { X = 1, Y = 1, Z = 1 } }

-- The out parameter comes back as a table of FVectors under number keys.
local function pointsOf(c)
    local o = {}
    c.Cable:GetCableParticleLocations(o)
    local idx = {}
    for k in pairs(o) do if type(k) == "number" then idx[#idx + 1] = k end end
    table.sort(idx)
    local pts = {}
    for _, k in ipairs(idx) do
        local v = o[k]
        local okG, g = pcall(function() return v:get() end)
        if okG and g then v = g end
        pts[#pts + 1] = { X = v.X, Y = v.Y, Z = v.Z }
    end
    return pts
end

-- Whoever has the real cable sends (not a copy), and only copies are rebuilt. A cable
-- from the save is real in both games until one player moves an end; then the other
-- has a copy and the mover's shape reaches it (the host alone sending for save cables
-- left a guest's moved one straight through the wall, bench 2026-11-25).
-- And only for a cable this game has sent (NP.shapeKeys): another game makes
-- its copy from a cable message, so of a cable never sent nobody has one.
-- Sent as a change, not in a join snapshot (sendCable): the newcomer's save
-- has those cables real.
-- Without that every game sent every save cable's shape, kilobytes each, to
-- every other game, where it was thrown away.
local function sendsShape(isCopy, key) return not isCopy and NP.shapeKeys[key] == true end

local function moved(a, b)
    if not b or #a ~= #b then return true end
    for i = 1, #a do
        if math.abs(a[i].X - b[i].X) + math.abs(a[i].Y - b[i].Y) + math.abs(a[i].Z - b[i].Z) > CFG.SHAPE_MOVE then return true end
    end
    return false
end

local function isCopyOf(c)
    local pc = c:GetComponentByClass(StaticFindObject(CFG.PERSIST_CLASS))
    return pc and pc:IsValid() and copies[tostring(pc.PersistentUniqueId)] or false
end

local function sendShapes()
    if #shapeQueue == 0 then
        if now() - lastShapeRound < CFG.SHAPE_EVERY then return end
        lastShapeRound = now()
        -- Only the cables this game has sent (NP.shapeKeys), by what the
        -- sweep knows of each path (CS.last: key and plugs, CS.fp: mooring),
        -- without a game call. Every path of the walk was queued before, four
        -- a tick without a pause, and each was looked up, checked and keyed
        -- (about ten calls) before NP.shapeKeys was asked: about a thousand
        -- calls a second in every game, with nothing to send in most (audit
        -- 2026-12-15). With nothing sent yet, no round at all.
        if next(NP.shapeKeys) == nil then return end
        for path, last in pairs(CS.last) do
            local fp = CS.fp[path]
            if last.key and NP.shapeKeys[last.key] and last.a ~= "-" and last.b ~= "-" and not (fp and fp.moor) then
                shapeQueue[#shapeQueue + 1] = path
            end
        end
    end
    for _ = 1, CFG.SHAPE_PER_TICK do
        local path = table.remove(shapeQueue)
        if not path then return end
        local okS, errS = pcall(function()
            -- Key and plugs as the sweep last read them: a cable unplugged
            -- since then is read in full by the next pass and leaves the queue
            -- with the next round.
            local last = CS.last[path]
            local key = last and last.key
            if not key or key:sub(1, 1) ~= "i" or not NP.shapeKeys[key] or last.a == "-" or last.b == "-" then return end
            local c, wait = CS.get(path)
            if wait then
                shapeQueue[#shapeQueue + 1] = path
                return "wait"
            end
            if not c or c.bMooringCable or not sendsShape(isCopyOf(c), key) then return end
            local pts = NP.toBoat(c, pointsOf(c))
            if #pts < 2 then return end
            local last = shapeSent[key]
            if last and not moved(pts, last.pts) and now() - last.at < CFG.SHAPE_AGAIN then return end
            if not last then log.debug("cable %s: shape sent, %d points", key, #pts) end
            shapeSent[key] = { pts = pts, at = now() }
            local parts = {}
            for i, p in ipairs(pts) do parts[i] = string.format("%.0f,%.0f,%.0f", p.X, p.Y, p.Z) end
            net.send("cshape", key, table.concat(parts, ";"), pts.onBoat and "b" or "")
        end)
        if not okS and not shapeErrLogged then
            shapeErrLogged = true
            log.error("cable shape error %s: %s", path, tostring(errS))
        end
        if okS and errS == "wait" then return end
    end
end

local function splineOf(c)
    local list = c:K2_GetComponentsByClass(StaticFindObject(CFG.SPLINE)) or {}
    local s = list[1]
    if s then
        local okG, g = pcall(function() return s:get() end)
        if okG and g then s = g end
        if s:IsValid() then return s end
    end
    return c:AddComponentByClass(StaticFindObject(CFG.SPLINE), true, CFG.IDENTITY, false)
end

-- Returns true when done (built, or nothing to do), false to try again later. Each copy
-- is built once: built again whenever the other's cable settled a little, a copy came
-- unplugged and was removed after its retries (bench 2026-11-25). A copy that does not
-- stay plugged in after the build is made again without a shape: straight beats gone.
CFG.SHAPE_CHECK = 1.5
local shapeSkip = {}         -- key -> until time: copies made again after a failed build

-- The shape is written straight into the cable component's particles, as Not The Last
-- Caretaker does: the copy stays plugged in, where BuildFromSpline unplugged both ends
-- and a run of follow-up faults came of it (bench kabelpunkter.lua 2026-12-05). Off the
-- boat a written copy is frozen (bDisableSimulation, set before writing or the engine
-- moved the points once more) and thawed when an end moves, so it does not settle anew
-- and twitch; on the boat it keeps simulating, the hull moves under it.
-- list: key -> { path, at = ends, t = when frozen, checked = when last looked at }, copies held still
-- held: key -> { f = its NP.follow entry, k = the end kept for the frames (NP.hold) }
local FZ = { list = {}, MOVE = 8, CHECK_EVERY = 0.5, followAt = -100, held = {} }

function FZ.ends(c)
    local a, b = c.SphereA:K2_GetComponentLocation(), c.SphereB:K2_GetComponentLocation()
    return { a.X, a.Y, a.Z, b.X, b.Y, b.Z }
end

function FZ.onBoat(c)
    for _, conn in ipairs({ c.ConnectorMeshA, c.ConnectorMeshB }) do
        local s = c:GetSocket(conn)
        if s and s:IsValid() then
            local o = s:GetOwner()
            for _ = 1, 6 do
                if not (o and o:IsValid()) then break end
                if o:IsA(StaticFindObject("/Script/Voyage.VoyageBoatPawn")) or o:GetFullName():find("BP_Boat_", 1, true) then return true end
                o = o:GetAttachParentActor()
            end
        end
    end
    return false
end

-- c: the cable when the caller has it in hand (no second lookup).
function FZ.thaw(key, c)
    local f = FZ.list[key]
    FZ.list[key] = nil
    if not f then return end
    pcall(function()
        c = c or StaticFindObject(f.path)
        if c and c:IsValid() then
            c.Cable.bDisableSimulation = false
            c.Cable:WakeUp()
        end
    end)
end

-- Each frozen copy is looked at every CHECK_EVERY s (as before), but no
-- longer all of them in the same tick (eight calls a copy, and a join freezes
-- every copy at once): a tick goes on where the last one stopped and takes the
-- copies that are due for at most the sweep's CS.BUDGET. Over the budget a
-- copy is looked at later than CHECK_EVERY and thaws that much later.
-- A copy frozen before the latest walk and not in it is gone, without being
-- asked for; one not found says the walk is out of date (CS.get), and its
-- entry goes without the second lookup FZ.thaw made.
function FZ.thawMoved()
    if next(FZ.list) == nil then return end
    local t, t0 = now(), os.clock()
    local key = FZ.cursor
    if key ~= nil and FZ.list[key] == nil then key = nil end
    while true do
        local k, f = next(FZ.list, key)
        if k == nil then
            FZ.cursor = nil
            return
        end
        key = k
        if (f.t or 0) < CS.at and not CS.set[f.path] and not CS.stale(3) then
            FZ.list[k] = nil
        elseif t - (f.checked or -100) >= FZ.CHECK_EVERY then
            f.checked = t
            local c
            local ok, still = pcall(function()
                c = StaticFindObject(f.path)
                if not (c and c:IsValid()) then
                    c = nil
                    return nil
                end
                if follow[k] or not c:IsConnected() then return false end
                local e = FZ.ends(c)
                for i = 1, 6 do if math.abs(e[i] - f.at[i]) > FZ.MOVE then return false end end
                return true
            end)
            if ok and still == nil then
                FZ.list[k] = nil
                if CS.set[f.path] then CS.set[f.path], CS.doubt = nil, true end
            elseif not (ok and still) then
                FZ.thaw(k, c)
            end
            if os.clock() - t0 >= CS.BUDGET then
                FZ.cursor = key
                return
            end
        end
    end
end

function FZ.write(key, c, pts, freeze)
    local cc = c.Cable
    if freeze then cc.bDisableSimulation = true end
    local ps = cc.Particles
    local n = #ps
    if n < 2 then return false end
    local a = c.SphereA:K2_GetComponentLocation()
    local function d2(p) return (p.X - a.X) ^ 2 + (p.Y - a.Y) ^ 2 + (p.Z - a.Z) ^ 2 end
    local rev = d2(pts[#pts]) < d2(pts[1])
    for i = 1, n do
        local f = (i - 1) / (n - 1)
        if rev then f = 1 - f end
        local q = f * (#pts - 1) + 1
        local k = math.min(math.floor(q), #pts - 1)
        local u, p, r = q - k, pts[k], pts[k + 1]
        local x, y, z = p.X + (r.X - p.X) * u, p.Y + (r.Y - p.Y) * u, p.Z + (r.Z - p.Z) * u
        local pos, old = ps[i].position, ps[i].OldPosition
        pos.X, pos.Y, pos.Z = x, y, z
        old.X, old.Y, old.Z = x, y, z
    end
    cc:WakeUp()
    if cc:IsVisible() then
        cc:SetVisibility(false, false)
        cc:SetVisibility(true, false)
    end
    if freeze then FZ.list[key] = { path = pathOf(c), at = FZ.ends(c), t = now() } end
    return true
end

-- A dock or a quest change moves the boat in one go, and every cable on it is
-- dragged that far within a frame: the particles whip for a moment while they
-- catch up (user 2026-12-07, all cables on the boat twitch when it jumps).
-- They are held still across the jump and let go once the hull has arrived.
-- In NP, not a local of its own: power.lua's main block is at Lua's limit of 200.
NP.HOLD = { secs = 0.6, boat = {}, untilT = 0 }   -- boat: path -> true, we turned its simulation off

function M.boatJump()
    NP.HOLD.untilT = now() + NP.HOLD.secs
    for _, c in ipairs(allCables()) do
        pcall(function()
            if not c:IsValid() or c.bMooringCable then return end
            local okB, on = pcall(FZ.onBoat, c)
            local p = okB and on and pathOf(c)
            -- Only what we switch off ourselves is switched on again.
            if p and not c.Cable.bDisableSimulation then
                c.Cable.bDisableSimulation = true
                NP.HOLD.boat[p] = true
            end
        end)
    end
end

function NP.HOLD.release()
    if not next(NP.HOLD.boat) or now() <= NP.HOLD.untilT then return end
    for path in pairs(NP.HOLD.boat) do
        pcall(function()
            local c = StaticFindObject(path)
            if c and c:IsValid() then c.Cable.bDisableSimulation = false c.Cable:WakeUp() end
        end)
    end
    NP.HOLD.boat = {}
end

-- A cable on the boat: its points go relative to the hull (cshape's last field
-- "b"), and are put back on the hull of the receiving game. In world points the
-- shape of a cable on a boat under way had moved on by every 3 s and went again,
-- and the copy was written where the sender's hull had been a moment before,
-- away from its sockets: it whipped back each time (user 2026-12-10, a fastened
-- cable glitching on the roof all through the trip).
-- The boat the cable lies on: boatAt asks for the deck, a socket low in the hull
-- is under it; with one boat in the world that one.
function NP.boatOf(c)
    local l = c.SphereA:K2_GetComponentLocation()
    local b = props.boatAt and props.boatAt(l)
    if b then return b end
    local only, n = nil, 0
    for _, x in pairs(require("boat").list()) do only, n = x, n + 1 end
    return n == 1 and only or nil
end
function NP.toBoat(c, pts)
    local okB, on = pcall(FZ.onBoat, c)
    if not (okB and on) then return pts end
    local b = NP.boatOf(c)
    if not b then return pts end
    local kml, tf = StaticFindObject("/Script/Engine.Default__KismetMathLibrary"), b:GetTransform()
    local out = { onBoat = true }
    for i, p in ipairs(pts) do
        local q = kml:InverseTransformLocation(tf, p)
        out[i] = { X = q.X, Y = q.Y, Z = q.Z }
    end
    return out
end
-- World points for this game's hull; nil while the cable's boat is not found here.
function NP.fromBoat(c, pts)
    if not pts.onBoat then return pts end
    local b = NP.boatOf(c)
    if not b then return nil end
    local kml, tf = StaticFindObject("/Script/Engine.Default__KismetMathLibrary"), b:GetTransform()
    local out = {}
    for i, p in ipairs(pts) do
        local q = kml:TransformLocation(tf, p)
        out[i] = { X = q.X, Y = q.Y, Z = q.Z }
    end
    return out
end

local function applyShape(key, pts)
    local c = resolve(key)
    if not c then return false end
    if not isCopyOf(c) or (shapeSkip[key] or 0) > now() then return true end
    local a, b = plugsOf(c)
    if a == "-" or b == "-" then return false end
    -- A cable into a player's body hangs off a moving player: it keeps the game's own
    -- shape (built along the other's shape it never stayed plugged in, bench 2026-11-27).
    if a:sub(1, 1) == "@" or b:sub(1, 1) == "@" then return true end
    if follow[key] then return true end
    if type(shapeBuilt[key]) == "table" and not moved(pts, shapeBuilt[key]) then return true end
    local sent = pts
    pts = NP.fromBoat(c, sent)
    if not pts then return false end
    local okB, boat = pcall(FZ.onBoat, c)
    local okW, wrote = pcall(FZ.write, key, c, pts, not (okB and boat))
    if okW and wrote then
        shapeBuilt[key] = sent
        if not shapeLogged[key] then
            shapeLogged[key] = true
            log.debug("cable %s: shape written (%d points, %s), now %s", key, #pts, (okB and boat) and "on the boat" or "frozen", stateOf(c))
        end
        return true
    end
    if not okW then log.error("cable %s: the points could not be written (%s), building along the spline", key, tostring(wrote)) end
    local path = pathOf(c)
    if shapeBuilt[key] == path then return true end
    local spl = splineOf(c)
    if not (spl and spl:IsValid()) then return true end
    spl:ClearSplinePoints(false)
    for _, p in ipairs(pts) do spl:AddSplinePoint(p, 1, false) end
    spl:UpdateSpline()
    applyingCable[key] = now() + 3
    local cls = pathOf(c:GetClass())
    local maxLen, len = lengthOf(c)
    local da, db = tostring(c.DirectionA), tostring(c.DirectionB)
    -- BuildFromSpline lets go of the cable but leaves both sockets taken: plugsOf still
    -- showed both ends, applyCable did nothing, an end let go a moment later, and a new
    -- TryEstablishConnection plugged nothing into the taken sockets. 22 of 22 copies were
    -- remade straight, through walls (player report and bench formkoppling 2026-11-29).
    -- Freed first, the copy plugs in again and stays.
    for _, conn in ipairs({ c.ConnectorMeshA, c.ConnectorMeshB }) do
        local s = c:GetSocket(conn)
        if s and s:IsValid() then s:BreakConnection(nil) end
    end
    c:BuildFromSpline(spl)
    shapeBuilt[key] = path
    pcall(applyCable, c, key, a, b)
    -- Freeing the sockets set the direction to 0,0; read by the cable sweep it was sent
    -- and turned the other's cable round.
    if tonumber(da) and tonumber(db) then pcall(setDir, c, key, a, b, tonumber(da), tonumber(db)) end
    if not shapeLogged[key] then
        shapeLogged[key] = true
        if log.debugOn then log.debug("cable %s: built from the other's shape (%d points), now %s", key, #pts, stateOf(c)) end
    end
    ExecuteInGameThreadWithDelay(math.floor(CFG.SHAPE_CHECK * 1000), function()
        pcall(function()
            local c2 = StaticFindObject(path)
            if not (c2 and c2:IsValid()) then return end
            local ca, cb = plugsOf(c2)
            if ca == a and cb == b and c2:IsConnected() then return end
            log("cable %s: after the shape %s, should be %s|%s", key, stateOf(c2), a, b)
            local pc = c2:GetComponentByClass(StaticFindObject(CFG.PERSIST_CLASS))
            local id = pc and pc:IsValid() and pc.PersistentUniqueId
            if id and id ~= 0 then props.suppressGone(tostring(id)) end
            retries[key] = nil
            require("persist").destroy(c2)
            shapeSkip[key] = now() + 60
            log("cable %s: unplugged after the shape, copy rebuilt without shape", key)
            spawnCopy(key, cls, a, b, tonumber(maxLen), tonumber(len))
        end)
    end)
    return true
end

CFG.SHAPE_WAIT = 30
-- A shape that cannot be built yet was tried again every tick for up to
-- SHAPE_WAIT s (the copy looked up, about twenty calls for its plugs), and
-- every shape that came in was written in the tick it came: a newcomer is
-- sent all of them at once ("shape" up to 78 ms a tick, reports 20261214).
-- SHAPE_RETRY: what a shape waits for is its copy (adopted half a second
-- after it was made) or the copy's plugs (tried again every RETRY_SECONDS),
-- so a look every half second finds it as soon as the shortest of those can
-- have happened. Per tick the sweep's CS.BUDGET, one shape at least; the rest
-- keeps its place for the next tick.
CFG.SHAPE_RETRY = 0.5
local function applyWantedShapes()
    if next(shapeWanted) == nil then return end
    local t, t0 = now(), os.clock()
    for key, w in pairs(shapeWanted) do
        if not w.at or t >= w.at then
            local ok, done = pcall(applyShape, key, w.pts)
            if not ok and not shapeErrLogged then shapeErrLogged = true log.error("cable shape error %s: %s", key, tostring(done)) end
            if not ok or done or t - w.t > CFG.SHAPE_WAIT then shapeWanted[key] = nil else w.at = t + CFG.SHAPE_RETRY end
            if os.clock() - t0 >= CS.BUDGET then break end
        end
    end
end

function M.wantShape(key, pts)
    shapeBuilt[key] = nil
    FZ.thaw(key)
    shapeWanted[key] = { pts = pts, t = now() }
end

local function handleShape(msg)
    local key = msg[3]
    local pts = {}
    for x, y, z in (msg[4] or ""):gmatch("(%-?[%d%.]+),(%-?[%d%.]+),(%-?[%d%.]+)") do
        pts[#pts + 1] = { X = tonumber(x), Y = tonumber(y), Z = tonumber(z) }
    end
    if #pts < 2 then return end
    if msg[5] == "b" then pts.onBoat = true end
    shapeLast[key] = pts
    shapeWanted[key] = { pts = pts, t = now() }
end

-- Cable flow shown on both sides. A machine works only in the game where the
-- material went in, so only there did the generator burn petrol and its cables
-- show flow (user 2026-12-01). Each game sends the cables where its game has
-- flow once a second (cflow); the other sets the same flow every frame for a
-- while, as peerpower does for the body cable. Cables shown for the peer are
-- not sent back.
-- A cable not found here is left alone for a while: looking it up again every
-- second scanned every saved object and the guest lagged 300 ms (2026-12-01).
-- The line is the sender's whole set of flowing cables (P15): every game sent
-- it once a second whether it changed or not, one line of about 26 bytes per
-- cable with no limit. Now it goes when the set changed (strengths in steps
-- of STEP), every REFRESH s, and at once for a player who just came; split in
-- parts of at most PART bytes: cflow|<snapshot>|<i>/<n>|<cables>. A receiver
-- that has every part of a snapshot drops what that sender said before and
-- is not in it; an empty set goes once, reliably (the end of the stream).
-- HOLD outlives two REFRESHes: cflow goes unreliable, and with HOLD just over
-- one REFRESH a single lost refresh stopped the cables for 4 s. A cable that
-- went out of a set stops with the next whole snapshot, the empty set goes
-- reliably and NP.left clears a leaver, so the long HOLD only covers losses
-- and a sender that crashed.
local FLOW = { SECONDS = 1, MISS_SECONDS = 30, HOLD = 11, MIN = 0.02, last = -100, forced = {}, hooked = false, miss = {},
    STEP = 0.05, REFRESH = 5, PART = 900, sentStr = nil, sentAt = -100, snap = 0, parts = {}, top = {} }

-- Each forced cable's object is kept (f.obj, P20) and looked up by path
-- again with every cflow line that names it (once a second): a
-- StaticFindObject per flowing cable per frame before. f.obj is a hold
-- (native.heldFields): freed between two frames it reads nil, and one lookup
-- by path follows; the entry goes when that finds nothing either.
FLOW.entry = native.heldFields("obj")
function FLOW.frame()
    local t = now()
    for key, f in pairs(FLOW.forced) do
        if t > f.untilT then
            FLOW.forced[key] = nil
        else
            local c = f.obj
            if not c then
                c = StaticFindObject(f.path)
                f.obj = c
                c = f.obj
            end
            if c then
                c.FlowStrength = f.s
                c.FlowDirection = f.d
            else
                FLOW.forced[key] = nil
            end
        end
    end
end

-- A cable's flow for the pass p, read in the sweep (CS.pollOne). The key is
-- the one the pass has for the path when it is done; a cable the pass cannot
-- read is keyed here.
function CS.readFlow(c, path, p)
    local st = c.FlowStrength
    if not st or math.abs(st) < FLOW.MIN then return end
    local l = c.SphereA:K2_GetComponentLocation()
    local f = { s = st, d = c.FlowDirection, x = l.X, y = l.Y, z = l.Z }
    if not CS.last[path] then f.key = keyOf(c) end
    p.flow[path] = f
end

function FLOW.send()
    if not FLOW.hooked then
        FLOW.hooked = true
        pcall(function() require("boat").addFrame(function() pcall(FLOW.frame) end) end)
    end
    if now() - FLOW.last < FLOW.SECONDS then return end
    -- What the sweep's last finished pass read (CS.readFlow), no game call per
    -- cable here. Before, this round looked up every cable of the walk by path
    -- and read its flow in one tick, once a second: about 1350 calls in a
    -- single tick with 270 cables, and after a base had unloaded one lookup
    -- of a missing path for each of its cables (see CS.get). The set is as
    -- old as the pass, a second or two; while the sweep waits (copies being
    -- summoned) it stays as last read.
    local flow = CS.flow
    if not flow then return end     -- no pass has finished in this world yet
    FLOW.last = now()
    local parts = {}
    local centres = next(flow) ~= nil and NP.centres() or {}   -- near any player
    for _, f in pairs(flow) do
        local near = false
        for _, p in ipairs(centres) do
            if (p.X - f.x) ^ 2 + (p.Y - f.y) ^ 2 + (p.Z - f.z) ^ 2 < MS.RADIUS ^ 2 then near = true break end
        end
        if near and f.key and not FLOW.forced[f.key] then
            local q = math.floor(f.s / FLOW.STEP + 0.5) * FLOW.STEP
            -- FlowDirection is not always a whole number; %d threw on it (player log 2026-12-05).
            parts[#parts + 1] = string.format("%s=%.2f=%d", f.key, q, math.floor((tonumber(f.d) or 0) + 0.5))
        end
    end
    table.sort(parts)
    local str = table.concat(parts, ";")
    if str == FLOW.sentStr and (str == "" or now() - FLOW.sentAt < FLOW.REFRESH) then return end
    FLOW.sentStr, FLOW.sentAt = str, now()
    FLOW.snap = FLOW.snap + 1
    if str == "" then
        net.sendSure("cflow", FLOW.snap, "1/1", "")
        return
    end
    local lines, cur, size = {}, {}, 0
    for _, p in ipairs(parts) do
        if size > 0 and size + #p + 1 > FLOW.PART then
            lines[#lines + 1] = table.concat(cur, ";")
            cur, size = {}, 0
        end
        cur[#cur + 1] = p
        size = size + #p + 1
    end
    lines[#lines + 1] = table.concat(cur, ";")
    for i, l in ipairs(lines) do net.send("cflow", FLOW.snap, i .. "/" .. #lines, l) end
end

-- One sender's snapshot is complete once all n parts have come: entries of
-- that sender from an older snapshot then stop. With a part lost they stay
-- until HOLD runs out or a later snapshot comes whole.
function FLOW.receive(msg)
    local t = now()
    local from = msg.from
    local snap = tonumber(msg[3])
    local i, n = (msg[4] or ""):match("^(%d+)/(%d+)$")
    i, n = tonumber(i), tonumber(n)
    if not (snap and i and n and from) then return end
    -- An older snapshot than one already taken (unreliable lines may pass
    -- each other, within milliseconds) is dropped. Older ones for 3 s are a
    -- sender that started over (a hot reload): its counter is taken anew.
    local top = FLOW.top[from]
    if top and snap < top.snap and t - top.at < 3 then return end
    FLOW.top[from] = { snap = snap, at = t }
    local got = FLOW.parts[from]
    if not got or got.snap ~= snap then
        got = { snap = snap, n = n, seen = {}, count = 0 }
        FLOW.parts[from] = got
    end
    if not got.seen[i] then got.seen[i], got.count = true, got.count + 1 end
    for key, st, d in (msg[5] or ""):gmatch("([^;=]+)=([%d%.%-]+)=([%d%-]+)") do
        pcall(function()
            local f = FLOW.forced[key]
            -- One source per cable: two games with flow of their own on the
            -- same cable took turns and it flickered. The first one is kept
            -- for as long as it keeps sending.
            if f and f.from ~= msg.from and t <= f.untilT then return end
            if not f then
                if FLOW.miss[key] and t - FLOW.miss[key] < FLOW.MISS_SECONDS then return end
                local c = resolve(key)
                if not (c and c:IsValid()) then
                    -- Not yet indexed is no miss (P18): looked up again with the next line.
                    if not (props.missUnsure and props.missUnsure(key:sub(2))) then FLOW.miss[key] = t end
                    return
                end
                FLOW.miss[key] = nil
                f = FLOW.entry({ path = pathOf(c), obj = c })
                FLOW.forced[key] = f
            else
                -- The kept object is refreshed by path: a freed and reused
                -- one is caught within a second.
                f.obj = StaticFindObject(f.path)
            end
            f.s, f.d, f.untilT, f.from, f.snap = tonumber(st), tonumber(d), t + FLOW.HOLD, msg.from, snap
        end)
    end
    if got.count >= got.n then
        for key, f in pairs(FLOW.forced) do
            if f.from == from and f.snap ~= snap then FLOW.forced[key] = nil end
        end
    end
end

-- A player has left (peers.onLeave, before its puppet goes): what was kept
-- for its slot is dropped, the next player in that slot is somebody else.
function NP.left(slot)
    snapshotWanted[slot] = nil
    NP.snapDrop(slot)
    -- An end that player held stays where it is instead of waiting, pinned to
    -- nothing, for a puppet that never comes back.
    for key, f in pairs(follow) do
        if f.from == slot then follow[key] = nil end
    end
    for _, l in pairs(looseInfo) do
        if l.from == slot then l.held, l.from = false, nil end
    end
    for key, f in pairs(FLOW.forced) do
        if f.from == slot then FLOW.forced[key] = nil end
    end
    FLOW.parts[slot], FLOW.top[slot] = nil, nil
    NP.chargeTo[slot], NP.farTo[slot] = nil, nil
    NP.sockAt = -100
    NP.present[slot] = nil
end

-- slot: whose puppet was made. A player new here loaded the save with every
-- cable real, so no cable is ours alone any more; a puppet made again for a
-- player already here changes nothing.
function NP.newcomer(slot)
    if not (slot and NP.present[slot]) then NP.keptReal = {} end
    if slot then NP.present[slot] = true end
    shapeSent = {}
    NP.sockAt = -100
    -- The newcomer has none of the flow: the set goes again at once.
    FLOW.sentStr = nil
end

-- The join snapshot's step, last in the tick so it can see whether a heavy
-- part ran in it (NP.snapStep).
local function snapPart()
    local okSn, errSn = part("state", NP.snapStep)
    if not okSn then
        log.error("state error: %s", tostring(errSn))
        NP.snap = nil
    end
end

-- The copy's loose end follows the other player's hand every frame (from boat.lua's
-- frame hook); moved only on the module's turn it jerked behind the puppet
-- (player report 2026-12-02 "cable not fluid"). The tick keeps it going until the
-- frame hook runs.
--
-- Every frame did all of it for each followed end: the cable by path, its
-- plugged socket, the vehicle test and the distance test, about sixteen game
-- calls before the hand was read, though neither test can change within a
-- frame. Now the tick does those (FZ.checkEnd) and keeps the end's sphere for
-- the frames, which read the hand and set the end: three calls and the hand.
--
-- NP.hold / NP.held: an object kept from the tick for the frames (native.hold:
-- a weak handle in the DLL, nil for an object that is gone). Without the DLL
-- the object, taken anew from its cable's path every tick.
NP.hold, NP.held, NP.unhold = native.hold, native.held, native.unhold

-- One followed end, once a tick (and at once in the frame for an end that
-- began to follow since the last tick): does it still follow, and may the
-- frames move it (f.go)?
function FZ.checkEnd(key, f)
    f.checked, f.go = true, false
    local c = StaticFindObject(f.path)
    if not (c and c:IsValid()) then follow[key] = nil return end
    -- The puppet of the player who holds it.
    local puppet = NP.puppet(f.from)
    if not (puppet and puppet:IsValid()) then return end
    -- The plugged end in the vehicle this player flies: the end pinned to
    -- the puppet's hand every frame held the gyro down (2026-12-01).
    local pawn = localPC().Pawn
    local other = f.side == "SphereA" and c.ConnectorMeshB or c.ConnectorMeshA
    local okS, sock = pcall(function() return c:GetSocket(other) end)
    if okS and sock and sock:IsValid() and pawn and pawn:IsValid() and sock:GetOwner():GetAddress() == pawn:GetAddress() then return end
    -- Never further from the plugged end than a player can carry it: ends
    -- taken for held stretched from a station to the boat for kilometres
    -- (user 2026-12-10). The end goes back under its socket and stays.
    local anchor = okS and sock and sock:IsValid() and sock:K2_GetComponentLocation()
    local pp = puppet:K2_GetActorLocation()
    if anchor and NP.tooFar(anchor, pp) then
        follow[key] = nil
        NP.putEnd(c[f.side], { X = anchor.X, Y = anchor.Y, Z = anchor.Z - 100 })
        log("cable %s: loose end %.0f m from its socket, no longer follows player %s", key,
            math.sqrt((anchor.X - pp.X) ^ 2 + (anchor.Y - pp.Y) ^ 2 + (anchor.Z - pp.Z) ^ 2) / 100, tostring(f.from))
        return
    end
    local e = FZ.held[key]
    if e and e.f ~= f then
        NP.unhold(e.k)
        e = nil
    end
    if not e then
        e = { f = f }
        FZ.held[key] = e
    end
    -- A handle that still answers is kept; else the sphere as it is now.
    if not (e.k and e.k.h and NP.held(e.k)) then
        NP.unhold(e.k)
        e.k = NP.hold(c[f.side])
    end
    f.go = true
end

-- The tick's part: every followed end checked, and what was kept for an end
-- that follows no longer let go (NP.follow is cleared in many places).
function FZ.followCheck()
    for key, e in pairs(FZ.held) do
        if follow[key] ~= e.f then
            NP.unhold(e.k)
            FZ.held[key] = nil
        end
    end
    for key, f in pairs(follow) do
        if not pcall(FZ.checkEnd, key, f) then follow[key] = nil end
    end
end

function FZ.followEnds()
    for key, f in pairs(follow) do
        local okF = pcall(function()
            if not f.checked then FZ.checkEnd(key, f) end
            local e = FZ.held[key]
            if not (f.go and e and e.f == f) then return end
            local sphere = NP.held(e.k)
            -- Gone since the tick: the next tick's check says what follows.
            if not sphere then f.go = false return end
            local puppet = NP.puppet(f.from)
            if not (puppet and puppet:IsValid()) then return end
            -- The other player's hand on the puppet (their weapon's socket when
            -- they hold one); a point above the puppet sat nowhere near it.
            local okG, gear = pcall(require, "gear")
            local hand
            if f.back then
                hand = require("anim").mesh(puppet):GetSocketLocation(FName("PowerSocket"))
            else
                hand = okG and gear.weaponSocketPoint(puppet, f.from)
            end
            if not hand then
                hand = puppet:K2_GetActorLocation()
                hand.Z = hand.Z + 100
            end
            sphere:K2_SetWorldLocation(hand, false, {}, true)
        end)
        if not okF then follow[key] = nil end
    end
end
function M.frame()
    FZ.followAt = now()
    FZ.followEnds()
    for path, t in pairs(NP.taut) do
        local c = t.c
        if mooringCopies[path] ~= t.len or not c then NP.taut[path] = nil
        else pcall(mooringLength, c, t.len) end
    end
end

function M.tick()
    NP.tickNo = NP.tickNo + 1
    pcall(NP.sweepHooks)
    worldSince = worldSince or now()
    NP.worldSince = worldSince
    tryHookSwitch()
    sendReady()
    NP.HOLD.release()
    hookSocketAct()
    for key, w in pairs(dirWaiting) do
        if now() > w.untilT then
            -- Not here after a minute: kept as a wish for when it comes (audit #5).
            dirWaiting[key] = nil
            NP.wishMiss("cdir", key, w.msg)
            log.debug("cable %s: direction, cable not here for a minute, waiting", key)
        elseif now() >= (w.at or 0) then
            -- Once a second: looking a missing cable up every tick, for each of
            -- several players' messages, is a scan of the saved objects each.
            w.at = now() + 1
            pcall(handleDir, w.msg)
        end
    end
    local okR, errR = part("retry", runRetries)
    if not okR then log.error("cable retry error: %s", tostring(errR)) end
    NP.switchTick()
    NP.pressedTick()
    pcall(FZ.followCheck)
    if now() - worldSince < 3 then
        snapPart()
        return
    end
    local due = {}
    for key, l in pairs(limited) do
        if now() >= l.at then due[#due + 1] = { key = key, msg = l.msg, quiet = l.quiet } end
    end
    for _, d in ipairs(due) do
        limited[d.key] = nil
        if not d.quiet then log.debug("cable %s: wait over, latest state used", d.key) end
        local okL, errL = pcall(handleCable, d.msg)
        if not okL then log.error("cable error: %s", tostring(errL)) end
    end
    if baselineAt and now() - baselineAt >= CFG.LOAD_GRACE and next(deferred) then
        local held = deferred
        deferred = {}
        for _, msg in pairs(held) do
            local okD, errD = pcall(handleCable, msg)
            if not okD then log.error("cable error: %s", tostring(errD)) end
        end
    end
    local okW, errW = part("wishes", NP.wishStep)
    if not okW then
        NP.wishing = nil
        log.error("wish error: %s", tostring(errW))
    end
    if now() - FZ.followAt > 0.2 then FZ.followEnds() end
    local okM, errM = part("mooring copies", keepMooringCopies)
    if not okM then log.error("cable error: %s", tostring(errM)) end
    local okA, errA = part("adopting", adoptPending)
    if not okA then log.error("cable error: %s", tostring(errA)) end
    local ok, err = part("cable sweep", pollCables)
    if not ok then log.error("cable error: %s", tostring(err)) end
    -- Shapes and charges are only for the other player: alone, the host spent
    -- 15-20 ms a second on them (bench log 2026-11-26).
    -- Any other player in the world: looking at one puppet only, all of this
    -- stopped for everyone while that one player was respawning.
    local together = NP.together()
    local okF, errF = part("shape", function() if together then sendShapes() end applyWantedShapes() FZ.thawMoved() end)
    if not okF then log.error("cable shape error: %s", tostring(errF)) end
    if together then
        local okFl, errFl = part("cable flow", FLOW.send)
        if not okFl then log.error("cable flow error: %s", tostring(errFl)) end
        NP.REG.lazyLeft = NP.REG.LAZY_PER_TICK
        local okR, errR = part("module register", NP.REG.step)
        if not okR then log.error("module registry error: %s", tostring(errR)) end
        local okMs, errMs = part("machine states", function() listModuleStates() pollModuleStates() end)
        if not okMs then log.error("machine state error: %s", tostring(errMs)) end
    elseif NP.wishReg then
        -- Nobody else stands in this world, but wishes wait for modules
        -- (NP.wishHere): the census alone goes on, so they need not be
        -- asked for by path.
        NP.REG.lazyLeft = NP.REG.LAZY_PER_TICK
        local okR, errR = part("module register", NP.REG.step)
        if not okR then log.error("module registry error: %s", tostring(errR)) end
    end
    if isHost and together then
        local okC, errC = part("charging", sendCharges)
        if not okC then log.error("electric error: %s", tostring(errC)) end
    end
    snapPart()
    part.log()
end

M.findSocket, M.stateOf, M.keyOf, M.resolve = findSocket, stateOf, keyOf, resolve
-- For the offline tests (luatests): the flow stream, the module registry and
-- the per-guest charge and machine-state rounds.
M.FLOW, M.NP, M.sendCharges, M.MS = FLOW, NP, sendCharges, MS
M.CS, M.pollCables, M.adoptPending, NP.plugsOf = CS, pollCables, adoptPending, plugsOf
-- For the tests: spawnCopy is set further up, at load.
M.spawnCopy = spawnCopy
M.listModuleStates, M.pollModuleStates = listModuleStates, pollModuleStates

-- For the boat's jolt log: cables with an end within radius cm of loc, how many are
-- copies, loose, unplugged or made again without a shape in the last minute.
function M.cablesNear(loc, radius)
    local n, copy, loose, off, straight = 0, 0, 0, 0, 0
    local r2 = radius * radius
    CS.each(3, function(c)
        pcall(function()
            local near = false
            for _, s in ipairs({ c.SphereA, c.SphereB }) do
                local l = s:K2_GetComponentLocation()
                if (l.X - loc.X) ^ 2 + (l.Y - loc.Y) ^ 2 + (l.Z - loc.Z) ^ 2 < r2 then near = true end
            end
            if not near then return end
            n = n + 1
            if isCopyOf(c) then copy = copy + 1 end
            local a, b = plugsOf(c)
            if a == "-" or b == "-" then loose = loose + 1 end
            if not c:IsConnected() then off = off + 1 end
            if (shapeSkip[keyOf(c)] or 0) > now() then straight = straight + 1 end
        end)
    end)
    return string.format("cables %d (copies %d, loose end %d, unconnected %d, straight without shape %d)", n, copy, loose, off, straight)
end

function M.handle(msg)
    if msg[1] == "switch" then handleSwitch(msg) return true end
    if msg[1] == "cflow" then pcall(FLOW.receive, msg) return true end
    if msg[1] == "mstates" then
        -- The host's snapshot; nobody else's word for every machine.
        if msg.from ~= net.HOST then return true end
        local changed = 0
        for key, st in (msg[3] or ""):gmatch("([^;=]+)=([%d%-]+)") do
            pcall(function()
                local _, m = NP.moduleOf(key)
                -- Not loaded here: set when it comes (audit #5).
                if not (m and m:IsValid()) then
                    NP.wishMiss("mstate", key, { "mstate", msg[2], key, st, from = msg.from })
                    return
                end
                NP.wishDrop("mstate", key)
                MS.seen[key], MS.wire[key] = tonumber(st), tonumber(st)
                if m:GetDesiredModuleState() ~= tonumber(st) then
                    m:SetDesiredModuleState(tonumber(st))
                    changed = changed + 1
                end
            end)
        end
        if changed > 0 then log("machine states from host: %d changed", changed) end
        return true
    end
    if msg[1] == "mstate" then
        local ok, err = pcall(handleModuleState, msg)
        if not ok then log.error("machine state error: %s", tostring(err)) end
        return true
    end
    if msg[1] == "cable" then handleCable(msg) return true end
    if msg[1] == "sockact" then handleSocketAct(msg) return true end
    if msg[1] == "sockst" then NP.handleSocketState(msg) return true end
    if msg[1] == "cdir" then handleDir(msg) return true end
    if msg[1] == "cshape" then pcall(handleShape, msg) return true end
    if msg[1] == "give" then receiveGive(msg) return true end
    if msg[1] == "charge" then
        -- Levels are the host's to say.
        if not isHost and msg.from == net.HOST then receiveCharges(msg) end
        return true
    end
    if msg[1] == "chargeback" then
        if isHost then receiveChargeBack(msg) end
        return true
    end
    if msg[1] == "ready" then
        if isHost and msg.from then
            snapshotWanted[msg.from] = true
            -- Levels that had fallen to 0 are sent once more to the newcomer: it
            -- has the save's levels (a fresh table: nothing sent to it yet).
            local to = {}
            for k, v in pairs(chargeSent) do
                if v <= 0 then to[k] = 1 end
            end
            NP.chargeTo[msg.from], NP.farTo[msg.from] = to, nil
            log("player %d ready", msg.from)
        end
        -- Not consumed: handlers later in main.lua's chain (lamp.lua) answer it too.
        return false
    end
    return false
end

-- A new world in the same game run: the first cable scan must be a fresh
-- baseline, or every cable of the new world looked changed and was sent.
function M.reset()
    -- Anchor pieces belong to the world that is left (destroyed with it).
    NP.hookCopies = {}
    quietSwitch, switchQueue, copies, applyingCable, pendingCables = {}, {}, {}, {}, {}
    NP.switchRecheck, NP.pressed, NP.sockLast = {}, {}, {}
    cableStates, lastPoll, baselineAt, settling = nil, 0, nil, {}
    mooringCopies, mooringPlugged, emptiedAt, returned, lastMooringCheck = {}, {}, {}, {}, 0
    follow, givenAway, lastCharge, chargeSent, typesOf, agreed = {}, {}, -100, {}, {}, {}
    NP.agreedAt = {}
    NP.follow, NP.shapeKeys, NP.sockAt, NP.sockByPath, NP.sockN = follow, {}, -100, {}, 0
    for _, e in pairs(FZ.held) do NP.unhold(e.k) end
    FZ.list, FZ.held, FZ.cursor, FZ.followAt = {}, {}, nil, -100
    -- Kept by cable path or key, or a time on the left world's clock (a new
    -- world's clock may start below it, and the wait would not end): they
    -- stayed across a world change.
    NP.moorSince, NP.busyLogged, NP.hookSweptAt = {}, {}, -100
    NP.goneAt, NP.goneSwept = {}, -100
    STABLE.missAt, STABLE.cursor = {}, {}
    goneEarly, consumedOf, looseInfo, retries, dirStates = {}, {}, {}, {}, {}
    NP.looseSince, NP.plugAt = {}, -100
    spawnLog, skippedMooring, blockedEnds, deferred, limited, missingSince = {}, {}, {}, {}, {}, {}
    lastShapeRound, shapeQueue, shapeSent, shapeWanted, shapeLast, shapeLogged, shapeBuilt, shapeSkip = -100, {}, {}, {}, {}, {}, {}, {}
    snapshotWanted, worldSince, readySent = {}, nil, false
    dirWaiting, heldSent, NP.plugsSent, NP.taut = {}, {}, {}, {}
    pass, chargeSlice = nil, nil
    NP.CH.resume, NP.objs = nil, {}
    -- The old world's cable paths, fingerprints and addresses mean nothing in
    -- the next one; a snapshot under way is for a world that is gone.
    CS.list, CS.at, CS.ownerKey, CS.fp, CS.last, CS.scratch = {}, -100, {}, {}, {}, {}
    CS.pawnAddr, CS.sockSig, CS.sockTab, CS.version, CS.forceNext = nil, nil, nil, nil, false
    CS.stats = { full = 0, gated = 0, missed = 0, at = -100 }
    CS.set, CS.doubt, CS.flow = {}, false, nil
    NP.bodyIdx, NP.bodyAt, NP.snap = {}, -100, nil
    NP.HOLD.boat, NP.HOLD.untilT = {}, 0
    M.unsaved = {}
    resetModuleStates()
    FLOW.forced, FLOW.last, FLOW.miss = {}, -100, {}
    FLOW.sentStr, FLOW.sentAt, FLOW.parts, FLOW.top = nil, -100, {}, {}
    NP.REG.reset()
    NP.chargeTo, NP.farTo = {}, {}
    NP.keptReal, NP.present = {}, {}
    NP.wish, NP.wishing, NP.wishFrom, NP.wishKept, NP.wishReg = {}, nil, nil, {}, false
    CS.stableSet, CS.stableAt = nil, nil
end


-- How every game names a thing and a socket on it, for placed.lua (mounted
-- cables plug into the same sockets, the boat's own ones too): the key of a
-- thing (keyOf), the thing of a key here (resolve), and "<key>#<socket name>".
M.keyOf = function(actor) return keyOf(actor) end
M.resolveKey = function(key) return resolve(key) end
M.findSocket = function(sockKey) return findSocket(sockKey) end
function M.socketKeyOf(sock)
    local owner = sock:GetOwner()
    if not (owner and owner:IsValid()) then return nil end
    return keyOf(owner) .. "#" .. sock:GetFName():ToString()
end

return M
