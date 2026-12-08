"""anim.applyPawn's game calls per character puppet and frame (audit #50):
the anim instance is kept, the velocity written at most 30 times a second and
not at all while the puppet stands still, the overrides built only for a new
gait, the blueprint hook registered once; and peers spawns at most one
character per tick, so a join into a full session does not make seven in one.

Counting fakes: test_peers_frame.py's makeChar (GetAnimInstance, the axis
vectors and the Velocity writes are counted)."""
from test_peers_frame import _errors, _setup

FRAMES = '''
-- One second of frames at 60 a second for character a with state st.
function frames(n, vel, step)
    for _ = 1, n do
        clock = clock + (step or 1 / 60)
        anim.applyPawn(st, a, vel, 0, false, nil, a.Mesh)
    end
end
'''


def _start(game):
    _setup(game)
    game.run(FRAMES)
    game.run('a = makeChar(2) st = anim.newState()')


def test_a_still_puppet_costs_almost_no_game_calls(game):
    _start(game)
    # The smoothed speed never reaches 0 exactly: under 1 cm/s is still.
    game.run('frames(60, { fwd = 0.4, right = -0.3, up = 0.1 })')
    assert game.eval('a.velWrites') == 1                   # zero, once
    assert game.eval('a.vecCalls') == 0
    assert game.eval('a.aiCalls') <= 2                     # asked again after 1 s
    assert game.eval('a.CharacterMovement.Velocity.X') == 0
    game.run('frames(120, { fwd = 0, right = 0, up = 0 })')
    assert game.eval('a.velWrites') == 1 and game.eval('a.vecCalls') == 0
    assert game.eval('a.aiCalls') <= 4


def test_a_moving_puppet_gets_its_velocity_at_most_30_times_a_second(game):
    _start(game)
    game.run('frames(60, { fwd = 300, right = 0, up = 0 })')
    writes = game.eval('a.velWrites')
    assert 25 <= writes <= 31
    assert game.eval('a.vecCalls') == 2 * writes
    assert game.eval('a.CharacterMovement.Velocity.X') == 300
    # Stopping: zero is written (once), then nothing.
    game.run('frames(30, { fwd = 0.2, right = 0, up = 0 })')
    assert game.eval('a.CharacterMovement.Velocity.X') == 0
    game.run('w = a.velWrites frames(60, { fwd = 0.2, right = 0, up = 0 })')
    assert game.eval('a.velWrites - w') == 0


def test_the_anim_instance_is_asked_again_when_it_is_no_longer_valid(game):
    _start(game)
    game.run('frames(10, nil)')
    assert game.eval('a.aiCalls') == 1
    game.run('a.ai.IsValid = function() return false end')
    game.run('frames(1, nil)')
    assert game.eval('a.aiCalls') == 2


def test_overrides_are_built_only_for_a_new_gait(game):
    _start(game)
    game.run('''
        reads = 0
        function gait(flags)
            return setmetatable({ fwd = 0, right = 0, up = 0, ladder = 0 }, { __index = function(_, k)
                if k == "flags" then reads = reads + 1 return flags end
            end })
        end
        st.want = gait("S")
        frames(60, nil)
    ''')
    first = game.eval('reads')
    assert 0 < first <= 12                       # one build
    game.run('runHooks(a.ai)')
    assert game.eval('a.ai.Sprinting') is True
    game.run('st.want = gait("C") frames(60, nil) runHooks(a.ai)')
    assert game.eval('reads') <= 2 * first
    assert game.eval('a.ai.Sprinting') is False and game.eval('a.ai.IsCrouching') is True
    # No gait: no override; the same gait again: built again.
    game.run('w = st.want st.want = nil frames(1, nil) a.ai.IsCrouching = nil runHooks(a.ai)')
    assert game.eval('a.ai.IsCrouching') is None
    game.run('st.want = w frames(1, nil) runHooks(a.ai)')
    assert game.eval('a.ai.IsCrouching') is True


def test_the_blueprint_hook_is_registered_once_for_every_puppet(game):
    _start(game)
    game.run('b = makeChar(3) stb = anim.newState() stb.want = { fwd = 0, right = 0, up = 0, ladder = 0, flags = "S" }')
    game.run('frames(5, nil) for _ = 1, 5 do anim.applyPawn(stb, b, nil, 0, false, nil, b.Mesh) end')
    assert game.eval('#hooks') == 1
    # Both callbacks write the override (which of them runs after the
    # blueprint's update is for the game to show).
    game.run('hooks[1].pre({ get = function() return b.ai end })')
    assert game.eval('b.ai.Sprinting') is True
    game.run('b.ai.Sprinting = nil hooks[1].post({ get = function() return b.ai end })')
    assert game.eval('b.ai.Sprinting') is True


SPAWN = '''
SPAWNS = 0
local world = {}
function world:SpawnActor() SPAWNS = SPAWNS + 1 return makeChar(9) end
local me = { IsValid = function() return true end, K2_GetActorLocation = function() return own end,
    GetWorld = function() return world end }
peers.init(function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end,
    function() return { Pawn = me } end, function() return clock end, function() end, "main")
'''


def test_a_join_into_a_full_session_spawns_one_character_a_tick(game):
    _setup(game)
    game.run(SPAWN)
    for i in range(2, 9):
        game.run(f'peers.ensure({i}) clock = 100 pos({i}, 100, {i * 100}, 0, 0)')
    game.run('peers.tick()')
    assert game.eval('SPAWNS') == 1
    for n in range(2, 8):
        game.run('clock = clock + 0.05 peers.tick()')
        assert game.eval('SPAWNS') == n
    game.run('clock = clock + 0.05 peers.tick()')
    assert game.eval('SPAWNS') == 7
    standing = sum(1 for i in range(2, 9) if game.eval(f'peers.find({i}).puppet ~= nil'))
    assert standing == 7
    assert _errors(game) == []
