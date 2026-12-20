"""The player character puppets (peers.lua PP, anim.applyPawn, audit #48):
the overrides the anim blueprint hook writes, their clean-up when a player
leaves, the movement component's velocity in the world frame, montages from
amon, and the tick that rebuilds a broken character and spaces its spawns.

The fake character is test_peers_frame.py's makePuppet; the game is not
called, so these show only that the Lua logic does what the assumed calls
need (whether the blueprint reads these fields is for the game to show)."""
import math

import pytest

from test_peers_frame import _errors, _setup

GAIT = '''
-- A pos line with the gait (anim.fields): fwd, right, up, flags, ladder.
function posg(id, st, x, y, yaw, flags, fwd, right)
    seq = seq + 1
    peers.onPos({ "pos", tostring(seq), string.format("%.3f", st), tostring(x), tostring(y), "0", tostring(yaw),
        "", "", "", "", "", tostring(fwd or 0), tostring(right or 0), "0", flags, "0", from = id })
end
FIELDS = { "Sprinting", "IsCrouching", "IsFalling", "IsSwimming", "IsDiving", "IsClimbingLadder",
    "IsUsingLadder", "ClimbLadderSpeed", "IsAlive", "CraftWeight" }
function clearFields(ai) for _, k in ipairs(FIELDS) do ai[k] = nil end end
function written(ai) local n = 0 for _, k in ipairs(FIELDS) do if ai[k] ~= nil then n = n + 1 end end return n end
'''


def _start(game):
    _setup(game)
    game.run(GAIT)


def _walk(game, ids, t0, t1, flags="-", yaw=0, vx=300.0, vy=0.0, ticks=True):
    """pos lines with the gait at 30 Hz, frames every 16 ms, ticks every 50 ms."""
    t, step = t0, 0.004
    next_pos, next_frame, next_tick = t0, t0, t0 + 0.007
    while t < t1:
        game.run(f'clock = {t}')
        if t >= next_pos:
            for i in ids:
                x, y = vx * (t - t0), vy * (t - t0)
                game.run(f'posg({i}, {t}, {x}, {y}, {yaw}, "{flags}", 300, 0)')
            next_pos += 1 / 30
        if t >= next_frame:
            game.run('peers.frame()')
            next_frame += 0.016
        if ticks and t >= next_tick:
            game.run('peers.tick()')
            next_tick += 0.05
        t += step


def test_the_override_goes_to_the_puppets_anim_instance_only(game):
    _start(game)
    game.run('a = makePuppet(2)')
    _walk(game, [2], 100, 101, flags="SC")
    game.run('runHooks(a.ai)')
    assert game.eval('a.ai.Sprinting') is True and game.eval('a.ai.IsCrouching') is True
    assert game.eval('a.ai.IsFalling') is False and game.eval('a.ai.IsAlive') is True
    assert game.eval('a.ai.CraftWeight') == 0
    # This player's own character runs the same blueprint: nothing written there.
    game.run('own_ai = { GetAddress = function() return 1 end } runHooks(own_ai)')
    assert game.eval('written(own_ai)') == 0
    # The gait changes: the next update carries it.
    _walk(game, [2], 101, 101.5, flags="FX")
    game.run('runHooks(a.ai)')
    assert game.eval('a.ai.Sprinting') is False and game.eval('a.ai.IsFalling') is True
    assert game.eval('a.ai.IsAlive') is False
    assert _errors(game) == []


def test_a_leaving_player_takes_only_its_own_override(game):
    _start(game)
    for i in range(2, 9):
        game.run(f'p{i} = makePuppet({i})')
    _walk(game, list(range(2, 9)), 100, 100.5, flags="S")
    game.run('peers.remove(5)')
    for i in range(2, 9):
        game.run(f'clearFields(p{i}.ai) runHooks(p{i}.ai)')
    for i in range(2, 9):
        assert game.eval(f'written(p{i}.ai)') == (0 if i == 5 else 10), i
    assert game.eval('p5.destroyed') is True
    assert _errors(game) == []


def test_a_new_world_drops_every_override(game):
    _start(game)
    game.run('a = makePuppet(2) b = makePuppet(3)')
    _walk(game, [2, 3], 100, 100.5, flags="S")
    game.run('peers.worldLeft() clearFields(a.ai) clearFields(b.ai) runHooks(a.ai) runHooks(b.ai)')
    assert game.eval('written(a.ai)') == 0 and game.eval('written(b.ai)') == 0


@pytest.mark.parametrize("yaw", [30, 90])
def test_velocity_goes_to_the_movement_component_in_the_world_frame(game, yaw):
    _start(game)
    game.run(f'a = makePuppet(2) a.yaw = {yaw} st = anim.newState()')
    game.run('anim.applyPawn(st, a, { fwd = 200, right = -50, up = 10 }, 0, false, nil)')
    r = math.radians(yaw)
    want = (200 * math.cos(r) + 50 * math.sin(r), 200 * math.sin(r) - 50 * math.cos(r), 10)
    for field in ('a.CharacterMovement.Velocity', 'a.CharacterMovement.Acceleration',
                  'a.RootComponent.ComponentVelocity'):
        got = tuple(game.eval(f'{field}.{k}') for k in "XYZ")
        assert got == pytest.approx(want, abs=1e-6), field


