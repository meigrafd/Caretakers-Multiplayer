"""power.lua: the receiver's wish store (audit #5). A switch, a machine state,
an F on a socket, a cable or its direction for an object not loaded in this
game (another player far away at another base) was logged as "not here" and
never applied: the game loaded its own old state when the player got there.
Now the last state that could not be applied is kept per kind and key and
tried again after props' index passes (props.passNo) or, for level objects,
after a while, with mock game objects."""

SETUP = '''
clock = 100
sent, consoles, presses, toggles, dirsSet = {}, {}, {}, {}, {}
objects = {}
cables = {}
package.loaded.boat = { addFrame = function() end }
FindObjects = function(_, cls)
    if cls == "ModulesConnectCable" then return cables end
    return {}
end
StaticFindObject = function(path) return objects[path] end
FName = function(s) return s end
ExecuteInGameThreadWithDelay = function() end
LoadAsset = function() end
local function rec(dest)
    return function(...) sent[#sent + 1] = { dest, table.concat({ ... }, "|") } end
end
fakeNet = { HOST = 1, me = 1, send = rec("*"), sendSure = rec("*R") }
function fakeNet.sendTo(slot, ...) rec(tostring(slot))(...) end
function fakeNet.sendToSure(slot, ...) rec(slot .. "R")(...) end
function fakeNet.sendHost(...) end

function name(s) return { ToString = function() return s end } end
local addr = 0
function obj(path, fields)
    local o = fields or {}
    o.path = path
    addr = addr + 16
    o.addr = addr
    function o:IsValid() return not self.gone end
    function o:GetFullName() return "Class " .. self.path end
    function o:GetAddress() return self.addr end
    function o:GetFName() return name(self.path:match("[^.:]+$")) end
    objects[path] = o
    return o
end
MODULE_CLS = obj("/Script/Voyage.VoyageModuleComponent")
PERSIST_CLS = obj("/Script/Voyage.VoyagePersistentActorComponent")
SOCKET_CLS = obj("/Script/Voyage.ModuleSocketComponent")
obj("/Script/Engine.Character")

-- What props' index has found: wire id -> persistent component. A thing not
-- in it is not loaded here; pass() is an index pass that finished.
byId = {}
fakeProps = { wire = function(s) return s end, version = 0, passes = 0, unsure = false, parked = {} }
function fakeProps.passNo() return fakeProps.passes end
function fakeProps.findById(id) return byId[tostring(id)] end
function fakeProps.missUnsure() return fakeProps.unsure end
function fakeProps.parkIfUnsure(kind, id, fn)
    if not fakeProps.unsure then return false end
    fakeProps.parked[#fakeProps.parked + 1] = fn
    return true
end
function fakeProps.isCopy() return false end
function fakeProps.suppressGone() end
function fakeProps.alias() end
function pass() fakeProps.passes = fakeProps.passes + 1 end

-- An actor with a save id, not loaded until load(a).
function addActor(n, id, cls)
    local a = obj("/Game/L.L:PersistentLevel." .. n)
    a.id, a.cls = id, cls or "BP_Tank_C"
    a.pc = obj(a.path .. ".Persist", { PersistentUniqueId = id })
    a.pc.owner = a
    function a.pc:GetOwner() return self.owner end
    a.comps = { [PERSIST_CLS] = a.pc }
    function a:GetComponentByClass(c) return self.comps[c] end
    a.sockets = {}
    function a:K2_GetComponentsByClass(c) if c == SOCKET_CLS then return self.sockets end return {} end
    function a:GetClass()
        local cls = self.cls
        return { GetFName = function() return name(cls) end, GetFullName = function() return "Class /Game/X." .. cls end }
    end
    function a:K2_GetActorLocation() return { X = 0, Y = 0, Z = 0 } end
    function a:IsA() return false end
    return a
end
function load(a) byId[tostring(a.id)] = a.pc end

function addModule(n, id, state)
    local a = addActor(n, id)
    local m = obj(a.path .. ".Module", { state = state })
    m.owner = a
    function m:GetOwner() return self.owner end
    function m:GetDesiredModuleState() return self.state end
    function m:SetDesiredModuleState(s) self.state = s end
    function m:SocketInteractAction(c) presses[#presses + 1] = c:GetFName():ToString() end
    a.comps[MODULE_CLS] = m
    return a, m
end
function addSocket(a, sname)
    local s = obj(a.path .. "." .. sname, { used = false })
    s.owner = a
    function s:GetOwner() return self.owner end
    function s:IsSocketConnected() return self.used end
    function s:K2_GetComponentLocation() return { X = 0, Y = 0, Z = 0 } end
    function s:SetSocketDirectionType(d) dirsSet[#dirsSet + 1] = d end
    a.sockets[#a.sockets + 1] = s
    return s
end
function addSwitch(n, id, on)
    local a = addActor(n, id, "BP_Module_Generic_Switch_C")
    a.on = on
    function a:IsOn() return self.on end
    function a:ToggleSwitch() self.on = not self.on toggles[#toggles + 1] = self.path end
    function a:TurnON() self.on = true end
    function a:TurnOFF() self.on = false end
    return a
end

pawn = addActor("BP_FirstPersonCharacter_New_C_1", 7, "BP_FirstPersonCharacter_New_C")
power = require("power")
power.peers = {
    ids = function() return { 2 } end, each = function() end,
    puppet = function() return nil end, any = function() return nil end,
    onLeave = function() end, onPuppet = function() end,
}
power.init(fakeNet, function() end, function() return { Pawn = pawn } end, function() return clock end, fakeProps,
    function(cmd) consoles[#consoles + 1] = cmd end, false, nil)

function msg(...) local t = { ... } t.from = 2 power.handle(t) end
function step() power.NP.wishStep() end
function wish(kind, key) return power.NP.wish[kind .. " " .. key] end
function sentKind(kind)
    local n = 0
    for _, s in ipairs(sent) do if s[2]:sub(1, #kind + 1) == kind .. "|" then n = n + 1 end end
    return n
end
'''


