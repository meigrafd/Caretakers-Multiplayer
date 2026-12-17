"""anim.applyPawn on a ladder (user 2026-12-16: the figure was gone, only the
name was left). The blueprint's ladder state moves the body to the ladder it
knows, and a puppet's is the world's origin: never switched on, the climbing
sequence is played on the body instead."""
from test_peers_frame import _setup

CLIMB = '''
a = makeChar(2) st = anim.newState() plays, rates, stops = {}, {}, 0
objs = StaticFindObject
StaticFindObject = function(p) if p:find("Ladder") then return { path = p, IsValid = function() return true end } end return objs(p) end
ai = a.Mesh:GetAnimInstance()
function ai:PlaySlotAnimationAsDynamicMontage(asset, slot, _, _, rate, loops)
    plays[#plays + 1] = asset.path:match("Ladder_(%a+)")
    return { IsValid = function() return true end }
end
function ai:Montage_SetPlayRate(_, r) rates[#rates + 1] = r end
function ai:StopSlotAnimation() stops = stops + 1 end
function climb(speed, n, seated)
    for _ = 1, n or 1 do
        clock = clock + 1 / 60
        st.want = { fwd = 0, right = 0, up = 0, flags = speed and "L" or "-", ladder = speed or 0 }
        anim.applyPawn(st, a, nil, 0, seated or false, nil, a.Mesh, nil)
    end
end
'''


def _start(game):
    _setup(game)
    game.run(CLIMB)


def test_climbing_is_played_once_and_never_the_blueprints_ladder(game):
    _start(game)
    game.run('climb(100, 20)')
    assert game.eval('#plays') == 1 and game.eval('plays[1]') == "Climb" and game.eval('#rates') == 0
    src = (__import__("conftest").SCRIPTS / "anim.lua").read_text(encoding="utf-8")
    assert "o.IsClimbingLadder, o.IsUsingLadder, o.ClimbLadderSpeed = false, false, 0" in src


def test_standing_holds_the_pose_and_down_slides(game):
    _start(game)
    game.run('climb(100) climb(0, 5) climb(50, 5)')
    assert game.eval('#plays') == 1 and [game.eval(f'rates[{i}]') for i in (1, 2)] == [0, 0.5] and game.eval('#rates') == 2
    game.run('climb(-150)')
    assert game.eval('#plays') == 2 and game.eval('plays[2]') == "Slide"


def test_off_the_ladder_the_sequence_ends_once(game):
    _start(game)
    game.run('climb(100, 3) climb(nil, 5)')
    assert game.eval('stops') == 1
    game.run('climb(100)')
    assert game.eval('#plays') == 2


def test_not_while_seated(game):
    _start(game)
    game.run('climb(100, 3, true)')
    assert game.eval('plays[1]') != "Climb"