def test_a_walking_puppet_moves_its_legs_the_way_it_goes(game):
    # Facing +Y (yaw 90) and walking along +X: sideways for the sender, and
    # the velocity the blueprint reads points along +X in the world.
    _start(game)
    game.run('a = makePuppet(2)')
    _walk(game, [2], 100, 101.5, yaw=90, vx=300)
    v = [game.eval(f'a.CharacterMovement.Velocity.{k}') for k in "XYZ"]
    assert v[0] == pytest.approx(300, rel=0.1)
    assert abs(v[1]) < 15 and abs(v[2]) < 1
    assert _errors(game) == []


def test_a_montage_from_amon_plays_once_on_the_anim_instance(game):
    _start(game)
    game.run('a = makePuppet(2)')
    _walk(game, [2], 100, 100.3)
    game.clock = 100.0
    game.run('anim.handle({ "amon", "1", "/Game/Anim/M_Swing.M_Swing", from = 2 })')
    game.clock = 102.0                  # the delay has passed
    _walk(game, [2], 100.3, 100.6)
    assert game.eval('#a.montages') == 1
    assert game.eval('a.montages[1].path') == "/Game/Anim/M_Swing.M_Swing"
    assert _errors(game) == []


SPAWN = '''
T = 1000
os.time = function() return T end
SPAWNS, FAIL_SPAWN = 0, false
local cls_world = {}
function cls_world:SpawnActor(cls, loc, rot)
    SPAWNS = SPAWNS + 1
    if FAIL_SPAWN then return nil end
    local made = makeChar(2)
    made.ai.addr = 7000 + 100 * SPAWNS
    last = made
    return made
end
local me = { IsValid = function() return true end, K2_GetActorLocation = function() return own end,
    GetWorld = function() return cls_world end }
peers.init(function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end,
    function() return { Pawn = me, IsValid = function() return true end, GetControlRotation = function() return { Pitch = 0, Yaw = camYaw or 0, Roll = 0 } end,
        PlayerCameraManager = { GetCameraLocation = function() return { X = camX or 0, Y = 0, Z = 0 } end } } end,
    function() return clock end, function() end, "main")
peers.ensure(2)
'''


def test_the_tick_spawns_a_character_and_rebuilds_a_dead_one(game):
    _start(game)
    game.run(SPAWN)
    _walk(game, [2], 100, 100.5, flags="S")
    assert game.eval('SPAWNS') == 1
    game.run('first = last')
    assert game.eval('peers.find(2).puppet == first')
    assert game.eval('first.moves') > 10
    game.run('first.alive = false')
    # Dead, but spawned less than PP.RETRY (5 s) ago: kept for now.
    _walk(game, [2], 100.5, 102, flags="S")
    assert game.eval('SPAWNS') == 1 and not game.eval('first.destroyed')
    game.run('T = T + 5')
    _walk(game, [2], 102, 103.2, flags="S")
    assert game.eval('SPAWNS') == 2 and game.eval('first.destroyed') is True
    assert game.eval('peers.find(2).puppet == last and last ~= first')
    # The old character's override went with it; the new one has its own.
    game.run('clearFields(first.ai) runHooks(first.ai) runHooks(last.ai)')
    assert game.eval('written(first.ai)') == 0 and game.eval('written(last.ai)') == 10
    assert any("dead, rebuilt" in l for l in _logs(game))
    assert _errors(game) == []


def test_a_failed_spawn_is_tried_again_only_after_the_retry_gap(game):
    _start(game)
    game.run(SPAWN)
    game.run('FAIL_SPAWN = true')
    _walk(game, [2], 100, 102, flags="-")
    assert game.eval('SPAWNS') == 1 and game.eval('peers.find(2).puppet') is None
    game.run('T = T + 4')
    _walk(game, [2], 102, 103, flags="-")
    assert game.eval('SPAWNS') == 1
    game.run('T = T + 1 FAIL_SPAWN = false')
    _walk(game, [2], 103, 103.5, flags="-")
    assert game.eval('SPAWNS') == 2 and game.eval('peers.find(2).puppet == last')
    assert _errors(game) == []


def _logs(game):
    from conftest import table
    return table(game.eval('logs'))


