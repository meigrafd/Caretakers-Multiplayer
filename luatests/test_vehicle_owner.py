"""vehicles.lua, who a vehicle follows (audit #52): the owner's lines; one who
sits in it takes it from an owner who does not; of two who sit in it at once
the lower slot is the pilot everywhere; a late line of the one who drove
before does not take it back; lines of a player no longer in the session are
dropped; and a player who leaves hands its vehicles to the host only.

The real module; the owner table is read through debug.getupvalue. This
game's own pawn is not the vehicle (this player is on foot)."""
import pytest

SETUP = '''
clock = 100
objects = {}
StaticFindObject = function(path) return objects[path] end
FName = function(s) return s end
RotP = function(r) return r.Pitch end
Rot = function(p, y, r) return { Pitch = p, Yaw = y, Roll = r } end
local function cls(path)
    local c = { path = path }
    function c:IsValid() return true end
    objects[path] = c
    return c
end
vehicleCls = cls("/Script/Voyage.VoyageVehiclePawn")
cls("/Script/Voyage.VoyagePersistentActorComponent")
cls("/Script/Voyage.VoyageModuleComponent")
physics = true
gyro = { IsPossessed = false }
gyro.RootComponent = { IsValid = function() return true end,
    IsSimulatingPhysics = function() return physics end,
    SetSimulatePhysics = function(_, on) physics = on end, WakeAllRigidBodies = function() end }
gyro.InteractiveObject = { SetInteractiveState = function(_, on) gyro.enter = on end }
function gyro:IsValid() return true end
function gyro:IsA(c) return c == vehicleCls end
function gyro:GetFullName() return "Gyro /Game/L.L:PersistentLevel.Gyro_1" end
function gyro:GetAddress() return 4096 end
function gyro:GetComponentByClass(c)
    if c == objects["/Script/Voyage.VoyagePersistentActorComponent"] then
        return { IsValid = function() return true end, PersistentUniqueId = 9 }
    end
end
function gyro:GetClass() return { GetFName = function() return { ToString = function() return "BP_Gyro_C" end } end } end
function gyro:K2_GetActorLocation() return { X = 0, Y = 0, Z = 0 } end
function gyro:K2_GetActorRotation() return { Pitch = 0, Yaw = 0, Roll = 0 } end
objects["/Game/L.L:PersistentLevel.Gyro_1"] = gyro
FindObjects = function() return { gyro } end
-- On foot: the own pawn is not the vehicle.
walker = { IsValid = function() return true end, IsA = function() return false end }
inSession = { [1] = true, [2] = true, [3] = true, [4] = true, [5] = true, [6] = true, [7] = true, [8] = true }
leaves = {}
fakePeers = { find = function(id) return inSession[id] and {} or nil end,
    onLeave = function(fn) leaves[#leaves + 1] = fn end }
function leave(slot)
    inSession[slot] = nil
    for _, fn in ipairs(leaves) do fn(slot) end
end
fakeNet = { HOST = 1, me = 1, host = true }
function fakeNet.isHost() return fakeNet.host end
function fakeNet.send() end
fakeNet.sendSure = fakeNet.send
vehicles = require("vehicles")
vehicles.peers = fakePeers
function start(me, host)
    fakeNet.me, fakeNet.host = me, host
    vehicles.reset()
    vehicles.init(fakeNet, function() end, function() return { Pawn = walker } end, function() return clock end, {})
    vehicles.tick()                                  -- the scan finds the gyro
end
function upval(fn, name)
    local i = 1
    while true do
        local n, v = debug.getupvalue(fn, i)
        if not n then return nil end
        if n == name then return v end
        i = i + 1
    end
end
function owner() return upval(vehicles.handle, "owner")["v9"] end
seq = 0
function veh(from, drives, x)
    seq = seq + 1
    vehicles.handle({ "veh", tostring(seq), "v9", tostring(x or seq), "0", "0", "0", "0", "0",
        drives and "1" or "0", string.format("%.3f", clock), from = from })
end
'''


def _start(game, me=1, host=True):
    game.run(SETUP)
    game.run(f'start({me}, {"true" if host else "false"})')


def test_a_vehicle_nobody_owns_follows_whoever_sends(game):
    _start(game)
    assert game.eval('owner()') is None
    game.run('veh(4, false)')
    assert game.eval('owner()') == 4
    assert game.eval('physics') is False             # the copy follows, no physics


