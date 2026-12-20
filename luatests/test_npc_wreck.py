"""npc.lua: a wreck at its owner is a wreck in every game (user 2026-12-20,
reports 20261220-221709 and -222348: a guest could not take a destroyed ball
robot nor an angel apart).
The game lets the dismantle tool work on a creature that died. A guest's copy
was only shown dead: alive with all its health, and no charge of the tool ever
began on it. The one copy the guest's own shots had killed after its owner's
death was taken apart half a minute later, came back as a fresh copy three
seconds on, and the wreck still lay at the host.
The copy now dies by the game's own damage when its owner says dead, with the
exp of that death not counted as this player's gain; a copy taken apart is
told to the game that runs the creature, which removes its wreck.
Mocks from test_npc_line.py."""
from test_npc_line import SETUP, _guest, _host

# A guest with the DLL's copy of the host's id7, and a combat subsystem that
# deals what it is asked to, less what the copy resists.
WRECK = '''
    spawns, made, ends = 0, {}, {}
    local nat = require("native")
    nat.spawnOn = true
    nat.keep = function(a) return { a = a } end
    nat.get = function(h) return h.a end
    nat.release = function() end
    nat.unwatchEnd = function() end
    nat.watchEnd = function(a, fn) ends[#ends + 1] = fn return #ends end
    nat.spawn = function()
        spawns = spawns + 1
        copy = makeShark(8 + spawns)
        shown = 0
        function copy:OnVisualizeDeath() shown = shown + 1 end
        made[copy:GetFullName():match("%S+%s+(%S+)")] = copy
        return copy
    end
    cls = { IsValid = function() return true end, GetAddress = function() return 7 end }
    dtype = { IsValid = function() return true end }
    StaticFindObject = function(path)
        if path == "/Game/NPC/BP_NPC_Shark.BP_NPC_Shark_C" then return cls end
        if path:find("BP_DamageTypePhysicalForce", 1, true) then return dtype end
        return made[path]
    end
    package.loaded.boat = { moveActor = function() end }
    dealt, resist = {}, 0
    combat = { DoDamage = function(_, a, by, with, dt, l, dir, dmg)
        dealt[#dealt + 1] = dmg
        a.health = math.max(0, a.health - dmg * (1 - resist))
    end }
    FindFirstOf = function(name) if name == "VoyageCombatSubsystem" then return combat end end
    mirrored = 0
    package.loaded.prog = { mirrored = function(fn) mirrored = mirrored + 1 return fn() end }
    toSlot = {}
    fakeNet.sendTo = function(slot, ...) toSlot[#toSlot + 1] = slot .. ">" .. table.concat({ ... }, "|") end
    seq = 10
    function line(health, class)
        seq = seq + 1
        clock = clock + 0.6
        npc.handle({ "npc", tostring(seq), "id7", class or "", "20", "0", "0", "0.0", "0", string.format("%.3f", clock), tostring(health), "0", from = 1 })
    end
    function dead() npc.handle({ "npchp", "9", "id7", "0", from = 1 }) end
    function later(s) clock = clock + s npc.tick() npc.sendStreams() end
    function apart() ends[#ends](0, "BP_Actor_Recycler_C.BP_Actor_Recycler_C:ExecuteUbergraph_BP_Actor_Recycler | main+1C5D5") end
    npc.handle({ "npcs", "5", "id7", from = 1 })
    line(100, "/Game/NPC/BP_NPC_Shark.BP_NPC_Shark_C")
    later(1)
'''


def _wreck(game):
    g = _guest(game)
    game.run(WRECK)
    assert game.eval('spawns') == 1
    return g


def test_the_copy_dies_here_when_its_owner_says_dead(game):
    _wreck(game)
    game.run('dead()')
    assert game.eval('copy.health') == 0
    assert list(game.eval('dealt').values()) == [100]    # what it had, by the game's own damage
    assert game.eval('shown') == 0                       # the game shows its own death


def test_the_exp_of_that_death_is_not_this_players_gain(game):
    """Else every enemy counted once for the one who killed it and once more
    for each other player (prog.lua adds up the guests' gains)."""
    _wreck(game)
    game.run('dead()')
    assert game.eval('mirrored') == 1


def test_it_dies_once(game):
    _wreck(game)
    game.run('dead() dead() line(0) later(1.1) later(1.1) line(0) later(3)')
    assert game.eval('#dealt') == 1 and game.eval('mirrored') == 1


def test_never_in_the_frame_hook_where_the_npc_lines_are_handled(game):
    """A death spawns and may load, and loading in the frame hook kills the
    game: a death that only an npc line tells waits for the tick."""
    _wreck(game)
    game.run('line(0)')
    assert game.eval('#dealt') == 0 and game.eval('copy.health') == 100
    game.run('later(1.1)')
    assert game.eval('copy.health') == 0


def test_one_dead_here_already_is_left(game):
    """The guest's own shots killed it a moment before the owner's word came."""
    _wreck(game)
    game.run('copy.health = 0 dead()')
    assert game.eval('#dealt') == 0 and game.eval('shown') == 0


