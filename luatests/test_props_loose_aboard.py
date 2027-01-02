"""props.lua: what lies loose with physics on a boat is told by the game that moves her and
fastened in the others: a magazine slid off the gyro platform at both guests
(rig 2027-01-02)."""
from test_props_boat_reads import BOAT

LOOSE = BOAT + '''
NETSEND = function(kind, ...) sent[#sent + 1] = kind .. "|" .. table.concat({ ... }, "|") end
owner.GetAddress = function() return 8 end
owner.IsActorBeingDestroyed = function() return false end
owner.Tags = { ForEach = function() end }
AT = { X = 100, Y = 0, Z = 50 }
function owner:K2_GetActorLocation() return AT end
PHYS, PARENT = true, nil
impl2 = { IsSimulatingPhysics = function() return PHYS end, GetAttachParent = function() return PARENT end,
    K2_GetComponentLocation = function() return AT end, K2_GetComponentToWorld = function() return {} end,
    SetSimulatePhysics = function(_, v) PHYS = v end,
    K2_AttachToComponent = function(_, h) PARENT = h end }
local inner = getmetatable(comp).__index
setmetatable(comp, { __index = function(t, k) return impl2[k] or inner(t, k) end })
HULL = { IsValid = function() return true end, GetAddress = function() return 901 end, GetAttachParent = function() end,
    GetOwner = function() return BOATOBJ end, GetFName = function() return { ToString = function() return "VehicleMesh" end } end }
function BOATOBJ:K2_GetComponentsByClass() return { HULL } end
local N = require("native")
N.all = function(c) return c == "BP_DynamicMeshActor_C" and { owner } or {} end
N.liveSet = function() return nil end
props.peers = { onLeave = function() end, count = function() return 2 end, puppets = function() return {} end, list = {} }
package.loaded.peers = props.peers
function seconds(n) for _ = 1, n do clock = clock + 1 pcall(props.tick) pcall(props.tick) end end
function said(what) local n = 0 for _, l in ipairs(sent) do if l:sub(1, #what) == what then n = n + 1 end end return n end
sent = {}
package.loaded.boat.peerControls = function() return THEIRS == true end
local real = StaticFindObject
StaticFindObject = function(p) return p == "/Script/Engine.Character" and { IsValid = function() return true end } or real(p) end
props.init({ send = NETSEND, sendSure = NETSEND, sendTo = function() end }, function() end,
    function() return { Pawn = { IsValid = function() return true end, GetComponentByClass = function() end, GetAddress = function() return 1 end,
        K2_GetActorLocation = function() return AT end, IsA = function() return FOOT == true end } } end, function() return clock end)
'''


def test_the_one_who_moves_her_tells_once_and_again_where_it_slid_to(game):
    game.run(LOOSE + 'props.isHost = true seconds(45)')
    assert game.eval('said("rest|")') == 1 and game.eval('said("prop|")') == 1
    assert game.eval('PHYS') is True                    # the game's own piece is left alone
    game.run('AT = { X = 160, Y = 0, Z = 50 } seconds(25)')
    assert game.eval('said("rest|")') == 2


def test_nothing_is_told_of_what_still_slides(game):
    game.run(LOOSE + 'props.isHost = true for i = 1, 40 do AT = { X = i * 5, Y = 0, Z = 50 } seconds(1) end')
    assert game.eval('said("rest|")') == 0


def test_a_guest_that_has_loaded_is_told(game):
    game.run(LOOSE + 'props.isHost = true seconds(25) sent = {} props.handle({ "ready", "1", from = 2 }) seconds(12)')
    assert game.eval('said("rest|")') == 1


def test_a_follower_fastens_it(game):
    game.run(LOOSE + 'FOOT = true THEIRS = true seconds(25)')
    assert game.eval('PARENT == HULL') is True and game.eval('said("rest|")') == 0


def test_in_a_vehicle_the_follower_leaves_it(game):
    game.run(LOOSE + 'THEIRS = true seconds(25)')
    assert game.eval('PARENT') is None


def test_the_helm_gone_it_is_fastened_at_once_where_it_was_told_to_be(game):
    game.run(LOOSE + '''FOOT, props.isHost = true, true
        function KML:TransformLocation(tf, l) return { X = l.X, Y = l.Y, Z = l.Z } end
        function owner:K2_SetActorLocationAndRotation(l) AT = l end
        function owner:K2_GetActorRotation() return { Pitch = 0, Yaw = 0, Roll = 0 } end
        seconds(25)''')
    assert game.eval('said("rest|")') == 1
    game.run('AT = { X = 300, Y = 0, Z = 50 } THEIRS = true props.helmGone() seconds(1)')
    assert game.eval('PARENT == HULL') is True and game.eval('AT.X') == 100
