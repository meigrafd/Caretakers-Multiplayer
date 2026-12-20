"""power.lua: the cable poll over one walk with a per-tick budget, the
fingerprint gate (P7), the body-cable index peerpower reads (P8) and the
host's join snapshot spread over ticks (P6), with mock game objects."""

SETUP = '''
clock = 100
sent = {}
objects = {}          -- path -> object
cables, modules, switches = {}, {}, {}
walks = { cables = 0 }
calls = 0             -- game calls on cables (GetSocket and the fingerprint reads)
package.loaded.boat = { addFrame = function() end }
FindObjects = function(_, cls)
    if cls == "ModulesConnectCable" then walks.cables = walks.cables + 1 return cables end
    if cls == "VoyageModuleComponent" then return modules end
    if cls == "VoyageModuleGenericSwitchActor" then return switches end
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

local addr = 0
function name(s) return { ToString = function() return s end } end
function obj(path, fields)
    local o = fields or {}
    o.path = path
    addr = addr + 16
    o.addr = addr
    function o:IsValid() return not self.gone end
    function o:GetFullName() return "Class " .. self.path end
    function o:GetAddress() return self.addr end
    objects[path] = o
    return o
end

-- An actor with a save id and named sockets.
function addActor(path, id)
    local a = obj(path)
    a.pc = { IsValid = function() return true end, PersistentUniqueId = id or 0 }
    function a:GetComponentByClass() return self.pc end
    function a:GetAttachParentActor() return self.parent end
    function a:K2_GetActorLocation() return { X = 0, Y = 0, Z = 0 } end
    a.RootComponent = { GetAttachSocketName = function() return name("None") end }
    a.sockets = {}
    return a
end
function addSocket(owner, sname)
    local s = obj(owner.path .. "." .. sname)
    s.owner = owner
    function s:GetOwner() return self.owner end
    function s:GetFName() return name(sname) end
    function s:K2_GetComponentLocation() return { X = 0, Y = 0, Z = 0 } end
    owner.sockets[sname] = s
    return s
end

function addCable(n, id, sa, sb)
    local c = obj("/Game/L.L:PersistentLevel.Cable_" .. n)
    c.ConnectorMeshA, c.ConnectorMeshB = "A", "B"
    c.socks = { A = sa, B = sb }
    function c:GetSocket(conn) calls = calls + 1 return self.socks[conn] end
    c.Cable = { CableLength = 500 }
    c.DirectionA, c.DirectionB = 0, 0
    c.bMooringCable = false
    c.pc = { IsValid = function() return true end, PersistentUniqueId = id }
    function c:GetComponentByClass() return self.pc end
    function c:GetClass()
        return { GetFName = function() return name("BP_ModuleCable_Electric_C") end,
            GetFullName = function() return "Class /Game/Cable.BP_ModuleCable_Electric_C" end }
    end
    c.SphereA = { K2_GetComponentLocation = function() return { X = 0, Y = 0, Z = 0 } end }
    c.SphereB = c.SphereA
    function c:K2_GetActorLocation() return { X = 0, Y = 0, Z = 0 } end
    function c:IsConnected() return true end
    cables[#cables + 1] = c
    return c
end

pawn = addActor("/Game/L.L:PersistentLevel.BP_FirstPersonCharacter_New_C_1", 7)
function pawn:GetClass() return { GetFName = function() return name("BP_FirstPersonCharacter_New_C") end } end
bodySock = addSocket(pawn, "ElectricSocket")
local pc = { Pawn = pawn }

guests = {}           -- slot -> true
batteries = {}        -- slot -> battery actor path
power = require("power")
power.peers = {
    ids = function() local t = {} for s in pairs(guests) do t[#t + 1] = s end table.sort(t) return t end,
    each = function() end,
    puppet = function() return nil end, any = function() return nil end,
    onLeave = function() end, onPuppet = function() end,
}
fakeProps = { wire = function(s) return s end, version = 0 }
power.init(fakeNet, function() end, function() return pc end, function() return clock end, fakeProps,
    function() end, true, nil)
power.setPuppetSocket(function(slot) return batteries[slot] end)

-- One poll pass (the poll waits a second between passes).
function poll()
    clock = clock + 1.01
    power.pollCables()
end
function cableLines()
    local n = 0
    for _, s in ipairs(sent) do if s[2]:sub(1, 6) == "cable|" then n = n + 1 end end
    return n
end

-- Three cables between modules.
m1 = addActor("/Game/L.L:PersistentLevel.Tank_1", 11)
m2 = addActor("/Game/L.L:PersistentLevel.Tank_2", 12)
s1, s2 = addSocket(m1, "Socket_1"), addSocket(m2, "Socket_1")
s3, s4 = addSocket(m1, "Socket_2"), addSocket(m2, "Socket_2")
s5, s6 = addSocket(m1, "Socket_3"), addSocket(m2, "Socket_3")
c1 = addCable("1", 101, s1, s2)
c2 = addCable("2", 102, s3, s4)
c3 = addCable("3", 103, s5, s6)
'''


