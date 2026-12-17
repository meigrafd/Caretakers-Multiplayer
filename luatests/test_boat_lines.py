"""boat.lua, which mooring line holds which boat (upstream 0.2.54): with one
list for all boats, a line on the barge held every boat the mod knew, the
Surface Runner too wherever it lay, and it could not be driven while the barge
was moored. A line belongs to the boat its socket's actor is or hangs on,
failing that to the boat nearest one of its ends."""
from conftest import table

SETUP = '''
package.preload.UEHelpers = function() return {} end
function LoopInGameThreadWithDelay() end
clock = 100
net = { HOST = 1, me = 1 }
function net.send() end
function net.sendTo() end
boat = require("boat")
boat.init(net, function() end, function() return {} end, function() return clock end, true)
-- An upvalue by name, in any function reachable from the module's own.
local function find(name)
    local seen = {}
    local function walk(fn)
        if seen[fn] then return end
        seen[fn] = true
        local i = 1
        while true do
            local n, v = debug.getupvalue(fn, i)
            if not n then return end
            if n == name then return v end
            if type(v) == "function" then
                local got = walk(v)
                if got then return got end
            elseif type(v) == "table" and n == "ML" then
                for _, f in pairs(v) do
                    if type(f) == "function" then
                        local got = walk(f)
                        if got then return got end
                    end
                end
            end
            i = i + 1
        end
    end
    return walk(boat.linesOf)
end
boats = find("boats")
local addr = 0
function actor(name, x, parent)
    addr = addr + 1
    local a = { addr = addr, name = name, at = { X = x, Y = 0, Z = 0 }, parent = parent }
    function a:IsValid() return true end
    function a:GetAddress() return self.addr end
    function a:GetFName() return { ToString = function() return self.name end } end
    function a:GetFullName() return "Actor /Game/W.W:PersistentLevel." .. self.name end
    function a:K2_GetActorLocation() return self.at end
    function a:GetAttachParentActor() return self.parent end
    return a
end
BARGE, RUNNER = actor("BP_Barge_C_1", 0), actor("BP_SurfaceRunner_C_1", 20000)
boats.id1, boats.id2 = BARGE, RUNNER
-- A line: plugged into sockets of `owners` (nil: none found), its ends at ax and bx.
cables = {}
function cable(path, owners, ax, bx)
    local c = { ConnectorMeshA = "A", ConnectorMeshB = "B" }
    function c:IsValid() return true end
    function c:GetSocket(conn)
        local o = owners and owners[conn]
        return o and { IsValid = function() return true end, GetOwner = function() return o end } or nil
    end
    c.SphereA = { K2_GetComponentLocation = function() return { X = ax or 9e6, Y = 0, Z = 0 } end }
    c.SphereB = { K2_GetComponentLocation = function() return { X = bx or 9e6, Y = 0, Z = 0 } end }
    cables[path] = c
end
StaticFindObject = function(path) return cables[path] end
function set(...) boat.mooringCables = { ... } end
'''


def _lines(game, key):
    return table(game.eval(f'boat.linesOf("{key}")'))


def test_a_line_holds_the_boat_its_socket_is_on(game):
    game.run(SETUP)
    game.run('BOLLARD = actor("BP_Bollard_C_4", 300)')
    game.run('cable("c1", { A = BOLLARD, B = BARGE }) cable("c2", { A = RUNNER, B = BOLLARD }) set("c1", "c2")')
    assert _lines(game, "id1") == ["c1"]
    assert _lines(game, "id2") == ["c2"]


def test_a_socket_on_a_module_of_the_boat_counts_for_the_boat(game):
    game.run(SETUP)
    game.run('MODULE = actor("BP_Cleat_C_9", 100, actor("BP_Deck_C_2", 100, BARGE))')
    game.run('cable("c1", { B = MODULE }) set("c1")')
    assert _lines(game, "id1") == ["c1"]
    assert _lines(game, "id2") == []


def test_a_socket_in_the_boats_level_instance_counts_for_the_boat(game):
    game.run(SETUP)
    game.run('FIXED = actor("BP_Cleat_C_1", 0)')
    game.run('function FIXED:GetFullName() return "Actor /Game/W.W:PersistentLevel.BP_Barge_C_1LevelInstance_3.BP_Cleat_C_1" end')
    game.run('cable("c1", { A = FIXED }) set("c1")')
    assert _lines(game, "id1") == ["c1"]


def test_without_a_socket_the_nearest_boat_within_reach_has_the_line(game):
    game.run(SETUP)
    game.run('cable("c1", nil, 19000, 500000) cable("c2", nil, 900000, 800000) set("c1", "c2")')
    assert _lines(game, "id2") == ["c1"]          # 10 m from the Runner, 190 m from the barge
    assert _lines(game, "id1") == []              # c2 is near no boat: it holds none


