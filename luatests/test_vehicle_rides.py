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


def test_one_that_gets_its_shared_name_rides_on_under_it(game):
    _guest(game)
    game.run('gyro.loc = { X = 1100, Y = 0, Z = 0 } look(2)')
    assert game.eval('riding() ~= nil')
    game.run('sail(50) vehicles.frame()')
    game.run('package.loaded.props.wire = function(id) return id == "9" and "g3-9" or id end clock = clock + 5 look()')
    assert game.eval('upval(vehicles.reset, "ride").on["v9"]') is None
    assert game.eval('upval(vehicles.reset, "ride").on["vg3-9"] ~= nil')
    game.run('for _ = 1, 20 do sail(50) vehicles.frame() end')
    assert game.eval('gyro.loc.X') == 2150 and game.eval('physics') is False


def test_the_hosts_word_once_more_brings_a_lost_copy_back_and_leaves_a_right_one_alone(game):
    _guest(game)
    game.run('gyro.loc = { X = 1100, Y = 0, Z = 0 } hostRests = function(x) vehicles.handle({ "vrest", "1", "v9", tostring(x), "0", "0", "0", "0", "0", "", "id5", from = 1 }) end')
    game.run('hostRests(100) sail(50) vehicles.frame()')
    assert game.eval('gyro.loc.X') == 1150
    game.run('n = moved hostRests(104) vehicles.frame()')
    assert game.eval('moved') == game.eval('n') and game.eval('riding().l.X') == 100       # 4 cm: it stays as it is
    game.run('upval(vehicles.reset, "ride").on = {} gyro.loc = { X = -9000, Y = 0, Z = 0 } hostRests(100) sail(50) vehicles.frame()')
    assert game.eval('gyro.loc.X') == 1200


def test_the_host_says_again_where_one_nobody_drove_rests(game):
    from test_gyro_rest import _start
    _start(game)
    game.run('for _ = 1, 15 do clock = clock + 1 vehicles.tick() end')
    assert game.eval('#lines') == 0
    game.run('for _ = 1, 10 do clock = clock + 1 vehicles.tick() end')
    assert game.eval('#lines') == 1 and game.eval('lines[1][1]') == "vrest"
    game.run('for _ = 1, 21 do clock = clock + 1 vehicles.tick() end')
    assert game.eval('#lines') == 2


# Whoever moves the boat has what is parked on it: a friend's gyro on the host's deck was pulled by its line at the
# host and stood still in the friend's own game until it had come to rest.
CONTROL = 'mover = 1 fakeBoat.controller = function(k) if k == "id5" then return mover end end function setOwner(o) upval(vehicles.handle, "owner")["v9"] = o end '


def test_whoever_moves_the_boat_has_the_vehicle_parked_on_it(game):
    _guest(game, 1, True)
    game.run(CONTROL + 'others = false veh(2, true, 1100) clock = clock + 0.1 veh(2, false, 1100) ownerRests(2, 100, "id5")')
    assert game.eval('owner()') == "me" and game.eval('physics') is True
    game.run('for _ = 1, 40 do clock = clock + 0.05 vehicles.sendOwned() end n = #lines')
    assert game.eval('n') == 0                              # it stands where its driver said: no word
    game.run('gyro.loc.X = 1140 for _ = 1, 8 do clock = clock + 0.05 gyro.loc.X = gyro.loc.X + 10 vehicles.sendOwned() end')
    assert game.eval('#lines') >= 2                         # pulled by its line: told within a quarter second


def test_not_on_a_boat_another_moves(game):
    _guest(game, 1, True)
    game.run(CONTROL + 'mover = 3 veh(2, true, 1100) clock = clock + 0.1 veh(2, false, 1100) ownerRests(2, 100, "id5")')
    assert game.eval('owner()') == 2


def test_its_last_driver_follows_the_one_who_moves_the_boat(game):
    _guest(game)
    game.run(CONTROL + 'gyro.loc = { X = 1100, Y = 0, Z = 0 } setOwner("me") look(2)')
    assert game.eval('owner()') == "me" and game.eval('riding() ~= nil')
    game.run('veh(1, false, 1150)')
    assert game.eval('owner()') == 1 and game.eval('riding()') is None
    # Nobody else's, though: a line of one who does not move that boat.
    game.run('ownerRests(1, 150, "id5") setOwner("me") veh(3, false, 1300)')
    assert game.eval('owner()') == "me"


def test_a_third_player_follows_too(game):
    _guest(game, 3)
    game.run(CONTROL + 'veh(2, true, 1100) clock = clock + 0.1 veh(2, false, 1100) ownerRests(2, 100, "id5")')
    assert game.eval('owner()') == 2
    game.run('clock = clock + 4 veh(1, false, 1150)')
    assert game.eval('owner()') == 1