def _setup(game):
    game.run(SETUP)
    return game.lua.globals()


def test_first_pass_reads_all_then_unchanged_cables_are_gated(game):
    g = _setup(game)
    game.run('poll()')
    cs = g.power.CS
    assert cs.stats.full == 3 and cs.stats.gated == 0
    assert g.walks.cables == 1                          # one walk for the whole pass
    game.run('calls = 0 poll()')
    assert cs.stats.gated == 3 and cs.stats.full == 3   # nothing read in full again
    assert g.cableLines() == 0
    assert g.walks.cables == 2


def test_a_changed_cable_is_read_in_full_and_sent(game):
    g = _setup(game)
    game.run('poll() poll()')
    game.run('c2.socks.B = nil')                        # unplugged at one end
    game.run('poll()')
    assert g.cableLines() == 1
    assert game.eval('sent[#sent][2]').startswith("cable|i102|")
    full = g.power.CS.stats.full
    game.run('poll()')                                  # loose end: always read in full
    assert g.power.CS.stats.full == full + 1


def test_length_and_direction_changes_pass_the_gate(game):
    g = _setup(game)
    game.run('poll() poll()')
    f0 = g.power.CS.stats.full
    game.run('c1.Cable.CableLength = 800 poll()')       # a copy follows the owner's length
    assert g.power.CS.stats.full == f0 + 1
    assert g.power.NP.bodyIdx is not None
    game.run('c3.DirectionA = 2 poll()')
    assert g.power.CS.stats.full == f0 + 2


def test_pawn_sockets_or_names_changing_reads_everything(game):
    g = _setup(game)
    game.run('poll() poll()')
    f0 = g.power.CS.stats.full
    game.run('fakeProps.version = 1 poll()')            # props.markOwn / alias
    assert g.power.CS.stats.full == f0 + 3
    game.run('poll()')
    assert g.power.CS.stats.full == f0 + 3
    game.run('pawn.addr = pawn.addr + 4096 poll()')     # a new pawn (at the wheel, respawned)
    assert g.power.CS.stats.full == f0 + 6


def test_round_robin_reads_every_cable_within_rr_passes(game):
    g = _setup(game)
    game.run('poll()')
    rr = int(g.power.CS.RR)
    seen = set()
    for _ in range(rr):
        game.run('''
            readNow = {}
            local raw = power.CS.readCable
            power.CS.readCable = function(c, path, p, last) readNow[#readNow + 1] = path return raw(c, path, p, last) end
            poll()
            power.CS.readCable = raw
        ''')
        i = 1
        while g.readNow[i] is not None:
            seen.add(g.readNow[i])
            i += 1
    assert len(seen) == 3


def test_a_fingerprint_that_throws_falls_back_to_a_full_read(game):
    g = _setup(game)
    game.run('poll()')
    game.run('c2.Cable = nil poll() poll()')            # c2.Cable.CableLength throws
    cs = g.power.CS
    assert cs.stats.full == 3 + 2                       # c2 read in full both passes
    assert game.eval('power.CS.fp[c2.path]') is None
    assert game.eval('power.CS.last[c2.path] ~= nil and power.CS.last[c2.path].pass') == game.eval('power.CS.passNo')


def test_gate_off_reads_every_cable(game):
    g = _setup(game)
    game.run('power.CS.GATE = false poll() poll()')
    assert g.power.CS.stats.full == 6 and g.power.CS.stats.gated == 0


