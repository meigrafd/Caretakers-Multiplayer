"""power.lua with an actor that has several module components (the Exodus
rocket: methane, oxygen, electricity). Each module gets a key of its own
(actor key ~ component name), its levels and machine state go to that module,
and a socket press goes to the module the socket belongs to. An actor with
one module keeps the plain actor key."""

SETUP = '''
clock = 100
sent = {}
objects = {}
modules = {}
package.loaded.boat = { addFrame = function() end }
FindObjects = function(_, cls)
    if cls == "VoyageModuleComponent" then return modules end
    return {}
end
StaticFindObject = function(path) return objects[path] end
local function rec(dest)
    return function(...) sent[#sent + 1] = { dest, table.concat({ ... }, "|") } end
end
fakeNet = { HOST = 1, me = 1, send = rec("*"), sendSure = rec("*R") }
function fakeNet.sendTo(slot, ...) rec(tostring(slot))(...) end
function fakeNet.sendToSure(slot, ...) rec(slot .. "R")(...) end
function fakeNet.sendHost(...) rec("host")(...) end

function obj(path, fields)
    local o = fields or {}
    o.path = path
    function o:IsValid() return true end
    function o:GetFullName() return "Object " .. self.path end
    function o:GetAddress() return self.path end
    objects[path] = o
    return o
end

-- An actor at (x, y) with modules named in names; types[i]: the resource type
-- module i stores.
function addActor(name, x, y, names, types)
    local apath = "/Game/L.L:PersistentLevel." .. name .. "_UAID_" .. name
    local a = obj(apath, { loc = { X = x, Y = y, Z = 0 }, mods = {} })
    function a:K2_GetActorLocation() return self.loc end
    a.RootComponent = { GetAttachParent = function() return nil end }
    function a:IsA() return false end
    function a:GetClass() return { GetFName = function() return { ToString = function() return name .. "_C" end } end } end
    function a:K2_GetComponentsByClass() return self.mods end
    function a:GetComponentByClass() return self.mods[1] end
    for i, n in ipairs(names) do
        local m = obj(apath .. "." .. n, { owner = a, levels = { [types[i]] = 10 }, state = 0, name = n, Sockets = { list = {} } })
        function m.Sockets:ForEach(fn) for k, v in ipairs(self.list) do fn(k, { get = function() return v end }) end end
        function m:GetOwner() return self.owner end
        function m:GetFName() local s = self.name return { ToString = function() return s end } end
        function m:GetMaxResourceAmount(t) return self.levels[t] and 100 or 0 end
        function m:GetTotalResourcesAmountForType(t) return self.levels[t] or 0 end
        function m:ForceAddResource(t, d) self.levels[t] = (self.levels[t] or 0) + d end
        function m:AddResource(t, d) self.levels[t] = (self.levels[t] or 0) + d end
        function m:RemoveResource(t, d) self.levels[t] = (self.levels[t] or 0) - d end
        function m:GetDesiredModuleState() return self.state end
        function m:SetDesiredModuleState(s) self.state = s end
        function m:SocketInteractAction(sock) self.pressed = sock.name end
        a.mods[#a.mods + 1] = m
        modules[#modules + 1] = m
    end
    return a
end

-- A socket on actor a, listed in module m's Sockets.
function addSocket(a, m, name)
    local s = obj(a.path .. "." .. name, { name = name, Port = { Type = 0 } })
    function s:GetFName() local n = self.name return { ToString = function() return n end } end
    m.Sockets.list[#m.Sockets.list + 1] = s
    a.sockets = a.sockets or {}
    a.sockets[#a.sockets + 1] = s
    return s
end

guests = { [2] = { X = 0, Y = 0 } }
power = require("power")
power.peers = {
    ids = function() return { 2 } end,
    each = function(fn)
        for s, l in pairs(guests) do
            fn(s, { K2_GetActorLocation = function() return { X = l.X, Y = l.Y, Z = 0 } end, IsValid = function() return true end })
        end
    end,
    puppet = function() return nil end, any = function() return nil end,
    onLeave = function() end, onPuppet = function() end,
}
pawn = { IsValid = function() return true end, K2_GetActorLocation = function() return { X = 0, Y = 0, Z = 0 } end }
local pc = { Pawn = pawn }
power.init(fakeNet, function() end, function() return pc end, function() return clock end, { wire = function(s) return s end },
    function() end, true, nil)
function census()
    for i = 1, 5 do clock = clock + 0.05 power.NP.REG.lazyLeft = 1000 power.NP.REG.step() end
end
function chargeRound()
    clock = clock + 2.1
    for i = 1, 5 do power.NP.REG.lazyLeft = 1000 power.sendCharges() clock = clock + 0.05 end
end
function charges()
    local out = {}
    for _, s in ipairs(sent) do
        local kind, rest = s[2]:match("^(%w+)|(.*)$")
        if kind == "charge" then for e in rest:gmatch("[^;|]+") do out[#out + 1] = e end end
    end
    table.sort(out)
    return table.concat(out, " ")
end
'''

