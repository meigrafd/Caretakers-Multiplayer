"""npc.lua with several guests (audit #68): a hit says who dealt it, the
same hit seen in two games counts once, a creature goes for whom the game's own
sight picks, only that player is bitten, a player who leaves is forgotten, and the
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
    down = {},
    onPuppet = function(fn) puppetFn = fn end,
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


def test_a_puppet_is_shown_to_the_creatures_as_it_is_made(game):
    """The game registers a pawn with their sight itself, a puppet it does not:
    creatures went for the host only (found by Bemno)."""
    _host(game)
    game.run('''
        StaticFindObject = function(path)
            if path:find("AIPerceptionSystem", 1, true) then
                return { RegisterPerceptionStimuliSource = function(_, _, sense, who) shownTo, shown = sense, who return true end }
            end
            return path
        end
        puppetFn(2, {}, doll(2, 500))
    ''')
    assert game.eval('shown == DOLLS[2]') is True and game.eval('shownTo') == "/Script/AIModule.AISense_Sight"


ATTACK = '''
shark.AttackPoint = { K2_GetComponentLocation = function() return { X = MOUTH, Y = 0, Z = -50 } end }
MOUTH = 1400
function after(slot) shark.Controller.CurrentTarget = DOLLS[slot] if DOLLS[slot] then DOLLS[slot].IsValid = function() return true end end end
function run(seconds) for _ = 1, math.floor(seconds / 0.05 + 0.5) do clock = clock + 0.05 npc.tick() end return #toSlot end
'''


def test_the_shark_bites_whom_the_game_has_it_after_in_the_games_rhythm(game):
    _host(game)
    game.run(ATTACK + 'doll(2, 500) doll(3, 1500) after(3)')
    assert game.eval('run(5)') == 0                          # after it, but no attack yet
    assert game.eval('#targets') == 0                        # and the mod picks nothing
    game.run('shark.AttackingMelee = true')
    assert game.eval('run(0.4)') == 0
    assert game.eval('run(0.3)') == 1
    assert game.eval('toSlot[1]') == "3>npcbite|id7|12.0|1400.0|0.0|-50.0|3"
    assert game.eval('run(2.5)') == 1 and game.eval('run(0.5)') == 2
    game.run('MOUTH = 1000')                                 # it snaps at nothing
    assert game.eval('run(6)') == 2


def test_a_hit_the_game_itself_dealt_is_not_told_twice(game):
    _host(game)
    game.run(ATTACK + 'doll(3, 1500) after(3) run(1) shark.AttackingMelee = true run(0.3) '
             'npc.puppetShot(DOLLS[3], 12) run(0.5)')
    assert game.eval('#toSlot') == 1


def test_a_dead_player_is_left_alone(game):
    _host(game)
    game.run(ATTACK + '''doll(3, 1500).SurvivalComponent = { bIsDead = false, IsValid = function() return true end }
        after(3) shark.AttackingMelee = true npc.handle({ "npcdown", "1", "1", from = 3 }) run(3)''')
    assert game.eval('#toSlot') == 0 and game.eval('DOLLS[3].SurvivalComponent.bIsDead') is True
    game.run('npc.handle({ "npcdown", "1", "0", from = 3 }) run(3)')
    assert game.eval('#toSlot') >= 1 and game.eval('DOLLS[3].SurvivalComponent.bIsDead') is False


def test_a_player_says_once_that_it_died_and_lives_again(game):
    _guest(game)
    game.run('''DEAD = false
        body = { IsValid = function() return true end,
            GetComponentByClass = function() return { IsValid = function() return true end, IsDead = function() return DEAD end } end }
        function pawn:GetComponentByClass() return WHEEL and { IsValid = function() return false end } or body:GetComponentByClass() end
        function pawn:GetDriver() return body end
        said = {}
        fakeNet.send = function(kind, v) if kind == "npcdown" then said[#said + 1] = v end end
        function run() for _ = 1, 3 do clock = clock + 0.05 npc.sayDown() end return table.concat(said) end''')
    assert game.eval('run()') == ""
    assert game.eval('(function() DEAD = true return run() end)()') == "1"
    assert game.eval('(function() DEAD = false return run() end)()') == "10"
    # At the wheel the pawn is the boat, and the one who dies is its driver.
    assert game.eval('(function() WHEEL, DEAD = true, true return run() end)()') == "101"


def test_a_player_who_leaves_is_no_longer_hunted_or_remembered(game):
    _host(game)
    game.run(ATTACK + 'doll(2, 500) doll(3, 1500) after(3) shark.AttackingMelee = true npc.peers.down[3] = true run(1)')
    game.run('npc.peers.down[3] = nil leave(3) shark.Controller.CurrentTarget = nil')
    assert game.eval('run(4)') == 0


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