def test_one_who_sits_in_it_takes_it_from_an_owner_who_does_not(game):
    _start(game)
    game.run('veh(4, false)')
    game.run('veh(6, false)')                        # does not sit in it: dropped
    assert game.eval('owner()') == 4
    game.run('veh(6, true)')
    assert game.eval('owner()') == 6
    assert game.eval('gyro.IsPossessed') is True and game.eval('gyro.enter') is False
    # A late line of the one who moved it before does not take it back.
    game.run('clock = 100.05 veh(4, false)')
    assert game.eval('owner()') == 6


@pytest.mark.parametrize("first,second", [(3, 7), (7, 3)])
def test_of_two_who_sit_in_it_at_once_the_lower_slot_is_the_pilot(game, first, second):
    for me, host in [(1, True), (5, False), (8, False)]:
        _start(game, me, host)
        game.run(f'veh({first}, true) clock = 100.02 veh({second}, true)')
        game.run(f'clock = 100.04 veh({first}, true) clock = 100.06 veh({second}, true)')
        assert game.eval('owner()') == 3, (me, first)


def test_a_driver_who_got_out_long_ago_is_no_seat_owner(game):
    # The owner's last driving line is over a second old: one who sits in it
    # takes it even with a higher slot.
    _start(game)
    game.run('veh(3, true) clock = 101.5 veh(7, true)')
    assert game.eval('owner()') == 7


def test_lines_of_a_player_not_in_the_session_are_dropped(game):
    _start(game)
    game.run('inSession[4] = nil veh(4, true)')
    assert game.eval('owner()') is None
    assert game.eval('vehicles.peerSeated(4)') is False


def test_a_line_from_anyone_takes_it_once_the_owner_has_left(game):
    _start(game, 5, False)
    game.run('veh(4, false)')
    game.run('inSession[4] = nil')                   # gone, its leave not handled yet
    game.run('veh(6, false)')
    assert game.eval('owner()') == 6


def test_the_host_takes_the_vehicle_of_a_player_who_leaves(game):
    _start(game)
    game.run('veh(4, true)')
    assert game.eval('physics') is False and game.eval('gyro.IsPossessed') is True
    game.run('leave(4)')
    assert game.eval('owner()') == "me"
    assert game.eval('physics') is True
    assert game.eval('gyro.IsPossessed') is False and game.eval('gyro.enter') is True
    assert game.eval('vehicles.peerSeated(4)') is False


def test_a_guest_lets_the_vehicle_of_a_player_who_leaves_go(game):
    _start(game, 5, False)
    game.run('veh(4, true)')
    game.run('leave(4)')
    assert game.eval('owner()') is None
    assert game.eval('physics') is True
    # The next sender (the host, sending where it came to rest) owns it.
    game.run('veh(1, false)')
    assert game.eval('owner()') == 1


def test_a_player_who_leaves_takes_only_its_own_vehicles(game):
    _start(game)
    game.run('veh(4, true)')
    game.run('leave(6)')
    assert game.eval('owner()') == 4


TOW = '''
fakeBoat = { mooringLines = "i9#MooringSocket|pBarge.Socket_4#View|3", ctl = 2 }
function fakeBoat.boatOfSocket(s) if s:find("Barge", 1, true) then return "id5" end end
function fakeBoat.controller(k) if k == "id5" then return fakeBoat.ctl end end
function startTow(me, host)
    fakeNet.me, fakeNet.host = me, host
    vehicles.reset()
    vehicles.init(fakeNet, function() end, function() return { Pawn = walker } end, function() return clock end, fakeBoat)
    vehicles.tick()
end
'''


def test_the_game_that_moves_the_boat_takes_the_vehicle_it_tows(game):
    """User 2026-12-17: the jet ski on a line held the barge; it ran in the
    game of the player who rode it last, a still copy in the boat's game."""
    game.run(SETUP + TOW)
    game.run('LINE = fakeBoat.mooringLines fakeBoat.mooringLines = ""')
    game.run('startTow(2, false)')
    game.run('veh(3, false)')                        # player 3 rode it last
    assert game.eval('owner()') == 3
    game.run('fakeBoat.mooringLines = LINE')         # then it was tied to the barge
    game.run('clock = clock + 1.5 vehicles.tick()')
    assert game.eval('vehicles.towedBy("v9")') == "id5"
    assert game.eval('owner()') == "me"
    assert game.eval('physics') is True
    # Player 3's late lines (not sitting in it) no longer take it back.
    game.run('veh(3, false)')
    assert game.eval('owner()') == "me"


