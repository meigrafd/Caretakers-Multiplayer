"""Frame slots (slots.lua, needle idea 14): at most one heavy scan per tick.
A refused scan asks again next tick, the longest waiter gets a free slot
first, and none waits more than MAX_WAIT ticks. Then the real callers: boxes,
machines, npc and power's module census and cable poll each walk their class
only with the slot, all due at once spread over the ticks, also in main.lua's
real order (power.tick with another player, the budgeted world rotation that
skips ticks)."""

from test_npc_line import SETUP as NPC_SETUP
from test_power_p17 import SETUP as POWER_SETUP


def _slots(game):
    game.run('slots = require("slots") slots.reset() slots.tick()')
    return game.require("slots")


# --- slots.lua -------------------------------------------------------------

def test_one_heavy_scan_per_tick(game):
    s = _slots(game)
    assert s.take("boxes") is True
    assert s.take("npc") is False              # the slot is taken this tick
    assert s.take("boxes") is True             # the holder may ask again
    game.run('slots.tick()')
    assert s.take("npc") is True               # next tick: the waiter first
    assert s.take("boxes") is False


def test_a_waiting_scan_is_never_starved(game):
    s = _slots(game)
    ran = []
    for t in range(1, 10):
        if t > 1:
            game.run('slots.tick()')
        # "census" asks first in every tick (power runs before the world
        # modules) and with "must" holds the slot each time.
        s.take("census", True)
        if s.take("boxes"):
            ran.append(t)
            break
    # Refused in ticks 1-3, forced (beside the holder) on tick 1 + MAX_WAIT.
    assert ran == [1 + s.MAX_WAIT]
    assert s.waiting("boxes") is None


def test_free_slot_goes_to_the_longest_waiter(game):
    s = _slots(game)
    assert s.take("shape") is True
    assert s.take("npc") is False              # npc waits since tick 1
    game.run('slots.tick()')
    # census runs first in the tick, but npc has waited: census yields.
    assert s.take("census") is False
    assert s.take("npc") is True
    game.run('slots.tick()')
    assert s.take("census") is True            # and gets the next one


def test_a_waiter_that_stopped_asking_is_forgotten(game):
    s = _slots(game)
    s.take("shape", True)
    assert s.take("machines") is False         # waits, then never asks again
    game.run('slots.tick()')
    game.run('slots.tick()')
    # machines did not ask in the last tick: it no longer keeps the free slot
    # from npc, although its wait is still on record.
    assert s.take("npc") is True
    assert s.waiting("machines") is not None
    for _ in range(s.FORGET):
        game.run('slots.tick() slots.take("shape", true)')
    game.run('slots.tick()')
    s.take("npc")
    assert s.waiting("machines") is None       # forgotten after FORGET ticks


def test_a_waiter_that_asked_last_tick_keeps_the_free_slot(game):
    s = _slots(game)
    s.take("x", True)
    assert s.take("old") is False              # waits since tick 1
    game.run('slots.tick()')
    # Tick 2: "new" comes first in the tick; "old" asked in tick 1 and waits
    # longer: "new" yields, "old" takes the slot.
    assert s.take("new") is False
    assert s.take("old") is True


def test_a_rare_asker_keeps_its_wait_between_asks(game):
    s = _slots(game)
    s.take("x", True)
    assert s.take("rare") is False             # tick 1: waits since tick 1
    for _ in range(s.MAX_WAIT + 1):
        game.run('slots.tick() slots.take("x", true)')
    # Tick 5: its next rotation turn; it waited past MAX_WAIT in between and
    # runs now beside the holder, not from zero again.
    assert s.take("rare") is True
    assert s.waiting("rare") is None


