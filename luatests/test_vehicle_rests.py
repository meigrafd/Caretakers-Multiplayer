"""vehicles.lua: a vehicle its owner has left stands on its boat in every game.
The one who drove it last owns it; the others' copies have no physics while
they follow the owner's lines, and kept none when the lines ended at rest: the
copy stood where the last line had put it, in the world. The host parked the
gyro on the barge. At the guest it sank into the deck as the barge rocked and
knocked the crates off the ceiling below it, and when the barge sailed it went
through the hull and stayed where the voyage had begun (user 2026-12-20,
reports 20261220-210942 and -211117).
The owner now says where it rests, on its boat (vrest); the copies get their
physics back there and stand on their own game's boat, as a vehicle nobody has
driven does. Still is still on the boat: one carried by a boat under way rests,
and one pushed off it is heard of again.
Mocks from test_vehicle_owner.py and test_gyro_rest.py."""
import pytest

from test_gyro_rest import BOATFRAME, REST
from test_vehicle_owner import SETUP

# The own game: the gyro driven, parked and left.
OWN = '''
sure = {}
fakeNet.sendSure = function(kind, ...) sure[#sure + 1] = { kind, ... } end
function lane(n, step) for i = 1, n do clock = clock + 0.05 if step then step() end vehicles.sendOwned() end end
function drive()
    pawnNow = gyro
    vehicles.init(fakeNet, function() end, function() return { Pawn = pawnNow } end, function() return clock end, fakeBoat)
    vehicles.tick()
    lane(10, function() gyro.loc.X = gyro.loc.X + 30 end)
end
function leave()
    pawnNow = walker
    clock = clock + 0.05
    vehicles.tick()
end
function said(kind)
    local t = {}
    for _, s in ipairs(sure) do if s[1] == kind then t[#t + 1] = s end end
    return t
end
function vehLines()
    local n = 0
    for _, s in ipairs(lines) do if s[1] == "veh" then n = n + 1 end end
    return n + #said("veh")
end
'''

BOAT = BOATFRAME + '''
-- This game's boat: where it is, and what stands within 900 of it is on it.
hostBoat.l = { X = 1000, Y = 0, Z = 0 }
hereBoat = { IsValid = function() return true end, GetTransform = function() return hostBoat end }
fakeBoat.find = function(k) return k == "id5" and hereBoat or nil end
package.loaded.props.boatFrameAt = function(l)
    if math.abs(l.X - hostBoat.l.X) < 900 then return "id5", hostBoat end
end
function sail(dx) hostBoat.l.X = hostBoat.l.X + dx gyro.loc.X = gyro.loc.X + dx end
'''


def _own(game, me=1, host=True):
    game.run(SETUP)
    game.run(f'start({me}, {"true" if host else "false"})')
    game.run(REST)
    game.run(OWN)


def test_the_owner_says_where_its_vehicle_rests(game):
    _own(game)
    game.run('drive() leave() lane(60)')                 # 3 s standing
    r = game.eval('#said("vrest")')
    assert r == 1
    assert game.eval('said("vrest")[1][2]') == "v9" and game.eval('said("vrest")[1][3]') == "300.0"
    assert game.eval('said("vrest")[1][10]') == ""       # on no boat: the world
    game.run('lane(100)')
    assert game.eval('#said("vrest")') == 1              # once


def test_not_while_someone_sits_in_it(game):
    _own(game)
    game.run('drive() lane(100)')                        # parked, the driver stays in it
    assert game.eval('#said("vrest")') == 0


@pytest.mark.parametrize("sat", [10, 80])                  # half a second and four in it before getting out
def test_said_once_however_long_its_driver_sat_still_in_it(game, sat):
    _own(game)
    game.run(f'drive() lane({sat}) leave() lane(400)')
    assert game.eval('#said("vrest")') == 1


def test_on_a_boat_it_is_a_place_on_that_boat(game):
    _own(game)
    game.run(BOAT + 'gyro.loc = { X = 1100, Y = 0, Z = 0 } drive() leave() lane(60)')
    assert game.eval('said("vrest")[1][3]') == "400.0" and game.eval('said("vrest")[1][10]') == "id5"


