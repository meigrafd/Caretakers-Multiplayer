"""power.lua: the cable flow snapshot (P15), the module registry with
per-guest charge routing and the machine-state list around the own player
(P17), with mock game objects."""

SETUP = '''
clock = 100
sent = {}
objects = {}          -- path -> object
cables, modules = {}, {}
package.loaded.boat = { addFrame = function() end }
FindObjects = function(_, cls)
    if cls == "ModulesConnectCable" then return cables end
    if cls == "VoyageModuleComponent" then return modules end
    return {}
end
StaticFindObject = function(path) return objects[path] end
FName = function(s) return s end
local function rec(dest)
    return function(...) sent[#sent + 1] = { dest, table.concat({ ... }, "|") } end
end
fakeNet = { HOST = 1, me = 1, send = rec("*"), sendSure = rec("*R") }
function fakeNet.sendTo(slot, ...) rec(tostring(slot))(...) end
function fakeNet.sendToSure(slot, ...) rec(slot .. "R")(...) end
function fakeNet.sendHost(...) end

function obj(path, fields)
    local o = fields or {}
    o.path = path
    function o:IsValid() return true end
    function o:GetFullName() return "Object " .. self.path end
    objects[path] = o
    return o
end

-- A module at (x, y): its owner actor and the module component.
function addModule(name, x, y, level, opts)
    opts = opts or {}
    local apath = "/Game/L.L:PersistentLevel." .. name .. "_UAID_" .. name
    local a = obj(apath, { loc = { X = x, Y = y, Z = 0 } })
    function a:K2_GetActorLocation() return { X = self.loc.X, Y = self.loc.Y, Z = self.loc.Z } end
    a.RootComponent = { GetAttachParent = function() return opts.mobile and a.parent or nil end }
    function a:IsA() return false end
    function a:GetClass() return { GetFName = function() return { ToString = function() return opts.cls or "BP_Tank_C" end } end } end
    local m = obj(apath .. ".VoyageModule", { level = level or 0, owner = a })
    function m:GetOwner() return self.owner end
    function m:GetMaxResourceAmount(t) return (t == 0 and (opts.store ~= false)) and 100 or 0 end
    function m:GetTotalResourcesAmountForType(t) return self.level end
    function m:GetDesiredModuleState() return self.state or 0 end
    modules[#modules + 1] = m
    return m, a
end

guests = {}           -- slot -> location
power = require("power")
power.peers = {
    ids = function() local t = {} for s in pairs(guests) do t[#t + 1] = s end table.sort(t) return t end,
    each = function(fn)
        local t = {} for s in pairs(guests) do t[#t + 1] = s end table.sort(t)
        for _, s in ipairs(t) do
            local l = guests[s]
            fn(s, { K2_GetActorLocation = function() return { X = l.X, Y = l.Y, Z = 0 } end, IsValid = function() return true end })
        end
    end,
    puppet = function() return nil end, any = function() return nil end,
    onLeave = function() end, onPuppet = function() end,
}
pawnAt = { X = 0, Y = 0, Z = 0 }
local pc = { Pawn = { IsValid = function() return true end, K2_GetActorLocation = function() return pawnAt end,
    -- For the cable sweep, which reads the flow now (CS.context).
    GetAddress = function() return 1 end,
    GetClass = function() return { GetFName = function() return { ToString = function() return "BP_FirstPersonCharacter_New_C" end } end } end } }
power.init(fakeNet, function() end, function() return pc end, function() return clock end, { wire = function(s) return s end },
    function() end, true, nil)
function census()
    for i = 1, 5 do clock = clock + 0.05 power.NP.REG.lazyLeft = 1000 power.NP.REG.step() end
end
function chargeRound(lazy)
    clock = clock + 2.1
    for i = 1, 5 do power.NP.REG.lazyLeft = lazy or 1000 power.sendCharges() clock = clock + 0.05 end
end
'''


def _setup(game):
    game.run(SETUP)
    return game.lua.globals()


def _sent(g, kind=None):
    out, i = [], 1
    while g.sent[i] is not None:
        dest, line = g.sent[i][1], g.sent[i][2]
        if kind is None or line.split("|")[0] == kind:
            out.append((dest, line))
        i += 1
    return out


