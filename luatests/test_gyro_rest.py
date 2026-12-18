"""vehicles.lua, the host's word on where a vehicle rests and its condition
(user 2026-12-14): a parked gyro stood elsewhere in the host's game until a
guest sat in it, and a guest who joined again found it broken while it was
whole at the host. The host answers a guest's "ready" with every vehicle's
place (vrest) and condition (vdur), and tells everyone when one nobody owns
came to rest elsewhere; a guest places its copy unless it is moved by a line
or a driver, and keeps what came before the vehicle was known."""
from test_vehicle_owner import SETUP

REST = '''
lines, toSlot = {}, {}
fakeNet.send = function(...) lines[#lines + 1] = { ... } end
fakeNet.sendSure = fakeNet.send
fakeNet.sendTo = function(slot, ...) toSlot[#toSlot + 1] = { slot, ... } end
gyro.loc = { X = 0, Y = 0, Z = 0 }
gyro.rot = { Pitch = 0, Yaw = 0, Roll = 0 }
function gyro:K2_GetActorLocation() return { X = self.loc.X, Y = self.loc.Y, Z = self.loc.Z } end
function gyro:K2_GetActorRotation() return { Pitch = self.rot.Pitch, Yaw = self.rot.Yaw, Roll = self.rot.Roll } end
durability = 500
module = { IsValid = function() return true end, GetDurability = function() return durability end,
    Repair = function(_, n) durability = durability + n end }
local byClass = gyro.GetComponentByClass
function gyro:GetComponentByClass(c)
    if c == objects["/Script/Voyage.VoyageModuleComponent"] then return module end
    return byClass(self, c)
end
moved = 0
fakeBoat = { moveActor = function(a, l, r) moved = moved + 1 a.loc = l a.rot = r end }
vehicles.init(fakeNet, function() end, function() return { Pawn = walker } end, function() return clock end, fakeBoat)
function rest(from, x, yaw)
    vehicles.handle({ "vrest", "1", "v9", tostring(x), "0", "0", "0", tostring(yaw or 0), "0", from = from })
end
'''


def _start(game, me=1, host=True):
    game.run(SETUP)
    game.run(f'start({me}, {"true" if host else "false"})')
    game.run(REST)


def test_the_host_answers_ready_with_place_and_condition(game):
    _start(game)
    game.run('gyro.loc = { X = 120, Y = -40, Z = 7 }')
    assert game.eval('vehicles.handle({ "ready", "1", from = 3 })') is False   # not consumed
    game.run('vehicles.tick()')
    assert game.eval('#toSlot') == 2
    assert [game.eval(f'toSlot[1][{i}]') for i in range(1, 5)] == [3, "vrest", "v9", "120.0"]
    assert [game.eval(f'toSlot[2][{i}]') for i in range(1, 5)] == [3, "vdur", "v9", "500.0"]
    game.run('clock = clock + 2 vehicles.tick()')
    assert game.eval('#toSlot') == 2                     # once


def test_a_driven_vehicle_gets_no_place_but_its_condition(game):
    _start(game)
    game.run('vehicles.handle({ "veh", "1", "v9", "0", "0", "0", "0", "0", "0", "1", "100.000", from = 4 })')
    game.run('vehicles.handle({ "ready", "1", from = 3 }) vehicles.tick()')
    assert game.eval('#toSlot') == 1 and game.eval('toSlot[1][2]') == "vdur"


def test_a_guest_ignores_ready(game):
    _start(game, 5, False)
    game.run('vehicles.handle({ "ready", "1", from = 3 }) vehicles.tick()')
    assert game.eval('#toSlot') == 0


def test_the_host_tells_where_an_unowned_vehicle_came_to_rest(game):
    _start(game)
    game.run('vehicles.tick()')                          # first look: nothing to tell
    game.run('clock = clock + 1 vehicles.tick()')
    assert game.eval('#lines') == 0
    game.run('gyro.loc = { X = 300, Y = 0, Z = 0 } clock = clock + 1 vehicles.tick()')   # moving
    assert game.eval('#lines') == 0
    game.run('clock = clock + 1 vehicles.tick()')        # still 1 s
    assert game.eval('#lines') == 0
    game.run('clock = clock + 1 vehicles.tick()')        # still 2 s: at rest
    assert game.eval('#lines') == 1
    assert game.eval('lines[1][1]') == "vrest" and game.eval('lines[1][3]') == "300.0"
    game.run('clock = clock + 1 vehicles.tick() clock = clock + 1 vehicles.tick()')
    assert game.eval('#lines') == 1                      # told once


def test_the_host_says_nothing_of_one_a_player_owns(game):
    _start(game)
    game.run('vehicles.handle({ "veh", "1", "v9", "0", "0", "0", "0", "0", "0", "0", "100.000", from = 4 })')
    game.run('vehicles.tick() gyro.loc = { X = 300, Y = 0, Z = 0 }')
    for _ in range(4):
        game.run('clock = clock + 1 vehicles.tick()')
    assert game.eval('#lines') == 0


def test_the_host_sends_a_condition_change_of_a_vehicle_nobody_owns(game):
    _start(game)
    game.run('clock = clock + 1.1 vehicles.tick()')     # seen whole
    game.run('durability = 100 clock = clock + 1.1 vehicles.tick()')
    assert any(game.eval(f'lines[{i}][1]') == "vdur" for i in range(1, game.eval('#lines') + 1))


