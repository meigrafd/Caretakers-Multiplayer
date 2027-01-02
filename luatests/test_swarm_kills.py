"""swarms.lua, guest (user 2026-12-15): creatures shot by a guest came back at
once. A copy that died with no killer named was nobody's kill, so the host's
lived on and the copy was made again; and what hatched from an egg sack in the
guest's game went to the host as the guest's doing, beside the host's own."""
import pytest

from test_swarm_guest import GUEST

KILLS = GUEST.replace('local pawn = {', '''
hooks = {}
RegisterHook = function(path, fn) hooks[path:match("[^:]+$")] = fn end
local find0 = StaticFindObject
StaticFindObject = function(path)
    if path:find("BP_EggSack01_C:ReceiveAnyDamage", 1, true) then return { IsValid = function() return true end } end
    if path == "/Game/W.W:PersistentLevel.Sack" then return SACK end
    return find0(path)
end
SACK = { EggSackInfo = { bDestroyed = false }, IsValid = function() return true end,
    GetFullName = function() return "BP_EggSack04_C /Game/W.W:PersistentLevel.Sack" end,
    K2_GetActorLocation = function() return v3(500, 0, 0) end, DestroyEgg = function(self) self.EggSackInfo.bDestroyed = true end }
CTRL = { IsValid = function() return true end, GetAddress = function() return 1 end,
    GetFName = function() return { ToString = function() return "PC" end } end,
    GetControlRotation = function() return { Pitch = 0, Yaw = 0, Roll = 0 } end,
    PlayerCameraManager = { GetCameraLocation = function() return v3(0, 0, 0) end } }
KILLER = nil
local get0 = h.GetParticle
function h:GetParticle(k) local p = get0(self, k) p.Instigator = { Get = function() return KILLER end } return p end
shots = { lastAt = nil }
package.loaded.shots = shots
local pawn = { IsValid = function() return true end, GetAddress = function() return 2 end,''').replace(
    'function() return { Pawn = pawn } end', 'function() CTRL.Pawn = pawn return CTRL end') + '''
-- The game kills a copy: the event first, then the particle is gone.
function die(x)
    local k = copyAt(x)
    hooks.OnParticleDeath_Event({ get = function() return h end }, nil, { get = function() return k end })
    parts[k] = nil
end
function count(kind) local n = 0 for _, l in ipairs(sent) do if l:sub(1, #kind + 1) == kind .. "|" then n = n + 1 end end return n end
'''


@pytest.fixture
def g(game):
    game.run(KILLS)
    game.run('scan() swn("900", 1000) scan()')
    return game


def test_a_nameless_death_where_i_shot_is_my_kill_and_stays_dead(g):
    g.run('clock = clock + 6 shots.lastAt = clock clock = clock + 0.2 die(1000) swp("900", 1000) scan()')
    assert g.eval('count("swk")') == 1
    assert g.eval('copyAt(1000)') is None
    g.run('swp("900", 1000) scan()')
    assert g.eval('copyAt(1000)') is None and g.eval('count("swk")') == 1


def test_a_shot_seen_a_tick_after_the_death_counts(g):
    g.run('die(1000) clock = clock + 0.05 shots.lastAt = clock scan()')
    assert g.eval('count("swk")') == 1


@pytest.mark.parametrize("before", [
    '',                                                        # no shot at all
    'shots.lastAt = clock clock = clock + 5',                  # long ago
    'shots.lastAt = clock CTRL.GetControlRotation = function() return { Pitch = 0, Yaw = 90, Roll = 0 } end',
    'shots.lastAt = clock CTRL.GetControlRotation = function() return { Pitch = 0, Yaw = 180, Roll = 0 } end',
    'shots.lastAt = clock CTRL.PlayerCameraManager = nil',     # no aim to be read
])
def test_any_other_nameless_death_is_left_to_the_host(g, before):
    g.run(before + ' die(1000) scan()')
    assert g.eval('count("swk")') == 0
    g.run('clock = clock + 6 swp("900", 1000) scan()')
    assert g.eval('copyAt(1000)') is not None                  # the host's lives


def test_a_named_killer_decides_as_before(g):
    g.run('shots.lastAt = clock KILLER = { IsValid = function() return true end, GetAddress = function() return 99 end,'
          ' GetFName = function() return { ToString = function() return "Other" end } end } die(1000) scan()')
    assert g.eval('count("swk")') == 0
    g.run('KILLER = CTRL swn("901", 2000) scan() die(2000) scan()')
    assert g.eval('count("swk")') == 1


def _hatch(g):
    g.run('for i = 1, 12 do parts[500 + i] = { X = 500 + i, Y = 0, Z = 0 } end scan()')


def test_what_hatches_from_a_sack_i_hit_is_not_sent(g):
    g.run('clock = clock + 21 hooks.ReceiveAnyDamage({ get = function() return SACK end }, { get = function() return 5 end }, nil,'
          ' { get = function() return CTRL end })')
    _hatch(g)
    assert g.eval('count("swg")') == 0 and g.eval('count("swe")') == 1
    assert g.eval('parts[501]') is None
    g.run('parts[501] = { X = 501, Y = 0, Z = 0 } scan()')      # filled up by the sack
    assert g.eval('count("swg")') == 0 and g.eval('parts[501]') is None


def test_what_hatches_from_a_sack_the_host_burst_is_not_sent(g):
    g.run('clock = clock + 21 swarms.handle({ "swed", "1", "/Game/W.W:PersistentLevel.Sack", "0", from = 1 })')
    _hatch(g)
    assert g.eval('count("swg")') == 0


def test_without_a_sack_my_own_animals_still_go_to_the_host(g):
    g.run('clock = clock + 21')
    _hatch(g)
    assert g.eval('count("swg")') == 12
    # A new world knows no sack of the old one.
    g.run('swarms.sackPlace(SACK, "x") swarms.reset()')
    assert g.eval('next(swarms.sackSeen)') is None


def test_a_thing_owned_by_my_pawn_is_my_kill(g):
    # A thrown or fired thing names itself as the killer; what owns it counts.
    g.run('KILLER = { IsValid = function() return true end, GetAddress = function() return 77 end,'
          ' GetFName = function() return { ToString = function() return "Grenade" end } end,'
          ' GetOwner = function() return CTRL.Pawn end } die(1000) scan()')
    assert g.eval('count("swk")') == 1


def test_a_named_killer_that_is_not_mine_is_noted_and_the_copy_comes_back(g):
    g.run('KILLER = { IsValid = function() return true end, GetAddress = function() return 99 end,'
          ' GetFName = function() return { ToString = function() return "Other" end } end,'
          ' GetOwner = function() return nil end } die(1000) scan()')
    assert g.eval('count("swk")') == 0
    assert g.eval('swarms.diedAt and next(swarms.diedAt) ~= nil') is True


def test_what_my_swarm_grenade_let_out_far_off_goes_to_the_host(g):
    g.run('clock = clock + 21 package.loaded.thrown = { swarmAt = function(x) return x == 1500 end }'
          ' parts[500], parts[501] = { X = 1500, Y = 0, Z = 0 }, { X = 1600, Y = 0, Z = 0 } scan()')
    assert g.eval('count("swg")') == 1 and g.eval('parts[501]') is None