# --- cflow (P15) -------------------------------------------------------------

CABLE = '''
function addCable(name, s)
    local path = "/Game/L.L:PersistentLevel.Cable_" .. name .. "_UAID_" .. name
    local c = obj(path, { FlowStrength = s, FlowDirection = 1 })
    c.SphereA = { K2_GetComponentLocation = function() return { X = 0, Y = 0, Z = 0 } end }
    cables[#cables + 1] = c
    return c
end
'''


def test_flow_goes_on_change_and_every_five_seconds(game):
    g = _setup(game)
    game.run(CABLE + 'guests[2] = { X = 0, Y = 0 } a = addCable("A", 0.5) b = addCable("B", 0.8)')
    # The flow is read by the cable sweep's pass; FLOW.send sends what it read.
    send = game.eval('function() clock = clock + 1.01 power.pollCables() power.FLOW.send() end')
    send()
    lines = _sent(g, "cflow")
    assert len(lines) == 1 and lines[0][1].startswith("cflow|1|1/1|")
    send(); send()                                    # unchanged
    game.run('a.FlowStrength = 0.51')                 # within the 0.05 step
    send()
    assert len(_sent(g, "cflow")) == 1
    send(); send()                                    # 5 s: sent again
    assert len(_sent(g, "cflow")) == 2
    game.run('a.FlowStrength = 0.7')
    send()
    assert len(_sent(g, "cflow")) == 3
    game.run('a.FlowStrength = 0 b.FlowStrength = 0')
    send()
    last = _sent(g, "cflow")[-1]
    assert last[0] == "*R" and last[1].endswith("|1/1|")   # the end, reliably
    send(); send(); send(); send(); send(); send()
    assert len(_sent(g, "cflow")) == 4                     # nothing more while empty


def test_flow_splits_long_sets(game):
    g = _setup(game)
    game.run(CABLE + 'guests[2] = { X = 0, Y = 0 } for i = 1, 80 do addCable("Long_Cable_Name_" .. i, 0.5) end')
    game.run('clock = clock + 1.01 power.pollCables() power.FLOW.send()')
    lines = [ln for _, ln in _sent(g, "cflow")]
    assert len(lines) >= 3
    n = len(lines)
    for i, ln in enumerate(lines, 1):
        kind, snap, part, body = ln.split("|", 3)
        assert part == f"{i}/{n}" and len(body) <= 900


def test_flow_receiver_replaces_a_senders_set(game):
    g = _setup(game)
    game.run(CABLE + 'addCable("A", 0) addCable("B", 0)')
    ka = game.eval('power.keyOf(objects["/Game/L.L:PersistentLevel.Cable_A_UAID_A"])')
    kb = game.eval('power.keyOf(objects["/Game/L.L:PersistentLevel.Cable_B_UAID_B"])')
    recv = game.eval('function(snap, part, body) power.FLOW.receive({ "cflow", "9", snap, part, body, from = 2 }) end')
    recv("1", "1/1", f"{ka}=0.50=1;{kb}=0.80=1")
    forced = game.eval('power.FLOW.forced')
    assert forced[ka] is not None and forced[kb] is not None
    recv("2", "1/2", f"{ka}=0.60=1")                 # part 2 lost: B stays
    assert forced[kb] is not None
    recv("3", "1/1", f"{ka}=0.60=1")                 # a whole snapshot without B
    assert forced[kb] is None and forced[ka] is not None
    recv("2", "2/2", f"{kb}=0.60=1")                 # an older one, late: dropped
    assert forced[kb] is None
    recv("4", "1/1", "")                             # the empty set: all of 2's stop
    assert forced[ka] is None


