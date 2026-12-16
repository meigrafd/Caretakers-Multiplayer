"""zone.lua: who runs the creatures for whom (user 2026-12-08). The host
leads every player within RANGE of it; players farther off form zones of
their own, led by one of them, so players far away together share their
creatures. The host decides and sends the zones; each game's modules hear
when this game leads or follows (npc, swarms, ocean), and an unclaimed
machine runs in the leader's game (machines.lua)."""
from conftest import table

R = 30000


def _compute(game, pos, prev=None):
    game.run('zone = require("zone")')
    lua_pos = "{" + ",".join(f"[{s}]={{X={x},Y=0,Z=0}}" for s, x in pos.items()) + "}"
    lua_prev = "{" + ",".join(f"[{s}]={l}" for s, l in (prev or {}).items()) + "}"
    out = game.eval(f'zone.compute({lua_pos}, {lua_prev}, {R}, 1)')
    return {int(k): int(v) for k, v in out.items()}


def test_near_the_host_everyone_follows_the_host(game):
    assert _compute(game, {1: 0, 2: 25000, 3: -10000}) == {1: 1, 2: 1, 3: 1}


def test_players_far_off_together_share_one_leader(game):
    out = _compute(game, {1: 0, 2: 100000, 3: 110000, 4: 300000})
    assert out == {1: 1, 2: 2, 3: 2, 4: 4}


def test_the_edge_does_not_flap(game):
    # Leaving needs more than RANGE, coming back JOIN * RANGE.
    assert _compute(game, {1: 0, 2: 29000}, {2: 1}) == {1: 1, 2: 1}
    assert _compute(game, {1: 0, 2: 31000}, {2: 1}) == {1: 1, 2: 2}
    assert _compute(game, {1: 0, 2: 25000}, {2: 2}) == {1: 1, 2: 2}
    assert _compute(game, {1: 0, 2: 19000}, {2: 2}) == {1: 1, 2: 1}


def test_a_leader_stays_and_two_zones_meeting_become_one(game):
    # 3 led before; 2 joins it although its slot is lower.
    assert _compute(game, {1: 0, 2: 105000, 3: 100000}, {3: 3}) == {1: 1, 2: 3, 3: 3}
    # 2 and 3 led two zones and meet: the lower slot stays.
    assert _compute(game, {1: 0, 2: 100000, 3: 110000}, {2: 2, 3: 3}) == {1: 1, 2: 2, 3: 2}


def test_a_player_not_seen_keeps_its_zone(game):
    assert _compute(game, {1: 0, 2: 100000}, {2: 2, 3: 2}) == {1: 1, 2: 2, 3: 2}


GAME = '''
logs, sent = {}, {}
ROLE, ME = "host", 1
PLACES = { [1] = { X = 0, Y = 0, Z = 0 } }
local pawn = { IsValid = function() return true end, K2_GetActorLocation = function() return PLACES[ME] end }
local function doll(s) return { K2_GetActorLocation = function() return PLACES[s] end } end
peers = { each = function(fn) for s, _ in pairs(PLACES) do if s ~= ME then fn(s, doll(s)) end end end,
    find = function(s) return PLACES[s] ~= nil end }
fakeNet = { HOST = 1 }
function fakeNet.send(...) sent[#sent + 1] = table.concat({ ... }, "|") end
roles, joins = {}, {}
zone = require("zone")
zone.reset()
zone.init(function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end, function() return { Pawn = pawn } end,
    function() return ROLE end, peers, fakeNet, function() return 300 end)
zone.onRole(function(leader, slot) roles[#roles + 1] = tostring(leader) .. ":" .. slot end)
zone.onJoin(function(slot) joins[#joins + 1] = slot end)
T = 100
function go(s) for _ = 1, s or 1 do T = T + 1 zone.tick(T) end end
'''


def test_the_host_sends_the_zones_and_a_guest_takes_them(game):
    game.run(GAME)
    game.run('PLACES[2] = { X = 100000, Y = 0, Z = 0 } PLACES[3] = { X = 105000, Y = 0, Z = 0 } go()')
    assert [s for s in table(game.eval('sent'))] == ["zone|2:2,3:2"]
    assert table(game.eval('roles')) == ["true:1"]
    # A guest: slot 3 follows 2, slot 2 leads and hears that 3 joined.
    game.run('ROLE = "guest" ME = 3 fakeNet.me = 3 roles = {} zone.reset()')
    game.run('zone.handle({ "zone", "1", "2:2,3:2", from = 1 }) go()')
    assert table(game.eval('roles')) == ["false:2"]
    assert game.eval('zone.mate(2)') is True and game.eval('zone.mate(1)') is False
    game.run('ME = 2 fakeNet.me = 2 roles = {} zone.reset() zone.handle({ "zone", "1", "2:2,3:2", from = 1 }) go()')
    assert table(game.eval('roles')) == ["true:2"]
    assert table(game.eval('joins')) == [3]
    # Only the host's word counts.
    game.run('zone.handle({ "zone", "1", "", from = 3 }) go()')
    assert game.eval('zone.leader()') == 2


def test_without_a_word_from_the_host_a_guest_follows_the_host(game):
    game.run(GAME)
    game.run('ROLE = "guest" ME = 2 fakeNet.me = 2 go()')
    assert game.eval('zone.leader()') == 1
    assert table(game.eval('roles')) == ["false:1"]


