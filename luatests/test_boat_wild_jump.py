"""boat.lua, a boat the owner's game shows hundreds of metres away from one step
to the next is not followed (2026-12-16 23:23 and 2026-12-17 00:39: a guest's
game lost the area around the boat, its boat flew off kilometres and every game
followed). The host takes the boat; a guest holds it until the poses are near
again; a jump the host's world makes is taken after WILD_HOLD seconds."""
import pytest

from test_boat_follow_cost import SETUP

WILD = '''
own = find("own")
taken = {}
own.forcedTake = function(key, actor, why) taken[#taken + 1] = why end
function warned(text) for _, l in ipairs(logs) do if l:find(text, 1, true) then return true end end return false end
'''


def _setup(game, host=False, sender=2):
    game.run(SETUP + WILD)
    if host:
        game.run('boat.init(net, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end, '
                 'function() return { Pawn = PAWN } end, function() return clock end, true) '
                 'own = find("own") own.forcedTake = function(key, actor, why) taken[#taken + 1] = why end '
                 'follow = find("follow")')
    if sender != 2:
        game.run(f'require("rt").heard({sender}, clock, clock) state.from = {sender}')


def test_a_guest_holds_the_boat_and_follows_again_once_near(game):
    _setup(game)
    game.run('frame(0) frame(100)')
    assert game.eval('HULL.at.X') == 100
    game.run('frame(603550) frame(603560) frame(603570)')
    assert game.eval('HULL.at.X') == 100
    # 6034.5 m from the hull at 1 m.
    assert game.eval('warned("player 2\'s boat is 6034 m from this one in one step, not followed")') is True
    assert game.eval('#taken') == 0                        # only the host takes the boat
    game.run('frame(250)')
    assert game.eval('HULL.at.X') == 250
    assert game.eval('warned("near this one again")') is True


@pytest.mark.parametrize("step", [1181, 3000, 3001, 49000])
def test_real_jumps_are_still_followed(game, step):
    # Docking was 11.8 m at most in 116 reports. Up to 30 m the boat slides
    # over in 150 cm steps (the playback's own rule), beyond it is put at once.
    _setup(game)
    game.run(f'frame(0) for i = 1, 30 do frame({step}) end')
    assert game.eval('HULL.at.X') == step
    assert game.eval('warned("not followed")') is False


def test_the_host_takes_a_guests_boat_that_jumped(game):
    _setup(game, host=True)
    game.run('frame(0) frame(-940000) frame(-939000)')
    assert game.eval('HULL.at.X') == 0
    assert game.eval('#taken') == 1 and game.eval('taken[1]') == "player 2's boat jumped 9400 m"


def test_a_jump_of_the_hosts_boat_is_taken_after_a_while(game):
    _setup(game, sender=1)
    game.run('frame(0) frame(80000)')
    assert game.eval('HULL.at.X') == 0
    game.run('for i = 1, 500 do frame(80000) end')      # 8 s
    assert game.eval('HULL.at.X') == 0
    game.run('for i = 1, 200 do frame(80000) end')      # past 10 s
    assert game.eval('HULL.at.X') == 80000
    assert game.eval('warned("the host\'s boat stayed 800 m away for 10 s, followed there")') is True


def test_an_old_last_pose_does_not_count_when_the_hull_is_near(game):
    # This game drove the boat meanwhile: the last pose it placed is old.
    _setup(game)
    game.run('frame(0) find("lastPlaced")[KEY] = { x = 900000, y = 0, z = 0, pitch = 0, yaw = 0, roll = 0 } frame(20)')
    assert game.eval('HULL.at.X') == 20
    assert game.eval('warned("not followed")') is False


def _tags(game, *names):
    game.run("ACTOR.Tags = {" + ",".join(f'{{ ToString = function() return "{n}" end }}' for n in names) + "}")


def test_a_boat_loaded_again_follows_its_owner_once_the_game_lets_it_go(game):
    # Out of range meanwhile, the host's stood 967 m from the guests' for good;
    # moved while its cables still waited for their sockets, the cables were
    # lost and the hull was held for good (rig 2027-01-02).
    _setup(game, host=True)
    _tags(game, "Restored", "DisabledPrimitive")
    game.run('frame(0) own.loaded(KEY)')
    assert game.eval('boat.followed(KEY)') is False
    game.run('for i = 1, 180 do frame(96700) end')         # 3 s: cables still wait
    assert game.eval('HULL.at.X') == 0 and game.eval('boat.followed(KEY)') is False
    _tags(game, "Restored")
    game.run('frame(96700)')
    assert game.eval('HULL.at.X') == 96700 and game.eval('boat.followed(KEY)') is True
    assert game.eval('#taken') == 0 and game.eval('warned("not followed")') is False


def test_a_boat_just_loaded_waits_for_the_games_mark(game):
    _setup(game)
    _tags(game)
    game.run('frame(0) own.loaded(KEY) frame(500)')
    assert game.eval('HULL.at.X') == 0
    game.run('for i = 1, 60 do frame(500) end')
    assert game.eval('HULL.at.X') == 500


def test_a_boat_the_game_never_lets_go_is_followed_anyway(game):
    _setup(game)
    _tags(game, "DisabledPrimitive")
    game.run('frame(0) own.loaded(KEY) for i = 1, 900 do frame(500) end')
    assert game.eval('HULL.at.X') == 500 and game.eval('warned("still held by the game")') is True
