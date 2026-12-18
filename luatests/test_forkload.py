"""The forklift (user 2026-12-15): fork height and tilt reach the copies, and what
the fork lifts is streamed, so that a player can stand on it."""
from test_props_index import SETUP as PROPS
from test_stack import TAGS
from test_vehicle_owner import SETUP as VEHICLE

FORK = '''
forkCls = { IsValid = function() return true end }
objects["/Script/Voyage.VoyageVehicleForkliftPawn"] = forkCls
local isA = gyro.IsA
function gyro:IsA(c) return c == forkCls or isA(self, c) end
gyro.ForkOffset, gyro.ForkTiltOffset = 120.04, -3.5
set = {}
function gyro:SetForkOffset(v) set[#set + 1] = v end
function gyro:SetForkTiltOffset(v) tilt = v end
'''


def _vehicle(game):
    game.run(VEHICLE + 'start(1, true)' + FORK)


def test_the_driver_sends_the_fork(game):
    _vehicle(game)
    assert game.eval('upval(upval(vehicles.sendOwned, "send"), "forkText")("v9", gyro)') == "120.0:-3.50"
    game.run('fakeNet.send = function(...) line = { ... } end upval(vehicles.sendOwned, "send")("v9", gyro)')
    assert game.eval('line[14]') == "120.0:-3.50"        # field 15 on the wire, after the line's number


def test_another_vehicle_sends_no_fork(game):
    game.run(VEHICLE + 'start(1, true)')
    assert game.eval('upval(upval(vehicles.sendOwned, "send"), "forkText")("v9", gyro)') == ""


def test_the_field_is_parsed(game):
    _vehicle(game)
    assert game.eval('vehicles.parseFork("120.0:-3.50")[2]') == -3.5
    for bad in ('nil', '""', '"1"', '"a:b"', '"1:2:3"'):
        assert game.eval(f'vehicles.parseFork({bad})') is None


def test_the_copy_sets_the_fork_between_two_lines(game):
    _vehicle(game)
    game.run('''
        package.loaded.rt.lag = function() return 0 end
        function line(st, f) seq = seq + 1 vehicles.handle({ "veh", tostring(seq), "v9", "1", "0", "0", "0", "0", "0", "1",
            string.format("%.3f", st), "", "", "", f, from = 2 }) end
        line(99.9, "10.0:0.00") line(100.1, "20.0:2.00")
        package.loaded.interp.delay = function() return package.loaded.rt.BASE end
        vehicles.frame()
    ''')
    assert abs(game.eval('set[#set]') - 15) < 0.01 and abs(game.eval('tilt') - 1) < 0.01
    game.run('n = #set vehicles.frame() same = #set - n clock = 100.6 vehicles.frame() vehicles.frame()')
    assert game.eval('same') == 0                        # nothing moved: no call
    assert game.eval('set[#set]') == 20


def test_a_parked_forklift_gets_its_fork_with_the_hosts_place(game):
    game.run(VEHICLE + 'start(2, false)' + FORK)
    game.run('vehicles.handle({ "vrest", "1", "v9", "0", "0", "0", "0", "0", "0", "55.0:1.00", from = 1 })')
    assert game.eval('set[1]') == 55


LOAD = '''
clock = 100
FName = function(s) return s end
ids = {}
StaticFindObject = function(p)
    if p:find("KismetSystemLibrary") then return lib end
    ids[p] = ids[p] or { path = p }
    return ids[p]
end
lib = { SphereOverlapActors = function(_, _, c, r, _, _, _, out) radius = r for i, a in ipairs(around) do out[i] = { get = function() return a end } end end }
box = { IsValid = function() return true end, K2_GetComponentLocation = function() return { X = 0, Y = 0, Z = 0 } end,
    GetScaledBoxExtent = function() return { X = 60, Y = 80, Z = 0 } end }
truck = { ForkMagnetBox = box, GetAddress = function() return 1 end }
local n = 10
function thing(o)
    n = n + 10
    local addr = n
    local r = { at = { X = 0, Y = 0, Z = 0 }, IsValid = function() return true end,
        IsSimulatingPhysics = function() return o.sim ~= false end, GetAttachParent = function() return o.parent end }
    function r:K2_GetComponentLocation() return self.at end
    local a = { RootComponent = r, IsValid = function() return true end, GetAddress = function() return addr end,
        IsA = function() return o.pawn == true end }
    function a:GetComponentByClass(c)
        if c.path:find("Persistent") then return o.saved ~= false and r or nil end
        return o.module and r or nil
    end
    return a
end
loads = {}
props = { load = function(root) loads[#loads + 1] = root return yes end }
yes = true
fork = require("forkload")
function look(dz) for _, a in ipairs(around) do local l = a.RootComponent.at a.RootComponent.at = { X = l.X, Y = l.Y, Z = l.Z + (dz or 0) } end
    clock = clock + 0.3 fork.look(truck, clock, props) end
'''


def test_a_piece_is_streamed_from_its_first_move_on(game):
    game.run(LOAD + 'around = { thing({}) } look() look(0.5) look(0.5)')
    assert game.eval('#loads') == 0 and game.eval('radius') == 250
    game.run('look(5)')
    assert game.eval('#loads') == 1
    game.run('look(0) look(0)')                          # held still in the air: goes on
    assert game.eval('#loads') == 3
    game.run('fork.look(truck, clock, props)')           # within LOOK: nothing asked
    assert game.eval('#loads') == 3


