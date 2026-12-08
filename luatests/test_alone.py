"""alone.lua: a guest far from the host had no creatures at all (user
2026-12-08): they are the host's, and the host's game had nothing loaded
there. A guest more than FAR from the host's puppet for HOLD s is alone and
its own game keeps its creatures and loot; back within NEAR it is the host's
again. ocean.lua then keeps the guest's own loot and starts its areas again."""
from conftest import table

ALONE = '''
logs = {}
ME = { X = 0, Y = 0, Z = 0 }
HOST = { X = 0, Y = 0, Z = 0 }
ROLE = "guest"
local pawn = { IsValid = function() return true end, K2_GetActorLocation = function() return ME end }
local doll = { K2_GetActorLocation = function() return HOST end }
peers = { puppet = function(id) if id == 1 then return doll end end }
alone = require("alone")
alone.reset()
alone.init(function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end, function() return { Pawn = pawn } end,
    function() return ROLE end, peers, 1)
T = 100
function go(s) for _ = 1, s do T = T + 1 alone.tick(T) end end
'''


def test_far_from_the_host_for_a_while_a_guest_is_alone(game):
    game.run(ALONE)
    game.run('ME.X = 40000 go(3)')
    assert game.eval('alone.on()') is False                 # not yet HOLD
    game.run('go(3)')
    assert game.eval('alone.on()') is True
    game.run('ME.X = 25000 go(5)')
    assert game.eval('alone.on()') is True                  # between NEAR and FAR: stays
    game.run('ME.X = 15000 go(1)')
    assert game.eval('alone.on()') is False
    assert len([l for l in table(game.eval('logs')) if l.startswith("ensam")]) == 2


def test_a_short_trip_and_the_host_never_count(game):
    game.run(ALONE)
    game.run('ME.X = 40000 go(3) ME.X = 0 go(1) ME.X = 40000 go(3)')
    assert game.eval('alone.on()') is False
    game.run('ROLE = "host" ME.X = 90000 go(20)')
    assert game.eval('alone.on()') is False


def test_alone_the_guest_keeps_its_own_loot_and_its_areas_run(game):
    from test_ocean import SETUP
    game.run(SETUP + ALONE)
    game.run('''area = { name = "Area1", MaxToSpawnActive = 7 }
        function area:IsValid() return true end
        function area:GetFName() return { ToString = function() return self.name end } end
        areas[1] = area start(false) ocean.tick()''')
    assert game.eval('area.MaxToSpawnActive') == 0
    game.run('run(61) ME.X = 40000 go(6)')
    assert game.eval('alone.on()') is True
    game.run('loot(2) run(10)')
    assert table(game.eval('gone')) == []                   # kept while alone
    assert game.eval('area.MaxToSpawnActive') == 7          # its own number again
    game.run('ME.X = 0 go(1) run(10)')
    assert table(game.eval('gone')) == [2]                  # back near the host: the host's again
    assert game.eval('area.MaxToSpawnActive') == 0


def test_alone_the_guests_own_swarm_creatures_stay_and_none_go_to_the_host(game):
    from test_swarm_guest import GUEST
    game.run(GUEST)
    game.run('scan() clock = clock + 30 parts[5] = { X = 50, Y = 0, Z = 0 } parts[6] = { X = 4000, Y = 0, Z = 0 }')
    game.run('package.loaded.alone = { on = function() return true end } scan() scan()')
    assert game.eval('parts[5] ~= nil and parts[6] ~= nil') is True
    assert [s for s in game.eval('sent').values() if s.startswith("swg")] == []
    game.run('package.loaded.alone = { on = function() return false end } scan()')
    assert game.eval('parts[6]') is None                    # back near the host: removed
    assert any(s.startswith("swg") for s in game.eval('sent').values())   # the one beside the guest: its doing


def test_alone_the_guests_npc_spawners_run_again(game):
    from test_npc_multi import _guest
    _guest(game)
    game.run('''sp = { MaxSpawn = 3, ToSpawn = 2 }
        function sp:IsValid() return true end
        function sp:GetFullName() return "VoyageNPCSpawnerActor /Game/W.W:PersistentLevel.Sp1" end
        local fo = FindObjects
        FindObjects = function(a, cls, ...) if cls == "VoyageNPCSpawnerActor" then return { sp } end return fo(a, cls, ...) end
        local sfo = StaticFindObject
        StaticFindObject = function(p) if p == "/Game/W.W:PersistentLevel.Sp1" then return sp end return sfo(p) end
        clock = clock + 2 npc.tick()''')
    assert game.eval('sp.MaxSpawn') == 0 and game.eval('sp.ToSpawn') == 0
    game.run('package.loaded.alone = { on = function() return true end } clock = clock + 2 npc.tick()')
    assert game.eval('sp.MaxSpawn') == 3 and game.eval('sp.ToSpawn') == 2
    game.run('package.loaded.alone = { on = function() return false end } clock = clock + 2 npc.tick()')
    assert game.eval('sp.MaxSpawn') == 0