def test_an_old_wait_after_a_long_pause_starts_over(game):
    s = _slots(game)
    s.take("x", True)
    assert s.take("a") is False
    for _ in range(s.FORGET + 1):
        game.run('slots.tick() slots.take("x", true)')
    # Asked again after more than FORGET ticks: a new wait, not overdue.
    assert s.take("a") is False
    assert s.waiting("a") == 1 + s.FORGET + 1  # this tick, not tick 1


def test_must_runs_beside_the_holder(game):
    s = _slots(game)
    assert s.take("npc") is True
    assert s.take("machines", True) is True
    assert s.holder() == "npc"


def test_diag_counts_and_starts_over(game):
    s = _slots(game)
    assert s.diag() is None                    # nothing asked: no text
    s.take("a")
    s.take("b")                                # refused
    game.run('slots.tick()')
    s.take("b")                                # waited 1 tick
    s.take("c", True)                          # ran beside b
    line = s.diag()
    assert "3 tagna" in line and "1 uppskjutna" in line and "1 tvingade" in line and "längst 1 tick" in line
    assert s.diag() is None


def test_reset_drops_the_waiters(game):
    s = _slots(game)
    s.take("a")
    s.take("b")
    assert s.waiting("b") is not None
    game.run('slots.reset()')
    assert s.waiting("b") is None and s.holder() is None


# --- the callers -----------------------------------------------------------

WORLD = '''
walks = {}                 -- this tick's FindObjects classes
local inner = FindObjects
FindObjects = function(_, cls, ...)
    walks[#walks + 1] = cls
    if cls == "VoyageModuleComponent" or cls == "ModulesConnectCable" then return inner(_, cls, ...) end
    if cls == "VoyageNPCBaseCharacter" then return found or {} end
    return {}
end
slots = require("slots")
-- The cable poll's per-tick context (pawn address, sockets): not what is
-- tested here, and the mock pawn has no address.
power.CS.context = function() return nil, nil, nil, "", 0 end
local log = function() end
local pawn = { IsValid = function() return true end, K2_GetActorLocation = function() return { X = 0, Y = 0, Z = 0 } end }
local pc = function() return { Pawn = pawn } end
local props = { wire = function(s) return s end, findById = function() return nil end, parkIfUnsure = function() return false end }
boxes = require("boxes")
boxes.init(fakeNet, log, pc, function() return clock end, props, true)
machines = require("machines")
machines.init(fakeNet, log, pc, function() return clock end, props, { modulesNamed = function() return {} end }, true)
function count(cls)
    local n = 0
    for _, c in ipairs(walks) do if c == cls then n = n + 1 end end
    return n
end
-- One main.lua tick: power first, then the world modules.
function worldTick()
    walks = {}
    clock = clock + 0.05
    slots.tick()
    power.NP.REG.lazyLeft = 1000
    power.NP.REG.step()
    npc.tick()
    boxes.tick()
    machines.positions()
    return #walks
end
'''

CLASSES = {
    "census": "VoyageModuleComponent",
    "npc": "VoyageNPCBaseCharacter",
    "boxes": "VoyageBaseInventoryComponent",
    "machines": "VoyageFabricatorComponent",
}


def _world(game):
    game.run(NPC_SETUP)
    game.run('npc.init(fakeNet, function() end, function() return {} end, function() return clock end,'
             ' function() end, true)')
    game.run(POWER_SETUP)
    game.run('for i = 1, 20 do addModule("M" .. i, i * 100, 0, 10) end')
    game.run(WORLD)
    return game.lua.globals()


def _counts(game):
    return {k: game.eval(f'count("{c}")') for k, c in CLASSES.items()}


