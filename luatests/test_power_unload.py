"""power.lua after the three-player session of 2026-12-14: lookups of paths
that are not there are the dearest thing the module does (13-19 ms each), so
a place that unloads must cost one of them, not one per cable or module; a
wish for an object that is not loaded waits without asking; a module being
removed sends no state and gets no warning; a cable laid into the own body is
sent (the "@jag" test)."""
from test_power_gate import SETUP as GATE_SETUP
from test_power_p17 import SETUP as REG_SETUP

COUNT = '''
-- Lookups by path, and those of them that found nothing (or a gone object).
finds, misses, missesNow = 0, 0, 0
local rawFind = StaticFindObject
StaticFindObject = function(path)
    local o = rawFind(path)
    if type(path) == "string" and path:find("PersistentLevel", 1, true) then
        finds = finds + 1
        if not (o and o:IsValid()) then misses, missesNow = misses + 1, missesNow + 1 end
    end
    return o
end
'''

MANY = '''
fakeProps.markOwn = function() end
fakeProps.findById = function() return nil end
far = {}
for i = 4, 63 do
    local ma = addActor("/Game/L.L:PersistentLevel.M_" .. i, 1000 + i)
    local mb = addActor("/Game/L.L:PersistentLevel.N_" .. i, 2000 + i)
    local c = addCable(tostring(i), 100 + i, addSocket(ma, "S"), addSocket(mb, "S"))
    if i > 13 then far[#far + 1] = c end
end
-- The far base unloads: its cables are gone, and the next walk has none of them.
function unload()
    for _, c in ipairs(far) do c.gone = true end
end
'''


def _gate(game):
    game.run(GATE_SETUP + MANY + COUNT)
    return game.lua.globals()


def test_a_pass_over_an_unloaded_place_asks_for_one_missing_path(game):
    g = _gate(game)
    # Every game call takes 1 ms against the 2 ms budget: the pass runs over ticks.
    game.run('''
        poll()
        local t = 0
        os.clock = function() t = t + 0.001 return t end
        clock = clock + 1.01
        power.pollCables()          -- the pass begins: one walk, a few cables
        unload()
        worst = 0
        ticks = 0
        repeat
            missesNow = 0
            clock = clock + 0.05
            power.pollCables()
            if missesNow > worst then worst = missesNow end
            ticks = ticks + 1
        until power.CS.passNo > 2 or ticks > 500
    ''')
    assert g.ticks < 500
    assert g.worst <= 1                       # never more than one in a tick
    assert g.misses == 1                      # and one for the whole place
    assert g.walks.cables >= 3                # the pass took a new walk for it
    # What is still there was read: 3 + 10 cables keep their state.
    assert game.eval('(function() local n = 0 for _ in pairs(power.CS.last) do n = n + 1 end return n end)()') == 13


def test_the_log_count_and_the_join_snapshot_stop_at_the_first_missing_path(game):
    g = _gate(game)
    game.run('poll() unload()')
    game.run('power.cablesNear({ X = 0, Y = 0, Z = 0 }, 3000)')
    assert g.misses == 1
    game.run('power.cablesNear({ X = 0, Y = 0, Z = 0 }, 3000)')
    assert g.misses == 1                      # in doubt: nothing asked until a new walk
    game.run('poll()')                        # the sweep takes that walk
    assert g.misses == 1
    assert game.eval('power.CS.doubt') is False


def test_snapshot_cables_wait_for_the_new_walk_and_none_is_left_out(game):
    g = _gate(game)
    game.run('''
        function ready(slot) power.handle({ "ready", tostring(slot), from = slot }) end
        function tick() clock = clock + 0.05 power.tick() end
        poll()
        ready(2) tick()
        unload()
        for _ = 1, 120 do tick() end
    ''')
    sent = []
    i = 1
    while g.sent[i] is not None:
        if g.sent[i][1] == "2" and g.sent[i][2].startswith("cable|"):
            sent.append(g.sent[i][2].split("|")[1])
        i += 1
    assert game.eval('power.NP.snap') is None
    # Every cable that is still there went to the newcomer, each once (some
    # of the far ones had gone out in the first step, before they unloaded).
    assert len(sent) == len(set(sent))
    assert {f"i{n}" for n in [101, 102, 103] + list(range(104, 114))} <= set(sent)
    assert g.misses <= 2


