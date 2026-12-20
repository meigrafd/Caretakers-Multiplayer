"""What a boat tows (tow.lua) and who runs it: a jet ski or a dead creature
on mooring lines runs in the game that moves the boat (user 2026-12-17: a dead
shark and a jet ski on lines held the barge, which swung round them; in the
boat's game they were copies with their physics off)."""
from test_npc_line import SETUP, _lines


def test_things_on_lines_straight_or_through_others_are_towed_by_their_boat(game):
    game.run('tow = require("tow")')
    game.run('function boatOf(s) if s:find("Barge", 1, true) then return "id5" end end')
    lines = "i9#MooringSocket|pBarge.Male_4#View|3;i-703#View|i9#MooringSocket|2;i-8#A|pQuay#B|1"
    g = game.lua.globals()
    g.LINES = lines
    game.run('by = tow.graph(LINES, boatOf)')
    assert game.eval('by["i9"]') == "id5"          # the jet ski, on the barge
    assert game.eval('by["i-703"]') == "id5"       # the shark, on the jet ski
    assert game.eval('by["i-8"]') is None          # tied to a quay, no boat
    assert game.eval('by["pQuay"]') is None


def test_the_walk_does_not_go_on_through_another_boat(game):
    game.run('tow = require("tow")')
    game.run('function boatOf(s) if s:find("Barge", 1, true) then return "id5" end'
             ' if s:find("Runner", 1, true) then return "id6" end end')
    g = game.lua.globals()
    g.LINES = "i9#M|pBarge.S#V|3;pBarge.T#V|pRunner.S#V|3;i4#M|pRunner.U#V|3"
    game.run('by = tow.graph(LINES, boatOf)')
    assert game.eval('by["i9"]') == "id5"
    assert game.eval('by["i4"]') == "id6"


WRECK = '''
fakeBoat = { mooringLines = "i7#VoyageModuleSocketView|pBarge.Male_4#View|3", ctl = 2 }
function fakeBoat.boatOfSocket(s) if s:find("Barge", 1, true) then return "id5" end end
function fakeBoat.controller(k) if k == "id5" then return fakeBoat.ctl end end
package.loaded.boat = fakeBoat
function giveMesh(a)
    a.Mesh = { sim = false }
    function a.Mesh:K2_GetComponentLocation() return { X = 1, Y = 2, Z = 3 } end
    function a.Mesh:SetAllBodiesSimulatePhysics(on) self.sim = on end
    function a.Mesh:WakeAllRigidBodies() end
    function a.Mesh:SetCollisionResponseToChannel() end
    return a
end
'''


def _host(game):
    game.run(SETUP + WRECK)
    game.run('npc.init(fakeNet, function() end, function() return {} end, function() return clock end,'
             ' function() end, true)')
    return game.lua.globals()


def test_the_host_hands_a_towed_wreck_to_the_game_that_moves_the_boat(game):
    g = _host(game)
    game.run('shark = giveMesh(makeShark(7)) shark.health = 0 found = { shark }')
    for i in range(10):
        game.run(f'clock = {100 + i * 0.1} npc.tick() npc.sendStreams()')
    assert game.eval('npc.ownerOf("id7")') == 2
    own = _lines(g, "npcown")
    assert own and own[-1][1] == "id7" and own[-1][2] == "2"
    # Back to the host once the line is gone.
    game.run('fakeBoat.mooringLines = ""')
    for i in range(10, 20):
        game.run(f'clock = {100 + i * 0.1} npc.tick()')
    assert game.eval('npc.ownerOf("id7")') == 1
    assert game.eval('shark.Mesh.sim') is True     # its ragdoll runs here again


def test_a_living_creature_on_a_line_stays_with_the_host(game):
    g = _host(game)
    game.run('shark = giveMesh(makeShark(7)) found = { shark }')
    for i in range(10):
        game.run(f'clock = {100 + i * 0.1} npc.tick() npc.sendStreams()')
    assert game.eval('npc.ownerOf("id7")') == 1
    assert not _lines(g, "npcown")


# A dead creature a player carries ------------------------------------------------

CARRY = '''
CARRIED, MOVED = nil, nil
package.loaded.props = { streamed = function() return CARRIED end, movedHere = function() return MOVED end }
fakeBoat.mooringLines = ""
'''


