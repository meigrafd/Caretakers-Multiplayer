-- A copy of another player's drop stays as the mod set it: falling, or held
-- on the boat.
--
-- A drop of several pieces is spawned as one and filled up (drops.lua). The
-- game then builds the pile's mesh anew, a moment later, and with it sets the
-- piece back to how it was spawned: no physics, full collision, fastened to
-- nothing. So the recycler's output hung at the top of the belt in the host's
-- game, or on the boat stood still in the world while the boat moved on, until
-- the sweep for frozen pieces found it 10-20 s later (user 2026-12-15; in 18
-- logs nearly every pile hung, 2 of about 50 single pieces did).
--
-- Each copy is looked at every tick for SECONDS after it was set. In the logs
-- the piece was back without physics before the first of the three pushes out
-- of the outlet (drops.nudgeOutput, the last 2.5 s after the fall began) and
-- nothing changed it after the third.
local M = {}

local alive = require("alive")
local log = require("log")
local native = require("native")
M.SECONDS = 3

local list = {}             -- actor address -> { actor, boat (refs), id, want, t, untilT, n }
local now, props

function M.init(nowFn, propsModule) now, props = nowFn, propsModule end

-- An object kept over ticks: the DLL's handle, which answers nil once it is
-- gone (a held reference to a destroyed one has crashed the game), or without
-- the DLL its path.
function M.ref(o)
    if not alive.of(o) then return nil end
    local h = native.keep(o)
    return h and { h = h } or { path = o:GetFullName():match("%S+%s+(%S+)") }
end
function M.deref(r)
    if not r then return nil end
    local o
    if r.h then o = native.get(r.h) else o = StaticFindObject(r.path) end
    return alive.of(o) and o or nil
end
function M.drop(r) if r and r.h then native.release(r.h) r.h = nil end end

local function forget(addr)
    local e = list[addr]
    list[addr] = nil
    if e then M.drop(e.actor) M.drop(e.boat) end
end

-- want: "fall" (physics on; with a boat, at her speed) or "hold" (fastened to
-- boat, query only). A new word about the same piece replaces the old one.
function M.set(comp, id, want, boat)
    local owner = alive.of(comp) and comp:GetOwner()
    if not alive.of(owner) then return end
    local addr = owner:GetAddress()
    forget(addr)
    list[addr] = { actor = M.ref(owner), id = id, want = want, boat = M.ref(boat), t = now(), untilT = now() + M.SECONDS, n = 0 }
end

-- The mesh built anew takes the speed as well: still in the air, the piece stood in
-- the world while the deck sailed on, 1.5 m at 11 km/h (rig 2027-01-02). Looked at
-- until it can have come down (AIR seconds from a hand's height).
M.AIR, M.STILL, M.MOVING = 0.5, 10, 50      -- cm/s: the piece stands, the boat sails
local function atHerSpeed(e, root)
    local boat = now() - e.t < M.AIR and M.deref(e.boat)
    if not boat then return end
    local b, v = boat:GetVelocity(), root:GetPhysicsLinearVelocity(FName("None"))
    if b.X ^ 2 + b.Y ^ 2 < M.MOVING ^ 2 or v.X ^ 2 + v.Y ^ 2 > M.STILL ^ 2 then return end
    root:SetPhysicsLinearVelocity({ X = b.X, Y = b.Y, Z = v.Z }, false, FName("None"))
end

-- True while the piece is still to be looked at.
local function look(addr, e, inHand)
    if now() > e.untilT then return false end
    local owner = M.deref(e.actor)
    if not owner or owner:IsActorBeingDestroyed() then return false end
    -- In a hand, or following another player's stream: theirs to set.
    if inHand == addr or props.remoteOf(e.id) then return false end
    -- The pile's new mesh may be another root.
    local root = owner.RootComponent
    if not alive.of(root) then return true end
    local fastened = alive.of(root:GetAttachParent())
    if e.want == "fall" then
        if root:IsSimulatingPhysics(FName("None")) then atHerSpeed(e, root) return true end
        -- Welded where it came to rest, by the game or the mod: done.
        if fastened then return false end
        props.unfasten(root)
        root:SetSimulatePhysics(true)
        atHerSpeed(e, root)
        root:WakeAllRigidBodies()
    else
        if fastened then return true end
        local boat = M.deref(e.boat)
        if not (boat and props.holdOnBoat(root, boat)) then return false end
    end
    e.n = e.n + 1
    if log.debugOn then log.debug("copy %s had lost its state, set again: %s (%d)", tostring(e.id), e.want, e.n) end
    return true
end

function M.tick()
    if next(list) == nil then return end
    local inHand = props.grabbedOwnerAddr()
    for addr, e in pairs(list) do
        local ok, more = pcall(look, addr, e, inHand)
        if not ok then log.debug("copy %s: %s", tostring(e.id), tostring(more)) end
        if not (ok and more) then forget(addr) end
    end
end

function M.reset() for addr in pairs(list) do forget(addr) end end
M.count = function() local n = 0 for _ in pairs(list) do n = n + 1 end return n end      -- tests

return M