def test_the_barge_moored_leaves_the_runner_free(game):
    # The report: the Runner could not be driven while the barge was moored.
    game.run(SETUP)
    game.run('BOLLARD = actor("BP_Bollard_C_4", 300)')
    game.run('cable("c1", { A = BOLLARD, B = BARGE }) cable("c2", { A = BOLLARD, B = BARGE }) set("c1", "c2")')
    assert len(_lines(game, "id1")) == 2
    assert _lines(game, "id2") == []


def test_a_line_that_is_gone_holds_nothing_and_a_new_list_is_read_at_once(game):
    game.run(SETUP)
    game.run('cable("c1", { A = BARGE }) set("c1", "c-gone")')
    assert _lines(game, "id1") == ["c1"]
    game.run('cable("c3", { A = BARGE }) set("c1", "c3")')
    assert _lines(game, "id1") == ["c1", "c3"]
    game.run('set()')
    assert _lines(game, "id1") == []


# A vehicle: IsA answers for the vehicles' class only.
VEHICLE = '''
VEHICLE_CLASS = { IsValid = function() return true end }
local findCable = StaticFindObject
StaticFindObject = function(path)
    if path == "/Script/Voyage.VoyageVehiclePawn" then return VEHICLE_CLASS end
    return findCable(path)
end
function vehicle(name, x, parent)
    local a = actor(name, x, parent)
    function a:IsA(cls) return cls == VEHICLE_CLASS end
    return a
end
CLEAT = actor("BP_MooringCable_Socket_C_4", 0, BARGE)
BOLLARD = actor("BP_Bollard_C_4", 300)
'''


def test_a_jet_ski_tied_to_the_barge_does_not_moor_the_barge(game):
    # Read live 2026-12-15: under way the barge counted as moored and could not be steered.
    game.run(SETUP)
    game.run(VEHICLE)
    game.run('SKI = vehicle("BP_JetSki_C_1", 100)')
    game.run('cable("c1", { A = SKI, B = CLEAT }, 100, 0) cable("c2", { A = CLEAT, B = SKI }, 0, 100) set("c1", "c2")')
    assert _lines(game, "id1") == []
    # The barge's own line to the quay still counts beside it.
    game.run('cable("c3", { A = BOLLARD, B = CLEAT }) set("c1", "c3")')
    assert _lines(game, "id1") == ["c3"]


def test_a_vehicle_on_the_deck_or_at_a_bollard_moors_no_boat(game):
    game.run(SETUP)
    game.run(VEHICLE)
    game.run('GYRO = vehicle("BP_Gyro_C_1", 100, BARGE)')
    game.run('cable("c1", { A = GYRO, B = CLEAT }, 100, 0) cable("c2", { A = GYRO, B = BOLLARD }, 100, 300)')
    game.run('cable("c3", { A = BOLLARD, B = GYRO }, 300, 100) set("c1", "c2", "c3")')
    assert _lines(game, "id1") == []


def test_a_line_to_a_creature_does_not_moor_the_boat(game):
    # 2026-12-17: moored to the whale the boat was held, calmed and drawn to it,
    # and could not be driven. Known by the game's Pawn class, not by a name.
    game.run(SETUP)
    game.run(VEHICLE)
    game.run('''
PAWN_CLASS = { IsValid = function() return true end }
local findPawn = StaticFindObject
StaticFindObject = function(path)
    if path == "/Script/Engine.Pawn" then return PAWN_CLASS end
    return findPawn(path)
end
WHALE = actor("BP_NPC_Whale_C_1", 2000)
function WHALE:IsA(cls) return cls == PAWN_CLASS end
cable("c1", { A = WHALE, B = CLEAT }, 2000, 0) set("c1")
''')
    assert _lines(game, "id1") == []
    # A line to the quay beside it still moors the boat.
    game.run('cable("c2", { A = BOLLARD, B = CLEAT }) set("c1", "c2")')
    assert _lines(game, "id1") == ["c2"]


def test_a_boat_that_is_a_vehicle_pawn_itself_still_counts(game):
    game.run(SETUP)
    game.run(VEHICLE)
    game.run('function BARGE:IsA(cls) return cls == VEHICLE_CLASS end')
    game.run('cable("c1", { A = BOLLARD, B = BARGE }) set("c1")')
    assert _lines(game, "id1") == ["c1"]


def test_a_line_between_two_boats_moors_neither(game):
    game.run(SETUP)
    game.run('cable("c1", { A = RUNNER, B = BARGE }) set("c1")')
    assert _lines(game, "id1") == []
    assert _lines(game, "id2") == []
