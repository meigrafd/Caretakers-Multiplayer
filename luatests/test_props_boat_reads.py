"""props.lua: the boats are read once per tick. Every pose sent asked
boat.list() anew (three game calls per boat), read the boat's transform, asked
for the boat's key (its save id) and, for a watched piece, did all of it a
second time: about 26 game calls per pose, 20 poses a second per watched
piece. Inside one tick they are the same values."""
from test_props_recycled import SETUP

BOAT = SETUP + '''
lists, transforms, keys = 0, 0, 0
BOATOBJ = { IsValid = function() return true end, GetAddress = function() return 900 end }
function BOATOBJ:GetActorBounds(_, o, e) o.X, o.Y, o.Z = 0, 0, 0 e.X, e.Y, e.Z = 5000, 5000, 5000 end
function BOATOBJ:GetTransform() transforms = transforms + 1 return { n = transforms } end
package.loaded.boat = {
    list = function() lists = lists + 1 return { id7 = BOATOBJ } end,
    find = function() return BOATOBJ end,
    keyOf = function() keys = keys + 1 return "id7" end,
    peerControls = function() return false end,
}
local real = StaticFindObject
KML = { IsValid = function() return true end }
function KML:InverseTransformLocation(tf, l) return { X = l.X, Y = l.Y, Z = l.Z } end
function KML:MakeRelativeTransform() return { Translation = { X = 1, Y = 2, Z = 3 }, Rotation = {} } end
function KML:Quat_Rotator() return { Pitch = 0, Yaw = 0, Roll = 0 } end
StaticFindObject = function(path)
    if path == "/Script/Engine.Default__KismetMathLibrary" then return KML end
    return real(path)
end
-- The first tick does its once-a-while passes (the frozen pieces, the boxes).
pcall(props.tick)
'''


def _poses(game):
    return [l for l in game.eval("sent").values() if l.startswith("prop|")]


def test_many_watched_pieces_read_the_boats_once_a_tick(game):
    game.run(BOAT)
    game.run('for i = 1, 6 do props.watch("d" .. i, comp, true) end')
    game.run('lists, transforms, keys, sent = 0, 0, 0, {} clock = clock + 0.05 pcall(props.tick)')
    poses = _poses(game)
    assert len(poses) == 6
    # On the boat, with its key, as before.
    assert all(l.split("|")[8] == "id7" for l in poses)
    assert game.eval('lists') == 1
    assert game.eval('transforms') == 1
    assert game.eval('keys') == 0


def test_each_tick_reads_the_boats_anew(game):
    game.run(BOAT)
    game.run('props.watch("d1", comp, true)')
    game.run('lists, transforms = 0, 0')
    for _ in range(3):
        game.run('clock = clock + 0.05 pcall(props.tick)')
    assert game.eval('transforms') == 3


def test_outside_a_tick_every_call_reads_anew(game):
    game.run(BOAT)
    game.run('lists, transforms = 0, 0 for i = 1, 3 do props.onBoat({ X = 0, Y = 0, Z = 0 }) end')
    assert game.eval('lists') == 3
    assert game.eval('transforms') == 3


def test_an_error_inside_does_not_leave_the_boats_kept(game):
    game.run(BOAT)
    game.run('pcall(props.withBoats, function() props.onBoat({ X = 0, Y = 0, Z = 0 }) error("x") end)')
    game.run('lists = 0 for i = 1, 2 do props.onBoat({ X = 0, Y = 0, Z = 0 }) end')
    assert game.eval('lists') == 2


def test_frames_between_two_ticks_take_the_boats_pose_of_the_frame(game):
    game.run(BOAT)
    game.run('''
        poseAsked = 0
        package.loaded.boat.poseNow = function(key) poseAsked = poseAsked + 1 return BOATOBJ, { frame = true } end
        holding = true pcall(props.tick) clock = clock + 0.05 pcall(props.tick)
        lists, transforms, sent = 0, 0, {}
        for i = 1, 3 do clock = clock + 0.04 props.frame() end
    ''')
    assert len(_poses(game)) == 3
    # The first frame after a tick asks for the boats (the tick had no use
    # for them); the next ones go by their keys and the frame's own pose.
    assert game.eval('lists') == 1 and game.eval('transforms') == 1
    assert game.eval('poseAsked') == 2
    # The next tick lets the keys go: a boat that came or went is seen.
    game.run('clock = clock + 0.01 pcall(props.tick) lists = 0 clock = clock + 0.04 props.frame()')
    assert game.eval('lists') == 1
