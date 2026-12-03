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