def test_pass_runs_over_ticks_within_its_budget(game):
    g = _setup(game)
    # Every game call takes 1 ms; the budget is 2 ms per tick.
    game.run('''
        for i = 4, 30 do
            local ma = addActor("/Game/L.L:PersistentLevel.M_" .. i, 1000 + i)
            local mb = addActor("/Game/L.L:PersistentLevel.N_" .. i, 2000 + i)
            addCable(tostring(i), 100 + i, addSocket(ma, "S"), addSocket(mb, "S"))
        end
        local t = 0
        os.clock = function() t = t + 0.001 return t end
    ''')
    game.run('clock = clock + 1.01 power.pollCables()')
    assert g.power.CS.stats.full < 30                  # not all in the first tick
    assert game.eval('power.NP.bodyAt') == g.clock
    ticks = 1
    while game.eval('power.CS.stats.full') < 30 and ticks < 100:
        game.run('clock = clock + 0.05 power.pollCables()')
        ticks += 1
    assert game.eval('power.CS.stats.full') == 30 and ticks > 3
    assert g.walks.cables == 1                          # one walk for all of those ticks


def test_body_index_lists_cables_at_bodies(game):
    g = _setup(game)
    game.run('''
        guests[2] = true
        bat = addActor("/Game/L.L:PersistentLevel.BP_Module_BatterySmall_C_9", 0)
        batteries[2] = bat.path
        batSock = addSocket(bat, "Socket")
        body = addCable("body", 201, bodySock, batSock)
        poll()
    ''')
    idx = game.eval('(power.bodyCables())')
    e = idx["/Game/L.L:PersistentLevel.Cable_body"]
    assert e is not None
    assert e.a == "@jag#ElectricSocket" and e.b == "@du2#VoyageModuleSocketView"
    assert idx["/Game/L.L:PersistentLevel.Cable_1"] is None
    game.run('poll()')                                   # gated: still listed
    assert game.eval('(power.bodyCables())')["/Game/L.L:PersistentLevel.Cable_body"] is not None
    game.run('body.gone = true poll()')                  # removed from the world
    assert game.eval('(power.bodyCables())')["/Game/L.L:PersistentLevel.Cable_body"] is None


def test_worn_tank_is_not_a_body_end(game):
    g = _setup(game)
    game.run('''
        tank = addActor("/Game/L.L:PersistentLevel.BP_Backpack_Tank_C_1", 55)
        tank.parent = pawn
        tankSock = addSocket(tank, "FuelSocket")
        worn = addCable("worn", 301, tankSock, s1)
        poll()
    ''')
    assert game.eval('(power.bodyCables())')["/Game/L.L:PersistentLevel.Cable_worn"] is None
    assert game.eval('power.CS.last["/Game/L.L:PersistentLevel.Cable_worn"].a') == "@rygg#FuelSocket"


def test_reset_clears_the_snapshot_and_index(game):
    g = _setup(game)
    game.run('poll() power.reset()')
    assert game.eval('#power.CS.list') == 0
    assert game.eval('next(power.CS.last)') is None
    game.run('poll()')                                   # a fresh first pass, all read
    assert g.power.CS.stats.full == 3 and g.power.CS.stats.gated == 0


# --- the join snapshot (P6) --------------------------------------------------

SNAP = '''
function addModule(n, state)
    local a = addActor("/Game/L.L:PersistentLevel.Mach_" .. n .. "_UAID_" .. n, 500 + n)
    function a:GetClass() return { GetFName = function() return name("BP_Recycler_C") end } end
    local m = obj(a.path .. ".VoyageModule")
    m.owner = a
    function m:GetOwner() return self.owner end
    function m:GetDesiredModuleState() return state end
    modules[#modules + 1] = m
end
for i = 1, 30 do addModule(i, i % 3) end
function ready(slot) power.handle({ "ready", tostring(slot), from = slot }) end
function tick() clock = clock + 0.05 power.tick() end
'''


def _lines(g, dest):
    out, i = [], 1
    while g.sent[i] is not None:
        if g.sent[i][1] == dest:
            out.append(g.sent[i][2])
        i += 1
    return out


def test_snapshot_goes_once_to_each_waiting_player_over_ticks(game):
    g = _setup(game)
    game.run(SNAP)
    game.run('ready(2) ready(3)')
    for _ in range(80):
        game.run('tick()')
    two, three = _lines(g, "2"), _lines(g, "3")
    assert two == three
    cablesTo2 = [ln for ln in two if ln.startswith("cable|")]
    assert len(cablesTo2) == 3
    states = ";".join(ln.split("|", 1)[1] for ln in two if ln.startswith("mstates|"))
    assert len(states.split(";")) == 30
    assert game.eval('power.NP.snap') is None


