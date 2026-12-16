"""boat.lua and the host setting "protect boat at anchor" (hostset.lua
boatsafe, user 2026-12-14): with the game mooring the boat, the damage guard
of the mod's old mooring holds again while a line is in or an anchor is down,
and only when the setting is on. Only the health is put back; the hull's
physics are not touched. Under way the boat takes damage as before."""
import pytest
from test_boat_game_moors import SETUP


@pytest.fixture
def b(game):
    game.run(SETUP)
    game.run('''
        SAFE = false
        package.loaded.hostset = { get = function(k) if k == "boatsafe" then return SAFE end end }
        guardHull = find("guardHull")
    ''')
    return game


def _calm_setup(b):
    b.run('''
        damping = {}
        BODY = { ang = 0.5 }
        function BODY:IsValid() return true end
        function BODY:GetAngularDamping() return self.ang end
        function BODY:SetAngularDamping(v) self.ang = v damping[#damping + 1] = v end
        boat.body = nil
        replace("body", function() return BODY end)
        peer = false
        function boat.peerControls() return peer end
    ''')


def _knock(b):
    """A knock takes 955 health; returns the health after the guard's next pass."""
    b.run('guardHull() HULL.Health = 9000 clock = clock + 1 guardHull()')
    return b.eval("HULL.Health")


@pytest.mark.parametrize("setting, lines, anchored, game_moors, held, after", [
    (False, 1, False, True, False, False),   # off: the game moors, no guard (as before)
    (False, 0, True, True, False, False),    # off: at anchor, no guard
    (False, 1, False, False, True, True),    # off: the mod's old mooring still guards
    (True, 1, False, True, True, True),      # on, moored
    (True, 0, True, True, True, False),      # on, at anchor
    (True, 0, False, True, False, False),    # on, under way
])
def test_when_the_guard_holds(b, setting, lines, anchored, game_moors, held, after):
    lua = lambda v: "true" if v else "false"
    got = b.eval(f"{{ boat.guardWanted({lua(setting)}, {lines}, {lua(anchored)}, {lua(game_moors)}) }}")
    assert tuple(got.values()) == (held, after)


def test_setting_off_moored_damage_as_before(b):
    assert _knock(b) == 9000


def test_setting_on_moored_no_damage(b):
    b.run("SAFE = true")
    assert _knock(b) == 9955


def test_setting_on_anchored_no_damage(b):
    b.run('SAFE = true lines = {} ACTOR.AnchorsDropped = true')
    assert _knock(b) == 9955


def test_setting_on_under_way_damage_as_before(b):
    b.run('SAFE = true lines = {} ACTOR.AnchorsDropped = false')
    assert _knock(b) == 9000


def test_setting_on_a_mine_does_no_damage_either(b):
    # User 2026-12-14: with the setting no damage at all at rest.
    b.run('SAFE = true guardHull() find("guardPass")[K] = { amount = 2000, t = clock } HULL.Health = 7955 guardHull()')
    assert b.eval("HULL.Health") == 9955


def test_the_old_mooring_alone_lets_a_mine_through(b):
    # Setting off, the mod's own mooring: knocks only (user 2026-12-13).
    b.run('boat.gameMoors = false guardHull() find("guardPass")[K] = { amount = 2000, t = clock } HULL.Health = 7955 guardHull()')
    assert b.eval("HULL.Health") == 7955


def test_the_guard_never_touches_physics(b):
    b.run('SAFE = true')
    _knock(b)
    b.run('lines = {} ACTOR.AnchorsDropped = true')
    _knock(b)
    assert b.eval("#physics") == 0


@pytest.mark.parametrize("setting, lines, anchored, peer, want", [
    (False, 1, True, False, False),   # off: never
    (True, 1, False, False, True),    # on, moored, this game moves it
    (True, 0, True, False, True),     # on, at anchor
    (True, 0, False, False, False),   # on, under way
    (True, 1, True, True, False),     # another game moves it: that game calms
])
def test_when_the_boat_is_calmed(b, setting, lines, anchored, peer, want):
    lua = lambda v: "true" if v else "false"
    assert b.eval(f"boat.calmWanted({lua(setting)}, {lines}, {lua(anchored)}, {lua(peer)})") is want


def test_calmed_at_anchor_and_put_back_when_the_anchor_comes_up(b):
    _calm_setup(b)
    b.run('SAFE = true lines = {} ACTOR.AnchorsDropped = true guardHull()')
    assert b.eval("BODY.ang") == 20
    b.run('ACTOR.AnchorsDropped = false clock = clock + 1 guardHull()')
    assert b.eval("BODY.ang") == 0.5
    assert b.eval("#physics") == 0


def test_calmed_moored_and_put_back_when_the_setting_goes_off(b):
    _calm_setup(b)
    b.run('SAFE = true guardHull()')
    assert b.eval("BODY.ang") == 20
    b.run('SAFE = false clock = clock + 1 guardHull()')
    assert b.eval("BODY.ang") == 0.5


def test_not_calmed_when_off_or_under_way(b):
    _calm_setup(b)
    b.run('guardHull() SAFE = true lines = {} clock = clock + 1 guardHull()')
    assert b.eval("#damping") == 0


def test_a_hull_already_damped_more_is_left_alone(b):
    _calm_setup(b)
    b.run('BODY.ang = 30 SAFE = true guardHull() lines = {} clock = clock + 1 guardHull()')
    assert b.eval("#damping") == 0 and b.eval("BODY.ang") == 30


def test_damping_the_game_put_back_is_set_again(b):
    # User 2026-12-14: the boat still rocked; the value is read back each second.
    _calm_setup(b)
    b.run('SAFE = true lines = {} ACTOR.AnchorsDropped = true guardHull()')
    b.run('BODY.ang = 0 clock = clock + 0.5 guardHull()')
    assert b.eval("BODY.ang") == 0                    # not before CHECK
    b.run('clock = clock + 1 guardHull()')
    assert b.eval("BODY.ang") == 20
    assert any("set to 20.00" in l for l in b.eval("logs").values())
