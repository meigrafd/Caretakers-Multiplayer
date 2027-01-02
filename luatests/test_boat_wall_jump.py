"""A jump on a boat under way: a wall met in it (boat.lua, own.offWall) and the character's second,
physical body (own.flyCylinder). The game gives the character
the wall's speed; here it is carried with the boat already, so the boat's speed came on top: who
jumped at a wall facing the stern flew back off it, 7.5 m at 50 km/h, and who jumped at one facing
the bow stuck to it."""
from test_boat_menu_pin import SETUP

WALL = SETUP + """
at = { X = 0, Y = 0, Z = 300 }
hullV = { X = 1000, Y = 0, Z = 0 }
hull = { IsValid = function() return true end, IsSimulatingPhysics = function() return true end,
    GetPhysicsLinearVelocityAtPoint = function() return hullV end }
barge = { IsValid = function() return true end, RootComponent = hull, GetAddress = function() return 77 end,
    GetFName = function() return { ToString = function() return "Barge" end } end, K2_GetComponentsByClass = function() return { hull } end }
hull.GetFName = barge.GetFName
function StaticFindObject() return nil end
FName = FName or function(s) return s end
move = { Velocity = { X = 0, Y = 0, Z = 0 } }
-- one frame in the air: the speed the game has for the character now -> what is left of it
function touch(x, y, z) move.Velocity = { X = x, Y = y, Z = z } boat.offWall(pawn, move, barge, at) end
function fresh(x, y, z) boat.carryState().v = nil touch(x, y, z) end
"""


def left(game):
    return [round(game.eval(f"move.Velocity.{k}")) for k in "XYZ"]


def test_a_wall_does_not_give_the_boats_speed_a_second_time(game):
    game.run(WALL)
    # At the wall towards the stern: thrown to the bow with the wall's speed, or a part of it.
    for back in (1120, 1000, 600):
        game.run("fresh(-510, 0, 150) touch(%d, 0, 180)" % back)
        assert left(game) == [0, 0, 150]
    # At the wall towards the bow: pressed into it. What goes along the wall stays.
    game.run("fresh(510, 80, 150) touch(999, 80, 140)")
    assert left(game) == [0, 80, 140]


def test_what_is_no_wall_of_the_boat_is_left_alone(game):
    game.run(WALL)
    for first, then in (((-510, 0, 150), (-470, 0, 130)),       # steering in the air
                        ((510, 0, 150), (0, 0, 130)),           # stopped by a wall, as it should
                        ((0, 510, 150), (0, 0, 130)),           # a wall at the side
                        ((0, 0, 150), (2500, 0, 900))):         # blown away
        game.run("fresh(%d, %d, %d)" % first + " touch(%d, %d, %d)" % then)
        assert tuple(left(game)) == then
    # The boat lies still.
    game.run("hullV = { X = 20, Y = 0, Z = 0 } fresh(-510, 0, 150) touch(200, 0, 130)")
    assert left(game)[0] == 200


def test_the_physical_cylinder_goes_with_the_body(game):
    """It stayed up to 3 m astern in every jump, in the walls there; and with the speed it had at the
    take-off it drove the body up in a jump right after a landing."""
    game.run(WALL + """
        cyl = { v = { X = 1, Y = 2, Z = -256 }, K2_GetComponentLocation = function() return { X = 20, Y = 0, Z = 250 } end,
            SetPhysicsLinearVelocity = function(s, v) s.v = v end }
        pawn.GetVelocity = function() return { X = 0, Y = 30, Z = 400 } end
        hullV = { X = 1400, Y = 0, Z = 5 } boat.flyCylinder(pawn, cyl, barge, at)
    """)
    assert [game.eval(f"cyl.v.{k}") for k in "XYZ"] == [1400 - 200, 30, 5 + 400 + 500]
    # A boat that lies still: the game does it by itself, nothing is set.
    game.run("hullV = { X = 20, Y = 10, Z = 5 } cyl.v = { X = 1, Y = 2, Z = -256 } boat.flyCylinder(pawn, cyl, barge, at)")
    assert game.eval("cyl.v.Z") == -256