def test_the_others_follow_the_boats_mover_for_a_towed_vehicle(game):
    game.run(SETUP + TOW)
    game.run('startTow(1, true)')
    game.run('veh(3, false)')
    assert game.eval('owner()') == 3
    game.run('veh(2, false)')                        # the boat's mover sends it
    assert game.eval('owner()') == 2
    # Not towed any more: a line of someone else not sitting in it is not taken.
    game.run('fakeBoat.mooringLines = "" clock = clock + 2')
    game.run('veh(3, false)')
    assert game.eval('owner()') == 2


def test_a_towed_vehicle_someone_sits_in_stays_theirs(game):
    game.run(SETUP + TOW)
    game.run('startTow(2, false)')
    game.run('veh(3, true)')                         # player 3 sits in it
    game.run('clock = clock + 0.5 vehicles.tick()')
    assert game.eval('owner()') == 3


BARGE = '''
CHAR = { IsValid = function() return true end }
local find = StaticFindObject
StaticFindObject = function(p) if p == "/Script/Engine.Character" then return CHAR end return find(p) end
local function part(addr) return { IsValid = function() return true end, GetAddress = function() return addr end, IsA = function(s, c) return s.person == true and c == CHAR end } end
barge, pad, hangar = part(8192), part(8193), part(8194)
HANG, AWAY = { pad }, 0
barge.K2_GetActorLocation = function() return { X = 900 + AWAY, Y = 0, Z = 0 } end
barge.GetAttachedActors = function(_, out, _, all) assert(all == true) for i, x in ipairs(HANG) do out[i] = { get = function() return x end } end end
gyro.K2_GetActorLocation = gyro.K2_GetActorLocation or function() return { X = 0, Y = 0, Z = 0 } end
package.loaded.boat = { list = function() return { id7 = barge } end, isBoat = function() return false end, frameNow = function() return clock end }
PAIR = {}
FindFirstOf = function() return { IsValid = function() return true end,
    EnableCollisionsBetweenActors = function(_, a, b, on) assert(a == gyro) PAIR[#PAIR + 1] = (on and "+" or "-") .. (b:GetAddress() - 8192) end } end
'''


def test_a_gyro_a_friend_flies_does_not_press_on_the_boat_here(game):
    # Set down on the landing pad it pushed the host's boat under.
    _start(game)
    game.run(BARGE + 'veh(3, true) vehicles.frame() vehicles.tick() veh(3, true) vehicles.frame()')
    assert game.eval('physics') is False
    # Once, not every frame; and the landing pad, an actor of its own on the boat, as well as the hull
    # (apart from the hull alone it was pressed under all the same).
    assert list(game.eval('PAIR').values()) == ['-0', '-1']
    # Something is built on the boat in the middle of the ride.
    game.run('PAIR = {} HANG[2] = hangar for _ = 1, 30 do clock = clock + 0.1 veh(3, true) vehicles.frame() end')
    assert list(game.eval('PAIR').values()) == ['-2']
    game.run('PAIR = {} leave(3) vehicles.tick()')                      # and it is this game's again
    assert game.eval('physics') is True
    assert sorted(game.eval('PAIR').values()) == ['+0', '+1', '+2']


def test_what_left_the_boat_during_the_ride_gets_it_back_too(game):
    # (A crate taken off the deck meanwhile: a forklift went through it until the game was started again.)
    _start(game)
    game.run(BARGE + 'HANG[2] = hangar veh(3, true) vehicles.frame() vehicles.tick() HANG[2] = nil PAIR = {} leave(3) vehicles.tick()')
    assert sorted(game.eval('PAIR').values()) == ['+0', '+1', '+2']


def test_whoever_is_at_the_helm_never_walks_through_it(game):
    _start(game)
    game.run(BARGE + 'pad.person = true veh(3, true) vehicles.frame() vehicles.tick() leave(3) vehicles.tick()')
    assert list(game.eval('PAIR').values()) == ['-0', '+0']


def test_a_boat_far_away_costs_nothing_until_it_is_near(game):
    _start(game)
    game.run(BARGE + 'AWAY = 100000 for _ = 1, 30 do clock = clock + 0.1 veh(3, true) vehicles.frame() end')
    assert list(game.eval('PAIR').values()) == []
    game.run('AWAY = 5000 for _ = 1, 30 do clock = clock + 0.1 veh(3, true) vehicles.frame() end')
    assert list(game.eval('PAIR').values()) == ['-0', '-1']