def test_the_snapshot_says_how_a_cable_with_a_loose_end_lies(game):
    # Laid straight to its end, one slid off a roof in the newcomer's game.
    g = _setup(game)
    game.run(SNAP)
    game.run("""loose = cables[1] loose.socks[loose.ConnectorMeshB] = nil
    loose.Cable.GetCableParticleLocations = function(_, o) for i = 1, 3 do o[i] = { X = i, Y = 0, Z = 0 } end end
    ready(2)""")
    for _ in range(80):
        game.run('tick()')
    shapes = [ln for ln in _lines(g, "2") if ln.startswith("cshape|")]
    assert len(shapes) == 1 and shapes[0].endswith("|1,0,0;2,0,0;3,0,0|l")


def test_ready_during_a_pass_waits_for_the_next(game):
    g = _setup(game)
    game.run(SNAP)
    game.run('ready(2) tick() tick()')
    game.run('ready(3)')
    for _ in range(80):
        game.run('tick()')
    two, three = _lines(g, "2"), _lines(g, "3")
    assert sorted(two) == sorted(three)
    assert len([ln for ln in three if ln.startswith("cable|")]) == 3


def test_a_leaver_is_dropped_from_the_pass(game):
    g = _setup(game)
    game.run(SNAP)
    game.run('ready(2) tick() tick() power.NP.left(2)')
    assert game.eval('power.NP.snap') is None


def _shape_keys(game):
    s = game.eval('(function() local t = {} for k in pairs(power.NP.shapeKeys) do t[#t + 1] = k end '
                  'table.sort(t) return table.concat(t, ",") end)()')
    return s.split(",") if s else []


def test_the_join_snapshot_does_not_mark_cables_for_shapes(game):
    # Audit #36: the snapshot only repeats the state for a newcomer whose save
    # has every cable real; marking them made the host read and send the
    # shape of every save cable to everyone.
    g = _setup(game)
    game.run(SNAP)
    game.run('poll() poll()')
    game.run('ready(2)')
    for _ in range(80):
        game.run('tick()')
    assert len([ln for ln in _lines(g, "2") if ln.startswith("cable|")]) == 3
    assert _shape_keys(game) == []
    # A change made here goes to everyone and marks that cable alone.
    game.run('c2.socks.B = nil poll()')
    assert any(ln.startswith("cable|i102|") for ln in _lines(g, "*"))
    assert _shape_keys(game) == ["i102"]
    game.run('ready(3)')
    for _ in range(80):
        game.run('tick()')
    assert _shape_keys(game) == ["i102"]


def test_reset_forgets_the_held_state_last_sent(game):
    # heldSent is per world like the rest of the cable state (review L8).
    game.run(SETUP)
    game.run('''
        function findUp(name)
            -- Through the module's functions and tables, to a function that
            -- has it as an upvalue.
            local seen, queue = {}, { power }
            while #queue > 0 do
                local x = table.remove(queue)
                if not seen[x] then
                    seen[x] = true
                    if type(x) == "table" then
                        for _, v in pairs(x) do
                            if type(v) == "function" or type(v) == "table" then queue[#queue + 1] = v end
                        end
                    else
                        local i = 1
                        while true do
                            local n, v = debug.getupvalue(x, i)
                            if not n then break end
                            if n == name then return v end
                            if type(v) == "function" or type(v) == "table" then queue[#queue + 1] = v end
                            i = i + 1
                        end
                    end
                end
            end
        end
        findUp("heldSent")["i1"] = "1"
        power.reset()
    ''')
    assert game.eval('next(findUp("heldSent"))') is None


def test_a_loose_end_is_put_on_the_surface_under_the_sent_point(game):
    # A gyro's anchor hook lay 20 cm inside the deck in the copies: only the
    # line going into the floor was seen (read live 2026-12-14).
    game.run('''
    power = require("power")
    DECK = 390
    local ksl = { LineTraceSingle = function(_, _, from, to) return to.Z <= DECK and from.Z >= DECK end }
    local was = StaticFindObject
    StaticFindObject = function(p) if p:find("KismetSystemLibrary") then return ksl end return was and was(p) end
    p = power.onSurface({}, { X = 1, Y = 2, Z = 370 })
    q = power.onSurface({}, { X = 1, Y = 2, Z = 9000 })
    ''')
    z = game.eval("p.Z")
    assert 390 + 18 - 2 <= z <= 390 + 18 + 2
    assert game.eval("q.Z") == 9000          # nothing below in reach: as sent