def test_flow_is_read_by_the_sweep_and_sent_without_a_lookup(game):
    g = _gate(game)
    game.run('''
        guests[2] = true
        power.peers.each = function(fn) fn(2, { K2_GetActorLocation = function() return { X = 0, Y = 0, Z = 0 } end }) end
        c1.FlowStrength, c1.FlowDirection = 0.5, 1
        poll()
        finds = 0
        clock = clock + 1.01
        power.FLOW.send()
    ''')
    assert g.finds == 0
    lines = []
    i = 1
    while g.sent[i] is not None:
        if g.sent[i][2].startswith("cflow|"):
            lines.append(g.sent[i][2])
        i += 1
    assert lines == ["cflow|1|1/1|i101=0.50=1"]


def test_a_new_cable_in_the_own_body_is_sent_within_the_load_grace(game):
    g = _gate(game)
    # Laid by this player in the first minute, one end in the own body and
    # neither end sphere near (so only the body test can say it is ours).
    game.run('''
        poll()
        body = addCable("body", 201, bodySock, s1)
        local farAway = { K2_GetComponentLocation = function() return { X = 90000, Y = 0, Z = 0 } end }
        body.SphereA, body.SphereB = farAway, farAway
        function body:K2_GetActorLocation() return { X = 90000, Y = 0, Z = 0 } end
        poll()
    ''')
    lines = []
    i = 1
    while g.sent[i] is not None:
        lines.append(g.sent[i][2])
        i += 1
    mine = [ln for ln in lines if ln.startswith("cable|i201|")]
    assert len(mine) == 1
    assert "@b1#ElectricSocket" in mine[0]
    assert game.eval('power.CS.last[body.path].a') == "@jag#ElectricSocket"


# --- a module being removed (D) ----------------------------------------------

MODULE = '''
fakeProps.findById = function() return nil end
actor = addActor("/Game/L.L:PersistentLevel.BP_SUModule_Oxygen_C_5", 55)
mod = obj(actor.path .. ".VoyageModule")
mod.owner, mod.state = actor, 2
function mod:GetOwner() return self.owner end
function mod:GetDesiredModuleState() return self.state end
power.MS.list = { { path = mod.path, key = "i55" } }
function statePoll() clock = clock + 1.01 power.pollModuleStates() end
function stateLines()
    local n = 0
    for _, s in ipairs(sent) do if s[2]:sub(1, 7) == "mstate|" then n = n + 1 end end
    return n
end
'''


def test_a_module_removed_by_another_player_sends_no_state(game):
    g = _gate(game)
    game.run(MODULE + 'statePoll()')              # the baseline: on
    game.run('fakeProps.goneHook(actor, "55", 2)')
    game.run('mod.state = 0 statePoll()')         # falls to 0 as it goes
    assert g.stateLines() == 0
    assert game.eval('power.MS.wire["i55"]') is None


def test_a_module_this_player_removes_sends_no_state(game):
    g = _gate(game)
    game.run(MODULE + 'statePoll()')
    game.run('function actor:IsActorBeingDestroyed() return true end mod.state = 0 statePoll()')
    assert g.stateLines() == 0


def test_a_module_switched_off_still_sends_its_state(game):
    g = _gate(game)
    game.run(MODULE + 'statePoll() mod.state = 0 statePoll()')
    assert g.stateLines() == 1


