"""vehicles.lua: a vehicle nobody sits in rides on a boat another game moves
(user 2026-12-20, report 20261220-215559, both games on 0.3.37: "the gyro
slides on the ship, the anchors hold it", and the guest slid about on the deck
himself while the host sailed).
A boat another game moves is placed here every frame. A vehicle standing on
it with its own physics is not carried by that: it slides and tips. Until
0.3.36 the guest's gyro went through the hull and stayed where the voyage
began; with 0.3.37 its anchor lines stay in, so it was dragged over the deck
on them instead.
It has no physics here now and is set to its place on that boat every frame
the boat moved: the place its owner or the host said, else where this game's
copy stands once it no longer falls or rises against the boat. In the game
that moves the boat it keeps its physics.
Mocks from test_vehicle_owner.py, test_gyro_rest.py and test_vehicle_rests.py."""
from test_gyro_rest import BOATFRAME, REST
from test_vehicle_owner import SETUP
from test_vehicle_rests import FOLLOW

# This game's copy of the boat, which player 1 moves; a stamp per move, as boat.poseNow gives it.
BOAT = BOATFRAME + '''
hostBoat.l = { X = 1000, Y = 0, Z = 0 }
hereBoat = { IsValid = function() return true end, GetTransform = function() return hostBoat end }
fakeBoat.find = function(k) return k == "id5" and hereBoat or nil end
package.loaded.props.boatFrameAt = function(l)
    if math.abs(l.X - hostBoat.l.X) < 900 then return "id5", hostBoat end
end
others, stamp = true, 1
fakeBoat.peerControls = function(k) return k == "id5" and others end
fakeBoat.poseNow = function(k) if k == "id5" then return hereBoat, hostBoat, hostBoat.r, stamp end end
function sail(dx) hostBoat.l.X = hostBoat.l.X + dx stamp = stamp + 1 end
function look(n) for _ = 1, n or 1 do clock = clock + 1.1 vehicles.tick() end end
function riding() return upval(vehicles.reset, "ride").on["v9"] end
'''


def _guest(game, me=2, host=False):
    game.run(SETUP)
    game.run(f'start({me}, {"true" if host else "false"})')
    game.run(REST)
    game.run(FOLLOW)
    game.run(BOAT)


def test_where_the_host_says_it_rests_it_rides_with_the_boat(game):
    _guest(game)
    game.run('gyro.loc = { X = 1100, Y = 0, Z = 0 } ownerRests(1, 100, "id5")')
    assert game.eval('physics') is False
    game.run('for _ = 1, 20 do sail(50) vehicles.frame() end')       # 10 m under way
    assert game.eval('gyro.loc.X') == 2100                # 100 on the boat, as said
    assert game.eval('physics') is False


def test_it_is_not_placed_while_the_boat_does_not_move(game):
    _guest(game)
    game.run('gyro.loc = { X = 1100, Y = 0, Z = 0 } ownerRests(1, 100, "id5") vehicles.frame() n = moved')
    game.run('for _ = 1, 50 do vehicles.frame() end')
    assert game.eval('moved') == game.eval('n')


def test_an_owners_word_does_the_same(game):
    _guest(game, 5)
    game.run('veh(4, false, 1100) ownerRests(4, 100, "id5")')
    assert game.eval('physics') is False
    game.run('sail(500) vehicles.frame()')
    assert game.eval('gyro.loc.X') == 1600


def test_one_from_the_save_rides_without_a_word_once_it_stands(game):
    """The report's case: a fresh session, the gyro on the barge from the save,
    no word about it until the voyage was over."""
    _guest(game)
    game.run('gyro.loc = { X = 1100, Y = 0, Z = 0 } look()')
    assert game.eval('riding()') is None                 # one look is no standing yet
    game.run('look()')
    assert game.eval('riding() ~= nil') and game.eval('physics') is True
    game.run('sail(300) vehicles.frame()')
    assert game.eval('gyro.loc.X') == 1400 and game.eval('physics') is False


def test_left_in_the_air_above_the_deck_it_lands_first(game):
    _guest(game)
    game.run('gyro.loc = { X = 1100, Y = 0, Z = 300 }')
    for _ in range(3):
        game.run('look() gyro.loc.Z = gyro.loc.Z - 100')  # falling
        assert game.eval('riding()') is None
    game.run('look() look()')
    assert game.eval('riding() ~= nil')


def test_not_on_a_boat_this_game_moves(game):
    """Without physics there the barge pulled on a thing that could not move."""
    _guest(game)
    game.run('others = false gyro.loc = { X = 1100, Y = 0, Z = 0 } look(3)')
    assert game.eval('riding()') is None and game.eval('physics') is True
    game.run('veh(4, false, 1100) ownerRests(4, 100, "id5")')
    assert game.eval('riding()') is None and game.eval('physics') is True


def test_nor_off_a_boat(game):
    _guest(game)
    game.run('gyro.loc = { X = 9000, Y = 0, Z = 0 } look(3)')
    assert game.eval('riding()') is None


def test_taking_the_wheel_gives_it_its_physics_back(game):
    _guest(game)
    game.run('gyro.loc = { X = 1100, Y = 0, Z = 0 } ownerRests(1, 100, "id5") sail(10) vehicles.frame()')
    assert game.eval('physics') is False
    game.run('others = false look()')
    assert game.eval('riding()') is None and game.eval('physics') is True
    game.run('n = moved sail(100) vehicles.frame()')
    assert game.eval('moved') == game.eval('n')          # not placed any more


def test_getting_in_ends_the_ride_at_once(game):
    _guest(game)
    game.run('gyro.loc = { X = 1100, Y = 0, Z = 0 } ownerRests(1, 100, "id5") sail(10) vehicles.frame()')
    game.run('''
        vehicles.init(fakeNet, function() end, function() return { Pawn = gyro } end, function() return clock end, fakeBoat)
        clock = clock + 0.05 vehicles.tick()
    ''')
    assert game.eval('riding()') is None and game.eval('physics') is True


def test_its_owners_lines_end_the_ride(game):
    _guest(game, 5)
    game.run('veh(4, false, 1100) ownerRests(4, 100, "id5")')
    assert game.eval('riding() ~= nil')
    game.run('clock = clock + 5 veh(4, true, 1200)')     # the owner got in and flies
    assert game.eval('riding()') is None and game.eval('physics') is False
    game.run('look(2)')                                   # and no look takes it while it is driven
    assert game.eval('riding()') is None


def test_a_rest_off_the_boat_ends_it_too(game):
    _guest(game)
    game.run('gyro.loc = { X = 1100, Y = 0, Z = 0 } ownerRests(1, 100, "id5")')
    game.run('ownerRests(1, 9000)')                       # pushed off: lies in the world
    assert game.eval('riding()') is None and game.eval('physics') is True
    assert game.eval('gyro.loc.X') == 9000


def test_a_new_world_rides_nothing(game):
    _guest(game)
    game.run('gyro.loc = { X = 1100, Y = 0, Z = 0 } ownerRests(1, 100, "id5") vehicles.reset()')
    assert game.eval('riding()') is None