# The modules' parts.

def test_leading_the_ocean_starts_the_areas_and_keeps_the_own_loot(game):
    from test_ocean import SETUP
    game.run(SETUP)
    game.run('''area = { name = "Area1", MaxToSpawnActive = 7 }
        function area:IsValid() return true end
        function area:GetFName() return { ToString = function() return self.name end } end
        areas[1] = area start(false) ocean.tick()''')
    assert game.eval('area.MaxToSpawnActive') == 0
    game.run('run(61) ocean.setRole(true) run(3)')
    assert game.eval('area.MaxToSpawnActive') == 7
    game.run('loot(2) run(10)')
    assert table(game.eval('gone')) == []                   # the leader's own
    game.run('ocean.setRole(false) run(61) loot(3) run(10)')
    assert table(game.eval('gone')) == [3]                  # following again: only the leader's
    assert game.eval('area.MaxToSpawnActive') == 0


def test_leading_the_swarms_keeps_the_own_creatures_and_asks_nobody(game):
    from test_swarm_guest import GUEST
    game.run(GUEST)
    game.run('scan() clock = clock + 30 swarms.setRole(true, 2) parts[5] = { X = 50, Y = 0, Z = 0 } scan() scan()')
    assert game.eval('parts[5] ~= nil') is True
    assert [s for s in game.eval('sent').values() if s.startswith("swg")] == []
    assert any(s.startswith("swn") for s in game.eval('sent').values())   # sent to its zone as the host did


def test_a_follower_takes_swarm_lines_only_from_its_leader(game):
    from test_swarm_guest import GUEST
    game.run(GUEST)
    game.run('package.loaded.zone = { leader = function() return 2 end, mate = function() return true end }')
    game.run('scan() swarms.handle({ "swn", "1", "900", "/Game/T.T", "1000", "0", "0", "0", "0", "0", "0", "0", "0", "1", "0", from = 1 }) scan()')
    assert game.eval('copyAt(1000)') is None                # the host is not this zone's leader
    game.run('swarms.handle({ "swn", "1", "901", "/Game/T.T", "2000", "0", "0", "0", "0", "0", "0", "0", "0", "1", "0", from = 2 }) scan()')
    assert game.eval('copyAt(2000) ~= nil') is True


def test_leading_the_npcs_lets_the_spawners_run(game):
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
    game.run('npc.setRole(true, 2)')
    assert game.eval('sp.MaxSpawn') == 3 and game.eval('sp.ToSpawn') == 2
    game.run('npc.setRole(false, 1) clock = clock + 2 npc.tick()')
    assert game.eval('sp.MaxSpawn') == 0


def test_a_follower_takes_npc_lists_only_from_its_leader(game):
    from test_npc_multi import _guest
    _guest(game)
    game.run('package.loaded.zone = { leader = function() return 3 end, mate = function() return true end }')
    game.run('npc.handle({ "npcbite", "1", "id7", "50", "0", "0", "0", "2", from = 1 })')
    assert game.eval('#damage') == 0                        # from the host: not this zone's


def test_coming_to_lead_kills_the_copies_of_the_old_leaders_swarm(game):
    # User 2026-12-08: kept, the copies were nobody's, stood still and showed
    # as glowing streaks.
    from test_swarm_guest import GUEST
    game.run(GUEST)
    game.run('swn("907", 1000) scan()')
    assert game.eval('copyAt(1000) ~= nil') is True
    game.run('swarms.setRole(true, 2) scan() scan()')
    assert game.eval('copyAt(1000)') is None and game.eval('crashes') == 0
    assert not any(l.startswith("swn|") for l in game.eval('sent').values())   # never told as this game's


def test_a_place_belongs_to_the_zone_of_the_player_nearest_to_it(game):
    # User 2026-12-08: the host's game, which loads a far zone's world too,
    # moved the guest's boat and sent the loot it found there as new.
    game.run(GAME)
    assert game.eval('zone.authorityAt({ X = 100000, Y = 0, Z = 0 })') == 1   # no zones yet: the host
    game.run('PLACES[2] = { X = 100000, Y = 0, Z = 0 } PLACES[3] = { X = 105000, Y = 0, Z = 0 } go()')
    game.run('zone.AUTH_EVERY = 0')
    assert game.eval('zone.authorityAt({ X = 104000, Y = 0, Z = 0 })') == 2
    assert game.eval('zone.authorityAt({ X = 1000, Y = 0, Z = 0 })') == 1
    assert game.eval('zone.ownsAt({ X = 104000, Y = 0, Z = 0 })') is False
    assert game.eval('zone.ownsAt({ X = 1000, Y = 0, Z = 0 })') is True
    # The guest leading the far zone owns its place.
    game.run('ROLE = "guest" ME = 2 fakeNet.me = 2 zone.reset() zone.AUTH_EVERY = 0')
    game.run('zone.handle({ "zone", "1", "2:2,3:2", from = 1 })')
    assert game.eval('zone.ownsAt({ X = 104000, Y = 0, Z = 0 })') is True
    assert game.eval('zone.ownsAt({ X = 1000, Y = 0, Z = 0 })') is False
