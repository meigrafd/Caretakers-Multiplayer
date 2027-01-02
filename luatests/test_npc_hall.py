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
-- The game's own AI has picked this player's puppet.
function AIM(slot) r.Controller:SetCurrentTarget(DOLLS[slot] or doll(slot, 500, -1575)) end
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
    game.run('r = robot(7) found = { r }')
    return game


@pytest.fixture
def guest(game):
    _start(game, False)
    game.run('npc.reset()')                              # following since now
    return game


# The DLL's hooks as native.lua asks for them: a hooked function's calls come as
# (lost, id, object, ...) from CoopNativeFnEvents, at most six at a time.
SHOTS = '''
hookedFn, calls = {}, {}
local shotFn = { IsValid = function() return true end, GetAddress = function() return 4242 end }
OBJ["/Game/Blueprints/Weapon/Abilities/BP_WeaponAbility_Common.BP_WeaponAbility_Common_C:OnAbilityActivated"] = shotFn
CoopNativeHooks = function() return true end
CoopNativeTrace = function() end
CoopNativeHookFn = function(addr, id) hookedFn[#hookedFn + 1] = { addr, id } return true end
CoopNativeFnEvents = function()
    local c = table.remove(calls, 1)
    if not c or not hookedFn[1] then return 0 end
    return 0, hookedFn[1][2], c
end
CoopNativeEnded = function() end
-- native.lua asked for the hooks before these mocks were there, and looks
-- functions up with the StaticFindObject of the moment it was loaded.
native.hooks()
native.hooksOn = true
for i = 1, 60 do
    local name = debug.getupvalue(native.onCall, i)
    if not name then break end
    if name == "rawFind" then debug.setupvalue(native.onCall, i, StaticFindObject) end
end
function ability(owner, addr, dmg, spread)
    local g = { WeaponData = { Attack = { Damage = dmg or 2 }, DirectionVariance = spread or 0 }, TotalNumActivations = 0 }
    function g:IsValid() return true end
    function g:GetAddress() return addr end
    function g:GetOwner() return owner end
    return g
end
-- The game fires n shots with this ability; the mod hears of them at its next pump.
function fire(g, n) for _ = 1, n or 1 do calls[#calls + 1] = g end native.pump() end
gun = ability(r, 501)
r.BP_WeaponAbility_Common = gun
'''


def _armed(host):
    host.run(SHOTS + 'AIM(2) step(8)')
    assert host.eval('#hookedFn') == 1 and host.eval('hookedFn[1][1]') == 4242
    return host


def test_shots_at_a_guest_are_heard_and_dealt_to_them(host):
    """User 2026-12-20: a ball robot did a guest no harm. Its shots were taken
    from a counter of the game's blueprint that the game never writes."""
    _armed(host)
    assert host.eval('#toSlot') == 0
    host.run('fire(gun, 3) step()')
    assert host.eval('toSlot[#toSlot]') == "2>npcbite|id7|6.00|0.0|0.0|-1587.0|2|c"
    host.run('step(3)')
    assert host.eval('#toSlot') == 1                     # each shot once


def test_the_games_counter_is_not_what_counts(host):
    """TotalNumActivations stays as it is in the game, and was all that was read."""
    _armed(host)
    host.run('gun.TotalNumActivations = 43 step(2)')
    assert host.eval('#toSlot') == 0
    host.run('fire(gun, 1) step()')
    assert host.eval('toSlot[#toSlot]').startswith("2>npcbite|id7|2.00|")


def test_what_it_fired_before_it_was_after_the_guest_is_nobodys(host):
    host.run(SHOTS + 'r.Controller.CurrentTarget = ME step(2) fire(gun, 5) AIM(2) step(8)')
    assert host.eval('#toSlot') == 0


def test_back_on_the_host_the_game_itself_deals_them(host):
    _armed(host)
    host.run('r.Controller.CurrentTarget = ME step(2)')
    host.run('fire(gun, 17) step(2)')
    assert host.eval('#toSlot') == 0
    # After the guest again: only what it fires from then on.
    host.run('AIM(2) step(3) fire(gun, 1) step()')
    assert host.eval('#toSlot') == 1 and host.eval('toSlot[1]').startswith("2>npcbite|id7|2.00|")