ROCKET = "pRocket_UAID_Rocket"


def _setup(game):
    game.run(SETUP)
    game.run('rk = addActor("Rocket", 10, 0, { "VoyageModule_Methane", "VoyageModule_Oxygen", "VoyageModule_Electricity" }, { 4, 5, 0 })')
    game.run('tank = addActor("Tank", 20, 0, { "VoyageModule" }, { 0 })')
    return game.lua.globals()


def _key(name, module=None):
    k = f"p/Game/L.L:PersistentLevel.{name}_UAID_{name}"
    return k + "~" + module if module else k


def test_each_module_of_the_rocket_has_its_own_key_and_levels(game):
    _setup(game)
    game.run('census() chargeRound()')
    line = game.eval('charges()')
    assert _key("Rocket", "VoyageModule_Methane") + "=4:10.0" in line
    assert _key("Rocket", "VoyageModule_Oxygen") + "=5:10.0" in line
    assert _key("Rocket", "VoyageModule_Electricity") + "=0:10.0" in line
    # One module: the plain actor key, as before.
    assert _key("Tank") + "=0:10.0" in line
    assert _key("Tank") + "~" not in line


def test_a_level_for_one_rocket_module_goes_to_that_module(game):
    _setup(game)
    key = _key("Rocket", "VoyageModule_Oxygen")
    game.run(f'power.NP.levels({{ "charge", 0, "{key}", levels = {{ [5] = 60 }}, far = true }})')
    assert game.eval('rk.mods[2].levels[5]') == 60
    assert game.eval('rk.mods[1].levels[5]') is None
    assert game.eval('rk.mods[1].levels[4]') == 10


def test_moduleOf_splits_the_key(game):
    _setup(game)
    a, m, base = game.eval(f'power.NP.moduleOf("{_key("Rocket", "VoyageModule_Electricity")}")')
    assert m.name == "VoyageModule_Electricity" and base == _key("Rocket")
    a, m, base = game.eval(f'power.NP.moduleOf("{_key("Tank")}")')
    assert m.name == "VoyageModule" and base == _key("Tank")
    a, m, base = game.eval(f'power.NP.moduleOf("{_key("Rocket", "NoSuchModule")}")')
    assert a is not None and m is None


def test_machine_state_for_a_rocket_module_goes_to_that_module(game):
    _setup(game)
    key = _key("Rocket", "VoyageModule_Electricity")
    game.run(f'power.handle({{ "mstate", 0, "{key}", "2", from = 2 }})')
    assert game.eval('rk.mods[3].state') == 2
    assert game.eval('rk.mods[1].state') == 0


def test_a_socket_press_goes_to_the_module_that_owns_the_socket(game):
    _setup(game)
    game.run('s1 = addSocket(rk, rk.mods[2], "VoyageModuleSocketView1")')
    game.run('''
        local sockets = rk.sockets
        rk.K2_GetComponentsByClass = function(self, cls)
            if cls and cls.sock then return sockets end
            return self.mods
        end
        local find = StaticFindObject
        StaticFindObject = function(p)
            if p == "/Script/Voyage.ModuleSocketComponent" then return { sock = true } end
            return find(p)
        end
    ''')
    m = game.eval('power.NP.socketModule(rk, s1, rk.mods[1])')
    assert m.name == "VoyageModule_Oxygen"
    # One module: the one given, nothing looked up.
    assert game.eval('power.NP.socketModule(tank, s1, tank.mods[1]) == tank.mods[1]') is True