def test_a_boat_under_way_carries_it_and_that_is_rest(game):
    _own(game)
    game.run(BOAT + 'gyro.loc = { X = 1100, Y = 0, Z = 0 } drive() leave()')
    game.run('lane(60, function() sail(50) end)')        # 10 m/s through the world, still on the deck
    assert game.eval('#said("vrest")') == 1
    assert game.eval('said("vrest")[1][3]') == "400.0"
    n = game.eval('vehLines()')
    game.run('lane(200, function() sail(50) end)')       # and the voyage goes on: no line, no waking
    assert game.eval('vehLines()') == n and game.eval('#said("vrest")') == 1


def test_pushed_off_the_boat_it_is_heard_of_again(game):
    _own(game)
    game.run(BOAT + 'gyro.loc = { X = 1100, Y = 0, Z = 0 } drive() leave() lane(60)')
    n = game.eval('vehLines()')
    game.run('lane(40, function() gyro.loc.Z = gyro.loc.Z - 40 end)')
    assert game.eval('vehLines()') - n >= 35
    game.run('gyro.loc.X = 5000 lane(60)')               # lies in the water, off the boat
    assert game.eval('#said("vrest")') == 2
    assert game.eval('said("vrest")[2][3]') == "5000.0" and game.eval('said("vrest")[2][10]') == ""


def test_the_boat_is_looked_for_once_a_second_not_on_every_line(game):
    _own(game)
    game.run(BOAT + '''
        traces = 0
        local at = package.loaded.props.boatFrameAt
        package.loaded.props.boatFrameAt = function(l) traces = traces + 1 return at(l) end
        gyro.loc = { X = 1100, Y = 0, Z = 0 } drive() leave() traces = 0
        lane(30, function() gyro.loc.X = gyro.loc.X + 2 end)       -- 1.5 s rolling on the deck
    ''')
    assert game.eval('traces') <= 3


# --- the others ----------------------------------------------------------------

FOLLOW = '''
function ownerRests(from, x, b)
    vehicles.handle({ "vrest", "1", "v9", tostring(x), "0", "0", "0", "0", "0", "", b or "", from = from })
end
'''


def _follow(game, me=5, host=False):
    game.run(SETUP)
    game.run(f'start({me}, {"true" if host else "false"})')
    game.run(REST)
    game.run(FOLLOW)


def test_the_copy_gets_its_physics_back_where_the_owner_rests(game):
    _follow(game)
    game.run('veh(4, true, 100) clock = clock + 0.1 veh(4, false, 300)')
    assert game.eval('physics') is False and game.eval('owner()') == 4
    game.run('ownerRests(4, 300)')
    assert game.eval('physics') is True
    assert game.eval('gyro.loc.X') == 300                # put there: no sample had placed it yet
    assert game.eval('owner()') == 4                     # the owner stays the owner
    # And nothing puts it back where the lines had it.
    game.run('gyro.loc.X = 320 n = moved clock = clock + 3 vehicles.frame() clock = clock + 3 vehicles.frame()')
    assert game.eval('moved') == game.eval('n') and game.eval('gyro.loc.X') == 320


def test_on_this_games_copy_of_the_boat_wherever_that_is(game):
    _follow(game)
    game.run(BOATFRAME + 'guestBoat = { IsValid = function() return true end, GetTransform = function() return { l = { X = 5000, Y = 0, Z = 0 }, r = Rot(0, 0, 0) } end }')
    game.run('veh(4, false, 1100) ownerRests(4, 100, "id5")')
    assert game.eval('gyro.loc.X') == 5100 and game.eval('physics') is True


def test_the_host_takes_a_guests_word_for_the_guests_vehicle(game):
    _follow(game, 1, True)
    game.run('veh(4, false, 300) ownerRests(4, 300)')
    assert game.eval('physics') is True


def test_but_nobody_elses(game):
    _follow(game)
    game.run('veh(4, false, 300) ownerRests(3, 900)')    # player 3 does not own it
    assert game.eval('physics') is False
    assert game.eval('gyro.loc.X') != 900


def test_when_it_moves_again_the_copy_follows_the_owners_lines(game):
    _follow(game)
    game.run('veh(4, false, 300) ownerRests(4, 300)')
    assert game.eval('physics') is True
    game.run('clock = clock + 5 veh(4, false, 340)')
    assert game.eval('physics') is False and game.eval('owner()') == 4


def test_a_word_that_comes_after_another_took_it_is_dropped(game):
    _follow(game)
    game.run('veh(4, false, 300) clock = clock + 0.1 veh(2, true, 400)')     # player 2 got in
    assert game.eval('owner()') == 2
    game.run('ownerRests(4, 300)')
    assert game.eval('physics') is False
