-- Death in multiplayer: nothing is reloaded. The death screen's own buttons
-- (continue from last save, load game) are swapped for "respawn on the boat"
-- and "respawn at your friend" (one button per other player when there are
-- several), and the dead character is brought back.
--
-- Dying turns the character into a ragdoll: the mesh simulates physics and the
-- capsule gets NoCollision with every channel ignored. Restoring only the
-- profile name leaves the channels ignored and the character falls through
-- floors, so the capsule's per-channel responses are captured while alive.
-- SurvivalComponent:Reset() destroys the pawn and crashes the game; the
-- attributes are set one by one instead.
local M = {}
local T = require("text")
local native = require("native")
local net = require("net")
local log = require("log")

local SURV = "/Script/Voyage.VoyageSurvivalComponent"
local BTN_CLASS = "/Game/UI/Focusable/BP_FocusableButton.BP_FocusableButton_C"
local WBL = "/Script/UMG.Default__WidgetBlueprintLibrary"
local VISIBLE, COLLAPSED = 0, 1
local A = { Oxygen = 4, Radiation = 5, Fever = 6, Hypothermia = 7, Health = 8, Stamina = 9, Nutrition = 2, Hydration = 3 }
local ELECTRICITY = 0
local RESPAWN_SHARE = 0.10

local localPC, puppetFn
local alive              -- captured body state of the living pawn
local aliveFor           -- address of the pawn it belongs to
local startPos           -- where the player stood when the world loaded
local dead = false
local buttons = {}       -- address -> action: "boat", "friend" or "friend:<slot>"
local hoverWas
local pending
local hudAddr            -- the death screen we changed
local builtFor           -- which players the buttons were made for (friendsKey)

local function pawn()
    local p = localPC().Pawn
    if p and p:IsValid() then return p end
end

local function survival(p)
    local s = p:GetComponentByClass(StaticFindObject(SURV))
    if s and s:IsValid() then return s end
end

local function vec(v) return { X = v.X, Y = v.Y, Z = v.Z } end

-- In singleplayer death reloads the save, so the game never lets go of what the
-- player holds; here a cable held at death stayed in the hand after the respawn
-- (user 2026-11-26). Cables, crates and levers are all held by the grab component.
local function letGo(p, when)
    local ok, res = pcall(function()
        local g = p:GetComponentByClass(StaticFindObject("/Script/Voyage.PhysicsGrabComponent"))
        if not (g and g:IsValid() and g:IsGrabbing()) then return nil end
        return g:GrabRelease()
    end)
    if ok and res ~= nil then log.debug("death: dropped what was held (%s): %s", when, tostring(res)) end
end

-- The body is only taken as "alive" when it is a walking character: no
-- ragdoll, its capsule colliding, not sitting in a seat or a vehicle, moving
-- as walking, falling or swimming. After deaths while sailing the revived
-- character had its capsule without collision (profile Custom, collision 0,
-- read live 2026-12-15): it fell through the deck, could not swim and fell
-- out of the world; the 22:05 revive the same day was fine. The state the
-- revive puts back was taken once per character at the first look, whatever
-- the character was doing then. nil when normal, else why not.
function M.notNormal(p)
    if p.Mesh:IsSimulatingPhysics(FName("None")) then return "ragdoll" end
    local ce = p.CapsuleComponent:GetCollisionEnabled()
    if ce == 0 then return "capsule without collision" end
    local parent = p:GetAttachParentActor()
    if parent and parent:IsValid() then return "attached to " .. parent:GetClass():GetFName():ToString() end
    local mode = p.CharacterMovement.MovementMode
    if not (mode == 1 or mode == 2 or mode == 3 or mode == 4) then return "movement mode " .. tostring(mode) end
    return nil
end