def test_a_guest_places_its_copy_where_the_host_has_it(game):
    _start(game, 5, False)
    game.run('rest(1, 250, 90)')
    assert game.eval('moved') == 1 and game.eval('gyro.loc.X') == 250 and game.eval('gyro.rot.Yaw') == 90
    game.run('rest(1, 252, 90)')                         # within 10 cm: left
    assert game.eval('moved') == 1


def test_only_the_hosts_word_counts(game):
    _start(game, 5, False)
    game.run('rest(4, 250)')
    assert game.eval('moved') == 0
    _start(game)                                         # and the host takes none
    game.run('rest(1, 250)')
    assert game.eval('moved') == 0


def test_not_placed_while_someone_flies_it_or_its_lines_come(game):
    _start(game, 5, False)
    game.run('vehicles.handle({ "veh", "1", "v9", "0", "0", "0", "0", "0", "0", "1", "100.000", from = 4 })')
    game.run('rest(1, 250)')
    assert game.eval('moved') == 0
    _start(game, 5, False)
    game.run('vehicles.handle({ "veh", "1", "v9", "0", "0", "0", "0", "0", "0", "0", "100.000", from = 4 })')
    game.run('rest(1, 250)')                             # the owner's end line will say
    assert game.eval('moved') == 0
    game.run('clock = clock + 3 rest(1, 250)')           # its lines over: the host's place
    assert game.eval('moved') == 1
    assert game.eval('upval(vehicles.handle, "remote")["v9"]') is None


def test_what_comes_before_the_vehicle_is_known_is_kept(game):
    _start(game, 5, False)
    game.run('objects["/Game/L.L:PersistentLevel.Gyro_1"] = nil')
    game.run('FindObjects = function() return {} end clock = clock + 6 vehicles.tick()')   # not in this world yet
    game.run('rest(1, 250)')
    game.run('vehicles.handle({ "vdur", "1", "v9", "200.0", from = 1 })')
    assert game.eval('moved') == 0 and game.eval('durability') == 500
    game.run('objects["/Game/L.L:PersistentLevel.Gyro_1"] = gyro FindObjects = function() return { gyro } end')
    game.run('clock = clock + 6 vehicles.tick()')
    assert game.eval('moved') == 1 and game.eval('gyro.loc.X') == 250


# --- on a boat: the place goes in the boat's frame (user 2026-12-18, report 031210) ---

BOATFRAME = '''
local function add(a, b, k) return { X = a.X + k * b.X, Y = a.Y + k * b.Y, Z = a.Z + k * b.Z } end
local function rot(a, b, k) return Rot(RotP(a) + k * RotP(b), a.Yaw + k * b.Yaw, a.Roll + k * b.Roll) end
KML = {
    InverseTransformLocation = function(_, t, p) return add(p, t.l, -1) end,
    TransformLocation = function(_, t, p) return add(p, t.l, 1) end,
    InverseTransformRotation = function(_, t, r) return rot(r, t.r, -1) end,
    TransformRotation = function(_, t, r) return rot(r, t.r, 1) end,
}
hostBoat = { l = { X = 1000, Y = 0, Z = 0 }, r = Rot(0, 0, 0) }
package.loaded.props = {
    boatFrameAt = function(l) if l.X > 900 then return "id5", hostBoat end end,
    kml = function() return KML end,
}
local i = 1
while true do
    local n = debug.getupvalue(vehicles.keyFor, i)
    if not n then break end
    if n == "props" then debug.setupvalue(vehicles.keyFor, i, nil) end
    i = i + 1
end
guestBoat = nil
fakeBoat.find = function(k) return k == "id5" and guestBoat or nil end
function boatRest(from, x)
    vehicles.handle({ "vrest", "1", "v9", tostring(x), "0", "0", "0", "0", "0", "", "id5", from = from })
end
'''


def test_the_place_on_a_boat_goes_in_the_boats_frame(game):
    _start(game)
    game.run(BOATFRAME + 'gyro.loc = { X = 1120, Y = -40, Z = 7 }')
    game.run('vehicles.handle({ "ready", "1", from = 3 }) vehicles.tick()')
    assert game.eval('toSlot[1][2]') == "vrest" and game.eval('toSlot[1][4]') == "120.0"
    assert game.eval('toSlot[1][11]') == "id5"
    game.run('gyro.loc = { X = 300, Y = 0, Z = 0 } package.loaded.props.boatFrameAt = function() end')
    game.run('vehicles.handle({ "ready", "1", from = 3 }) vehicles.tick()')
    assert game.eval('toSlot[3][4]') == "300.0" and game.eval('toSlot[3][11]') == ""   # off the boat: the world


def test_a_guest_puts_it_on_its_own_copy_of_the_boat_wherever_that_is(game):
    _start(game, 5, False)
    game.run(BOATFRAME + 'guestBoat = { IsValid = function() return true end, GetTransform = function() return { l = { X = 5000, Y = 0, Z = 0 }, r = Rot(0, 0, 0) } end }')
    game.run('boatRest(1, 120)')
    assert game.eval('moved') == 1 and game.eval('gyro.loc.X') == 5120


def test_without_the_boat_here_yet_it_waits(game):
    _start(game, 5, False)
    game.run(BOATFRAME + 'boatRest(1, 120)')
    assert game.eval('moved') == 0
    game.run('guestBoat = { IsValid = function() return true end, GetTransform = function() return { l = { X = 5000, Y = 0, Z = 0 }, r = Rot(0, 0, 0) } end }')
    game.run('clock = clock + 1 vehicles.tick()')
    assert game.eval('moved') == 1 and game.eval('gyro.loc.X') == 5120