def test_one_lost_refresh_does_not_stop_the_flow(game):
    # cflow goes unreliable; an unchanged set comes every REFRESH s. One lost
    # refresh must be covered by the next.
    g = _setup(game)
    game.run(CABLE + 'addCable("A", 0)')
    ka = game.eval('power.keyOf(objects["/Game/L.L:PersistentLevel.Cable_A_UAID_A"])')
    recv = game.eval('function(snap) power.FLOW.receive({ "cflow", "9", snap, "1/1", "' + ka + '=0.50=1", from = 2 }) end')
    refresh = game.eval('power.FLOW.REFRESH')
    recv("1")
    # The refresh at REFRESH s is lost; the frames go on until the next one.
    t = 0.0
    while t < 2 * refresh:
        game.run(f'clock = {100 + t} power.FLOW.frame()')
        assert game.eval('power.FLOW.forced')[ka] is not None, t
        t += 0.5
    game.run(f'clock = {100 + 2 * refresh}')
    recv("3")
    assert game.eval('power.FLOW.forced')[ka] is not None



def test_forced_cable_is_kept_not_looked_up_each_frame(game):
    """P20: FLOW.frame writes the kept cable object; the path is looked up
    once per cflow line naming it, and when the object is no longer valid."""
    g = _setup(game)
    game.run(CABLE + '''
        cableA = addCable("A", 0)
        finds = 0
        local raw = StaticFindObject
        StaticFindObject = function(path) finds = finds + 1 return raw(path) end
    ''')
    ka = game.eval('power.keyOf(cableA)')
    recv = game.eval('function(snap) power.FLOW.receive({ "cflow", "9", snap, "1/1", "' + ka + '=0.50=1", from = 2 }) end')
    recv("1")
    game.run('finds = 0')
    for i in range(30):
        game.run(f'clock = {100 + i / 60} power.FLOW.frame()')
    assert game.eval('finds') == 0 and game.eval('cableA.FlowStrength') == 0.5
    # The next line looks it up again by path (a reused object is caught).
    recv("2")
    assert game.eval('finds') == 1
    # Gone: one lookup in the frame, then the entry is dropped.
    game.run('cableA.IsValid = function() return false end objects[cableA.path] = nil finds = 0')
    game.run('power.FLOW.frame()')
    assert game.eval('finds') == 1 and game.eval('power.FLOW.forced')[ka] is None

# --- module registry and charges (P17) ----------------------------------------

def test_charges_go_to_the_guests_near_them(game):
    g = _setup(game)
    game.run('''
        guests[2] = { X = 0, Y = 0 }
        guests[3] = { X = 20000, Y = 0 }
        addModule("A", 100, 0, 50)        -- near guest 2
        addModule("B", 20100, 0, 60)      -- near guest 3
        addModule("C", 10000, 0, 70)      -- near nobody
        census()
        guests[3] = { X = 2000, Y = 0 }
        addModule("D", 1000, 0, 80)       -- near both (after the next census)
        clock = clock + 10
        census()
        guests[3] = { X = 20000, Y = 0 }
        chargeRound()
    ''')
    lines = _sent(g, "charge")
    to2 = " ".join(ln for d, ln in lines if d == "2")
    to3 = " ".join(ln for d, ln in lines if d == "3")
    assert "A_UAID_A=0:50.0" in to2 and "B_UAID_B" not in to2
    assert "B_UAID_B=0:60.0" in to3 and "A_UAID_A" not in to3
    assert not any("C_UAID_C" in ln for _, ln in lines)
    game.run('guests[3] = { X = 2000, Y = 0 } chargeRound()')
    both = [ln for d, ln in _sent(g, "charge") if d == "*"]
    assert any("D_UAID_D=0:80.0" in ln for ln in both)


def test_drop_to_zero_goes_reliably_to_that_guest(game):
    g = _setup(game)
    game.run('''
        guests[2] = { X = 0, Y = 0 }
        guests[3] = { X = 20000, Y = 0 }
        a = addModule("A", 100, 0, 50)
        census()
        chargeRound()
        a.level = 0
        chargeRound()
        chargeRound()
    ''')
    zero = [(d, ln) for d, ln in _sent(g, "charge") if "A_UAID_A=0:0.0" in ln]
    assert zero == [("2R", zero[0][1])]


def test_level_drained_while_the_guest_was_away_goes_as_zero_once(game):
    # The host drains a battery while the guest is far: the guest never got a
    # level, and when it comes near, the 0 goes once, reliably.
    g = _setup(game)
    game.run('''
        guests[2] = { X = 50000, Y = 0 }
        a = addModule("A", 100, 0, 0)
        census()
        chargeRound()
        guests[2] = { X = 0, Y = 0 }
        census()
        chargeRound()
        chargeRound()
    ''')
    zero = [(d, ln) for d, ln in _sent(g, "charge") if "A_UAID_A=0:0.0" in ln]
    assert len(zero) == 1 and zero[0][0] in ("2R", "*R")