def test_what_is_no_loose_piece_is_left_alone(game):
    for o in ('sim = false', 'saved = false', 'module = true', 'pawn = true', 'parent = box'):
        game.run('package.loaded.forkload = nil')
        game.run(LOAD + 'around = { thing({ ' + o + ' }) } look() look(9) look(9)')
        assert game.eval('#loads') == 0, o


def test_a_refused_piece_is_tried_again_only_when_it_moves(game):
    game.run(LOAD + 'yes = false around = { thing({}) } look() look(9) look(0) look(0)')
    assert game.eval('#loads') == 1
    game.run('look(9)')
    assert game.eval('#loads') == 2


PIECE = PROPS + TAGS + '''
sent = {}
props.init({ me = 1, send = function(...) sent[#sent + 1] = table.concat({ ... }, "|") end,
             sendSure = function(...) sent[#sent + 1] = table.concat({ ... }, "|") end },
    function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end,
    function() return { Pawn = pawn } end, function() return clock end)
pc, owner = addThing(-60)
root = { col = 3, sim = true, at = { X = 1, Y = 2, Z = 3 }, IsValid = function() return true end, GetAddress = function() return 900 end,
    GetFullName = function() return "Mesh /Game/L.L:PersistentLevel.Barrel_-60.Mesh" end,
    GetOwner = function() return owner end, GetAttachParent = function() return nil end, IsBeingDestroyed = function() return false end }
function root:SetSimulatePhysics(on) self.sim = on end
function root:SetCollisionEnabled(n) self.col = n end
function root:K2_GetComponentLocation() return self.at end
function root:K2_GetComponentRotation() return { Pitch = 0, Yaw = 0, Roll = 0 } end
function owner:SetActorEnableCollision(on) self.solid = on end
function owner:GetAttachedActors() end
function owner:GetAddress() return 901 end
owner.RootComponent = root
function owner:GetComponentByClass() return pc end
package.loaded.boat.moveActor = function(_, l) root.at = l end
package.loaded.boat.poseNow = function() end
lib = { IsPrimitiveWelded = function() return false end }
StaticFindObject = function(p) if p:find("Barrel") then return root end return lib end
step()
function pose(flag, z, from) seq = (seq or 0) + 1 props.handle({ "prop", tostring(seq), "-60", "1", "2", tostring(z), "0", "0", "0", "",
    nil, flag, from = from or 2, seq = seq }) end
'''


def test_a_load_can_be_stood_on_and_a_carried_piece_cannot(game):
    game.run(PIECE + 'pose("2", 50)')
    assert game.eval('root.sim') is False and game.eval('owner.solid') is True and game.eval('root.col') == 1
    game.run('pose("1", 60)')                            # taken off the fork into the hand
    assert game.eval('owner.solid') is False
    game.run('pose("2", 70) props.settle("-60")')
    assert game.eval('root.col') == 3 and game.eval('root.sim') is True and game.eval('owner.solid') is True


def test_a_load_takes_over_from_a_watch_of_a_lower_slot(game):
    game.run(PIECE + 'props.watch("-60", root, true) pose(nil, 50)')
    assert game.eval('props.watching("-60")') is True    # of two watches the lower slot's goes on
    game.run('pose("2", 50)')
    assert game.eval('props.watching("-60")') is False and game.eval('props.remoteOf("-60")') is True


def test_my_load_is_streamed_as_one_and_rests_after_the_fork(game):
    game.run(PIECE + 'ok = props.load(root, clock) for i = 1, 40 do props.watchTick("-60") end')
    assert game.eval('ok') is True and game.eval('props.watching("-60")') is True
    assert game.eval('sent[#sent]').startswith("prop|-60|") and game.eval('sent[#sent]').endswith("|2")
    game.run('clock = clock + 1.1 for i = 1, 14 do props.watchTick("-60") end')
    assert game.eval('props.watching("-60")') is False
    assert any(s.startswith("rest|-60") for s in game.eval('sent').values())


def test_a_piece_another_player_carries_is_not_my_load(game):
    game.run(PIECE + 'pose("1", 50)')
    assert game.eval('props.load(root, clock)') is False


def test_a_copy_fastened_at_a_machine_is_loosened_in_full_where_it_comes_to_rest(game):
    # user 2026-12-18: quest tubes fastened at the fabricator, carried off by the host,
    # kept the welded type and weld tags in the guest's game and could not be picked up.
    game.run(PIECE + '''
        owner.Tags = tagList("Restored", "Detachable", "WeldChain")
        root.type = 22
        function root:SetCollisionObjectType(t) self.type = t end
        function root:SetCollisionResponseToChannel() end
        pose("2", 50) pose("2", 60) props.settle("-60")
    ''')
    assert game.eval('root.type') == 5
    assert game.eval('hasTag(owner, "Detachable")') is False and game.eval('hasTag(owner, "WeldChain")') is False
    assert game.eval('hasTag(owner, "Restored")') is True
    assert game.eval('root.col') == 3 and game.eval('root.sim') is True