def test_each_ability_deals_its_own_damage(host):
    host.run(SHOTS + 'special = ability(r, 502, 30) r.BP_WeaponAbility_Special = special '
             'AIM(2) step(8)')
    host.run('fire(gun, 2) fire(special, 1) step()')
    got = sorted(host.eval('toSlot').values())
    assert got == ["2>npcbite|id7|30.00|0.0|0.0|-1587.0|2|s", "2>npcbite|id7|4.00|0.0|0.0|-1587.0|2|c"]


def test_a_players_own_shots_and_another_creatures_are_not_this_ones(host):
    _armed(host)
    host.run('mine = ability(ME, 777, 99) other = ability({ IsValid = function() return true end, '
             'GetAddress = function() return 31337 end }, 778, 99) fire(mine, 4) fire(other, 4) step(2)')
    assert host.eval('#toSlot') == 0


def test_an_ability_gone_by_the_time_it_is_told_counts_nothing(host):
    _armed(host)
    host.run('dead = ability(r, 501) dead.IsValid = function() return false end fire(dead, 2) step(2)')
    assert host.eval('#toSlot') == 0


def test_a_dead_creature_is_listened_to_no_more(host):
    _armed(host)
    host.run('r.health = 0 for _ = 1, 6 do clock = clock + 0.6 npc.tick() npc.sendStreams() end')
    assert host.eval('next(npc.fired)') is None and host.eval('next(npc.firedAt)') is None
    host.run('fire(gun, 2) step(3)')
    assert host.eval('#toSlot') == 0


def test_nor_one_whose_guest_has_left(host):
    _armed(host)
    host.run('DOLLS[2] = nil step(2)')
    assert host.eval('next(npc.fired)') is None and host.eval('next(npc.firedAt)') is None


def test_the_hook_is_asked_for_once(host):
    _armed(host)
    host.run('fire(gun, 1) step(20)')
    assert host.eval('#hookedFn') == 1


def test_without_the_dll_no_shot_is_heard_and_nothing_fails(host):
    host.run(SHOTS + 'native.hooksOn = false doll(2, 500, -1575) r.Controller.CurrentTarget = ME step(20)')
    assert host.eval('#hookedFn') == 0 and host.eval('#toSlot') == 0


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


def test_a_dead_one_taken_over_answers_the_world_as_before(guest):
    """Followed, its parts let boats and players through. Run here (carried, on a tow line) it fell through the deck."""
    guest.run("""
        FName = function(s) return s end
        local function part(name) local c = { answers = {} }
            function c:IsValid() return true end
            function c:GetFName() return { ToString = function() return name end } end
            function c:GetCollisionResponseToChannel(ch) return self.answers[ch] or 2 end
            function c:SetCollisionResponseToChannel(ch, v) self.answers[ch] = v end
            function c:IsSimulatingPhysics() return false end
            for _, n in ipairs({ "SetAllBodiesSimulatePhysics", "WakeAllRigidBodies", "SetSimulatePhysics" }) do c[n] = function() end end
            return c end
        local seen = {}
        local function find(fn, name, depth)
            if seen[fn] or depth > 4 then return end
            seen[fn] = true
            for i = 1, 250 do
                local n, v = debug.getupvalue(fn, i)
                if not n then break end
                if type(v) == "function" then
                    if n == name then return v end
                    local r = find(v, name, depth + 1)
                    if r then return r end
                end
            end
        end
        for _, f in pairs(npc) do if type(f) == "function" and not tame then seen = {} tame = find(f, "tame", 0) end end
        m = { Mesh = part("Mesh"), CapsuleComponent = part("Capsule"), IsValid = function() return true end, GetAddress = function() return 4711 end,
            GetHealth = function(_, h, x) x.MaxHealth = 100 return true end, SetActorTickEnabled = function() end, SetActorEnableCollision = function() end }
        m.K2_GetComponentsByClass = function() return { m.Mesh, m.CapsuleComponent } end
        function open() local n = 0 for _, p in ipairs({ m.Mesh, m.CapsuleComponent }) do for _, a in pairs(p.answers) do if a == 0 then n = n + 1 end end end return n end
        tame(m, "id7") FOLLOWED = open() npc.ownWreck(m, "id7") OWN = open()
    """)
    assert guest.eval("FOLLOWED") > 0 and guest.eval("OWN") == 0