def test_the_host_hands_a_carried_wreck_to_the_carriers_game(game):
    # Run at the host and moved by a guest's hand, the two places drove each
    # other on: the shark flew 90 m off in 14 s (report 20261219-212202).
    g = _host(game)
    game.run(CARRY + 'shark = giveMesh(makeShark(7)) shark.health = 0 found = { shark }')
    game.run('CARRIED = { [shark:GetAddress()] = 3 }')
    for i in range(10):
        game.run(f'clock = {100 + i * 0.1} npc.tick() npc.sendStreams()')
    assert game.eval('npc.ownerOf("id7")') == 3
    own = _lines(g, "npcown")
    assert own and own[-1][1] == "id7" and own[-1][2] == "3"
    # Back to the host once it has come to rest (the stream is over).
    game.run('CARRIED = nil')
    for i in range(10, 20):
        game.run(f'clock = {100 + i * 0.1} npc.tick()')
    assert game.eval('npc.ownerOf("id7")') == 1
    assert game.eval('shark.Mesh.sim') is True
    assert _lines(g, "npcown")[-1][2] == "1"


def test_a_living_creature_in_a_hand_stays_with_the_host(game):
    g = _host(game)
    game.run(CARRY + 'shark = giveMesh(makeShark(7)) found = { shark } CARRIED = { [shark:GetAddress()] = 3 }')
    for i in range(10):
        game.run(f'clock = {100 + i * 0.1} npc.tick() npc.sendStreams()')
    assert game.eval('npc.ownerOf("id7")') == 1
    assert not _lines(g, "npcown")


def test_in_a_hand_and_on_a_line_the_hand_decides(game):
    g = _host(game)
    game.run(CARRY + 'fakeBoat.mooringLines = "i7#VoyageModuleSocketView|pBarge.Male_4#View|3"')
    game.run('shark = giveMesh(makeShark(7)) shark.health = 0 found = { shark } CARRIED = { [shark:GetAddress()] = 3 }')
    for i in range(10):
        game.run(f'clock = {100 + i * 0.1} npc.tick() npc.sendStreams()')
    assert game.eval('npc.ownerOf("id7")') == 3


def test_a_body_in_this_players_hand_is_not_placed_from_the_stream(game):
    # From the grab on, before the leader's word: placed where the other game
    # has it, it was pulled out of the hand.
    game.run(SETUP)
    game.run('fakeNet.me = 2 npc.init(fakeNet, function() end, function() return { Pawn = nil } end,'
             ' function() return clock end, function() end, false)')
    game.run('''
        moves = 0
        package.loaded.boat = { moveActor = function() moves = moves + 1 end }
        MOVED = nil
        package.loaded.props = { movedHere = function() return MOVED end }
        StaticFindObject = function(path) if copy and copy:GetFullName():match("%S+%s+(%S+)") == path then return copy end end
        npc.handle({ "npcs", "5", "id7", from = 1 })
        npc.handle({ "npc", "7", "id7", "/Game/NPC/BP_NPC_Shark.BP_NPC_Shark_C", "20", "0", "0", "0.0", "0", "100.000", "100", "0", from = 1 })
        clock = 101 npc.tick()
        copy = makeShark(9)
        copy.CharacterMovement = {}
        found = { copy }
        clock = 102.1 npc.tick()
        function line(n, x, t) npc.handle({ "npc", tostring(n), "id7", "", tostring(x), "0", "0", "0.0", "0", t, "100", "0", from = 1 }) end
    ''')
    game.run('line(8, 40, "102.200") clock = 102.3 npc.frame()')
    assert game.eval('moves') >= 1
    before = game.eval('moves')
    game.run('MOVED = { copy:GetAddress() } clock = 102.45 npc.tick()')
    assert game.eval('npc.inHand["id7"]') is True
    game.run('line(9, 80, "102.400") clock = 102.5 npc.frame() line(10, 120, "102.500") clock = 102.6 npc.frame()')
    assert game.eval('moves') == before
    # Let go and at rest: placed again.
    game.run('MOVED = nil clock = 102.75 npc.tick()')
    assert game.eval('next(npc.inHand)') is None
    game.run('line(11, 160, "102.700") clock = 102.8 npc.frame()')
    assert game.eval('moves') > before