def test_the_boats_new_mover_takes_what_is_parked_on_it(game):
    _guest(game)
    game.run(CONTROL + 'gyro.loc = { X = 1100, Y = 0, Z = 0 } ownerRests(1, 100, "id5") others, mover = false, 2 look()')
    assert game.eval('riding()') is None and game.eval('physics') is True and game.eval('owner()') == "me"


def test_carried_by_a_boat_under_way_it_rests_and_says_so(game):
    """Three games, a boat drifting at 2 m/s: the parked gyro stood 44 cm off for one and 89 cm for another."""
    _guest(game)
    game.run(CONTROL + """gyro.loc = { X = 1100, Y = 0, Z = 0 } setOwner("me") look(3) said = {}
        fakeNet.sendSure = function(...) said[#said + 1] = table.concat({ ... }, "|") end
        for i = 1, 80 do clock = clock + 0.05 sail(10) if i % 3 > 0 then vehicles.frame() end vehicles.sendOwned() end""")
    assert game.eval('riding() ~= nil')
    rests = [x for x in game.eval('said').values() if x.startswith("vrest|")]
    assert len(rests) == 1 and rests[0].split("|")[2] == "100.0" and "id5" in rests[0]     # its place on the boat, not beside it


ONBOAT = """
function vehOn(from, wx, bx, as)      -- wx: its place in the world as its driver has it, bx: on the boat (nil: on none)
    seq = seq + 1
    vehicles.handle({ "veh", tostring(seq), "v9", tostring(wx), "0", "0", "0", "0", "0", as or "0", string.format("%.3f", clock), "", "", "", "", "",
        bx and string.format("id5:%.1f:0.0:0.0:0.0:0.0:0.0", bx) or "", from = from })
end
function run(n, wx, bx, as) for _ = 1, n do clock = clock + 0.05 vehOn(1, wx, bx, as) vehicles.frame() end end
"""


def test_a_place_on_the_boat_is_a_place_on_this_games_boat(game):
    _guest(game)
    game.run(CONTROL + ONBOAT + 'run(20, 1190, 100)')       # the sender's boat is 90 cm further on its way
    assert abs(game.eval('gyro.loc.X') - 1100) < 0.5
    game.run('sail(300) run(4, 1490, 100)')
    assert abs(game.eval('gyro.loc.X') - 1400) < 0.5
    assert abs(game.eval('gyro.loc.Z')) < 0.5


def test_leaving_the_boat_and_coming_to_it_makes_no_jump(game):
    _guest(game)
    game.run(CONTROL + ONBOAT + 'run(20, 1190, 100, "1") at = gyro.loc.X run(1, 1190, nil, "1") first = gyro.loc.X run(20, 1190, nil, "1")')
    assert abs(game.eval('first - at')) < 20                # 90 cm made up in four tenths of a second
    assert abs(game.eval('gyro.loc.X') - 1190) < 0.5
    game.run('run(1, 1190, 100, "1") back = gyro.loc.X run(20, 1190, 100, "1")')
    assert abs(game.eval('back') - 1190) < 20 and abs(game.eval('gyro.loc.X') - 1100) < 0.5


def test_a_line_without_or_with_a_broken_place_on_the_boat_goes_by_the_world(game):
    _guest(game)
    assert game.eval('vehicles.parseBoat("")') is None and game.eval('vehicles.parseBoat("id5:1:2")') is None and game.eval('vehicles.parseBoat(nil)') is None
    d = game.eval('vehicles.parseBoat(vehicles.boatText({ X = 1.25, Y = -2, Z = 3 }, { 4, -5, 6 }, "id5"))')
    assert d.b == "id5" and d.l.Y == -2 and d.r[2] == -5
    assert game.eval('vehicles.boatText({ X = 1, Y = 2, Z = 3 }, { 0, 0, 0 }, "")') == ""


def test_the_host_gets_into_the_gyro_a_friend_parked_and_everybody_sees_it_fly(game):
    """Taken without the time its boat was looked for, every line of the flight failed: nobody saw it."""
    _guest(game, 1, True)
    game.run(CONTROL + """others = false veh(2, true, 1100) clock = clock + 0.1 veh(2, false, 1100) ownerRests(2, 100, "id5")
        lines = {} fakeNet.send = function(...) lines[#lines + 1] = { ... } end
        gyro.IsA = function(_, c) return c == vehicleCls end
        vehicles.init(fakeNet, function() end, function() return { Pawn = gyro } end, function() return clock end, fakeBoat)
        vehicles.tick()
        for i = 1, 40 do clock = clock + 0.05 gyro.loc.X = gyro.loc.X + 30 vehicles.sendOwned() end n = 0
        for _, l in ipairs(lines) do if l[1] == "veh" and l[9] == "1" then n = n + 1 end end""")
    assert game.eval('n') >= 38


