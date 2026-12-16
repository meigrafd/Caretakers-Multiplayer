"""npc.lua with several guests (audit #68): a hit says who dealt it, the
same hit seen in two games counts once, a shark goes for the player who hit
it, only that player is bitten, a player who leaves is forgotten, and the
host's word (npcown, npcbite) counts only from the host."""
from test_npc_line import SETUP

MULTI = '''
DAMAGE = { IsValid = function() return true end }
StaticFindObject = function(path) if path:find("DamageType", 1, true) then return DAMAGE end end
damage = {}
COMBAT = {}
function COMBAT:DoDamage(target, instigator, causer, dt, l, dir, dmg)
    damage[#damage + 1] = { target = target, by = instigator, dmg = dmg }
end
FindFirstOf = function(cls) if cls == "VoyageCombatSubsystem" then return COMBAT end end
toSlot = {}
function fakeNet.sendTo(slot, kind, ...) toSlot[#toSlot + 1] = slot .. ">" .. table.concat({ kind, ... }, "|") end
-- The other players' puppets: slot -> actor; leave(slot) is peers.onLeave.
DOLLS, leaveFns = {}, {}
function doll(slot, x, z)
    local d = { at = { X = x, Y = 0, Z = z or -50 } }
    function d:GetAddress() return 5000 + slot end
    function d:K2_GetActorLocation() return self.at end
    d.RootComponent = { GetAttachParent = function() return nil end }
    DOLLS[slot] = d
    return d
end
npc.peers = {
    each = function(fn) for slot = 1, 8 do if DOLLS[slot] then fn(slot, DOLLS[slot]) end end end,
    puppet = function(slot) return DOLLS[slot] end,
    nearest = function() return nil end,
    onLeave = function(fn) leaveFns[#leaveFns + 1] = fn end,
}
function leave(slot) for _, fn in ipairs(leaveFns) do fn(slot) end DOLLS[slot] = nil end
function hit(from, dmg, own) npc.handle({ "npchit", "1", "id7", tostring(dmg), own and "1" or "0", from = from }) end
'''


def _host(game):
    game.run(SETUP)
    game.run(MULTI)
    game.run('npc.init(fakeNet, function() end, function() return {} end, function() return clock end,'
             ' function() end, true)')
    # A shark in the water, active here.
    game.run('''
        shark = makeShark(7)
        shark.pos = { X = 0, Y = 0, Z = -100 }
        shark.RootComponent = { GetAttachParent = function() return nil end }
        shark.EnableMeleeAbility = true
        shark.MeleeAttack = { Damage = 12 }
        function shark:GetMeleeAttackRange() return 2000 end
        targets = {}
        shark.Controller = { IsValid = function() return true end }
        function shark.Controller:SetCurrentTarget(t) targets[#targets + 1] = t end
        found = { shark }
        clock = clock + 5 npc.tick()
    ''')
    return game.lua.globals()


def _guest(game, me=2):
    game.run(SETUP)
    game.run(MULTI)
    game.run('fakeNet.me = %d' % me)
    game.run('pawn = { K2_GetActorLocation = function() return { X = 0, Y = 0, Z = 0 } end }')
    game.run('function pawn:GetComponentByClass() return { IsDead = function() return false end } end')
    game.run('npc.init(fakeNet, function() end, function() return { Pawn = pawn } end, function() return clock end,'
             ' function() end, false)')
    return game.lua.globals()


def test_the_same_hit_from_two_guests_counts_once(game):
    _host(game)
    game.run('hit(2, 10, false) hit(3, 10, false)')
    assert game.eval('#damage') == 1
    game.run('clock = clock + 1 hit(2, 10, true) hit(3, 10, true)')     # each its own shot
    assert game.eval('#damage') == 3
    game.run('clock = clock + 1 hit(2, 10, false) hit(2, 10, false)')   # one guest, two hits
    assert game.eval('#damage') == 5


def test_a_hit_is_dealt_by_the_senders_puppet(game):
    _host(game)
    game.run('d3 = doll(3, 4000) hit(3, 10, true)')
    assert game.eval('damage[1].by == d3') is True