def _setup(game):
    game.run(SETUP)
    return game.lua.globals()


def test_machine_state_applied_after_an_index_pass_and_not_sent_back(game):
    g = _setup(game)
    game.run('a, m = addModule("Tank_5", 5, 0)')
    game.run('msg("mstate", "2", "i5", "1")')              # not loaded here
    assert game.eval('wish("mstate", "i5") ~= nil') is True
    # It streams in with this game's old state; the poll lists it.
    game.run('load(a) power.MS.list = { { path = m.path, key = "i5" } } power.MS.wire.i5 = 0')
    game.run('clock = clock + 1.1 power.pollModuleStates()')
    for _ in range(5):
        game.run('power.pollModuleStates()')
    assert g.m.state == 0
    game.run('step()')                                      # no pass yet: not due
    assert g.m.state == 0
    game.run('pass() step()')
    assert g.m.state == 1
    game.run('clock = clock + 1.1 for i = 1, 5 do power.pollModuleStates() end')
    assert game.eval('sentKind("mstate")') == 0
    # The game sets its loaded state over it: not sent, undone by the check.
    game.run('m.state = 0 clock = clock + 1.1 for i = 1, 5 do power.pollModuleStates() end')
    assert game.eval('sentKind("mstate")') == 0
    game.run('clock = clock + 4 step()')
    assert g.m.state == 1
    game.run('clock = clock + 13 step() step()')
    assert game.eval('wish("mstate", "i5")') is None


