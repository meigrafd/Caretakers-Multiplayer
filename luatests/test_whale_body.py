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
