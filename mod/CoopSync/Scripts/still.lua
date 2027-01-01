-- Physics off for a piece the mod moves itself, with its body coming along.
--
-- Loose loot with joints (BP_DynamicSkeletalMeshActor_C: dead robots, rags,
-- some rubbish) is a skeletal mesh, and its physics is a body per bone. The
-- game sets KinematicBonesUpdateType to SkipAllBones on it: with physics off,
-- moving the actor moves the picture and leaves the bodies where they are.
-- For the game that is right, it moves such a piece with physics on only. The
-- mod turns physics off to place what another player carries, and the body
-- stayed where he had picked it up: a robot lay on the deck for all to see,
-- its body 59 m away, no trace of 225 through the picture met it, and it could
-- not be aimed at, taken apart or grabbed (report 20261221-233927, measured in
-- the running game; by the look of it also the robot "frozen as an empty
-- shell" of 2026-12-08, which physics turned on did not help).
--
-- SkipSimulatingBones, the engine's default, moves the bodies along while
-- physics is off and leaves them alone while it is on. It is not set back:
-- the piece may be fastened to a boat next, which has to carry the bodies too.
local alive = require("alive")
local M = {}

M.SKIP_SIMULATING, M.SKIP_ALL = 0, 1   -- EKinematicBonesUpdateToPhysics

-- What sits inside the piece (the seed in a human pod: the game's tag NoGrab, no
-- collision) is welded into its body, with physics of its own switched on. Whenever the
-- engine makes the pod's body anew (its collision switched off or to query only) that
-- weld is gone, and it is not made again for a body without collision. The seed then
-- fell for itself, still fastened to the pod: two pods on the boat were empty at the
-- host, their seeds 241 km down and 200 km away (user 2027-01-01, read in the running
-- game). Without physics of its own it stays where it is fastened.
M.INSIDE = "NoGrab"
function M.inside(root)
    local list = {}
    root:GetOwner():GetAttachedActors(list, true, true)
    for _, e in ipairs(list) do
        local a = e.get and e:get() or e
        if alive.of(a) and a:ActorHasTag(FName(M.INSIDE)) and alive.of(a.RootComponent) then a.RootComponent:SetSimulatePhysics(false) end
    end
end

-- Physics off for root; its bodies follow it from its next move on.
function M.off(root)
    -- Other components have no such property; what is read then is no number.
    if root.KinematicBonesUpdateType == M.SKIP_ALL then root.KinematicBonesUpdateType = M.SKIP_SIMULATING end
    pcall(M.inside, root)
    root:SetSimulatePhysics(false)
end

-- How far the body of a piece with joints is from where it is seen, in cm, for
-- the log (its own size, up to a metre, is normal); nil for any other piece.
function M.apart(root)
    if type(root.KinematicBonesUpdateType) ~= "number" then return nil end
    local l, c = root:K2_GetComponentLocation(), root:GetCenterOfMass(FName("None"))
    return math.sqrt((l.X - c.X) ^ 2 + (l.Y - c.Y) ^ 2 + (l.Z - c.Z) ^ 2)
end

return M