@pytest.mark.parametrize("how,why", [
    ("first.Mesh.IsSimulatingPhysics = function() return true end", "ragdoll"),
    ("first.Mesh.K2_GetComponentLocation = function() return { X = 500, Y = 0, Z = 0 } end", "body far away"),
])
def test_a_ragdoll_or_a_body_far_from_its_actor_is_rebuilt_in_one_tick(game, how, why):
    # PP.broken: not only death; the old character goes and the new one
    # comes in the same tick (one spawn per tick for all players).
    _start(game)
    game.run(SPAWN)
    _walk(game, [2], 100, 100.5, flags="S")
    game.run('first = last')
    game.run(how)
    game.run('T = T + 5')
    game.run('clock = 102 peers.tick()')
    assert game.eval('first.destroyed') is True
    assert game.eval('SPAWNS') == 2 and game.eval('peers.find(2).puppet == last and last ~= first')
    assert any(f"{why}, rebuilt" in l for l in _logs(game))
    assert _errors(game) == []


def test_a_sound_character_is_kept_and_checked_at_most_once_a_second(game):
    _start(game)
    game.run(SPAWN)
    _walk(game, [2], 100, 100.5, flags="S")
    game.run('first = last checks = 0')
    game.run('first.Mesh.IsSimulatingPhysics = function() checks = checks + 1 return false end')
    game.run('T = T + 10')
    _walk(game, [2], 100.5, 102.6, flags="S")
    assert game.eval('SPAWNS') == 1 and not game.eval('first.destroyed')
    assert 2 <= game.eval('checks') <= 3
    assert _errors(game) == []


def test_the_seat_animation_plays_once_and_stops_when_the_player_stands(game):
    _start(game)
    game.run('''a = makePuppet(2) st = anim.newState() plays, stops = 0, 0
        function a.ai:PlaySlotAnimationAsDynamicMontage() plays = plays + 1 end
        function a.ai:StopSlotAnimation() stops = stops + 1 end''')
    for _ in range(3):
        game.run('anim.applyPawn(st, a, nil, 0, true, nil)')
    assert game.eval('plays') == 1 and game.eval('stops') == 0
    game.run('anim.applyPawn(st, a, nil, 0, false, nil) anim.applyPawn(st, a, nil, 0, false, nil)')
    assert game.eval('plays') == 1 and game.eval('stops') == 1
    # A rebuilt character (resetPawn) has no seat animation yet: it plays again.
    game.run('anim.applyPawn(st, a, nil, 0, true, nil) anim.resetPawn(st) anim.applyPawn(st, a, nil, 0, true, nil)')
    assert game.eval('plays') == 3
    assert _errors(game) == []


def test_reset_pawn_drops_the_override_and_asks_for_the_anim_instance_again(game):
    _start(game)
    game.run('a = makePuppet(2)')
    _walk(game, [2], 100, 100.5, flags="S")
    game.run('clearFields(a.ai) runHooks(a.ai)')
    assert game.eval('written(a.ai)') == 10
    calls = game.eval('a.aiCalls')
    game.run('anim.resetPawn(peers.find(2).anim) clearFields(a.ai) runHooks(a.ai)')
    assert game.eval('written(a.ai)') == 0
    _walk(game, [2], 100.5, 100.6, flags="S")
    assert game.eval('a.aiCalls') > calls
    game.run('clearFields(a.ai) runHooks(a.ai)')
    assert game.eval('written(a.ai)') == 10
    assert _errors(game) == []


def test_a_spawned_character_carries_its_players_name_turned_to_the_camera(game):
    """The game's locator dots were never seen in the players' games (user 2026-12-10):
    each character gets the player's name above its head, turned every
    frame to face the own camera, and renamed with the player."""
    _start(game)
    game.run(SPAWN)
    game.run('peers.setName(2, "Anna")')
    _walk(game, [2], 100, 100.5, flags="S")
    tag = game.eval('last.tag')
    assert tag is not None and tag.text == "Anna"
    assert tag.cls == "/Script/Engine.TextRenderComponent"
    turns = tag.turns
    game.run('camYaw = 30 peers.frame()')
    assert tag.turns == turns + 1 and tag.yaw == 210
    game.run('peers.setName(2, "Bert")')
    assert tag.text == "Bert"
    assert _errors(game) == []


def test_a_name_tag_grows_with_the_distance_to_the_camera(game):
    """Hard to read from afar (user 2026-12-10): the name keeps about its
    near size on screen, up to a cap, and is not resized for small changes."""
    _start(game)
    game.run(SPAWN)
    game.run('peers.setName(2, "Anna")')
    _walk(game, [2], 100, 100.5, flags="S")
    tag = game.eval('last.tag')
    assert tag.size == 16
    game.run('camX = 1800 clock = clock + 1 peers.frame()')
    assert tag.size == 48
    game.run('camX = 1850 clock = clock + 1 peers.frame()')
    assert tag.size == 48
    game.run('camX = 100000 clock = clock + 1 peers.frame()')
    assert tag.size == 600
    game.run('camX = 100 clock = clock + 1 peers.frame()')
    assert tag.size == 16
    assert _errors(game) == []