def test_charge_lines_stay_under_the_byte_cap(game):
    g = _setup(game)
    game.run('''
        guests[2] = { X = 0, Y = 0 }
        guests[3] = { X = 50000, Y = 0 }
        for i = 1, 200 do addModule("Battery_With_A_Long_Name_" .. i, i, 0, 10 + i) end
        census()
        chargeRound()
    ''')
    lines = [ln for _, ln in _sent(g, "charge")]
    near = [ln for ln in lines if not ln.endswith("|f")]
    assert sum(ln.count("=") for ln in near) == 200
    assert all(len(ln) - len("charge|") <= 902 for ln in lines)


def test_a_far_level_comes_once_reliably_and_again_only_when_it_changed(game):
    """200 m away in the same station (user 2026-12-11): nothing was sent past
    60 m, so a base ran on each game's own levels there."""
    g = _setup(game)
    game.run('''
        guests[2] = { X = 0, Y = 0 }
        a = addModule("A", 20000, 0, 500)
        census()
        for _ = 1, 10 do chargeRound() end
    ''')
    assert len(_sent(g, "charge")) == 1
    dest, line = _sent(g, "charge")[0]
    assert dest == "2R" and "A_UAID_A=0:500.0" in line and line.endswith("|f")
    game.run('a.level = 496 for _ = 1, 5 do chargeRound() end')          # under 2 %
    assert len(_sent(g, "charge")) == 1
    game.run('a.level = 400 for _ = 1, 5 do chargeRound() end')
    assert "=0:400.0" in _sent(g, "charge")[1][1]
    game.run('a.level = 0 for _ = 1, 10 do chargeRound() end')
    assert len(_sent(g, "charge")) == 3 and "=0:0.0" in _sent(g, "charge")[2][1]
    # The guest has come there: every round again.
    game.run('a.level = 30 guests[2] = { X = 20000, Y = 0 } chargeRound() chargeRound()')
    assert [ln for d, ln in _sent(g, "charge")[3:] if ln.endswith("=0:30.0")].__len__() == 2


def test_a_level_that_ran_empty_far_away_is_said_again_once_close(game):
    g = _setup(game)
    game.run('''
        guests[2] = { X = 0, Y = 0 }
        a = addModule("A", 20000, 0, 500)
        census()
        for _ = 1, 6 do chargeRound() end
        a.level = 0 for _ = 1, 6 do chargeRound() end
    ''')
    before = len(_sent(g, "charge"))
    game.run('guests[2] = { X = 20000, Y = 0 } for _ = 1, 10 do chargeRound() end')
    late = _sent(g, "charge")[before:]
    assert len(late) == 1 and late[0][0] in ("2R", "*R") and late[0][1].endswith("=0:0.0")


def test_census_reads_keys_lazily_within_the_budget(game):
    g = _setup(game)
    game.run('''
        guests[2] = { X = 0, Y = 0 }
        for i = 1, 757 do addModule("M" .. i, i, 0, 5) end
        census()
    ''')
    keyed = game.eval('(function() local n = 0 for _, e in ipairs(power.NP.REG.list) do if e.key then n = n + 1 end end return n end)()')
    assert game.eval('#power.NP.REG.list') == 757 and keyed == 0
    game.run('clock = clock + 2.1 power.NP.REG.lazyLeft = 20 power.sendCharges()')
    keyed = game.eval('(function() local n = 0 for _, e in ipairs(power.NP.REG.list) do if e.key then n = n + 1 end end return n end)()')
    assert 0 < keyed <= 20


def test_modules_without_a_store_are_never_read_again(game):
    g = _setup(game)
    game.run('''
        guests[2] = { X = 0, Y = 0 }
        m = addModule("Lamp", 100, 0, 0, { store = false })
        reads = 0
        local f = m.GetTotalResourcesAmountForType
        m.GetTotalResourcesAmountForType = function(...) reads = reads + 1 return f(...) end
        census()
        chargeRound() chargeRound()
    ''')
    assert game.eval('reads') == 0
    assert game.eval('power.NP.REG.list[1].noStore') is True