def test_switch_keeps_only_the_last_state(game):
    g = _setup(game)
    game.run('sw = addSwitch("Lever_7", 7, false)')
    game.run('msg("switch", "2", "i7", "1") msg("switch", "2", "i7", "0")')
    assert game.eval('#wish("switch", "i7").msgs') == 1
    game.run('load(sw) pass() step()')
    assert game.eval('#toggles') == 0 and g.sw.on is False
    game.run('msg("switch", "2", "i7", "1")')               # loaded now: applied at once
    assert g.sw.on is True and game.eval('wish("switch", "i7")') is None

    game.run('sw2 = addSwitch("Lever_8", 8, false)')
    game.run('msg("switch", "2", "i8", "0") msg("switch", "2", "i8", "1")')
    game.run('load(sw2) pass() step()')
    assert g.sw2.on is True and game.eval('#toggles') == 2


def test_a_change_made_here_drops_the_wish(game):
    g = _setup(game)
    game.run('a, m = addModule("Tank_6", 6, 0)')
    game.run('msg("mstate", "2", "i6", "1")')
    game.run('load(a) power.MS.list = { { path = m.path, key = "i6" } }')
    game.run('clock = clock + 1.1 for i = 1, 5 do power.pollModuleStates() end')   # baseline 0
    game.run('m.state = 2 clock = clock + 1.1 for i = 1, 5 do power.pollModuleStates() end')
    assert game.eval('sentKind("mstate")') == 1
    assert game.eval('wish("mstate", "i6")') is None
    game.run('pass() step()')
    assert g.m.state == 2


def test_socket_presses_are_replayed_in_order(game):
    g = _setup(game)
    game.run('a = addModule("Tank_8", 8, 0) addSocket(a, "In") addSocket(a, "Out") addSocket(a, "Balance")')
    game.run('msg("sockact", "2", "i8", "In") msg("sockact", "2", "i8", "Out")')
    assert game.eval('#presses') == 0
    # Loaded, no pass yet: a third press waits behind the two older ones.
    game.run('load(a) msg("sockact", "2", "i8", "Balance")')
    assert [game.eval(f'presses[{i}]') for i in (1, 2, 3)] == ["In", "Out", "Balance"]
    assert game.eval('wish("sockact", "i8")') is None


MODES = '''
function modal(a, s, mode)          -- F steps 0 -> 1 -> 2 -> 0, as the game does
    s.Port = { Type = mode }
    local m = a.comps[MODULE_CLS]
    function m:SocketInteractAction(c)
        presses[#presses + 1] = c:GetFName():ToString()
        c.Port.Type = (c.Port.Type + 1) % 3
    end
    function s:SetSocketDirectionType(d) dirsSet[#dirsSet + 1] = d self.Port.Type = d end
end
'''


def test_a_socket_ends_in_the_senders_mode_whatever_it_was(game):
    g = _setup(game)
    game.run(MODES + 'a = addModule("Tank_8", 8, 0) s = addSocket(a, "In") load(a)')
    for was in range(3):
        for want in range(3):
            game.run(f'modal(a, s, {was}) msg("sockst", "2", "i8", "In", "{want}")')
            assert g.s.Port.Type == want
            game.run(f'msg("sockst", "2", "i8", "In", "{want}")')       # said twice: the same
            assert g.s.Port.Type == want


def test_a_socket_not_loaded_yet_gets_the_last_mode_said(game):
    g = _setup(game)
    game.run(MODES + 'a = addModule("Tank_8", 8, 0) s = addSocket(a, "In") o = addSocket(a, "Out") modal(a, s, 0) modal(a, o, 0)')
    game.run('msg("sockst", "2", "i8", "In", "1") msg("sockst", "2", "i8", "Out", "1") msg("sockst", "2", "i8", "In", "2")')
    game.run('load(a) pass() step()')
    assert (g.s.Port.Type, g.o.Port.Type) == (2, 1)