def test_a_copy_that_resists_gets_twice_as_much_the_next_round(game):
    _wreck(game)
    game.run('resist = 0.5 dead()')
    assert game.eval('copy.health') == 50
    assert game.eval('shown') == 1                       # looks dead meanwhile
    game.run('later(1.1)')
    assert game.eval('copy.health') == 0
    assert list(game.eval('dealt').values()) == [100, 100]
    game.run('later(1.1) later(1.1)')
    assert game.eval('#dealt') == 2 and game.eval('shown') == 1


def test_one_that_cannot_be_hurt_is_shown_dead_and_left_after_six_rounds(game):
    """A round is a call into the game, and a wreck lies there for minutes."""
    _wreck(game)
    game.run('resist = 1 dead() for _ = 1, 20 do later(1.1) end')
    assert game.eval('#dealt') == game.eval('npc.WRECK.TRIES') == 6
    assert game.eval('copy.health') == 100 and game.eval('shown') == 1


def test_one_without_health_is_shown_dead_as_before(game):
    _wreck(game)
    game.run('function copy:GetHealth(h, m) h.Health = 0 m.MaxHealth = 0 return true end dead() dead()')
    assert game.eval('#dealt') == 0 and game.eval('shown') == 1


def test_a_round_that_fails_is_followed_by_the_next(game):
    _wreck(game)
    game.run('combat.DoDamage = function() error("boom") end dead() combat.DoDamage = function(_, a) a.health = 0 end later(1.1)')
    assert game.eval('copy.health') == 0


def test_a_wreck_taken_apart_here_is_told_to_the_game_that_runs_it(game):
    _wreck(game)
    game.run('dead() apart()')
    assert list(game.eval('toSlot').values()) == ["1>npcscrap|id7"]


def test_and_no_copy_of_it_is_made_again(game):
    """It came back three seconds later (22:23:37), alive, while the host's
    wreck still lay there."""
    _wreck(game)
    game.run('dead() apart() for _ = 1, 30 do line(0) later(2) end')
    assert game.eval('spawns') == 1


def test_until_the_leader_says_that_it_lives(game):
    _wreck(game)
    game.run('dead() apart() later(3) line(100) later(3)')
    assert game.eval('spawns') == 2


def test_or_its_list_has_dropped_it_and_has_it_again(game):
    _wreck(game)
    game.run('dead() apart() later(3)')
    game.run('npc.handle({ "npcs", "6", "", from = 1 }) later(3)')
    assert game.eval('npc.WRECK.key.id7') is None
    game.run('npc.handle({ "npcs", "7", "id7", from = 1 }) line(0, "/Game/NPC/BP_NPC_Shark.BP_NPC_Shark_C") later(3)')
    assert game.eval('spawns') == 2


def test_a_living_copy_taken_apart_is_none_of_this(game):
    _wreck(game)
    game.run('apart() later(3)')
    assert game.eval('#toSlot') == 0 and game.eval('spawns') == 2


def test_a_copy_the_game_removes_after_its_death_is_only_shown_dead_next_time(game):
    """Or it would die here, with its effects, every few seconds."""
    _wreck(game)
    game.run('dead() ends[#ends](0, "Pawn.Pawn:ReceiveTick | Voyage+1") later(3)')
    assert game.eval('spawns') == 2 and game.eval('#toSlot') == 0
    game.run('line(0) later(1.1) later(1.1)')
    assert game.eval('#dealt') == 1                      # the first copy's
    assert game.eval('copy.health') == 100 and game.eval('shown') == 1


def test_a_new_world_knows_none_of_it(game):
    _wreck(game)
    game.run('dead() apart() npc.reset()')
    assert game.eval('next(npc.WRECK.key)') is None and game.eval('next(npc.WRECK.at)') is None


# --- the game that runs the creature ------------------------------------------

HOSTED = '''
    shark = makeShark(7) found = { shark }
    npc.tick() npc.sendStreams()
    destroyed = {}
    package.loaded.persist = { destroy = function(a) destroyed[#destroyed + 1] = a found = {} return "DestroyActor" end }
    function scrap(from, key) return npc.handle({ "npcscrap", "1", key or "id7", from = from }) end
'''


def test_the_host_removes_the_wreck_a_guest_took_apart(game):
    _host(game)
    game.run(HOSTED + 'shark.health = 0')
    assert game.eval('scrap(2)') is True
    assert game.eval('#destroyed') == 1 and game.eval('destroyed[1] == shark')


def test_but_nothing_that_lives(game):
    _host(game)
    game.run(HOSTED)
    assert game.eval('scrap(2)') is True
    assert game.eval('#destroyed') == 0


def test_nor_what_it_does_not_have(game):
    _host(game)
    game.run(HOSTED + 'shark.health = 0')
    assert game.eval('scrap(2, "id99")') is True
    assert game.eval('#destroyed') == 0


def test_a_follower_removes_nothing_on_that_word(game):
    _guest(game)
    game.run(HOSTED + 'shark.health = 0')
    assert game.eval('scrap(3)') is True
    assert game.eval('#destroyed') == 0