def test_all_due_at_once_spread_over_the_ticks(game):
    _world(game)
    # Machines' first list ever runs whatever holds the slot (must); the
    # census's first slice has the slot. npc and boxes wait.
    game.run('worldTick()')
    first = _counts(game)
    assert first == {"census": 1, "npc": 0, "boxes": 0, "machines": 1}
    seen = {k: 0 for k in CLASSES}
    double = 0
    for _ in range(200):                       # 10 s of ticks
        n = game.eval('worldTick()')
        c = _counts(game)
        for k in CLASSES:
            seen[k] += c[k]
        if n > 1:
            double += 1
    # Every scan kept running near its own interval (npc and boxes every
    # 2 s, machines every 3 s, the census's five slices once in 10 s)...
    assert seen["npc"] >= 4 and seen["boxes"] >= 4 and seen["machines"] >= 3
    assert seen["census"] >= 4
    # ... and none waited more than MAX_WAIT ticks for its slot.
    line = game.eval('slots.diag()')
    longest = int(line.split("längst ")[1].split(" ")[0])
    assert longest <= game.eval('slots.MAX_WAIT')
    # Two in one tick only when one was forced.
    forced = int(line.split(" tvingade")[0].split(", ")[-1])
    assert double <= forced


# main.lua's real order: drops (machines' list) before power.tick, which runs
# the cable poll, the shape round and the census when another player is in the
# world; then the world modules in a budgeted rotation that does not reach
# npc, boxes and machines in every tick.
GAME = '''
puppetActor = { IsValid = function() return true end,
    K2_GetActorLocation = function() return { X = 0, Y = 0, Z = 0 } end }
power.peers.any = function() return puppetActor end
power.peers.puppet = function() return puppetActor end
HEAVY = { VoyageModuleComponent = true, ModulesConnectCable = true, VoyageNPCBaseCharacter = true,
    VoyageBaseInventoryComponent = true, VoyageFabricatorComponent = true }
function heavyWalks()
    local n = 0
    for _, c in ipairs(walks) do if HEAVY[c] then n = n + 1 end end
    return n
end
-- Every ask, and each scan's longest run of refused asks (one per tick).
asked, refusedRun, refusedMax, refusedTick = {}, {}, {}, {}
gameTickNo = 0
local take = slots.take
slots.take = function(name, must)
    local ok = take(name, must)
    asked[name] = true
    if ok then
        refusedRun[name] = 0
    elseif refusedTick[name] ~= gameTickNo then
        refusedTick[name] = gameTickNo
        refusedRun[name] = (refusedRun[name] or 0) + 1
        if refusedRun[name] > (refusedMax[name] or 0) then refusedMax[name] = refusedRun[name] end
    end
    return ok
end
-- turn: does the rotation reach npc, boxes and machines in this tick.
function gameTick(turn)
    walks = {}
    gameTickNo = gameTickNo + 1
    clock = clock + 0.05
    slots.tick()
    machines.positions()
    power.tick()
    if turn then npc.tick() boxes.tick() machines.positions() end
    return heavyWalks()
end
-- power.tick waits 3 s into a world before its polls.
power.tick()
clock = clock + 3.1
'''


def _game(game):
    _world(game)
    game.run(GAME)


def _run_game(game, ticks, turn):
    double = 0
    seen = {k: 0 for k in list(CLASSES) + ["cables"]}
    for t in range(ticks):
        n = game.eval(f'gameTick({"true" if turn(t) else "false"})')
        c = _counts(game)
        c["cables"] = game.eval('count("ModulesConnectCable")')
        for k in seen:
            seen[k] += c[k]
        if n > 1:
            double += 1
    return seen, double


def test_the_real_tick_order_with_cables_and_shapes(game):
    _game(game)
    seen, double = _run_game(game, 200, lambda t: True)     # 10 s
    assert seen["cables"] >= 8                  # the poll's walk, every ~1 s
    assert seen["census"] >= 4 and seen["npc"] >= 4 and seen["boxes"] >= 4 and seen["machines"] >= 3
    line = game.eval('slots.diag()')
    forced = int(line.split(" tvingade")[0].split(", ")[-1])
    assert double <= forced
    g = game.lua.globals()
    for name in ("cables", "census", "npc", "boxes", "machines"):
        assert g.asked[name], name
        assert (g.refusedMax[name] or 0) <= game.eval('slots.MAX_WAIT'), name
    # Once the poll keeps the cable list fresh, the shape round and the flow
    # stream never have to walk and so never ask for the slot (they do in the
    # first ticks of a world, before the poll's first walk).
    game.run('asked = {}')
    _run_game(game, 100, lambda t: True)
    assert g.asked["cables"] and g.asked["shape"] is None and g.asked["flow"] is None


