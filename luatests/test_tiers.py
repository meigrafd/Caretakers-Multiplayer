"""Distance tiers (tiers.lua, peers.watchers/minDist2): far objects go out on
fewer stream lane runs, spread by a key hash; npc.lua never thins an NPC that
hunts, vehicles.lua never thins the driven vehicle, the first line or a driver
change, and a thinned vehicle still sends its reliable rest line."""

import pytest

from test_npc_line import SETUP as NPC_SETUP, _lines
from test_vehicle_lane import SETUP as VEH_SETUP


# --- tiers.lua -------------------------------------------------------------

def test_every_by_distance(game):
    t = game.require("tiers")
    every = lambda m: t.every((m * 100) ** 2)    # metres -> squared cm
    assert every(0) == 1 and every(39) == 1
    assert every(41) == 2 and every(99) == 2
    assert every(101) == 4 and every(249) == 4
    assert every(251) == 8 and every(5000) == 8
    assert game.eval('(require("tiers").every(math.huge))') == 8
    # Unknown (nil, NaN): full rate.
    assert game.eval('(require("tiers").every(nil))') == 1
    assert game.eval('(require("tiers").every(0/0))') == 1


def test_due_hits_exactly_one_run_in_every(game):
    game.run('tiers = require("tiers")')
    for every in (1, 2, 4, 8):
        for key in ("id7", "id12345", "v9", "p/Game/X.Y:Z"):
            hits = [r for r in range(1, 81) if game.eval(f'tiers.due({r}, "{key}", {every})')]
            assert len(hits) == 80 // every
            # Evenly spaced: never two in a row, never a longer hole.
            assert all(b - a == every for a, b in zip(hits, hits[1:]))


def test_hash_is_stable_and_spreads_keys(game):
    game.run('tiers = require("tiers")')
    assert game.eval('tiers.hash("id42")') == game.eval('tiers.hash("id42")')
    # The same in a fresh Lua state (another game computes the same phase).
    h = game.eval('tiers.hash("id42")')
    game.run('package.loaded.tiers = nil tiers = require("tiers")')
    assert game.eval('tiers.hash("id42")') == h
    phases = {game.eval(f'tiers.hash("id{i}") % 8') for i in range(1, 41)}
    assert len(phases) >= 6


# --- peers.watchers / minDist2 -----------------------------------------------

PEERS_SETUP = '''
StaticFindObject = function() return nil end
FName = function(s) return s end
package.preload.UEHelpers = function() return {} end
package.loaded.boat = { relaxOffset = function(o) return o end }
peers = require("peers")
peers.init(function() end, function() return {} end, function() return 100 end, function() end, "main")
'''


def test_min_dist2_reads_last_pos_and_unknown_counts_as_near(game):
    game.run(PEERS_SETUP)
    # Nobody else: nobody to send to.
    assert game.eval('peers.minDist2(peers.watchers({}), 0, 0, 0)') == float("inf")
    game.run('peers.ensure(2) peers.ensure(3)')
    # Slot 3 has sent no pos yet: everything counts as near it.
    game.run('peers.find(2).wx, peers.find(2).wy, peers.find(2).wz = 30000, 0, 0')
    assert game.eval('peers.minDist2(peers.watchers({}), 0, 0, 0)') == 0
    game.run('peers.find(3).wx, peers.find(3).wy, peers.find(3).wz = 0, 4000, 300')
    assert game.eval('peers.minDist2(peers.watchers({}), 0, 0, 0)') == 4000 ** 2 + 300 ** 2
    # The out table is reused and trimmed when a player goes.
    game.run('ws = peers.watchers({}) peers.list[3] = nil ws2 = peers.watchers(ws)')
    assert game.eval('ws == ws2') and game.eval('#ws') == 1
    assert game.eval('peers.minDist2(ws, 0, 0, 0)') == 30000 ** 2
    # No place for the object: full rate.
    assert game.eval('peers.minDist2(ws, nil, 0, 0)') == 0


# --- npc.lua -----------------------------------------------------------------

