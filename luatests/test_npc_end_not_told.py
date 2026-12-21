"""A creature's end is told to the others by the game that runs it and by no
other (report 20261221-221004): props.lua sends a gone for every saved thing
removed here, the others remove what has that save id, and a creature has the
same id in every game. A guest removed its own hidden arch angel because the
angel had died in the host's game, and the wreck vanished from the deck in the
host's and the third player's game."""
from test_npc_far_dead import FAKES
from test_npc_hidden import GUEST
from test_npc_line import SETUP

CREATURES = '''
NPC = { IsValid = function() return true end }
StaticFindObject = function(path) if path == "/Script/Voyage.VoyageNPCBaseCharacter" then return NPC end end
-- A creature as the game knows it; thing: something else at an address.
function creature(a) function a:IsA(c) return c == NPC end return a end
function thing(addr)
    return { IsA = function() return false end, GetAddress = function() return addr end,
        GetFullName = function() return "BP_Crate_C /Game/Map.Map:PersistentLevel.Crate" end }
end
-- What props.lua asks while the game ends the actor (its EndPlay hook).
asked = {}
function ending(a)
    function a:K2_DestroyActor() asked[#asked + 1] = tostring(npc.endNotTold(self)) end
    return a
end
'''


def _guest(game):
    game.run(SETUP + GUEST + CREATURES)


def test_a_guests_own_hidden_creature_is_not_told(game):
    _guest(game)
    game.run('a = creature(own(5, 9000)) found = { a } step(2)')
    assert game.eval('a.hiddenInGame') is True
    assert game.eval('npc.endNotTold(a)') == "hidden here"


def test_its_stand_in_for_the_hosts_creature_is_not_told(game):
    _guest(game)
    game.run('a = creature(own(7, 9000)) found = { a } step(2)')       # the host lists id7
    assert not game.eval('a.hiddenInGame')
    assert game.eval('npc.endNotTold(a)') == "another game runs it"


def test_the_one_a_game_runs_itself_is_told(game):
    game.run(SETUP + CREATURES)
    game.run('npc.init(fakeNet, function() end, function() return { Pawn = nil } end, function() return clock end, function() end, true)')
    game.run('a = creature(makeShark(5)) found = { a } for _ = 1, 3 do clock = clock + 1.1 npc.tick() end')
    assert game.eval('npc.actors().id5') is not None
    assert game.eval('npc.endNotTold(a)') is None


def test_another_thing_at_a_marked_address_is_told(game):
    # The game gives a freed actor's address to the next one it makes.
    _guest(game)
    game.run('a = creature(own(5, 9000)) b = creature(own(7, 9001)) found = { a, b } step(2)')
    assert game.eval('npc.endNotTold(thing(9000))') is None
    assert game.eval('npc.endNotTold(thing(9001))') is None
    # And another creature at the hidden one's address, by its name.
    assert game.eval('npc.endNotTold(creature(own(6, 9000)))') is None


def test_the_own_one_removed_for_a_death_elsewhere_is_not_told(game):
    # Neither hidden nor a stand-in: the host's own, alive, the creature killed in a far zone.
    game.run(SETUP + FAKES + CREATURES)
    game.run('npc.init(fakeNet, function() end, function() return {} end, function() return clock end, function() end, true)')
    game.run('hp(7, 0, 3)')
    game.run('a = ending(creature(makeShark(7))) clock = 200 npc.removeFarDead({ a })')
    assert [game.eval('asked[1]'), game.eval('#asked')] == ["removed here for its death in another game", 1]
    # The mark is taken with the removal: the next creature there is its game's own.
    assert game.eval('npc.endNotTold(a)') is None
    game.run('package.loaded.store, package.loaded.lobby, package.loaded.zone = nil, nil, nil')
