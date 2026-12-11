"""Another game's fabricator output stood still in the outlet for a moment; taken
as its rest, it was fastened there in every game (user 2026-12-10). Still near
where it came out, it is pushed away from the machine and down, at most 3 times."""
from test_drops_queue import SETUP

NUDGE = '''
objects.MACHINE = { IsValid = function() return true end, K2_GetActorLocation = function() return { X = 0, Y = 0, Z = 0 } end }
package.loaded.machines = { nearMachine = function() return { actor = "MACHINE" } end }
v = nil
comp = { SetPhysicsLinearVelocity = function(_, vel) v = vel end, WakeAllRigidBodies = function() end }
f = { comp = comp, id = "h-1", start = { X = 100, Y = 0, Z = 50 }, nudges = 0 }
'''


def test_output_still_in_the_outlet_is_pushed_out(game):
    game.run(SETUP + NUDGE)
    assert game.eval("drops.nudgeOutput(f, { X = 110, Y = 0, Z = 50 })")
    assert game.eval("v.X") == 150 and game.eval("v.Y") == 0 and game.eval("v.Z") == -150
    game.run("drops.nudgeOutput(f, f.start) drops.nudgeOutput(f, f.start)")
    assert not game.eval("drops.nudgeOutput(f, f.start)")


def test_output_that_left_the_outlet_rests_as_before(game):
    game.run(SETUP + NUDGE)
    assert not game.eval("drops.nudgeOutput(f, { X = 300, Y = 0, Z = -100 })")
    assert game.eval("v") is None
