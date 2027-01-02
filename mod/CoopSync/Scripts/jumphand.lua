-- What the own player holds on a boat under way: just taken off it, and in a jump.
--
-- A thing taken off what it was fastened to, or out of a socket, stands still in the world for a
-- moment: an engine's cylinder pulled out at 50 km/h stayed 400 m behind. In its first moments in
-- the hand it gets the boat's speed, where it lacks it.
--
-- The game holds a loose thing with a spring to the place in front of the player and a brake
-- towards the player's speed, which it takes together from the character's own and that of the
-- body the character stands on. In a jump nothing is under the player: on a boat the character is
-- carried along by its place (boat.lua, carryAirborne), and the game knows of no speed of the
-- boat's. So the held thing was braked towards a standstill in the world: it hung up to 1.4 m
-- astern of the hand at 50 km/h, and one thrown to the bow in a jump came back at the thrower.
--
-- Any speed or force given to the thing against that brake pushes the player along instead (the
-- hand pulls at both). So in the air the thing is carried by its place, as the character is:
-- before the hand as it was on deck, turning with the view, not through walls; and it has the
-- character's own speed, with which the hand finds nothing to do. Let go of or thrown (then the
-- game has put the throw on top) it gets the boat's speed, once.
local M = {}
local alive = require("alive")
local native = require("native")

local CFG = {
    SLOW = 20,      -- cm/s: on a boat this slow nothing is done
    FRESH = 0.5,    -- s in the hand for which it is given the boat's speed where it lacks it
    NONE = 0.3,     -- it lacks it: slower in the world than this part of the boat's speed
    LATE = 0.05,    -- s: at most so much of the way it is put on by when it has left the hand
    GRAB = "/Script/Voyage.PhysicsGrabComponent",
    -- What the hand holds and does not carry: a cable's end (the cable holds it by its other one),
    -- a door, a lever, a vehicle.
    NOT = { "/Script/Voyage.ModulesConnectCable", "/Script/Voyage.VoyageDoorActor", "/Script/Voyage.VoyageModuleGenericSwitchActor",
        "/Script/Voyage.VoyageVehiclePawn" },
}
M.CFG = CFG

local localPC, now, boat, props
-- What is held: { k = hold, addr, key = the boat's, plain,
--   hand = { off, eye }: on deck, where it is as seen along the view from the eyes,
--   air = { own = the character's speed it was given, u = the boat's, t } while in a jump }
local S = nil
local grab = { pawn = nil, k = nil }
local FN

local function none() FN = FN or FName("None") return FN end
local function plus(a, b, k) k = k or 1 return { X = a.X + b.X * k, Y = a.Y + b.Y * k, Z = a.Z + b.Z * k } end

-- What the game's own hand holds; true after it: just let go of, and props.lua still waits that out.
local function inHand(pawn)
    local addr = pawn:GetAddress()
    local g = grab.pawn == addr and native.held(grab.k) or nil
    if not g then
        g = pawn:GetComponentByClass(StaticFindObject(CFG.GRAB))
        if not alive.of(g) then return nil end
        if grab.k then native.unhold(grab.k) end
        grab.pawn, grab.k = addr, native.hold(g)
    end
    local c = g.GrabbedComponent:Get()
    if alive.of(c) then return c, false end
    return props.letGoing(), true
end

-- The boat's speed where the player is; nil on one that lies still.
local function boatSpeed(b, l)
    local hull = boat.body(b)
    local u = hull and hull:GetPhysicsLinearVelocityAtPoint(l, none())
    if u and u.X * u.X + u.Y * u.Y + u.Z * u.Z > CFG.SLOW ^ 2 then return { X = u.X, Y = u.Y, Z = u.Z } end
end

-- A thing by itself (CFG.NOT), and none that has a body per bone.
local function plain(c)
    if S.plain == nil then
        local ok, yes = pcall(function()
            if type(c.KinematicBonesUpdateType) == "number" then return false end
            for _, path in ipairs(CFG.NOT) do
                local cls = StaticFindObject(path)
                if alive.of(cls) and c:GetOwner():IsA(cls) then return false end
            end
            return true
        end)
        S.plain = ok and yes == true
    end
    return S.plain
end