def test_the_rotation_skips_ticks_and_no_scan_waits_past_max_wait_asks(game):
    _game(game)
    # npc, boxes and machines get a turn only every 4th or 5th tick, as when
    # the world budget runs out; the census and the cable poll ask each tick.
    seen, double = _run_game(game, 400, lambda t: t % 9 in (0, 4))
    assert seen["npc"] >= 4 and seen["boxes"] >= 4 and seen["census"] >= 4 and seen["cables"] >= 16
    g = game.lua.globals()
    for name in ("cables", "census", "npc", "boxes", "machines"):
        assert (g.refusedMax[name] or 0) <= game.eval('slots.MAX_WAIT'), name
    line = game.eval('slots.diag()')
    forced = int(line.split(" tvingade")[0].split(", ")[-1])
    assert double <= forced


def test_cable_poll_waits_a_tick_for_the_slot(game):
    _world(game)
    game.run('walks = {} clock = clock + 1.1 slots.tick() slots.take("npc") power.pollCables()')
    assert game.eval('count("ModulesConnectCable")') == 0
    game.run('walks = {} clock = clock + 0.05 slots.tick() power.pollCables()')
    assert game.eval('count("ModulesConnectCable")') == 1


def test_shape_round_asks_only_when_it_would_walk(game):
    _world(game)
    game.run('power.CS.snapshot()')
    assert game.eval('power.CS.stale(3)') is False
    game.run('clock = clock + 3.5')
    assert game.eval('power.CS.stale(3)') is True


def test_boxes_asks_again_next_tick_not_a_poll_later(game):
    _world(game)
    game.run('walks = {} clock = clock + 1 slots.tick() slots.take("npc") boxes.tick()')
    assert game.eval('count("VoyageBaseInventoryComponent")') == 0
    # 50 ms later: the poll (every 0.5 s) is not due, the scan asks anyway.
    game.run('walks = {} clock = clock + 0.05 slots.tick() boxes.tick()')
    assert game.eval('count("VoyageBaseInventoryComponent")') == 1


def test_machines_keep_their_list_while_refused(game):
    _world(game)
    game.run('walks = {} slots.tick() machines.positions()')
    assert game.eval('count("VoyageFabricatorComponent")') == 1
    # Due again (3 s on) but another scan holds the slot: the last list stays.
    game.run('walks = {} clock = clock + 3.1 slots.tick() slots.take("npc") machines.positions()')
    assert game.eval('count("VoyageFabricatorComponent")') == 0
    game.run('walks = {} clock = clock + 0.05 slots.tick() machines.positions()')
    assert game.eval('count("VoyageFabricatorComponent")') == 1


def test_census_slice_waits_for_the_slot(game):
    _world(game)
    game.run('walks = {} slots.tick() slots.take("boxes") power.NP.REG.step()')
    assert game.eval('count("VoyageModuleComponent")') == 0
    game.run('walks = {} clock = clock + 0.05 slots.tick() power.NP.REG.step()')
    assert game.eval('count("VoyageModuleComponent")') == 1


def test_npc_scan_waits_for_the_slot(game):
    _world(game)
    game.run('walks = {} slots.tick() slots.take("boxes") npc.tick()')
    assert game.eval('count("VoyageNPCBaseCharacter")') == 0
    game.run('walks = {} clock = clock + 0.05 slots.tick() npc.tick()')
    assert game.eval('count("VoyageNPCBaseCharacter")') == 1