def test_machine_states_are_read_around_the_own_player(game):
    g = _setup(game)
    game.run('''
        guests[2] = { X = 50000, Y = 0 }
        near = addModule("Pump", 500, 0, 0, { cls = "BP_Pump_C" })
        addModule("Far", 52000, 0, 0, { cls = "BP_Pump_C" })
        addModule("Lever", 400, 0, 0, { cls = "BP_Module_Generic_Switch_C" })
        census()
        for i = 1, 5 do power.NP.REG.lazyLeft = 20 power.listModuleStates() end
        for i = 1, 5 do power.pollModuleStates() end
        near.state = 2
        clock = clock + 1.1
        for i = 1, 5 do power.pollModuleStates() end
    ''')
    lst = game.eval('power.MS.list')
    assert lst[1] is not None and lst[2] is None
    assert "Pump_UAID_Pump" in lst[1]["key"]
    ms = _sent(g, "mstate")
    assert len(ms) == 1 and ms[0][1].endswith("|2")


def test_module_key_is_read_again_when_the_ids_change(game):
    # The registry kept a module's first key for good: a guest's machine read
    # before the host's id map kept its bare local id, and the host never
    # found it.
    g = _setup(game)
    game.run('''
        ids = { version = 0, map = {} }
        function ids.wire(s) return ids.map[s] or s end
        power.init(fakeNet, function() end, function() return { Pawn = nil } end, function() return clock end, ids,
            function() end, false, nil)
        local a = obj("/Game/L.L:PersistentLevel.Crafter_3")
        function a:GetComponentByClass() return { IsValid = function() return true end, PersistentUniqueId = 42 } end
        function a:GetClass() return { GetFName = function() return { ToString = function() return "BP_Crafter_C" end } end } end
        e = { owner = a.path, path = a.path .. ".VoyageModule" }
        power.NP.REG.lazyLeft = 10
    ''')
    assert game.eval('power.NP.REG.info(e).key') == "i42"
    game.run('ids.map["42"] = "h42" ids.version = 1')
    game.run('power.NP.REG.lazyLeft = 0')
    assert game.eval('power.NP.REG.info(e).key') == "i42"       # no budget: the old key a tick more
    game.run('power.NP.REG.lazyLeft = 10')
    assert game.eval('power.NP.REG.info(e).key') == "ih42"
    assert game.eval('power.NP.REG.lazyLeft') == 9
    assert game.eval('power.NP.REG.info(e).key') == "ih42"
    assert game.eval('power.NP.REG.lazyLeft') == 9               # read once per change


def test_carried_module_is_listed_at_its_new_place(game):
    # Known modules' places were read again only every FULL_EVERY-th census:
    # a lamp carried off stayed at its old place, out of the machine-state
    # list, and switching it at the new place was never sent.
    g = _setup(game)
    game.run('''
        guests[2] = { X = 30000, Y = 0 }
        lampM, lampA = addModule("Lamp", 500, 0, 50, { cls = "BP_Lamp_C" })
        census()
        for i = 1, 5 do power.NP.REG.lazyLeft = 20 power.listModuleStates() end
        for i = 1, 5 do power.pollModuleStates() end      -- baseline: off
        -- Carried 30 km off with the player; switched on there.
        lampA.loc = { X = 30500, Y = 0, Z = 0 }
        pawnAt = { X = 30000, Y = 0, Z = 0 }
        lampM.state = 2
        clock = clock + 10
        census()                                         -- not a full one
        for i = 1, 5 do power.NP.REG.lazyLeft = 20 power.listModuleStates() end
        clock = clock + 1.1
        for i = 1, 5 do power.pollModuleStates() end
    ''')
    assert game.eval('power.NP.REG.round % power.NP.REG.FULL_EVERY') != 0
    assert game.eval('power.NP.REG.list[1].mobile') is True
    ms = _sent(g, "mstate")
    assert len(ms) == 1 and "Lamp_UAID_Lamp" in ms[0][1] and ms[0][1].endswith("|2")
    # Its charge goes to the guest at the new place.
    game.run('chargeRound()')
    assert any("Lamp_UAID_Lamp=0:50.0" in ln for d, ln in _sent(g, "charge") if d in ("2", "*"))