local function view()
    local pc = localPC()
    return pc:GetControlRotation(), pc.PlayerCameraManager:GetCameraLocation()
end

local function noteHand(pawn, c)
    local r, cam = view()
    local l, p = c:K2_GetComponentLocation(), pawn:K2_GetActorLocation()
    local off = props.kml():LessLess_VectorRotator({ X = l.X - cam.X, Y = l.Y - cam.Y, Z = l.Z - cam.Z }, r)
    S.hand = { off = { X = off.X, Y = off.Y, Z = off.Z }, eye = { X = cam.X - p.X, Y = cam.Y - p.Y, Z = cam.Z - p.Z } }
end

local function inAir(pawn, c, u, l, t)
    local h = S.hand
    if not h then return end
    local v = pawn.CharacterMovement.Velocity
    local own = { X = v.X, Y = v.Y, Z = v.Z }
    local to = props.kml():GreaterGreater_VectorRotator(h.off, (view()))
    c:K2_SetWorldLocation({ X = l.X + h.eye.X + to.X, Y = l.Y + h.eye.Y + to.Y, Z = l.Z + h.eye.Z + to.Z }, true, {}, true)
    c:SetPhysicsLinearVelocity(own, false, none())
    S.air = { own = own, u = u, t = t }
end

local function leaves(t)
    local A, c = S.air, native.held(S.k)
    S.air = nil
    if not alive.of(c) or not c:IsSimulatingPhysics(none()) or alive.of(c:GetAttachParent()) then return end
    local v = plus(c:GetPhysicsLinearVelocity(none()), A.u)
    c:K2_SetWorldLocation(plus(c:K2_GetComponentLocation(), v, math.min(math.max(t - A.t, 0), CFG.LATE)), true, {}, true)
    c:SetPhysicsLinearVelocity(v, false, none())
end

local function finish()
    if S then native.unhold(S.k) S = nil end
end

local function step(t)
    local key = boat.deckKey()
    local pawn = key and localPC().Pawn
    if not alive.of(pawn) then finish() return end
    local c, let = inHand(pawn)
    if S and S.air and (not c or let) then leaves(t) end
    if not c then finish() return end
    local addr = c:GetAddress()
    if S and (S.addr ~= addr or S.key ~= key) then finish() end
    if not S then S = { k = native.hold(c), addr = addr, key = key, since = t } end
    if let or not c:IsSimulatingPhysics(none()) or not plain(c) then S.air = nil return end
    -- Never on top of a speed it has: let go of by a player walking aft it is slower than the boat,
    -- and given the boat's speed once more it shot off to the bow.
    if t - S.since <= CFG.FRESH and not S.fresh then
        local b = boat.poseNow(key)
        local u = b and boatSpeed(b, pawn:K2_GetActorLocation())
        local v = c:GetPhysicsLinearVelocity(none())
        if u and v.X ^ 2 + v.Y ^ 2 + v.Z ^ 2 < CFG.NONE ^ 2 * (u.X ^ 2 + u.Y ^ 2 + u.Z ^ 2) then
            c:SetPhysicsLinearVelocity(u, false, none())
        elseif u then S.fresh = true end
    end
    if alive.of(pawn.BasedMovement.MovementBase) then
        -- On deck again: the speed the game's hand reckons with there.
        if S.air then c:SetPhysicsLinearVelocity(plus(S.air.own, S.air.u), false, none()) S.air = nil end
        noteHand(pawn, c)
        return
    end
    local b = boat.poseNow(key)
    local l = pawn:K2_GetActorLocation()
    local u = b and boatSpeed(b, l)
    if u then inAir(pawn, c, u, l, t) else S.air = nil end
end

-- Every frame, after the boats are in their places and the player with them.
function M.frame()
    local ok, err = pcall(step, now())
    if not ok then
        finish()
        require("faults").fold("jumphand", "held thing in a jump on a boat error", err)
    end
end

function M.air() return S and S.air end        -- tests

function M.reset()
    finish()
    if grab.k then native.unhold(grab.k) end
    grab.pawn, grab.k = nil, nil
end

function M.init(localPCFn, nowFn, boatModule, propsModule)
    localPC, now, boat, props = localPCFn, nowFn, boatModule, propsModule
end

return M
