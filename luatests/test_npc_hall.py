"""npc.lua in a station's dry hall below sea level (reports 20261215-213501):
two ball robots went for the host only, a guest could not hurt them, and the
traps that let them out worked for the host only."""
import math

import pytest

from test_npc_multi import MULTI
from test_npc_line import SETUP, _lines

HALL = '''
ROBOT = "/Game/NPC/BP_NPC_Shark.BP_NPC_Shark_C"
DATA = "/Game/Data/NPCData/DA_Robot.DA_Robot"
OBJ = {}
local sfo = StaticFindObject
StaticFindObject = function(p) return OBJ[p] or sfo(p) end
function thing(name) return { IsValid = function() return true end, GetFullName = function() return "X " .. name end } end
OBJ[DATA], OBJ[ROBOT] = thing(DATA), thing(ROBOT)
OBJ["/Script/Voyage.VoyageNPCInterface:InitializeNPC"] = thing("init")
function robot(id, x, z)
    local a = makeShark(id)
    a.pos = { X = x or 0, Y = 0, Z = z or -1587 }
    a.bBallLocomotion, a.bLocked, a.bOverrideLocked = true, false, false
    a.NPCComponent = { NPCData = OBJ[DATA] }
    a.Controller.target = nil
    function a.Controller:SetCurrentTarget(t) self.CurrentTarget = t t.IsValid = function() return true end end
    function a.Controller:SetActorTickEnabled(v) self.ticks = v end
    function a.Controller:IsActorTickEnabled() return true end
    a.calls = {}
    function a:CallFunction(fn, d)
        assert(fn == OBJ["/Script/Voyage.VoyageNPCInterface:InitializeNPC"] and d == OBJ[DATA])
        self.calls[#self.calls + 1] = "init" self.health, self.maxHealth = 250, 250
    end
    function a:SetActorEnableCollision(v) self.collides = v end
    return a
end
-- As the game makes one: no health until it has its data.
function bare(id, x)
    local a = robot(id, x)
    a.health, a.maxHealth, a.NPCComponent = 0, 0, {}
    function a:GetHealth(h, m) h.Health, m.MaxHealth = self.health, self.maxHealth return true end
    return a
end
native = require("native")
native.spawnOn = true
made = {}
native.spawn = function(_, cls, l) made[#made + 1] = bare(700 + #made, l.X) return made[#made] end
kept = {}
native.keep = function(o) kept[#kept + 1] = o return #kept end
native.get = function(h) return kept[h] end
native.release = function() end
native.watchEnd = function() end
local fo = FindObjects
FindObjects = function(n, cls, ...) if cls == "VoyageNPCSpawnerActor" then return {} end return fo(n, cls, ...) end
ME = { pos = { X = 3000, Y = 0, Z = -1575 }, CharacterMovement = { MovementMode = 1 } }
function ME:IsValid() return true end
function ME:GetAddress() return 9000 end
function ME:K2_GetActorLocation() return self.pos end
ME.RootComponent = { GetAttachParent = function() return nil end }
swim = {}
npc.peers.swims = function(slot) return swim[slot] end
function step(n) for _ = 1, n or 1 do clock = clock + 0.6 npc.tick() end end
'''


def _start(game, host):
    game.run(SETUP + MULTI + HALL)
    if not host:
        game.run('fakeNet.me = 2')
    game.run('npc.init(fakeNet, function() end, function() return { Pawn = ME } end, function() return clock end,'
             ' function() end, %s)' % ("true" if host else "false"))
    return game


@pytest.fixture
def host(game):
    _start(game, True)
    game.run('r = robot(7) found = { r } swim[2], swim[3] = false, false')
    return game


@pytest.fixture
def guest(game):
    _start(game, False)
    game.run('npc.reset()')                              # following since now
    return game


def test_a_robot_below_sea_level_goes_for_the_nearer_guest(host):
    host.run('doll(2, 500, -1575) r.Controller.CurrentTarget = ME step(8)')
    assert host.eval('r.Controller.CurrentTarget == DOLLS[2]') is True


def test_a_shark_outside_leaves_a_guest_in_the_dry_hall_alone(host):
    host.run('''r.bBallLocomotion = false r.EnableMeleeAbility, r.MeleeAttack = true, { Damage = 50 }
        function r:GetMeleeAttackRange() return 400 end
        doll(2, 500, -1575) step(5) npc.handle({ "npchit", "1", "id7", "5", "1", from = 2 }) step(5)''')
    assert host.eval('#toSlot') == 0
    host.run('swim[2] = true npc.handle({ "npchit", "1", "id7", "5", "1", from = 2 }) step(5)')
    assert host.eval('toSlot[1]').startswith("2>npcbite|id7|50.0")