def test_module_first_listed_sends_a_state_off_the_wire(game):
    # A module first polled here took its state as the baseline even when it
    # differed from the last state on the wire for it.
    g = _setup(game)
    game.run('''
        pump = addModule("Pump", 500, 0, 0, { cls = "BP_Pump_C" })
        census()
        for i = 1, 5 do power.NP.REG.lazyLeft = 20 power.listModuleStates() end
        power.MS.wire[power.NP.REG.list[1].key] = 0     -- last sent or received: off
        pump.state = 2
        for i = 1, 5 do power.pollModuleStates() end
        clock = clock + 1.1
        for i = 1, 5 do power.pollModuleStates() end
    ''')
    ms = _sent(g, "mstate")
    assert len(ms) == 1 and ms[0][1].endswith("|2")
    # A module never on the wire stays a plain baseline.
    game.run('''
        addModule("Tank", 600, 0, 0, { cls = "BP_Tank_C" }).state = 2
        clock = clock + 10
        census()
        for i = 1, 5 do power.NP.REG.lazyLeft = 20 power.listModuleStates() end
        clock = clock + 1.1
        for i = 1, 5 do power.pollModuleStates() end
    ''')
    assert len(_sent(g, "mstate")) == 1


def test_machine_states_keep_a_time_budget_per_tick(game):
    # A station with many modules: one tick reads only as many as fit in
    # MS.BUDGET ms and the next goes on where it stopped (2026-12-12).
    g = _setup(game)
    game.run('''
        guests[2] = { X = 0, Y = 0 }
        mods = {}
        for i = 1, 12 do mods[i] = addModule("Pump" .. i, 100 + i, 0, 0, { cls = "BP_Pump_C" }) end
        reads, fake = 0, 0
        os.clock = function() return fake end
        for _, m in ipairs(mods) do
            local f = m.GetDesiredModuleState
            m.GetDesiredModuleState = function(...)
                reads = reads + 1
                fake = fake + 0.001   -- each read costs 1 ms
                return f(...)
            end
        end
        census()
        for i = 1, 5 do power.NP.REG.lazyLeft = 20 power.listModuleStates() end
        power.pollModuleStates()
        first = reads
        for i = 1, 20 do power.pollModuleStates() end
    ''')
    assert len([x for x in game.eval('power.MS.list').values()]) == 12
    first = game.eval('first')
    assert 1 <= first < 12
    assert game.eval('reads') == 12


def test_a_slow_charge_slice_goes_on_in_the_next_tick(game):
    # User 2026-12-12, a storm at sea: the charge round took the host's game
    # up to 160 ms a tick. A slice stops after CH.BUDGET ms and goes on where
    # it stopped; every module still comes.
    g = _setup(game)
    game.run('''
        guests[2] = { X = 0, Y = 0 }
        for i = 1, 30 do addModule("M" .. i, i * 10, 0, i) end
        census()
        local ms = 0
        realClock = os.clock
        os.clock = function() ms = ms + 1 return ms / 1000 end
        clock = clock + 2.1
        power.NP.REG.lazyLeft = 1000
        power.sendCharges()
    ''')
    assert game.eval('power.NP.CH.resume') is not None
    first = " ".join(ln for _, ln in _sent(g, "charge"))
    assert 0 < sum(f"M{i}_UAID_M{i}=" in first for i in range(1, 31)) < 6
    game.run('for i = 1, 200 do power.NP.REG.lazyLeft = 1000 power.sendCharges() clock = clock + 0.05 end os.clock = realClock')
    every = " ".join(ln for _, ln in _sent(g, "charge"))
    assert all(f"M{i}_UAID_M{i}=0:{i}.0" in every for i in range(1, 31))


