-- What the forklift lifts (user 2026-12-15: a player on a pallet was lifted by
-- the driver, and stood still in the pallet in both games).
--
-- The game's fork pulls what is in its magnet box, with physics, in the
-- driver's game. Nothing told the others: a pallet put down was sent as resting
-- and from then on only lay there. Here the driver's game looks every LOOK s at
-- the loose pieces around the fork; one that moved is streamed like a piece let
-- go (props.load) for as long as it is near the fork, and rests by the usual
-- way afterwards. The copies keep a collision one can stand on (props.lua,
-- field 12 "2" of prop), so a player on the load goes up with it.
-- Pieces the truck shoves along the floor are streamed the same way: their
-- physics runs in the driver's game.
local alive = require("alive")
local log = require("log")
local M = {}

M.CLASS = "/Script/Voyage.VoyageVehicleForkliftPawn"
M.LOOK = 0.25
-- A resting piece trembles well under this.
M.MOVED = 2
-- The load stands on the fork, its cargo on the load: the magnet box's own size
-- and a crate's height more.
M.CARGO = 150
local TYPES = { 0, 1, 2, 3, 4, 5, 6 }
local at, seen = -100, {}

local function candidate(a, actor)
    if not alive.of(a) or a:GetAddress() == actor:GetAddress() then return nil end
    local root = a.RootComponent
    if not alive.of(root) or not root:IsSimulatingPhysics(FName("None")) then return nil end
    -- Fastened to a pallet it goes with the pallet.
    if alive.of(root:GetAttachParent()) then return nil end
    if not alive.of(a:GetComponentByClass(StaticFindObject("/Script/Voyage.VoyagePersistentActorComponent"))) then return nil end
    if alive.of(a:GetComponentByClass(StaticFindObject("/Script/Voyage.VoyageModuleComponent"))) then return nil end
    if a:IsA(StaticFindObject("/Script/Engine.Pawn")) then return nil end
    return root
end

-- actor: the forklift this game drives.
function M.look(actor, t, props)
    if t - at < M.LOOK then return end
    at = t
    local box = actor.ForkMagnetBox
    if not alive.of(box) then return end
    local c, e = box:K2_GetComponentLocation(), box:GetScaledBoxExtent()
    local r = math.sqrt(e.X * e.X + e.Y * e.Y + e.Z * e.Z) + M.CARGO
    local out = {}
    StaticFindObject("/Script/Engine.Default__KismetSystemLibrary"):SphereOverlapActors(actor, { X = c.X, Y = c.Y, Z = c.Z }, r,
        TYPES, StaticFindObject("/Script/Engine.Actor"), { actor }, out)
    local last = seen
    seen = {}
    for _, e1 in ipairs(out) do
        local ok, err = pcall(function()
            local a = e1.get and e1:get() or e1
            local root = candidate(a, actor)
            if not root then return end
            local addr, l = a:GetAddress(), root:K2_GetComponentLocation()
            local o = last[addr]
            local n = { X = l.X, Y = l.Y, Z = l.Z, on = o and o.on }
            seen[addr] = n
            if o and not n.on then
                n.on = (l.X - o.X) ^ 2 + (l.Y - o.Y) ^ 2 + (l.Z - o.Z) ^ 2 >= M.MOVED * M.MOVED
            end
            -- False: in someone's hand, or it cannot be sent.
            if n.on and not props.load(root, t) then n.on = false end
        end)
        if not ok then log.error("fork load: %s", tostring(err)) end
    end
end

function M.reset() at, seen = -100, {} end

return M