def test_shots_at_a_guest_are_counted_and_dealt_to_them(host):
    host.run('''gun = { TotalNumActivations = 40, WeaponData = { Attack = { Damage = 2 }, DirectionVariance = 0 } }
        function gun:IsValid() return true end
        r.BP_WeaponAbility_Common = gun
        doll(2, 500, -1575) r.Controller.CurrentTarget = ME step(8)''')
    assert host.eval('#toSlot') == 0                     # what it fired before is nobody's
    host.run('gun.TotalNumActivations = 43 step()')
    assert host.eval('toSlot[#toSlot]') == "2>npcbite|id7|6.00|0.0|0.0|-1587.0|2|c"
    host.run('step(3)')
    assert host.eval('#toSlot') == 1
    # Back on the host: the game itself deals those.
    host.run('DOLLS[2].at.X = 9000 step(2) gun.TotalNumActivations = 60 step(2)')
    assert host.eval('#toSlot') == 1


def test_the_spread_leaves_fewer_hits_far_off(host):
    near, far = host.eval('npc.hitShare(0.05, 500)'), host.eval('npc.hitShare(0.05, 5000)')
    assert near == 1 and math.isclose(far, 1 - math.sqrt(1 - 0.04), rel_tol=1e-9)


def _line(key, x, data=True):
    return ('npc.handle({ "npc", "1", "%s", ROBOT, "%d", "0", "-1587", "0", "0", "%%f", "250", "0", "00", %s, seq = 1, run = 1, '
            'from = 1, at = clock })' % (key, x, "DATA" if data else '""')) % 100


def test_a_fresh_copy_has_health_and_can_be_hit(guest):
    guest.run(_line("id7", 0) + ' npc.handle({ "npcs", "1", "id7", from = 1 }) step(4)')
    assert guest.eval('#made') == 1 and guest.eval('made[1].calls[1]') == "init"
    assert guest.eval('made[1].collides ~= false') is True


def test_without_data_a_copy_stays_out_of_reach_as_before(guest):
    guest.run(_line("id7", 0, False) + ' npc.handle({ "npcs", "1", "id7", from = 1 }) step(4)')
    assert guest.eval('#made[1].calls') == 0 and guest.eval('made[1].collides') is False


def _sprung(g):
    return [s for s in g.eval('toSlot').values() if "npcspring" in s]


def test_a_trap_set_off_by_a_guest_is_told_once(guest):
    guest.run('npc.handle({ "npcs", "1", "", from = 1 }) clock = clock + 40 step(2) found = { robot(8, 2500) } step(8)')
    assert _sprung(guest) == ["1>npcspring|/Game/NPC/BP_NPC_Shark.BP_NPC_Shark_C|/Game/Data/NPCData/DA_Robot.DA_Robot|2500.0|0.0|-1587.0|0.0"]


@pytest.mark.parametrize("what", [
    'found = { robot(8, 9000) }',                                             # far from this player
    'local s = robot(8, 2500) s.bBallLocomotion = false found = { s }',       # an animal
    'npc.stoppedSpawners.x = { 1, 1, at = clock + 1, loc = { X = 2000, Y = 0, Z = -1500 } } found = { robot(8, 2500) }',
])
def test_what_no_trap_made_is_not_told(guest, what):
    guest.run('npc.handle({ "npcs", "1", "", from = 1 }) clock = clock + 40 step(2) ' + what + ' step(8)')
    assert _sprung(guest) == []


def test_what_the_save_brought_is_not_told(guest):
    guest.run('npc.handle({ "npcs", "1", "", from = 1 }) found = { robot(8, 2500) } step(8)')
    assert _sprung(guest) == []


def test_the_leader_lets_one_robot_out_for_two_guests(host):
    host.run('''function spring(from, x) npc.handle({ "npcspring", "1", ROBOT, DATA, tostring(x), "0", "-1300", "90", from = from }) end
        spring(2, 1000) spring(3, 1200)''')
    assert host.eval('#made') == 1 and host.eval('made[1].health') == 250
    host.run('spring(2, 5000)')                          # the other one of the pair
    assert host.eval('#made') == 2
    host.run('made[1].health = 0 spring(3, 1000)')       # dead: the trap lets out the next
    assert host.eval('#made') == 3


def test_a_robot_that_gets_no_health_is_not_left_standing(host):
    host.run('''removed = 0 npc.removeActor = function() removed = removed + 1 end OBJ[DATA] = nil
        npc.handle({ "npcspring", "1", ROBOT, DATA, "0", "0", "0", "0", from = 2 })''')
    assert host.eval('removed') == 1


def test_a_guest_makes_nothing_for_another(guest):
    guest.run('npc.handle({ "npcspring", "1", ROBOT, DATA, "0", "0", "0", "0", from = 3 })')
    assert guest.eval('#made') == 0