def test_a_module_object_is_kept_not_looked_up_every_round(game):
    _setup(game)
    game.run('''
        guests[2] = { X = 0, Y = 0 }
        addModule("A", 100, 0, 50)
        census()
        finds = 0
        local find = StaticFindObject
        StaticFindObject = function(p) if p:find("VoyageModule", 1, true) then finds = finds + 1 end return find(p) end
        chargeRound()
        first = finds
        chargeRound() chargeRound()
    ''')
    assert game.eval('first') > 0
    assert game.eval('finds') == game.eval('first')


def test_a_module_not_found_is_not_looked_for_again_for_a_while(game):
    # A path not found is not looked for again for MISS_SECONDS: at sea, with
    # the world streaming in, a lookup took 20-25 ms, and modules not loaded
    # were looked for on every round (user 2026-12-13).
    _setup(game)
    game.run('''
        finds = 0
        local find = StaticFindObject
        StaticFindObject = function(p) finds = finds + 1 return find(p) end
        missing = "/Game/L.L:PersistentLevel.Gone_UAID_Gone"
    ''')
    assert game.eval('power.NP.objOf(missing)') is None
    assert game.eval('power.NP.objOf(missing)') is None   # the miss is kept
    assert game.eval('finds') == 1
    game.run('clock = clock + power.NP.MISS_SECONDS + 0.1')
    assert game.eval('power.NP.objOf(missing)') is None   # missed a while ago
    assert game.eval('finds') == 2


def test_the_host_writes_when_a_modules_electricity_runs_out_and_comes_back(game):
    """Power out for the host, 30 s later for the guests, no log said when
    (report 20261218-222501)."""
    g = _setup(game)
    game.run('''
        dbg = {} local L = require("log") L.debugOn = true L.sink = function(_, fmt, ...) dbg[#dbg + 1] = string.format(fmt, ...) end
        guests[2] = { X = 0, Y = 0 }
        a = addModule("A", 0, 0, 500)
        census()
        chargeRound() chargeRound()
        a.level = 0 chargeRound() chargeRound() chargeRound()
        a.level = 40 chargeRound() chargeRound()
    ''')
    lines = [l for l in game.eval('dbg').values() if "electricity" in l]
    game.run('require("log").debugOn = false')
    assert len(lines) == 2, lines
    assert "electricity out here (500.0 -> 0.0), told to 1 near" in lines[0]
    assert "electricity back here (0.0 -> 40.0)" in lines[1]


def test_what_the_game_put_aside_of_an_unloaded_module_is_not_listed(game):
    """The host flew off and back: for up to a minute the unloaded battery was
    still there under a GUID, with the save id of the one that had come back and
    nothing in it, and the guests were told the battery was empty (two copies on
    one PC, 2026-12-19)."""
    g = _setup(game)
    game.run('guests[2] = { X = 0, Y = 0 } real = addModule("A", 0, 0, 50) shell, aside = addModule("B", 0, 0, 0)')
    game.run('aside.path = "/Game/L.L:PersistentLevel.0658339644964EB9958458A15995C726" shell.path = aside.path .. ".ModuleComponent"')
    game.run('census() chargeRound()')
    assert game.eval('#power.NP.REG.list') == 1
    assert len(_sent(g, "charge")) == 1


SINGLE = '''
single, owner = addModule("Cell", 0, 0, 0)
function owner:GetClass() return { IsValid = function() return true end, GetFullName = function() return "Class /Game/Blueprints/Modules/" .. folder .. "/BP_X.BP_X_C" end } end
function single:ForceAddResource(t, d) self.level = self.level + d end
function single:RemoveResource(t, d) self.level = self.level - d end
single.AddResource = single.ForceAddResource
power.NP.moduleOf = function(key) return owner, single, key end
'''


def test_a_single_use_part_is_never_emptied_by_another_players_level(game):
    """Empty, its blueprint destroys it and drops its scrap: that is for the
    game it was used up in, which then says it is gone."""
    _setup(game)
    game.run('folder = "SingleUse"' + SINGLE)
    level = 'single.level = %s power.NP.levels({ "charge", 1, "i5", levels = { [0] = %s } }) '
    game.run(level % (370.5, 0))
    assert game.eval('single.level') == 1
    game.run(level % (370.5, 200))
    assert game.eval('single.level') == 200
    game.run('folder = "Storage" ' + level % (370.5, 0))
    assert game.eval('single.level') == 0