def test_unanchored_cable_is_copied_only_into_free_sockets(game):
    g = _setup(game)
    game.run('power.pollCables() clock = clock + 61')        # past the load grace
    game.run('a = addModule("Tank_50", 50, 0) b = addModule("Tank_51", 51, 0)')
    game.run('sa, sb = addSocket(a, "S1"), addSocket(b, "S1")')
    cable = 'msg("cable", "2", "i900", "/Game/Cable.BP_ModuleCable_Electric_C", "i50#S1", "i51#S1", "1000", "500")'
    game.run(cable)
    game.run('clock = clock + 7 ' + cable)                   # after the missing-socket wait
    assert game.eval('wish("cable", "i900") ~= nil') is True
    assert game.eval('#consoles') == 0
    # The sockets come, taken by this game's own cable (not indexed yet): no copy.
    game.run('sa.used, sb.used = true, true load(a) load(b) pass() step()')
    assert game.eval('#consoles') == 0 and game.eval('wish("cable", "i900") ~= nil') is True
    game.run('sa.used, sb.used = false, false clock = clock + 2 pass() step()')   # after the miss's backoff
    assert game.eval('#consoles') == 1 and game.eval("consoles[1]").startswith("summon ")
    assert game.eval('wish("cable", "i900")') is None


def test_cable_direction_outlives_sixty_seconds(game):
    g = _setup(game)
    game.run('a = addModule("Tank_60", 60, 0) b = addModule("Tank_61", 61, 0)')
    game.run('sa, sb = addSocket(a, "S1"), addSocket(b, "S1")')
    game.run('''
        c = addActor("Cable_901", 901, "BP_ModuleCable_Electric_C")
        c.ConnectorMeshA, c.ConnectorMeshB = "A", "B"
        c.socks = { A = sa, B = sb }
        function c:GetSocket(conn) return self.socks[conn] end
        c.DirectionA, c.DirectionB = 0, 0
        c.SphereA = { K2_GetComponentLocation = function() return { X = 0, Y = 0, Z = 0 } end }
        c.SphereB = c.SphereA
    ''')
    game.run('msg("cdir", "2", "i901", "i60#S1", "1", "2")')
    for _ in range(70):
        game.run('clock = clock + 1 power.tick()')
    assert game.eval('wish("cdir", "i901") ~= nil') is True
    game.run('load(a) load(b) load(c) pass() step()')
    assert g.c.DirectionA == 1 and g.c.DirectionB == 2


def test_level_objects_are_tried_again_by_time(game):
    g = _setup(game)
    path = "/Game/L.L:PersistentLevel.Pump_UAID_X"
    game.run(f'''
        lm = {{ state = 0 }}
        function lm:IsValid() return true end
        function lm:GetDesiredModuleState() return self.state end
        function lm:SetDesiredModuleState(s) self.state = s end
        la = {{ comps = {{ [MODULE_CLS] = lm }} }}
        function la:IsValid() return true end
        function la:GetComponentByClass(c) return self.comps[c] end
    ''')
    game.run(f'msg("mstate", "2", "p{path}", "2")')
    assert game.eval(f'wish("mstate", "p{path}") ~= nil') is True
    game.run(f'objects["{path}"] = la clock = clock + 1 step()')
    assert g.lm.state == 0
    game.run('clock = clock + 3 step()')                     # no index pass for level objects
    assert g.lm.state == 2


def test_wishes_go_with_gone_reset_and_age(game):
    g = _setup(game)
    game.run('msg("mstate", "2", "i70", "1") msg("switch", "2", "ci70/Switch_1", "1")')
    game.run('msg("mstate", "2", "i71", "1")')
    assert game.eval('wish("switch", "ci70/Switch_1") ~= nil') is True
    owner = 'local o = {} function o:IsA() return false end return o'
    game.run(f'fakeProps.goneHook((function() {owner} end)(), "70", 2)')
    assert game.eval('wish("mstate", "i70")') is None
    assert game.eval('wish("switch", "ci70/Switch_1")') is None
    game.run('fakeProps.missingGoneHook("71")')
    assert game.eval('wish("mstate", "i71")') is None
    game.run('msg("mstate", "2", "i72", "1")')
    game.run('clock = clock + power.NP.W.AGE + 1 step()')
    assert game.eval('wish("mstate", "i72")') is None
    game.run('msg("mstate", "2", "i73", "1") power.reset()')
    assert game.eval('next(power.NP.wish)') is None


