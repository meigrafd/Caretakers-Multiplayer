"""Lines at a creature and the game without TryEstablishConnection (2026-12-17).

A guest joined; its own line from the save, between the boat and the whale,
came out at the boat while the mod was plugging it (applyingCable). That
change was taken unsent and went out later with a change of length alone,
past every check, and the host removed the line in every game. An end that
comes out at a creature another game runs is not sent either: there the
creature is a copy put in place each frame. Update 8 removed
TryEstablishConnection; the mod asks the game once whether it is there."""
from test_power_gate import SETUP as GATE_SETUP
from test_unload_far import FAR, _lines

NPC = '''
npcOwner = {}
package.loaded.npc = {
    known = function(key) return npcOwner[key] ~= nil end,
    ownerOf = function(key) return npcOwner[key] end,
}
'''


def test_an_end_out_at_a_creature_another_game_runs_is_not_sent(game):
    game.run(GATE_SETUP + FAR + NPC)
    g = game.lua.globals()
    # Tank_1 (save id 11) stands in for the whale, run by the host (slot 1).
    game.run('npcOwner["id11"] = 1 fakeNet.me = 2')
    game.run('c1.bMooringCable = true place(c1, 400) poll() poll()')
    game.run('c1.socks.B = nil poll()')
    assert _lines(g, "i101") == []


def test_an_end_out_at_the_own_creature_is_sent(game):
    game.run(GATE_SETUP + FAR + NPC)
    g = game.lua.globals()
    game.run('npcOwner["id11"] = 1 c1.bMooringCable = true place(c1, 400) poll() poll()')
    game.run('c1.socks.B = nil poll()')
    assert len(_lines(g, "i101")) == 1


def test_a_plug_change_taken_unsent_goes_out_with_its_checks(game):
    game.run(GATE_SETUP + FAR)
    g = game.lua.globals()
    game.run('c1.bMooringCable = true place(c1, 230000) poll() poll()')
    told = len(_lines(g, "i101"))
    # The plugs the others know of differ from what this game read: far from
    # the player, the change is held back even when the length changes.
    game.run('c1.socks.A = nil poll() c1.Cable.CableLength = 3000 poll()')
    assert len(_lines(g, "i101")) == told


def test_the_game_is_asked_once_whether_it_has_try_establish(game):
    game.run(GATE_SETUP)
    game.run('''
asked = 0
local find = StaticFindObject
StaticFindObject = function(path)
    if path == "/Script/Voyage.ModulesConnectCable:TryEstablishConnection" then asked = asked + 1 return nil end
    return find(path)
end
''')
    assert game.eval('power.NP.hasTry()') is False
    assert game.eval('power.NP.hasTry()') is False
    assert game.eval('asked') == 1