def test_what_was_this_games_rides_once_another_moves_the_boat(game):
    """Both kept it after the helm had changed hands and stood 25 cm apart for good."""
    _guest(game, 1, True)
    game.run(CONTROL + 'others = false veh(2, true, 1100) clock = clock + 0.1 veh(2, false, 1100) ownerRests(2, 100, "id5")')
    assert game.eval('owner()') == "me"
    game.run('others, mover = true, 3 look(2)')
    assert game.eval('owner()') == 3 and game.eval('riding() ~= nil')


def test_the_first_time_over_the_boat_makes_no_jump_either(game):
    _guest(game)
    game.run(CONTROL + ONBOAT + 'run(20, 1590, nil, "1") at = gyro.loc.X run(1, 1590, 100, "1") first = gyro.loc.X run(20, 1590, 100, "1")')
    assert abs(game.eval('first - at')) < 130 and abs(game.eval('gyro.loc.X') - 1100) < 0.5


def test_the_boats_mover_leaves_and_the_host_takes_the_vehicle_with_the_boat(game):
    """Begun and stopped again within a second, the host's lines left it 3 m off for the friend who stayed."""
    _guest(game, 1, True)
    game.run(CONTROL + 'mover = 2 gyro.loc = { X = 1100, Y = 0, Z = 0 } veh(2, false, 1100) ownerRests(2, 100, "id5")')
    assert game.eval('owner()') == 2 and game.eval('riding() ~= nil')
    game.run('leave(2)')
    assert game.eval('owner()') is None
    game.run('others, mover = false, 1 look()')
    assert game.eval('owner()') == "me" and game.eval('riding()') is None and game.eval('physics') is True


def test_said_to_rest_on_anothers_boat_it_is_that_players_at_once(game):
    """Kept until the next look, a wave within that second made it lift off again in the game that had left it."""
    _guest(game)
    game.run(CONTROL + """gyro.loc = { X = 1100, Y = 0, Z = 0 } setOwner("me") look(3)
        for i = 1, 80 do clock = clock + 0.05 vehicles.frame() vehicles.sendOwned() end""")
    assert game.eval('owner()') == 1 and game.eval('riding() ~= nil')


PUSH = """
apart, asked = {}, 0
ps = { IsValid = function() return true end, EnableCollisionsBetweenActors = function(_, _, x, on) asked = asked + 1 apart[x:GetAddress()] = not on or nil end }
FindFirstOf = function(c) if c == "VoyagePersistentSubsystem" then return ps end end
local function thing(addr) return { IsValid = function() return true end, GetAddress = function() return addr end, IsA = function() return false end } end
gyro.GetAddress = function() return 4096 end
barge, pad = thing(77), thing(78)
barge.K2_GetActorLocation = function() return hostBoat.l end
barge.GetAttachedActors = function(_, out) out[1] = pad end
fakeBoat.list = function() return { id5 = barge } end
package.loaded.boat = fakeBoat
"""


def test_a_copy_put_onto_the_deck_from_far_off_does_not_push_the_boat(game):
    """It was asked for where the copy stood, 160 m astern: the boat heeled 58 degrees as the friend got in."""
    _guest(game, 3)
    game.run(PUSH + 'gyro.loc = { X = -17000, Y = 0, Z = 0 } veh(4, true, 1100)')
    assert game.eval('apart[77] and apart[78]') is True


def test_one_that_flies_in_is_asked_for_in_time_and_not_on_every_line(game):
    _guest(game, 3)
    game.run(PUSH + 'gyro.loc = { X = -30000, Y = 0, Z = 0 } FIRST = nil')
    game.run("""for x = -30000, 1000, 1000 do clock = clock + 0.05 gyro.loc.X = x veh(4, true, x) if apart[77] and not FIRST then FIRST = x end end""")
    assert game.eval('FIRST') <= -9000                 # 20 lines a second at 200 m/s, and 100 m before the boat at the latest
    assert game.eval('asked') == 2
    game.run('clock = clock + 0.05 veh(4, false, 1100) vehicles.handle({ "vrest", "1", "v9", "9000", "0", "0", "0", "0", "0", "", "", from = 4 })')
    assert game.eval('next(apart)') is None             # pushes again once its driver has left it