def test_retries_are_limited_per_tick(game):
    g = _setup(game)
    game.run('mods = {} for i = 1, 12 do local a, m = addModule("T" .. i, 100 + i, 0) mods[i] = m '
             'msg("mstate", "2", "i" .. (100 + i), "1") load(a) end')
    game.run('pass() step()')
    done = game.eval('(function() local n = 0 for _, m in ipairs(mods) do if m.state == 1 then n = n + 1 end end return n end)()')
    assert done == game.eval('power.NP.W.PER_TICK')
    for _ in range(3):
        game.run('step()')
    done = game.eval('(function() local n = 0 for _, m in ipairs(mods) do if m.state == 1 then n = n + 1 end end return n end)()')
    assert done == 12


def test_waiting_direction_goes_with_reset(game):
    """A direction parked for a cable not here yet belongs to the world it came
    in: after a world change it must not be set on a cable of the same key."""
    g = _setup(game)
    game.run('a = addModule("Tank_62", 62, 0) b = addModule("Tank_63", 63, 0)')
    game.run('sa, sb = addSocket(a, "S1"), addSocket(b, "S1")')
    game.run('''
        c = addActor("Cable_902", 902, "BP_ModuleCable_Electric_C")
        c.ConnectorMeshA, c.ConnectorMeshB = "A", "B"
        c.socks = { A = sa, B = sb }
        function c:GetSocket(conn) return self.socks[conn] end
        c.DirectionA, c.DirectionB = 0, 0
        c.SphereA = { K2_GetComponentLocation = function() return { X = 0, Y = 0, Z = 0 } end }
        c.SphereB = c.SphereA
    ''')
    game.run('msg("cdir", "2", "i902", "i62#S1", "1", "2")')
    game.run('power.reset()')
    game.run('load(a) load(b) load(c)')
    for _ in range(3):
        game.run('clock = clock + 1.1 power.tick()')
    assert g.c.DirectionA == 0 and g.c.DirectionB == 0
    assert game.eval('#dirsSet') == 0


def test_a_wish_that_keeps_missing_is_tried_less_often(game):
    # Report 20261208-200447: a guest far from its boat's cables spent 370 ms
    # a second looking them up again.
    _setup(game)
    game.run('msg("switch", "2", "i77", "1")')
    game.run('tries = 0 local fn = power.NP.WISH_FN.switch '
             'power.NP.WISH_FN.switch = function(m) tries = tries + 1 return fn(m) end')
    for _ in range(60):
        game.run('clock = clock + 1 pass() step()')
    # Without the backoff one try a pass, 60; with it 1, 2, 4, ... 32 s apart.
    assert 4 <= game.eval('tries') <= 7


def test_a_newer_word_for_a_missing_object_keeps_its_wait(game):
    # Report 20261208-212056: a far base's machines changed state every few
    # seconds; each new word started the wish over and the guest lagged.
    _setup(game)
    game.run('tries = 0 local fn = power.NP.WISH_FN.switch '
             'power.NP.WISH_FN.switch = function(m) tries = tries + 1 return fn(m) end')
    for i in range(60):
        game.run(f'msg("switch", "2", "i77", "{i % 2}") clock = clock + 1 pass() step()')
    assert game.eval('tries') <= 8
    # Far away from there: tried soon again.
    game.run('pawn.K2_GetActorLocation = function() return { X = 50000, Y = 0, Z = 0 } end')
    game.run('before = tries clock = clock + 1 pass() step()')
    game.run('clock = clock + 1 pass() step()')
    assert game.eval('tries') > game.eval('before')