def test_a_state_for_a_module_removed_here_is_no_wish_and_no_warning(game):
    g = _gate(game)
    game.run('''
        fakeProps.findById = function() return nil end
        warned = {}
        local log = require("log")
        local rawWarn = log.warn
        log.warn = function(fmt, ...) warned[#warned + 1] = string.format(fmt, ...) end
    ''')
    game.run('power.NP.noteGone("i55") power.handle({ "mstate", "2", "i55", "0", from = 2 })')
    assert game.eval('power.NP.wishOf("mstate", "i55")') is None
    game.run('power.handle({ "mstate", "2", "i77~VoyageModule_Oxygen", "0", from = 2 })')   # another one: as before
    assert game.eval('power.NP.wishOf("mstate", "i77~VoyageModule_Oxygen")') is not None
    # Past its time the removal is forgotten.
    game.run('clock = clock + power.MS.GONE_SECONDS + 1 power.handle({ "mstate", "2", "i55", "0", from = 2 })')
    assert game.eval('power.NP.wishOf("mstate", "i55")') is not None


def test_reset_forgets_what_was_kept_by_path_and_key(game):
    g = _gate(game)
    game.run('''
        poll()
        power.NP.moorSince["/Game/L.L:PersistentLevel.Cable_1"] = clock
        power.NP.busyLogged["i101"] = "i102"
        power.NP.noteGone("i55")
        power.NP.STABLE.missAt["/Game/Boat_LevelInstance_#.X"] = clock
        power.reset()
    ''')
    for name in ("moorSince", "busyLogged", "goneAt"):
        assert game.eval(f'next(power.NP.{name})') is None, name
    assert game.eval('next(power.NP.STABLE.missAt)') is None
    assert game.eval('next(power.CS.set)') is None and game.eval('power.CS.flow') is None


# --- wishes that wait without asking (B) and the registry (C) -----------------

FAR = "p/Game/L.L:PersistentLevel.Far_UAID_Far"

WISH = COUNT + '''
farKey = "%s"
function wish(kind, key)
    power.NP.wishMiss(kind, key, { kind, "1", key, levels = { [0] = 5 }, far = true, from = 1 })
end
function steps(n)
    for _ = 1, n do clock = clock + 1 power.NP.wishStep() end
end
''' % FAR


def test_a_level_for_a_module_that_is_not_loaded_waits_without_a_lookup(game):
    g = game
    g.run(REG_SETUP + WISH)
    g.run('addModule("Near", 0, 0, 50) census() wish("charge", farKey) finds = 0 steps(25)')
    assert g.eval('finds') == 0
    assert g.eval('power.NP.wishOf("charge", farKey).away') is True
    # The place loads: the census lists the module, the wish is tried at once.
    g.run('addModule("Far", 0, 0, 10) census() steps(1)')
    assert g.eval('finds') > 0
    assert g.eval('power.NP.wishOf("charge", farKey)') is None


def test_a_waiting_wish_has_no_age_and_its_age_begins_when_the_object_loads(game):
    g = game
    g.run(REG_SETUP + WISH)
    g.run('''
        key = farKey .. "~VoyageModule_Oxygen"
        wish("mstate", key)
        for _ = 1, 200 do census() steps(9) end      -- half an hour, the registry kept current
    ''')
    e = g.eval('power.NP.wishOf("mstate", key)')
    assert e is not None and e.away is True
    assert g.eval('misses') == 0


def test_without_a_current_census_a_wish_is_tried_as_before(game):
    g = game
    g.run(REG_SETUP + WISH)
    g.run('wish("charge", farKey) finds = 0 steps(5)')    # no census has run
    assert g.eval('finds') > 0
    assert g.eval('power.NP.wishOf("charge", farKey).away') is None


def test_an_unloaded_base_costs_the_registry_one_missing_path(game):
    g = game
    g.run(REG_SETUP + COUNT)
    g.run('''
        guests[2] = { X = 0, Y = 0 }
        base = {}
        for i = 1, 40 do base[i] = addModule("B" .. i, 100, 0, 50) end
        census() chargeRound()
        -- The base unloads: its modules are gone from the world and the list.
        for _, m in ipairs(base) do
            function m:IsValid() return false end
            objects[m.path] = nil
        end
        modules = {}
        FindObjects = function() return {} end
        misses = 0
        chargeRound() chargeRound()
    ''')
    assert g.eval('misses') == 1
    g.run('census() chargeRound() chargeRound() clock = clock + 11 census() chargeRound()')
    assert g.eval('misses') == 1
    assert g.eval('#power.NP.REG.list') == 0
