"""The whale's body on a guest's copy is put at the owner's pose every frame
(npc.placeBody), not only with a new line: in between the guest's game moved
it, 4 m off and 43 degrees turned, and it jerked back at each line (user
2026-12-17, 20:58)."""
from test_npc_line import SETUP

MESH = '''
mesh = { l = { X = 0, Y = 0, Z = 0 }, r = { Pitch = 0, Yaw = 0, Roll = 0 }, sets = 0 }
function mesh:K2_GetComponentLocation() return self.l end
function mesh:K2_GetComponentRotation() return self.r end
function mesh:K2_SetWorldLocationAndRotation(l, r)
    self.l = { X = l.X, Y = l.Y, Z = l.Z } self.r = { Pitch = r.Pitch, Yaw = r.Yaw, Roll = r.Roll }
    self.sets = self.sets + 1
end
whale = { Mesh = mesh }
pose = { x = 1000, y = 2000, z = 0, body = { dx = -500, dy = 290, dz = -1191, pitch = 0, yaw = -120, roll = 3 } }
'''


def test_the_body_is_put_at_the_owners_pose(game):
    game.run(SETUP + MESH)
    game.run('npc.placeBody("w", whale, pose)')
    assert game.eval('mesh.l.X') == 500 and game.eval('mesh.l.Y') == 2290 and game.eval('mesh.l.Z') == -1191
    assert game.eval('mesh.r.Yaw') == -120


def test_a_body_moved_by_the_game_between_frames_is_counted_and_put_back(game):
    game.run(SETUP + MESH)
    game.run('npc.placeBody("w", whale, pose)')
    game.run('mesh.l = { X = 50, Y = 2200, Z = -1198 } mesh.r = { Pitch = 0, Yaw = -163, Roll = 0 }')
    game.run('npc.placeBody("w", whale, pose)')
    assert game.eval('npc.bodyDrift.w') == 1
    assert game.eval('mesh.r.Yaw') == -120
    # Left where it was put: nothing counted.
    game.run('npc.placeBody("w", whale, pose)')
    assert game.eval('npc.bodyDrift.w') == 1


# The game keeps a pose of its own for such a body and puts a body that does
# not simulate back there every frame: at the guests the copy's body stayed at
# one fixed place while the mod set it anew each frame, 27 m from the owner's;
# a guest who stepped on it was torn 240 m down with it when the owner's dived
# (report 20261219-230025). The pose goes into that stored pose as well.
STORED = '''
whale.MeshRelativeTransform = { Translation = { X = 1190608, Y = 384759, Z = -1288 }, Rotation = { X = 0, Y = 0, Z = 0, W = 1 },
    Scale3D = { X = 2, Y = 2, Z = 2 } }
'''


def test_the_games_own_stored_pose_for_the_body_follows_the_owners(game):
    game.run(SETUP + MESH + STORED)
    game.run('npc.placeBody("w", whale, pose)')
    assert game.eval('whale.MeshRelativeTransform.Translation.X') == 500
    assert game.eval('whale.MeshRelativeTransform.Translation.Y') == 2290
    assert game.eval('whale.MeshRelativeTransform.Translation.Z') == -1191
    # Yaw -120, roll 3 as the engine turns a rotator into a quaternion.
    import math
    sy, cy = math.sin(math.radians(-120) / 2), math.cos(math.radians(-120) / 2)
    sr, cr = math.sin(math.radians(3) / 2), math.cos(math.radians(3) / 2)
    q = game.eval('whale.MeshRelativeTransform.Rotation')
    assert abs(q.X - (-sr * cy)) < 1e-9 and abs(q.Y - (-sr * sy)) < 1e-9
    assert abs(q.Z - (cr * sy)) < 1e-9 and abs(q.W - (cr * cy)) < 1e-9
    # The scale is the game's.
    assert game.eval('whale.MeshRelativeTransform.Scale3D.X') == 2


def test_the_stored_pose_moves_on_with_every_frame(game):
    game.run(SETUP + MESH + STORED)
    game.run('npc.placeBody("w", whale, pose)')
    game.run('pose.z = -20000 pose.body.pitch = 50')
    game.run('npc.placeBody("w", whale, pose)')
    assert game.eval('whale.MeshRelativeTransform.Translation.Z') == -21191
    assert game.eval('mesh.l.Z') == -21191


def test_a_creature_without_such_a_stored_pose_is_placed_all_the_same_and_said_once(game):
    game.run(SETUP + MESH)
    game.run('npc.placeBody("w", whale, pose)')
    game.run('npc.placeBody("w", whale, pose)')
    assert game.eval('mesh.sets') == 2 and game.eval('mesh.l.X') == 500
    assert game.eval('type(npc.bodyPinSaid.w)') == 'string'