def test_a_parked_older_socket_word_does_not_undo_a_newer_one(game):
    g = _setup(game)
    game.run(MODES + 'a = addModule("Tank_8", 8, 0) s = addSocket(a, "In") modal(a, s, 0)')
    game.run('fakeProps.unsure = true msg("sockst", "2", "i8", "In", "1") fakeProps.unsure = false load(a)')
    game.run('msg("sockst", "2", "i8", "In", "2") for _, f in ipairs(fakeProps.parked) do f() end')
    assert g.s.Port.Type == 2
    # The own press of this tick is the newest word of all.
    game.run('power.NP.pressed["i8#In"] = { path = "x", key = "i8", name = "In", was = 2, times = 1 }')
    game.run('msg("sockst", "2", "i8", "In", "0")')
    assert g.s.Port.Type == 2


def test_a_cable_into_a_module_that_is_not_here_is_made_when_it_is(game):
    """User 2026-12-19: a cable another player built popped up at the own
    player and was gone seconds later. Its copy is made at the player and its
    ends are put at their sockets; one socket's module (a chip that had fallen
    off the boat in this game) was not here."""
    _setup(game)
    game.run('power.pollCables() clock = clock + 61')        # past the load grace
    game.run('a = addModule("Tank_50", 50, 0) b = addModule("Tank_51", 51, 0)')
    game.run('sa, sb = addSocket(a, "S1"), addSocket(b, "S1") load(a)')      # only one of the two is here
    cable = 'msg("cable", "2", "i900", "/Game/Cable.BP_ModuleCable_Electric_C", "i50#S1", "i51#S1", "1000", "500")'
    game.run(cable)
    game.run('clock = clock + 7 ' + cable)
    assert game.eval('#consoles') == 0                       # no copy hanging from the one socket to the player
    assert game.eval('wish("cable", "i900") ~= nil') is True
    game.run('load(b) clock = clock + 2 pass() step()')      # the module is here
    assert game.eval('#consoles') == 1 and game.eval("consoles[1]").startswith("summon ")


def test_an_end_at_a_players_body_does_not_hold_a_cable_back(game):
    _setup(game)
    game.run('power.pollCables() clock = clock + 61')
    game.run('a = addModule("Tank_50", 50, 0) sa = addSocket(a, "S1") load(a)')
    assert game.eval('power.NP.absentSocket("i50#S1", "@jag#ElectricSocket")') is None
    assert game.eval('power.NP.absentSocket("i50#S1", "-")') is None
    assert game.eval('power.NP.absentSocket("i50#S1", "i51#S1")') == "i51#S1"


def test_a_cable_is_made_as_soon_as_its_modules_are_listed_again(game):
    """One flew 1.5 km off and back: the wait of the boat's lines had grown to a
    minute while the place was not loaded, and went on once it was (two copies
    on one PC, 2026-12-19)."""
    _setup(game)
    game.run('power.pollCables() clock = clock + 61')
    game.run('a = addModule("Tank_50", 50, 0) b = addModule("Tank_51", 51, 0) sa, sb = addSocket(a, "S1"), addSocket(b, "S1")')
    cable = 'msg("cable", "2", "i900", "/Game/Cable.BP_ModuleCable_Electric_C", "i50#S1", "i51#S1", "1000", "500")'
    game.run(cable + ' clock = clock + 7 ' + cable)
    game.run('for i = 1, 60 do clock = clock + 1 pass() step() end')
    assert game.eval('wish("cable", "i900").misses') >= 5
    # Loaded; a census of the register, which reads nothing else here.
    game.run('''
        load(a) load(b)
        power.NP.slots.take = function() return true end
        function list(m)
            local all = { m }
            FindObjects = function(_, cls) if cls == "VoyageModuleComponent" then return all end return {} end
            for _ = 1, 5 do power.NP.REG.at = power.NP.REG.census and power.NP.REG.at or -100 power.NP.REG.step() end
        end
        list(nil) clock = clock + 1 step()
    ''')
    assert game.eval('#consoles') == 0                       # nothing new listed: the wait goes on
    game.run('list(a.comps[MODULE_CLS]) step()')
    assert game.eval('#consoles') == 1
    game.run('clock = clock + 1 step()')
    assert game.eval('#consoles') == 1