FAKE_PEERS = '''
fakePeers = { at = {} }
function fakePeers.watchers(out)
    out = out or {}
    for i = #out, 1, -1 do out[i] = nil end
    for _, p in pairs(fakePeers.at) do out[#out + 1] = p end
    return out
end
function fakePeers.minDist2(ws, x, y, z)
    local best = math.huge
    for _, p in ipairs(ws) do
        local d2 = (p.wx - x) ^ 2 + (p.wy - y) ^ 2 + (p.wz - z) ^ 2
        if d2 < best then best = d2 end
    end
    return best
end
function fakePeers.each() end
function fakePeers.onLeave() end
function fakePeers.puppet(id) return nil end
'''


def _npc_host(game, peers=True):
    game.run(NPC_SETUP + FAKE_PEERS)
    if peers:
        game.run('npc.peers = fakePeers')
    game.run('npc.init(fakeNet, function() end, function() return {} end, function() return clock end,'
             ' function() end, true)')
    return game.lua.globals()


def _swim(game, n, start=100.0):
    """n lane runs 0.05 s apart, the shark moving 30 cm each."""
    for i in range(n):
        game.run(f'clock = {start + i * 0.05} shark.pos.X = shark.pos.X + 30 npc.tick() npc.sendStreams()')


@pytest.mark.parametrize("metres,every", [(10, 1), (60, 2), (150, 4), (400, 8)])
def test_moving_npc_line_rate_follows_the_nearest_player(game, metres, every):
    g = _npc_host(game)
    game.run(f'fakePeers.at[2] = {{ wx = 0, wy = {metres * 100}, wz = 0 }}')
    game.run('shark = makeShark(7) found = { shark }')
    _swim(game, 81)
    n = len(_lines(g, "npc"))
    # The first run sends (nothing was sent yet), then one in `every`.
    assert abs(n - (1 + 80 // every)) <= 1
    if every > 1:
        assert game.eval('npc.thinned') > 0


def test_nearest_of_several_players_decides(game):
    g = _npc_host(game)
    game.run('fakePeers.at[2] = { wx = 0, wy = 50000, wz = 0 } fakePeers.at[3] = { wx = 0, wy = 1000, wz = 0 }')
    game.run('shark = makeShark(7) found = { shark }')
    _swim(game, 40)
    assert len(_lines(g, "npc")) >= 39


def test_without_player_registry_nothing_is_thinned(game):
    g = _npc_host(game, peers=False)
    game.run('shark = makeShark(7) found = { shark }')
    _swim(game, 40)
    assert len(_lines(g, "npc")) == 40


def test_hunting_npc_is_never_thinned(game):
    g = _npc_host(game)
    # Far from everyone (by the registry's places) but hunting a player: the
    # hunt part turns it to the puppet slot 2 stands in (its puppet is near).
    game.run('''
        fakePeers.at[2] = { wx = 0, wy = 90000, wz = 0 }
        doll = { IsValid = function() return true end, GetAddress = function() return 77 end,
                 K2_GetActorLocation = function() return { X = 0, Y = 100, Z = -500 } end,
                 RootComponent = { GetAttachParent = function() return nil end } }
        function fakePeers.each(fn) fn(2, doll) end
        shark = makeShark(7) found = { shark }
        shark.pos.Z = -500
        shark.Controller.SetCurrentTarget = function() end
        shark.Controller.CurrentTarget = nil
        shark.EnableMeleeAbility = false
        function shark:GetMeleeAttackRange() return 200 end
    ''')
    # Provoked by slot 2 (a hit on the NPC the scan found), so the host hunts for it.
    game.run('clock = 99 npc.tick()')
    game.run('npc.handle({ "npchit", "", "id7", "10", "1", from = 2 })')
    _swim(game, 40)
    assert len(_lines(g, "npc")) >= 39
    assert game.eval('npc.thinned') == 0


def test_far_still_npc_keeps_its_keepalive(game):
    g = _npc_host(game)
    game.run('fakePeers.at[2] = { wx = 0, wy = 90000, wz = 0 }')
    game.run('shark = makeShark(7) found = { shark }')
    for i in range(80):                      # 4 s still
        game.run(f'clock = {100 + i * 0.05} npc.tick() npc.sendStreams()')
    n = len(_lines(g, "npc"))
    # NPC_KEEPALIVE 1 s, at most every=8 runs (0.4 s) late: 3-5 lines.
    assert 3 <= n <= 5


# --- vehicles.lua ---------------------------------------------------------------

def _veh_lines(g):
    n, i = 0, 1
    while g.sent[i] is not None:
        if g.sent[i] == "veh":
            n += 1
        i += 1
    return n


def _veh_setup(game):
    game.run(VEH_SETUP + FAKE_PEERS)
    game.run('''
        sure = {}
        function fakeNet.sendSure(kind, ...) sure[#sure + 1] = table.concat({ kind, ... }, "|") end
        vehicles.peers = fakePeers
        fakePeers.find = function(id) return fakePeers.at[id] end
        fakePeers.at[2] = { wx = 0, wy = 90000, wz = 0 }
        pawnNow = gyro
        vehicles.init(fakeNet, function() end, function() return { Pawn = pawnNow } end, function() return clock end, {})
    ''')
    return game.lua.globals()


def test_driven_vehicle_far_from_everyone_goes_on_every_fourth_run_at_most(game):
    # 900 m from the only other player the tiers say every 8th run; a driven
    # vehicle never goes past DRIVEN_FAR_STEP (the others must hear of its
    # driver within a second).
    g = _veh_setup(game)
    game.run('vehicles.tick()')                       # drives the gyro
    for i in range(40):
        game.run(f'clock = clock + 0.05 gyro.pos.X = gyro.pos.X + 30 vehicles.sendOwned()')
    assert game.eval('vehicles.DRIVEN_FAR_STEP') == 4
    assert 10 <= _veh_lines(g) <= 11
    assert game.eval('vehicles.thinned') >= 29


def test_driven_vehicle_with_a_player_near_is_not_thinned(game):
    g = _veh_setup(game)
    game.run('fakePeers.at[2] = { wx = 0, wy = 3000, wz = 0 } vehicles.tick()')
    for i in range(40):
        game.run(f'clock = clock + 0.05 gyro.pos.X = gyro.pos.X + 30 fakePeers.at[2].wx = gyro.pos.X vehicles.sendOwned()')
    assert _veh_lines(g) == 40
    assert game.eval('vehicles.thinned') == 0


def test_step_is_capped_and_unknown_is_full_rate(game):
    t = game.require("tiers")
    assert t.step(3000 ** 2, 4) == 1 and t.step(9000 ** 2, 4) == 2 and t.step(20000 ** 2, 4) == 4
    assert t.step(90000 ** 2, 4) == 4 and t.step(90000 ** 2, 2) == 2 and t.step(None, 4) == 1


def test_nearest2_reads_the_last_pos_and_takes_an_unknown_player_for_near(game):
    game.run('package.preload.UEHelpers = function() return {} end package.loaded.peers = nil P = require("peers")')
    game.run('P.list = {}')
    assert game.eval('P.nearest2(0, 0, 0)') == float("inf")           # nobody else
    game.run('P.list = { [2] = { wx = 300, wy = 400, wz = 0 }, [3] = { wx = 9000, wy = 0, wz = 0 } }')
    assert game.eval('P.nearest2(0, 0, 0)') == 250000
    assert game.eval('P.selfNearest2()') == 0                          # own place not read yet
    game.run('P.setSelf(9000, 0, 100)')
    assert game.eval('P.selfNearest2()') == 10000
    game.run('P.list[4] = {}')                                         # joining: no pos yet
    assert game.eval('P.nearest2(0, 0, 0)') == 0


def test_far_coasting_vehicle_is_thinned_and_still_sends_rest_and_exit(game):
    g = _veh_setup(game)
    game.run('vehicles.tick()')
    game.run('clock = clock + 0.05 gyro.pos.X = gyro.pos.X + 30 vehicles.sendOwned()')
    # Gets out: the driver change goes out at once (reliably), never thinned.
    game.run('pawnNow = nil clock = clock + 0.05 vehicles.tick() vehicles.sendOwned()')
    assert game.eval('#sure') == 1 and game.eval('sure[1]').split("|")[8] == "0"
    n0 = _veh_lines(g)
    # Coasts for 2 s, 400 m from the other player: every 8th run.
    for i in range(40):
        game.run('clock = clock + 0.05 gyro.pos.X = gyro.pos.X + 30 vehicles.sendOwned()')
    coast = _veh_lines(g) - n0
    assert 4 <= coast <= 6
    assert game.eval('vehicles.thinned') > 30
    # Comes to rest: the reliable rest line still comes, and then silence.
    for i in range(100):
        game.run('clock = clock + 0.05 vehicles.sendOwned()')
    # (And the word that it rests, test_vehicle_rests.py.)
    assert game.eval('#sure') == 3 and game.eval('sure[3]').split("|")[0] == "vrest"
    n = game.eval('#sent') + 0
    game.run('for i = 1, 20 do clock = clock + 0.05 vehicles.sendOwned() end')
    assert game.eval('#sent') == n


def test_near_coasting_vehicle_goes_at_full_rate(game):
    g = _veh_setup(game)
    game.run('fakePeers.at[2].wy = 500')
    game.run('vehicles.tick() pawnNow = nil clock = clock + 0.05 vehicles.tick() vehicles.sendOwned()')
    n0 = _veh_lines(g)
    for i in range(40):
        game.run('clock = clock + 0.05 gyro.pos.X = gyro.pos.X + 30 vehicles.sendOwned()')
    assert _veh_lines(g) - n0 == 40


# --- review fixes: pre-roll under thinning, the gate's gaps ---------------------

@pytest.mark.parametrize("still_runs", [52, 60])
def test_far_npc_starting_to_move_gets_its_preroll(game, still_runs):
    # Tier 8 (400 m): the gate steps every 8th run, 0.4 s apart, past
    # gate.PREROLL_GAP. The first moving line must still be preceded by the
    # still pose of the step just before (not the keepalive up to 1 s back).
    # 52 runs: the step before the motion sent nothing (the pre-roll line is
    # needed); 60: that step was a keepalive itself.
    g = _npc_host(game)
    game.run('fakePeers.at[2] = { wx = 0, wy = 40000, wz = 0 }')
    game.run('shark = makeShark(7) found = { shark }')
    for i in range(still_runs):
        game.run(f'clock = {100 + i * 0.05} npc.tick() npc.sendStreams()')
    _swim(game, 40, start=100 + still_runs * 0.05)
    lines = _lines(g, "npc")
    first = [i for i, ln in enumerate(lines) if ln[3] != "0"][0]
    pre, mov = lines[first - 1], lines[first]
    assert pre[3] == "0"
    # One tier step (8 runs of 0.05 s) before the moving line, not more.
    assert float(mov[8]) - float(pre[8]) == pytest.approx(0.4, abs=0.06)
    if still_runs == 52:
        # Sent together with the moving line: the pre-roll, not a keepalive.
        assert float(lines[first - 2][8]) < float(pre[8]) - 0.5

def test_far_npc_window_follows_the_tier(game):
    _npc_host(game)
    game.run('fakePeers.at[2] = { wx = 0, wy = 40000, wz = 0 }')
    game.run('shark = makeShark(7) found = { shark }')
    for i in range(20):
        game.run(f'clock = {100 + i * 0.05} npc.tick() npc.sendStreams()')
    gates = '''(function()
        local up = 1
        while true do
            local name, val = debug.getupvalue(npc.sendStreams, up)
            if not name then return nil end
            if name == "onThisRun" then
                local u2 = 1
                while true do
                    local n2, v2 = debug.getupvalue(val, u2)
                    if not n2 then return nil end
                    if n2 == "npcGates" then return v2["id7"].window end
                    u2 = u2 + 1
                end
            end
            up = up + 1
        end end)()'''
    assert game.eval(gates) == 8
    # The player comes near: full rate, but the step before was 8 runs back.
    game.run('fakePeers.at[2].wy = 500')
    game.run('clock = 101 npc.tick() npc.sendStreams()')
    assert game.eval(gates) == 8
    game.run('clock = 101.05 npc.tick() npc.sendStreams()')
    assert game.eval(gates) == 1


def _moved(a, b):
    return (abs(float(a[3]) - float(b[3])) >= 1 or abs(float(a[4]) - float(b[4])) >= 1
            or abs(float(a[5]) - float(b[5])) >= 1 or abs(float(a[6]) - float(b[6])) >= 0.1)


@pytest.mark.parametrize("step_cm,every_s,turn", [(2, 0.2, 0), (0, 0.05, 0.1), (1, 0.05, 0)])
def test_near_slow_npc_keeps_the_base_delay(game, step_cm, every_s, turn):
    # A slow NPC next to the other player (crab, idling fish, a shark turning
    # a few degrees a second): its lines go through the gate, the gaps are the
    # gate's. The receiver's delay stays RENDER_DELAY (0.15) by the gaps alone
    # (near not even passed).
    g = _npc_host(game)
    game.run('fakePeers.at[2] = { wx = 0, wy = 500, wz = 0 }')
    game.run('shark = makeShark(7) found = { shark }')
    runs_per_step = round(every_s / 0.05)
    for i in range(200):
        if i % runs_per_step == 0:
            game.run(f'shark.pos.X = shark.pos.X + {step_cm} shark.yaw = shark.yaw + {turn}')
        game.run(f'clock = {100 + i * 0.05} npc.tick() npc.sendStreams()')
    lines = _lines(g, "npc")
    game.run('interp = require("interp") s = interp.new(0.15)')
    prev = None
    for ln in lines:
        game.run(f'interp.note(s, {ln[8]}, {"true" if prev and _moved(prev, ln) else "false"})')
        prev = ln
    assert game.eval('interp.target(s)') == pytest.approx(0.15)
    assert game.eval('interp.delay(s, 0) + interp.delay(s, 5)') == pytest.approx(0.30)

def test_self_dist2_and_near(game):
    game.run(PEERS_SETUP)
    # Own place unknown (no pos read yet): never near.
    assert game.eval('peers.selfDist2(0, 0, 0)') == float("inf")
    assert game.eval('require("tiers").near(peers.selfDist2(0, 0, 0))') is False
    game.run('peers.setSelf(100, 0, 0)')
    assert game.eval('peers.selfDist2(100, 3000, 0)') == 3000 ** 2
    assert game.eval('require("tiers").near(peers.selfDist2(100, 3000, 0))') is True
    assert game.eval('require("tiers").near(peers.selfDist2(100, 5000, 0))') is False
    assert game.eval('require("tiers").near(nil)') is False
    # A new world: forgotten.
    game.run('peers.worldLeft()')
    assert game.eval('peers.selfDist2(100, 0, 0)') == float("inf")


def test_gate_preroll_window_is_the_callers(game):
    game.run('gate = require("gate") g = gate.new()')
    game.run('gate.put(g, "a") gate.step(g, false, 10, 0, 0, 100)')
    # 0.4 s later, changed: no pre-roll in the default window, one in 8 * 0.2.
    game.run('gate.put(g, "b") gate.step(g, false, 10.4, 0, 0, 100)')
    game.run('gate.put(g, "c") s1, p1 = gate.step(g, true, 10.8, 0, 0, 100)')
    assert game.eval('p1') is False
    game.run('g = gate.new() gate.put(g, "a") gate.step(g, false, 10, 0, 0, 100)')
    game.run('gate.put(g, "b") gate.step(g, false, 10.4, 0, 0, 100, nil, 1.6)')
    game.run('gate.put(g, "c") s2, p2 = gate.step(g, true, 10.8, 0, 0, 100, nil, 1.6)')
    assert game.eval('p2') is True and game.eval('g.prev[1]') == "b"