-- One line on the body's collision, for the log.
function M.bodyLine(p)
    local cap, mesh = p.CapsuleComponent, p.Mesh
    local tags = {}
    pcall(function() p.Tags:ForEach(function(_, v) tags[#tags + 1] = v:get():ToString() end) end)
    return string.format("capsule %d (%s), mesh %s (%s), movement %s, tags %s",
        cap:GetCollisionEnabled(), cap:GetCollisionProfileName():ToString(),
        mesh:IsSimulatingPhysics(FName("None")) and "ragdoll" or "animated", mesh:GetCollisionProfileName():ToString(),
        tostring(p.CharacterMovement.MovementMode), table.concat(tags, ","))
end

local function capture(p)
    local cap, mesh = p.CapsuleComponent, p.Mesh
    local s = {
        capEnabled = cap:GetCollisionEnabled(),
        capProfile = cap:GetCollisionProfileName():ToString(),
        capResp = {},
        meshProfile = mesh:GetCollisionProfileName():ToString(),
        meshLoc = vec(mesh.RelativeLocation),
    }
    local r = mesh.RelativeRotation
    s.meshRot = Rot(RotP(r), r.Yaw, r.Roll)
    for ch = 0, 31 do s.capResp[ch] = cap:GetCollisionResponseToChannel(ch) end
    pcall(function()
        local cyl = p.CollisionCylinderPhysical
        local c = { enabled = cyl:GetCollisionEnabled(), profile = cyl:GetCollisionProfileName():ToString(), resp = {} }
        for ch = 0, 31 do c.resp[ch] = cyl:GetCollisionResponseToChannel(ch) end
        s.cyl = c
    end)
    pcall(function() s.postEnabled = p.PlayerPostProcess.bEnabled end)
    return s
end

-- The boat to respawn on: the game's main boat by its locator, else the boat
-- this player last stood on (spot.lua), else the nearest boat the mod knows.
-- The locator alone missed the barge a guest had sailed off with, and a
-- guest dying out there could only go back to the start or to the host, far
-- from the boat (user 2026-12-08).
local function knownBoat()
    local okB, boatMod = pcall(require, "boat")
    if not okB then return nil end
    local key = package.loaded.spot and package.loaded.spot.lastBoat
    local b = key and boatMod.find(key)
    if b then return b end
    local p = pawn()
    local at = p and p:K2_GetActorLocation()
    local best, bestD
    for _, c in pairs(boatMod.list()) do
        local okL, v = pcall(function() return c:K2_GetActorLocation() end)
        if okL then
            local d = at and ((v.X - at.X) ^ 2 + (v.Y - at.Y) ^ 2) or 0
            if not bestD or d < bestD then best, bestD = c, d end
        end
    end
    return best
end

local function mainBoat()
    local ok, locs = pcall(native.all, "VoyageLocatorComponent", 0x10)
    for _, l in ipairs((ok and locs) or {}) do
        local okO, o = pcall(function()
            if l.properties.Name:ToString() ~= "Mainboat" then return nil end
            local o = l:GetOwner()
            if not (o and o:IsValid()) then return nil end
            -- The level also holds an empty placeholder barge at the world
            -- origin; reviving "on the boat" put the guest there (2026-11-15).
            local v = o:K2_GetActorLocation()
            if math.abs(v.X) < 100 and math.abs(v.Y) < 100 then return nil end
            return o
        end)
        if okO and o then return o end
    end
end

local function boat()
    local b = mainBoat()
    if b then return b end
    local ok, k = pcall(knownBoat)
    if ok then return k end
end

-- Where the boat lies by the others' word while it is not loaded here. It
-- sailed on with them while the player lay dead, and "on the boat" put the
-- player where the world had once loaded, far astern (test rig 2027-01-02).
local function farBoat()
    local m = package.loaded.resync
    return m and m.farBoat(package.loaded.spot and package.loaded.spot.lastBoat)
end

-- The backup station (the game's save point) nearest to where the player
-- died, within the respawn range of the host settings (M.range; until
-- 2026-12-09 the zone range, split off at the user's wish), and the place in front of it: STATION_FRONT in
-- the station's own frame, where a player stands to use it (measured at
-- the Lazarus complex, 2026-12-08). A guest who stayed behind while another
-- sailed the boat away had only the boat, the start or a far friend to go
-- back to (user 2026-12-08).
M.STATION_CLASS = "BP_Module_Checkpoint_C"
M.STATION_FRONT = { X = 0, Y = 250, Z = 110 }
-- The host's respawn range in cm; 300 m until the host's settings came.
function M.range()
    local ok, m = pcall(function() return require("hostset").get("respawn") end)
    return ((ok and tonumber(m)) or 300) * 100
end
-- A station on a boat is not one: the boat has its own button, and in a new
-- world the barge's station was taken before the player had ever been
-- aboard (user 2026-12-09). The game marks no station as reached: all are
-- on and ready from the start (read live 2026-12-09).
local function onBoat(s)
    if s:GetFullName():find("/Boats/", 1, true) then return true end
    local ok, par = pcall(function() return s:GetAttachParentActor() end)
    return ok and par ~= nil and par:IsValid()
end

-- report: each station's distance to the debug log (once per death screen),
-- to check which one was taken.
function M.station(report)
    local p = pawn()
    if not p then return nil end
    local at = p:K2_GetActorLocation()
    local ok, all = pcall(FindAllOf, M.STATION_CLASS)
    local best, bestD = nil, M.range() ^ 2
    local seen = {}
    for _, s in ipairs((ok and all) or {}) do
        local okL, v, boat = pcall(function()
            if not s:IsValid() or s:GetFullName():find("Default__", 1, true) then return nil end
            return s:K2_GetActorLocation(), onBoat(s)
        end)
        if okL and v then
            local d = (v.X - at.X) ^ 2 + (v.Y - at.Y) ^ 2 + (v.Z - at.Z) ^ 2
            if report then seen[#seen + 1] = string.format("%d m%s", math.floor(math.sqrt(d) / 100), boat and " (boat)" or "") end
            if not boat and d <= bestD then best, bestD = s, d end
        end
    end
    if report then
        log.debug("death: backup stations %s, limit %d m, taken %s", #seen > 0 and table.concat(seen, ", ") or "-",
            M.range() // 100, best and string.format("%d m", math.floor(math.sqrt(bestD) / 100)) or "none")
    end
    if not best then return nil end
    local l = StaticFindObject("/Script/Engine.Default__KismetMathLibrary"):TransformLocation(best:GetTransform(), M.STATION_FRONT)
    return { X = l.X, Y = l.Y, Z = l.Z, yaw = best:K2_GetActorRotation().Yaw - 90 }
end

-- The other players standing in the world, in slot order: { id, actor, name }.
-- Without the player list (M.peers, set by main) the one puppet main's getter
-- gives, as before there were several.
local function friends()
    local list = {}
    if M.peers then
        M.peers.each(function(id, actor) list[#list + 1] = { id = id, actor = actor, name = M.peers.name(id) } end)
    elseif puppetFn then
        local d = puppetFn()
        if d and d:IsValid() then list[1] = { actor = d } end
    end
    return list
end

-- The host can turn the respawn at other players off (hostset friendspawn,
-- user 2026-12-20): then the death screen offers the boat and a backup
-- station only. Without the setting (a test without hostset) it is on.
local function atFriends()
    local ok, on = pcall(function() return require("hostset").get("friendspawn") end)
    return not ok or on ~= false
end
-- The players the death screen has a button for.
local function offered()
    return atFriends() and friends() or {}
end

-- Slots are handed on to the next player to join, so the name is part of it.
local function friendsKey(list)
    local parts = {}
    for _, f in ipairs(list) do parts[#parts + 1] = tostring(f.id) .. "=" .. tostring(f.name) end
    return table.concat(parts, "|")
end

-- The puppet an action means, looked up when the respawn happens: the player
-- may have left since the button was made. "friend" alone is the nearest one.
local function friendFor(where, p)
    local id = tonumber(where:match("^friend:(%d+)$"))
    if id then return M.peers and M.peers.puppet(id) or nil end
    if M.peers then return (M.peers.nearest(p:K2_GetActorLocation())) end
    local d = puppetFn and puppetFn()
    if d and d:IsValid() then return d end
end

local function step(label, fn)
    local ok, err = pcall(fn)
    if not ok then log.error("death: %s failed: %s", label, tostring(err)) end
end

local function setAttr(s, t, fn)
    local o = {}
    if not (s:HasAttribute(t) and s:GetAttributeMaxValue(t, o)) then return end
    local mx = o.OutValue
    local mn = (function() local m = {} s:GetAttributeMinValue(t, m) return m.OutValue end)()
    local cur = (function() local c = {} s:GetAttributeValue(t, c) return c.OutValue end)()
    local v = fn(cur, mn, mx)
    if v then s:SetAttributeValue(t, v, true) end
end

-- Takes the tag "NotPersistent" off the actor's Tags (TArray<FName>).
-- Returns whether it was there.
function M.unNotPersistent(p)
    local keep, had = {}, false
    p.Tags:ForEach(function(_, v)
        local name = v:get():ToString()
        if name == "NotPersistent" then had = true else keep[#keep + 1] = name end
    end)
    if not had then return false end
    p.Tags:Empty()
    for i, name in ipairs(keep) do p.Tags[i] = FName(name) end
    log("death: the character was tagged NotPersistent, tag removed (saved again)")
    return true
end

-- The living body's collision and mesh as taken (capture), put back.
function M.restoreBody(p, b)
    local cap, mesh = p.CapsuleComponent, p.Mesh
    step("physics", function() mesh:SetSimulatePhysics(false) end)
    step("attached", function() mesh:K2_AttachToComponent(p.MeshSmoother, FName("None"), 0, 0, 0, true) end)
    step("meshplats", function() mesh:K2_SetRelativeLocationAndRotation(b.meshLoc, b.meshRot, false, {}, false) end)
    step("meshprofil", function() mesh:SetCollisionProfileName(FName(b.meshProfile), true) end)
    step("kapselprofil", function() cap:SetCollisionProfileName(FName(b.capProfile), true) end)
    step("capsule", function() cap:SetCollisionEnabled(b.capEnabled) end)
    step("kapselsvar", function() for ch = 0, 31 do cap:SetCollisionResponseToChannel(ch, b.capResp[ch]) end end)
    -- Ladders use the second cylinder; after a death it stayed as the ragdoll
    -- left it and ladders no longer worked.
    if b.cyl then
        local cyl = p.CollisionCylinderPhysical
        step("cylinderprofil", function() cyl:SetCollisionProfileName(FName(b.cyl.profile), true) end)
        step("cylinder", function() cyl:SetCollisionEnabled(b.cyl.enabled) end)
        step("cylindersvar", function() for ch = 0, 31 do cyl:SetCollisionResponseToChannel(ch, b.cyl.resp[ch]) end end)
    end
    -- Death turns on the damage glitch post process (the red around the
    -- screen); a living player has it off.
    if b.postEnabled ~= nil then step("efterbehandling", function() p.PlayerPostProcess.bEnabled = b.postEnabled end) end
end

local function revive(p)
    local s = survival(p)
    if s then
        step("bIsDead", function() s.bIsDead = false end)
        step("host", function()
            local full = function(_, _, mx) return mx end
            local none = function(_, mn) return mn end
            setAttr(s, A.Health, function(_, mn, mx) return mn + (mx - mn) * RESPAWN_SHARE end)
            setAttr(s, A.Oxygen, full)
            setAttr(s, A.Stamina, full)
            setAttr(s, A.Radiation, none)
            setAttr(s, A.Fever, none)
            setAttr(s, A.Hypothermia, none)
            local atLeast = function(cur, mn, mx) local f = mn + (mx - mn) * 0.25 if cur < f then return f end end
            setAttr(s, A.Nutrition, atLeast)
            setAttr(s, A.Hydration, atLeast)
        end)
    end
    step("battery", function()
        local pm = p.PlayerModuleComponent
        local want = pm:GetMaxResourceAmount(ELECTRICITY) * RESPAWN_SHARE
        local cur = pm:GetResourceAmount(ELECTRICITY)
        if cur < want and pm:AddResource(ELECTRICITY, want - cur) <= 0 then
            pm:ForceAddResource(ELECTRICITY, want - cur)
        end
        log.debug("death: battery %.0f -> %.0f, module state %s", cur, pm:GetResourceAmount(ELECTRICITY), tostring(pm.ModuleState))
    end)
    -- Death adds warnings (red pulsing screen edge) that the revive leaves;
    -- the game adds them again if they still apply.
    step("varningar", function()
        for w = 1, 5 do
            if p:HasCharacterWarning(w) then p:RemoveCharacterWarning(w) end
        end
    end)
    -- The game's own undo: death runs SetRagdoll(true), which also changes the
    -- second collision cylinder ladders use, and plays the Audio_Death_Filter
    -- timeline, a low-pass that leaves footsteps, monsters and tools silent.
    step("ragdoll", function() p:SetRagdoll(false) end)
    step("alive", function() p:OnAliveChangedDelegate_Event(p, true) end)
    -- Death tags the character "NotPersistent" (the persistent subsystem's
    -- SetActorNonPersistent: the game only offers loading a save after it).
    -- Left on, no save after the revive held the player character at all, and
    -- the next load gave a new, empty one (user 2026-12-14, saves dumped:
    -- the character in the save before the death, in none after; tag seen on
    -- the revived pawn).
    step("persistent", function() M.unNotPersistent(p) end)
    step("ljudfilter", function()
        p.Audio_Death_Filter:Stop()
        p.Audio_Death_Filter:SetPlaybackPosition(0, true, true)
        p.Audio_DeathFilter_Type:SetFilterCutoffFrequency(20000)
    end)
    local b = alive
    if not b then log.error("death: no normal body state taken before the death, the collision stays as the death left it") return end
    M.restoreBody(p, b)
    -- Death turns off the character's own tick, where ladder climbing runs.
    step("tick", function() p:SetActorTickEnabled(true) end)
    step("movement", function() p.CharacterMovement:Activate(false) p.CharacterMovement:SetMovementMode(1, 0) end)
    local pc = localPC()
    step("camera", function()
        local r = pc:GetControlRotation()
        pc:SetControlRotation(Rot(0, r.Yaw, 0))
    end)
    step("mouse", function() pc.bShowMouseCursor = false end)
    step("styrning", function() StaticFindObject(WBL):SetInputMode_GameOnly(pc, false) end)
end

-- The death screen of this death: the one we already changed, or one whose
-- own buttons are showing (an earlier death's screen may still exist).
local function deathHud()
    local ok, ws = pcall(FindAllOf, "BP_VoyageDeathHud_C")
    for _, w in ipairs((ok and ws) or {}) do
        if w:IsValid() and not w:GetFullName():find("Default__") then
            if hudAddr then
                if w:GetAddress() == hudAddr then return w end
            else
                local okL, v = pcall(function() return w.LoadGame:IsVisible() end)
                if okL and v then return w end
            end
        end
    end
end

-- For the chat (chat.lua): its line closes when the death screen comes.
function M.screenOpen() return deathHud() ~= nil end

-- Revived on a cold land place the player froze to death again within seconds. The
-- body's temperature set once goes back to the surroundings', so it is held for
-- SECONDS. Found by Bemno (upstream 2026-12-12).
M.WARM = { SECONDS = 300, EVERY = 250, TEMPERATURE = 1, BODY = 37 }
function M.holdWarm()
    local W = M.WARM
    if not W.untilT then return end
    if os.clock() >= W.untilT then
        W.untilT = nil
        log.debug("death: the warmth after the respawn is over")
        return
    end
    local p = pawn()
    local s = p and survival(p)
    if not s or s:IsDead() then return end
    setAttr(s, W.TEMPERATURE, function(cur) if cur < W.BODY then return W.BODY end end)
    setAttr(s, A.Hypothermia, function(cur, mn) if cur > mn then return mn end end)
end
function M.keepWarm()
    M.WARM.untilT = os.clock() + M.WARM.SECONDS
    if M.WARM.loop then return end
    M.WARM.loop = true
    LoopInGameThreadWithDelay(M.WARM.EVERY, function() pcall(M.holdWarm) end)
end

local function respawn(where)
    local p = pawn()
    if not p then return end
    local dest
    if where:sub(1, 6) == "friend" and not atFriends() then
        -- Turned off while the death screen was open, or asked for by name.
        log("death: the host has turned the respawn at players off (%s), boat instead", where)
        where = "boat"
    end
    if where:sub(1, 6) == "friend" then
        local d = friendFor(where, p)
        if d then
            local v = d:K2_GetActorLocation()
            -- With several players two may respawn at the same friend: each
            -- lands on its own side of it (by own slot). With one other player
            -- the place is the one it always was.
            local ang = 0
            if M.peers and M.peers.count() > 1 then ang = ((net.me or 1) - 1) * math.pi / 4 end
            dest = { X = v.X + 80 * math.cos(ang), Y = v.Y + 80 * math.sin(ang), Z = v.Z + 120 }
        else
            -- The friend left while the death screen was open: revived at the
            -- place of death the player could die again at once.
            log("death: companion (%s) no longer exists, boat instead", where)
            where = "boat"
        end
    end
    local yaw
    if where == "station" then
        local okS, s = pcall(M.station)
        if okS and s then
            dest, yaw = s, s.yaw
        else
            log("death: no backup station within %d m, the boat instead", M.range() // 100)
            where = "boat"
        end
    end
    if where == "boat" then
        local b = boat()
        if b then
            local v = b:K2_GetActorLocation()
            dest = { X = v.X, Y = v.Y, Z = v.Z + 400 }
        else
            dest = farBoat()
            dest = dest and { X = dest.X, Y = dest.Y, Z = dest.Z + 400 } or startPos
        end
    end
    local hud = deathHud()
    if hud then step("hud", function() hud:RequestOverlayRemoval() end) end
    revive(p)
    M.keepWarm()
    if dest then
        step("move", function()
            local at, rot = { X = dest.X, Y = dest.Y, Z = dest.Z }, Rot(0, yaw or p:K2_GetActorRotation().Yaw, 0)
            -- Refused where something stands (the Surface Runner is higher than
            -- the 4 m): the game looks for the nearest free place itself.
            if p:K2_TeleportTo(at, rot) == false then p:SafeTeleport(at, rot, at, nil) end
        end)
    end
    dead, buttons, hoverWas, hudAddr = false, {}, nil, nil
    if alive then M.watch = { from = os.clock(), fixes = 0, fixedAt = -100 } end
    local okL, line = pcall(M.bodyLine, p)
    log.debug("death: body after the revive: %s", okL and line or tostring(line))
    log("death: respawned (%s) at %s", where,
        dest and string.format("%.0f %.0f %.0f", dest.X, dest.Y, dest.Z) or "same place")
    if dest and package.loaded.resync then step("far boat", function() package.loaded.resync.revivedAt(dest) end) end
end

local function copyLook(from, to) require("menu").copyLook(from, to) end

local function copySlot(from, slot)
    if not (slot and slot:IsValid()) then return end
    local src = from.Slot
    pcall(function() slot:SetPadding(src.Padding) end)
    pcall(function() slot:SetHorizontalAlignment(src.HorizontalAlignment) end)
    pcall(function() slot:SetVerticalAlignment(src.VerticalAlignment) end)
    pcall(function() slot:SetSize(src.Size) end)
end

local function addButtons(hud)
    local panel = hud.LoadGame:GetParent()
    hud.LoadGame:SetVisibility(COLLAPSED)
    pcall(function() hud.ContinueFromLast:SetVisibility(COLLAPSED) end)
    local cls, wbl, pc = StaticFindObject(BTN_CLASS), StaticFindObject(WBL), localPC()
    local list = {}
    local okS, st = pcall(M.station, true)
    if okS and st then list[#list + 1] = { T("respawn_station"), "station" } end
    list[#list + 1] = { (boat() or farBoat()) and T("respawn_boat") or T("respawn_start"), "boat" }
    local fr = offered()
    builtFor = friendsKey(fr)
    -- One button per other player, in slot order. With one other player it is
    -- the plain "at your friend" as before; with several each carries the name.
    for _, f in ipairs(fr) do
        if #fr == 1 then
            list[#list + 1] = { T("respawn_friend"), f.id and ("friend:" .. f.id) or "friend" }
        else
            list[#list + 1] = { T("respawn_friend") .. " (" .. (f.name or ("Player " .. tostring(f.id))) .. ")", "friend:" .. f.id }
        end
    end
    for _, x in ipairs(list) do
        local btn = wbl:Create(hud, cls, pc)
        if btn and btn:IsValid() then
            copyLook(hud.LoadGame, btn)
            copySlot(hud.LoadGame, panel:AddChild(btn))
            btn:SetText(FText(x[1]), 0)
            btn:SetVisibility(VISIBLE)
            buttons[btn:GetAddress()] = x[2]
        end
    end
    hudAddr = hud:GetAddress()
    log.debug("death: death screen buttons replaced (%d choices)", #list)
end

local function pollHover(hud)
    local hovered
    local okC, arr = pcall(function() return hud.LoadGame:GetParent():GetAllChildren() end)
    for _, c in ipairs((okC and arr) or {}) do
        local okW, w = pcall(function() return c:get() end)
        w = okW and w or c
        if w and w:IsValid() and buttons[w:GetAddress()] and w:IsHovered() then hovered = w:GetAddress() end
    end
    hoverWas = hovered
end

-- coopnet reports the left mouse button straight from Windows; the game
-- swallows clicks on added buttons.
function M.mouse(msg)
    if dead and msg[3] == "1" and hoverWas and buttons[hoverWas] then pending = buttons[hoverWas] end
end

-- Test bench: pick an option as if its button had been clicked: "boat",
-- "friend" (the nearest player) or "friend:<slot>".
-- A respawn at a friend riding an elevator waits until the ride is over and
-- the elevator's height agrees between the games, at most LIFT.WAIT s (user
-- 2026-12-12, report 20261212-212432): the friend rode down, in this game the
-- elevator had not moved and stayed at the top, the player was put into the
-- empty shaft at the friend's height, and when the friend's stop came the
-- elevator here was put down onto the player, who stuck in its floor.
-- Waited for: the friend going up or down faster than CLIMB cm/s (a ride
-- seen from here, whatever this game's elevator does), or an elevator here
-- near the friend that moved or was put somewhere (doors.liftBusyNear), each
-- until SETTLE s after.
local LIFT = { RADIUS = 1500, SETTLE = 2, WAIT = 20, CLIMB = 60, since = nil, logged = false }
M.LIFT = LIFT
function M.choose(where)
    if not dead then return end
    pending, LIFT.since, LIFT.logged = tostring(where), os.clock(), false
    LIFT.z, LIFT.zAt, LIFT.climbAt = nil, nil, nil
end

-- The elevator a pending respawn at a friend waits for, or nil.
local function liftWait(where, p)
    if where:sub(1, 6) ~= "friend" or not atFriends() or not LIFT.since or os.clock() - LIFT.since >= LIFT.WAIT then return nil end
    local doors = package.loaded.doors
    if not (doors and doors.liftBusyNear) then return nil end
    local d = friendFor(where, p)
    if not (d and d:IsValid()) then return nil end
    local l, t = d:K2_GetActorLocation(), os.clock()
    local first = LIFT.z == nil
    if LIFT.z and t > LIFT.zAt and math.abs(l.Z - LIFT.z) / (t - LIFT.zAt) > LIFT.CLIMB then LIFT.climbAt = t end
    LIFT.z, LIFT.zAt = l.Z, t
    if LIFT.climbAt and t - LIFT.climbAt < LIFT.SETTLE then return "(the friend rides)" end
    -- The first look gives no speed yet: one tick later.
    if first then return "(looking)" end
    return doors.liftBusyNear(l, LIFT.RADIUS, LIFT.SETTLE)
end

-- "Respawn" under Help (user 2026-12-11): a player stuck somewhere dies by
-- their own choice and gets the death screen with its respawn buttons. Health
-- goes to its minimum through the game's own setter, notified, so the game's
-- death follows as from any other cause. "ok", "dead" (already) or "fail".
function M.suicide()
    local p = pawn()
    local s = p and survival(p)
    if not s then return "fail" end
    if s:IsDead() then return "dead" end
    local ok, err = pcall(setAttr, s, A.Health, function(_, mn) return mn end)
    if not ok then
        log.error("death: chosen death failed: %s", tostring(err))
        return "fail"
    end
    log("death: the player chose to die (Help > Respawn)")
    return "ok"
end

-- After a revive the body is checked for WATCH.SECONDS: undone (capsule
-- collision not what was put back, or the mesh a ragdoll again) it is logged
-- with the tags and put back, at most WATCH.FIXES times, once a second. The
-- fall through the deck began within 6 s of the revive (23:57:05 -> 23:57:11,
-- 2026-12-14); 30 s also covers the game's own delayed death steps. Any undo is
-- logged, so a longer one shows in the report.
M.WATCH = { SECONDS = 30, FIXES = 5 }
function M.watchBody(p)
    local w = M.watch
    if not w then return end
    local t = os.clock()
    if t - w.from > M.WATCH.SECONDS then
        M.watch = nil
        local okL, line = pcall(M.bodyLine, p)
        log.debug("death: body %d s after the revive: %s", M.WATCH.SECONDS, okL and line or tostring(line))
        return
    end
    local b = alive
    if not b or t - w.fixedAt < 1 or w.fixes >= M.WATCH.FIXES then return end
    local ok, undone = pcall(function()
        if p.Mesh:IsSimulatingPhysics(FName("None")) then return "ragdoll again" end
        -- In a seat or a vehicle the game sets the capsule itself.
        local parent = p:GetAttachParentActor()
        if parent and parent:IsValid() then return nil end
        local mode = p.CharacterMovement.MovementMode
        if not (mode == 1 or mode == 2 or mode == 3 or mode == 4) then return nil end
        if p.CapsuleComponent:GetCollisionEnabled() ~= b.capEnabled then return "capsule collision changed" end
    end)
    if not (ok and undone) then return end
    w.fixes, w.fixedAt = w.fixes + 1, t
    local okL, line = pcall(M.bodyLine, p)
    log.warn("death: %.1f s after the revive the body was undone (%s): %s; put back (%d)", t - w.from, undone,
        okL and line or tostring(line), w.fixes)
    M.restoreBody(p, b)
end

function M.init(logFn, localPCFn, puppetFnArg)
    log, localPC, puppetFn = log.of(logFn), localPCFn, puppetFnArg
end

function M.reset()
    M.watch, M.notTakenWhy, M.WARM.untilT = nil, nil, nil
    alive, aliveFor, startPos, dead, buttons, hoverWas, pending, hudAddr = nil, nil, nil, false, {}, nil, nil, nil
    builtFor = nil
end

-- Runs while in the world.
function M.tick()
    local p = pawn()
    if not p then return end
    local s = survival(p)
    if not s then return end
    if not s:IsDead() then
        if dead then dead, buttons, hudAddr = false, {}, nil end
        local a = p:GetAddress()
        if aliveFor ~= a then
            local okN, why = pcall(M.notNormal, p)
            if okN and not why then
                alive, aliveFor = capture(p), a
                startPos = startPos or vec(p:K2_GetActorLocation())
                local okL, line = pcall(M.bodyLine, p)
                log.debug("death: living body taken: %s", okL and line or tostring(line))
            elseif M.notTakenWhy ~= tostring(why) then
                M.notTakenWhy = tostring(why)
                log.debug("death: living body not taken yet: %s", tostring(why))
            end
        end
        M.watchBody(p)
        return
    end
    if not dead then
        dead, buttons, pending, hudAddr = true, {}, nil, nil
        log("death: player died")
        letGo(p, "at death")
    end
    if pending then
        local okW, lift = pcall(liftWait, pending, p)
        if okW and lift then
            if not LIFT.logged then
                LIFT.logged = true
                log("death: respawn at %s waits for elevator %s to stop", pending, lift)
            end
            return
        end
        local where = pending
        pending, LIFT.since = nil, nil
        respawn(where)
        local q = pawn()
        if q then letGo(q, "after the resurrection") end
        return
    end
    local hud = deathHud()
    if not hud then return end
    -- A friend may show up (or leave) while the death screen is open, or the
    -- host may turn the respawn at players on or off: the buttons are made
    -- anew whenever the players offered are not the ones they were made for.
    if next(buttons) ~= nil and friendsKey(offered()) ~= builtFor then
        local okC, arr = pcall(function() return hud.LoadGame:GetParent():GetAllChildren() end)
        for _, c in ipairs((okC and arr) or {}) do
            local okW, w = pcall(function() return c:get() end)
            w = okW and w or c
            if w and w:IsValid() and buttons[w:GetAddress()] then w:RemoveFromParent() end
        end
        buttons = {}
    end
    if next(buttons) == nil then addButtons(hud) end
    pollHover(hud)
end

return M
