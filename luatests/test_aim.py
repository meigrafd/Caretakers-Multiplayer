"""The aim (user 2026-12-14: the others saw a weapon held, never where it
pointed): the sender reads its own anim instance's Pitch and Yaw (anim.aim),
sends them as pos fields 18-19 when they turned by AIM_STEP, and the puppet's
anim instance gets the same values (anim.applyPawn's override)."""
from test_peers_frame import _setup

UPVAL = '''
function upval(fn, name)
    local i = 1
    while true do
        local n, v = debug.getupvalue(fn, i)
        if not n then return nil end
        if n == name then return v end
        i = i + 1
    end
end
'''


def test_aim_reads_the_own_anim_instance(game):
    game.run('anim = require("anim")')
    assert game.eval('(anim.aim({ Pitch = -12.6, Yaw = 3.4 }))') == "-13"
    assert game.eval('select(2, anim.aim({ Pitch = -12.6, Yaw = 3.4 }))') == "3"
    assert game.eval('(anim.aim({}))') is None


def test_a_turned_aim_counts_as_a_change(game):
    game.run(UPVAL)
    game.run('gate = require("gate") moved = upval(gate.pos, "aimMoved")')
    assert not game.eval('moved("1", "0")')          # under AIM_STEP
    assert game.eval('moved("10", "0")')
    assert game.eval('moved("179", "-180")') is False   # 1 degree across the wrap
    assert game.eval('moved(nil, "0")') and not game.eval('moved(nil, nil)')


def test_the_puppet_gets_the_senders_aim(game):
    _setup(game)
    game.run(UPVAL)
    game.run('a = makeChar(2) st = anim.newState()')
    game.run('anim.stamped(st, { fwd = 0, right = 0, up = 0, flags = "-", ladder = 0, aimP = -20, aimY = 5 })')
    game.run('clock = clock + 0.02 anim.applyPawn(st, a, nil, 0, false, nil, a.Mesh)')
    game.run('ov = upval(anim.applyPawn, "overrides")[st.pawnAi]')
    assert game.eval('ov.Pitch') == -20 and game.eval('ov.Yaw') == 5


def test_no_aim_from_an_older_game_leaves_the_blueprints_own(game):
    _setup(game)
    game.run(UPVAL)
    game.run('a = makeChar(2) st = anim.newState()')
    game.run('anim.stamped(st, { fwd = 0, right = 0, up = 0, flags = "-", ladder = 0 })')
    game.run('clock = clock + 0.02 anim.applyPawn(st, a, nil, 0, false, nil, a.Mesh)')
    game.run('ov = upval(anim.applyPawn, "overrides")[st.pawnAi]')
    assert game.eval('ov.Pitch') is None
