"""vehicles.lua (P13): the driven vehicle's veh lines go out from main.lua's
stream lane (vehicles.sendOwned) at the tick rate; the rotation tick keeps
ownership and seats but sends nothing."""

SETUP = '''
clock = 100
sent = {}
objects = {}
StaticFindObject = function(path) return objects[path] end
FindObjects = function() return { gyro } end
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
gyro = { pos = { X = 0, Y = 0, Z = 0 } }
function gyro:IsValid() return true end
function gyro:IsA(c) return c == vehicleCls end
function gyro:GetFullName() return "Gyro /Game/L.L:PersistentLevel.Gyro_1" end
function gyro:GetAddress() return 4096 end
function gyro:GetComponentByClass() return { IsValid = function() return true end, PersistentUniqueId = 9 } end
function gyro:GetClass() return { GetFName = function() return { ToString = function() return "BP_Gyro_C" end } end } end
function gyro:K2_GetActorLocation() return { X = self.pos.X, Y = self.pos.Y, Z = self.pos.Z } end
function gyro:K2_GetActorRotation() return { Pitch = 0, Yaw = 0, Roll = 0 } end
objects["/Game/L.L:PersistentLevel.Gyro_1"] = gyro
fakeNet = { HOST = 1, me = 1, isHost = function() return true end }
function fakeNet.send(kind, ...) sent[#sent + 1] = kind end
fakeNet.sendSure = fakeNet.send
vehicles = require("vehicles")
vehicles.init(fakeNet, function() end, function() return { Pawn = gyro } end, function() return clock end, {})
'''


def _veh(g):
    n, i = 0, 1
    while g.sent[i] is not None:
        if g.sent[i] == "veh":
            n += 1
        i += 1
    return n


def test_rotation_tick_sends_nothing_lane_sends_every_tick(game):
    game.run(SETUP)
    g = game.lua.globals()
    game.run('vehicles.tick()')                      # takes the driven gyro
    assert _veh(g) == 0
    # Ticks 48-55 ms apart: none is skipped by the send limiter.
    for i in range(20):
        game.run(f'clock = clock + {0.048 if i % 2 else 0.055} gyro.pos.X = gyro.pos.X + 30 vehicles.sendOwned()')
    assert _veh(g) == 20
    assert game.eval('vehicles.lines') == 20


def test_getting_out_of_a_parked_vehicle_sends_the_exit_reliably(game):
    # Parked (at rest) the lane sent nothing more once the driver got out, so
    # no drv=0 line ever went and the copies stayed taken until SEAT_TIMEOUT.
    game.run(SETUP)
    game.run('''
        sure = {}
        function fakeNet.sendSure(kind, ...) sure[#sure + 1] = table.concat({ kind, ... }, "|") end
        pawnNow = gyro
        vehicles.init(fakeNet, function() end, function() return { Pawn = pawnNow } end, function() return clock end, {})
        vehicles.tick()
        for i = 1, 80 do clock = clock + 0.05 vehicles.sendOwned() end   -- 4 s parked
        n0 = #sure
        pawnNow = nil
        clock = clock + 0.05
        vehicles.tick()
        for i = 1, 10 do clock = clock + 0.05 vehicles.sendOwned() end
    ''')
    g = game.lua.globals()
    assert g.n0 == 1                                  # the rest line, drv=1
    # The exit, and that it rests: its driver had sat still in it, and nobody was told.
    assert game.eval('#sure') == 3 and game.eval('sure[3]').startswith("vrest|")
    assert game.eval('sure[2]').split("|")[8] == "0"
    n = game.eval('#sent')
    game.run('for i = 1, 10 do clock = clock + 0.05 vehicles.sendOwned() end')
    assert game.eval('#sent') == n and game.eval('#sure') == 3


PARKED = '''
    sure, reads = {}, 0
    function fakeNet.sendSure(kind, ...) sure[#sure + 1] = table.concat({ kind, ... }, "|") end
    local loc = gyro.K2_GetActorLocation
    function gyro:K2_GetActorLocation() reads = reads + 1 return loc(self) end
    pawnNow = gyro
    vehicles.init(fakeNet, function() end, function() return { Pawn = pawnNow } end, function() return clock end, {})
    vehicles.tick()
    function lane(n, step) for i = 1, n do clock = clock + 0.05 if step then step() end vehicles.sendOwned() end end
    lane(80)                                    -- 4 s parked: the rest line
    pawnNow = nil
    clock = clock + 0.05
    vehicles.tick()                             -- got out
    lane(10)                                    -- the exit line
    sent, sure, reads = {}, {}, 0
'''


def test_a_parked_vehicle_pushed_later_sends_again(game):
    """User 2026-12-20 (report 20261220-203458): flew the gyro onto a
    platform, got out, pushed it off later. No line went while it fell or lay
    in the water: once at rest, an owned vehicle was never looked at again."""
    game.run(SETUP)
    game.run(PARKED)
    g = game.lua.globals()
    game.run('lane(200)')                       # 10 s standing
    assert _veh(g) == 0 and game.eval('#sure') == 0
    game.run('lane(40, function() gyro.pos.Z = gyro.pos.Z - 40 end)')      # it falls for 2 s
    # Heard of within a look (0.25 s = 5 lane runs), then on every run.
    assert 35 <= _veh(g) <= 40
    assert game.eval('#sure') == 0              # still moving: no end line yet
    game.run('lane(60)')                        # it lies there
    # The rest line, reliably, and the word that it rests (test_vehicle_rests.py).
    assert game.eval('#sure') == 2
    line = game.eval('sure[1]').split("|")
    assert line[0] == "veh" and float(line[4]) == -1600.0 and line[8] == "0"
    assert game.eval('sure[2]').split("|")[0] == "vrest"
    n = _veh(g)
    game.run('lane(100)')
    assert _veh(g) == n and game.eval('#sure') == 2


def test_a_parked_vehicle_that_stands_is_looked_at_at_most_four_times_a_second(game):
    game.run(SETUP)
    game.run(PARKED)
    g = game.lua.globals()
    game.run('lane(200)')                       # 10 s
    assert _veh(g) == 0
    # Lane runs 0.05 s apart: on the first run 0.25 s after the last look.
    assert 30 <= game.eval('reads') <= 41
    # A resting body's own jitter (under REST_NEAR_CM) wakes nothing.
    game.run('gyro.pos.Z = gyro.pos.Z + 6 lane(20)')
    assert _veh(g) == 0 and game.eval('#sure') == 0


def test_the_driven_vehicle_is_not_looked_at_for_waking(game):
    game.run(SETUP)
    game.run('''
        reads = 0
        local loc = gyro.K2_GetActorLocation
        function gyro:K2_GetActorLocation() reads = reads + 1 return loc(self) end
        vehicles.tick()
        for i = 1, 100 do clock = clock + 0.05 gyro.pos.X = gyro.pos.X + 30 vehicles.sendOwned() end
    ''')
    # One read per line, and one a second for the boat it is on or above (field 17).
    assert 100 <= game.eval('reads') <= 106