def test_the_shark_goes_for_who_hit_it_and_bites_only_that_player(game):
    _host(game)
    game.run('doll(2, 500) doll(3, 1500)')
    game.run('clock = clock + 1 npc.tick()')
    assert game.eval('#targets') == 0                        # nobody hit it: it swims on
    game.run('hit(3, 10, true) clock = clock + 1 npc.tick()')
    assert game.eval('targets[#targets] == DOLLS[3]') is True
    bites = list(game.eval('toSlot').values())
    assert bites and all(b.startswith("3>npcbite|id7|") and b.endswith("|3") for b in bites)


def test_a_player_who_leaves_is_no_longer_hunted_or_remembered(game):
    _host(game)
    game.run('doll(2, 500) doll(3, 1500) hit(3, 10, true) clock = clock + 1 npc.tick()')
    game.run('toSlot = {} leave(3) clock = clock + 1 npc.tick()')
    assert list(game.eval('toSlot').values()) == []
    # A new player in slot 3 did not hit the shark.
    game.run('doll(3, 1500) clock = clock + 1 npc.tick()')
    assert list(game.eval('toSlot').values()) == []


def test_the_npcs_a_leaver_ran_come_back_to_the_host(game):
    _host(game)
    game.run('npc.owners()["id7"] = 3 sent = {} leave(3)')
    assert game.eval('npc.ownerOf("id7")') == 1
    assert any(l.startswith("npcown|id7|1|") for l in game.eval('sent').values())


def test_a_guest_takes_bites_and_owners_only_from_the_host(game):
    _guest(game, me=2)
    game.run('npc.handle({ "npcbite", "1", "id7", "20", "0", "0", "0", "2", from = 3 })')
    assert game.eval('#damage') == 0
    game.run('npc.handle({ "npcbite", "1", "id7", "20", "0", "0", "0", "4", from = 1 })')
    assert game.eval('#damage') == 0                           # another player's bite
    game.run('npc.handle({ "npcbite", "1", "id7", "20", "0", "0", "0", "2", from = 1 })')
    assert game.eval('#damage') == 1 and game.eval('damage[1].target == pawn') is True
    game.run('npc.handle({ "npcown", "1", "id7", "3", "0", "0", "0", "0", from = 3 })')
    assert game.eval('npc.ownerOf("id7")') == 1
    game.run('npc.handle({ "npcown", "1", "id7", "3", "0", "0", "0", "0", from = 1 })')
    assert game.eval('npc.ownerOf("id7")') == 3


def test_a_guest_ignores_hits_and_lists_from_other_guests(game):
    _guest(game, me=2)
    game.run('hit(3, 10, true)')
    assert game.eval('#damage') == 0
    assert game.eval('npc.handle({ "npcs", "1", "id9", from = 3 })') is True


def test_a_creatures_shot_at_a_puppet_goes_to_that_player(game):
    # The laser shark (user 2026-12-14): its beam hit the guest's puppet in
    # the host's game, the guest took nothing. Hits summed, sent with the tick.
    _host(game)
    game.run('d3 = doll(3, 1500) toSlot = {}')
    game.run('shark.Controller.CurrentTarget = d3 function d3:IsValid() return true end')
    assert game.eval('npc.puppetShot(d3, 4)') is True
    assert game.eval('npc.puppetShot(d3, 6)') is True
    assert game.eval('#toSlot') == 0
    game.run('npc.sendShots()')
    assert list(game.eval('toSlot').values()) == ["3>npcbite|id7|10.0|0.0|0.0|-100.0|3"]


def test_a_puppet_hit_while_no_creature_is_after_it_is_not_sent(game):
    _host(game)
    game.run('d3 = doll(3, 1500) toSlot = {}')
    assert game.eval('npc.puppetShot(d3, 4)') is True        # a puppet: never an NPC hit
    game.run('npc.sendShots()')
    assert game.eval('#toSlot') == 0
    game.run('other = { GetAddress = function() return 99 end }')
    assert game.eval('npc.puppetShot(other, 4)') is False
