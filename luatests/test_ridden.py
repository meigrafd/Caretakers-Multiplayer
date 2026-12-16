"""Jet ski, gyrocopter and forklift another player drives (user 2026-12-15: no
engine sound, no light): what the driver's game has reaches the copy (ridden.lua),
which runs by itself again once nobody else drives it."""
from test_vehicle_owner import SETUP

JET = '''
jetCls = { IsValid = function() return true end }
objects["/Script/Voyage.VoyageVehicleJetSkiPawn"] = jetCls
local isA = gyro.IsA
function gyro:IsA(c) return c == jetCls or isA(self, c) end
local function part(t) t = t or {} t.IsValid = function() return true end return t end
calls, trig = {}, {}
local function sound(tag)
    return part({ SetFloatParameter = function(_, n, v) calls[#calls + 1] = tag .. n vals = vals or {} vals[tag .. n] = v end,
        SetBoolParameter = function(_, n, v) trig[#trig + 1] = n end, IsVirtualized = function() return far == true end,
        IsPlaying = function() return true end, Activate = function() active = (active or 0) + 1 end })
end
gyro.EngineAudio, gyro.WaterAudio = sound("e"), sound("w")
gyro.ThrottleAudioParameter, gyro.SteeringAudioParameter = "Throttle", "Steering"
gyro.SpeedAudioParameter, gyro.WaterLevelAudioParameter = "Speed", "WaterLevel"
gyro.EngineStartupAudioTrigger, gyro.EngineShutdownAudioTrigger = "Startup", "Shutdown"
gyro.AudioSpeedDivisor, gyro.ReverseThrottleScale, gyro.SteeringWheelYawScale = 100, 0.5, 2
gyro.WaterLevelSocket = part({ K2_GetComponentLocation = function() return { X = 0, Y = 0, Z = 7 } end })
gyro.SteeringComp = part({ RelativeRotation = { Pitch = 0, Yaw = 5, Roll = 0 } })
gyro.SmoothedThrottle, gyro.bIsEnginePlaying = 0, false
lamp = part({ HasPower = false, PowerStateChanged = function(s, on) s.HasPower = on lampCalls = (lampCalls or 0) + 1 end })
gyro.LightChildActor = part({ ChildActor = lamp })
tick = true
function gyro:SetActorTickEnabled(on) tick = on end
ridden = require("ridden")
package.loaded.rt.lag = function() return 0 end
package.loaded.interp.delay = function() return package.loaded.rt.BASE end
function ride(drives, x, f, from)
    seq = seq + 1
    vehicles.handle({ "veh", tostring(seq), "v9", tostring(x), "0", "0", "0", "0", "0", drives and "1" or "0",
        string.format("%.3f", clock), "", "", "", "", f, from = from or 2 })
    vehicles.frame()
end
'''


def _copy(game):
    game.run(SETUP + 'start(1, true)' + JET)


def test_the_driver_sends_what_its_tick_came_to(game):
    _copy(game)
    game.run('fakeNet.send = function(...) line = { ... } end fakeNet.sendSure = fakeNet.send')
    game.run('gyro.SmoothedThrottle, gyro.bIsEnginePlaying, lamp.HasPower = -0.8, true, true')
    game.run('send = upval(vehicles.sendOwned, "send") send("v9", gyro)')
    assert game.eval('line[15]') == "1:0.40:10.00:1"     # field 16 on the wire; backwards: half
    # The light's power is gone for a moment only: still on.
    game.run('lamp.HasPower = false clock = clock + 0.2 send("v9", gyro)')
    assert game.eval('line[15]').endswith(":1")
    game.run('clock = clock + 0.6 send("v9", gyro)')
    assert game.eval('line[15]').endswith(":0")


def test_another_vehicle_sends_nothing(game):
    game.run(SETUP + 'start(1, true)')
    game.run('fakeNet.send = function(...) line = { ... } end upval(vehicles.sendOwned, "send")("v9", gyro)')
    assert game.eval('line[15]') == ""


def test_the_field_is_parsed(game):
    _copy(game)
    assert game.eval('ridden.parse("1:0.40:-10.0:0").extra') == -10
    for bad in ('nil', '""', '"1:0.4:1"', '"x:0:0:0"', '"1:0.4:-:1"'):
        assert game.eval(f'ridden.parse({bad})') is None


def test_the_copy_sounds_and_shines_like_the_drivers(game):
    _copy(game)
    game.run('ride(true, 0, "1:0.40:10.0:1") clock = clock + 0.1 ride(true, 150, "1:0.60:10.0:1")')
    assert game.eval('tick') is False
    assert game.eval('table.concat(trig, ",")') == "Startup"
    assert game.eval('gyro.bIsEnginePlaying') is True and game.eval('lamp.HasPower') is True
    assert game.eval('vals.eThrottle') == 0.6 and game.eval('vals.eSteering') == 10
    assert abs(game.eval('vals.eSpeed') - 15) < 0.01 and abs(game.eval('vals.wSpeed') - 15) < 0.01
    assert game.eval('vals.wWaterLevel') == 7


def test_no_call_for_what_has_not_changed(game):
    _copy(game)
    game.run('ride(true, 0, "1:0.40:10.0:1") n, l = #calls, lampCalls clock = clock + 0.1 ride(true, 0, "1:0.40:10.0:1")')
    assert game.eval('#calls') == game.eval('n') and game.eval('lampCalls') == game.eval('l')


def test_engine_and_light_go_off_with_the_drivers(game):
    _copy(game)
    game.run('ride(true, 0, "1:0.40:0.0:1") clock = clock + 0.1 ride(true, 0, "0:0.00:0.0:0")')
    assert game.eval('table.concat(trig, ",")') == "Startup,Shutdown"
    assert game.eval('lamp.HasPower') is False


def test_in_hearing_again_the_engine_is_started_again(game):
    _copy(game)
    game.run('far = true ride(true, 0, "1:0.40:0.0:1") far = false clock = clock + 0.6 ride(true, 0, "1:0.40:0.0:1")')
    assert game.eval('table.concat(trig, ",")') == "Startup,Startup"
    game.run('clock = clock + 0.6 ride(true, 0, "1:0.40:0.0:1")')
    assert game.eval('#trig') == 2


def test_the_game_has_its_jet_ski_back_once_nobody_else_rides(game):
    # Got out: the copy's own Tick stops the engine, going by bIsEnginePlaying.
    _copy(game)
    game.run('ride(true, 0, "1:0.40:0.0:1") clock = clock + 0.1 ride(false, 0, "1:0.00:0.0:1")')
    assert game.eval('tick') is True and game.eval('gyro.bIsEnginePlaying') is True
    # Gone without a word, left the session, or this game's world is left.
    for end in ('clock = clock + 5 vehicles.tick() vehicles.frame()', 'leave(2) vehicles.tick() vehicles.frame()',
                'vehicles.reset()'):
        game.run('package.loaded.vehicles, package.loaded.ridden = nil, nil')
        _copy(game)
        game.run('ride(true, 0, "1:0.40:0.0:1")')
        assert game.eval('tick') is False
        game.run(end)
        assert game.eval('tick') is True, end


def test_i_sit_down_in_it_and_it_is_mine_at_once(game):
    _copy(game)
    game.run('ride(true, 0, "1:0.40:0.0:1")')
    game.run('vehicles.init(fakeNet, function() end, function() return { Pawn = gyro } end, function() return clock end, {})')
    game.run('vehicles.tick() vehicles.frame()')
    assert game.eval('tick') is True


def test_an_older_line_without_the_field_changes_nothing(game):
    _copy(game)
    game.run('ride(true, 0, nil)')
    assert game.eval('tick') is True and game.eval('#calls') == 0


GYRO = JET + '''
jetCls, objects["/Script/Voyage.VoyageVehicleJetSkiPawn"] = nil, nil
gyroCls = { IsValid = function() return true end }
objects["/Script/Voyage.VoyageVehicleGyroCopter"] = gyroCls
function gyro:IsA(c) return c == vehicleCls or c == gyroCls end
energy = 3
gyro.CustomModule = { IsValid = function() return true end, GetResourceAmount = function(_, t) return t == 5 and energy or 0 end }
gyro.CurrentThrottle, gyro.PropellerVelocity, gyro.RotorAudioRPMScale = 0.7, 400, 0.01
gyro.EngineThrottleAudioParameter, gyro.RotorRPMAudioParameter = "Throttle", "RPM"
gyro.RotorAudio = gyro.WaterAudio
'''


def test_the_gyros_pilot_sends_engine_and_rotor(game):
    game.run(SETUP + 'start(1, true)' + GYRO)
    game.run('fakeNet.send = function(...) line = { ... } end fakeNet.sendSure = fakeNet.send lamp.HasPower = true')
    game.run('send = upval(vehicles.sendOwned, "send") send("v9", gyro)')
    assert game.eval('line[15]') == "1:0.70:4.00:1"
    game.run('energy = 0 clock = clock + 0.6 send("v9", gyro)')
    assert game.eval('line[15]').startswith("0:0.00:4.00")


def test_the_gyro_is_heard_until_its_rotor_has_run_down(game):
    game.run(SETUP + 'start(1, true)' + GYRO)
    game.run('ride(true, 0, "1:0.70:4.00:1")')
    assert game.eval('tick') is False and game.eval('active') == 1
    assert game.eval('vals.eThrottle') == 0.7 and game.eval('vals.wRPM') == 4
    assert game.eval('lamp.HasPower') is True and game.eval('#trig') == 0
    # Got out: the lines go on while it runs down.
    game.run('clock = clock + 0.1 ride(false, 0, "0:0.00:2.00:0")')
    assert game.eval('tick') is False
    assert game.eval('vals.eThrottle') == 0 and game.eval('vals.wRPM') == 2 and game.eval('lamp.HasPower') is False
    game.run('clock = clock + 1.1 vehicles.frame()')
    assert game.eval('tick') is True


FORK = JET + '''
jetCls, objects["/Script/Voyage.VoyageVehicleJetSkiPawn"] = nil, nil
forkCls = { IsValid = function() return true end }
objects["/Script/Voyage.VoyageVehicleForkliftPawn"] = forkCls
function gyro:IsA(c) return c == vehicleCls or c == forkCls end
gyro.ForkOffset, gyro.ForkTiltOffset, gyro.Acceleration, gyro.HornInput, gyro.EngineStartupDelay = 0, 0, 0.5, 0, 0.2
gyro.EngineThrottleAudioParameter = "Throttle"
function gyro:SetHornInput(v) horn = v end
lampComp = gyro.LightChildActor
'''


def test_the_forklifts_driver_sends_engine_horn_and_light(game):
    game.run(SETUP + 'start(1, true)' + FORK)
    game.run('fakeNet.send = function(...) line = { ... } end fakeNet.sendSure = fakeNet.send')
    game.run('gyro.bIsEnginePlaying, gyro.HornInput, gyro.Acceleration = true, 1, -0.25')
    game.run('upval(vehicles.sendOwned, "send")("v9", gyro)')
    assert game.eval('line[15]') == "1:-0.25:1.00:0"
    assert game.eval('ridden.parse(line[15]).throttle') == -0.25


def test_the_forklifts_copy_keeps_its_tick_and_gets_the_rest(game):
    # Its Tick places mast and fork; the throttle it lets run down, the light it
    # would turn off every frame.
    game.run(SETUP + 'start(1, true)' + FORK)
    # Shown a little behind the newest line, as in play.
    game.run('package.loaded.interp.delay = function() return package.loaded.rt.BASE + 0.1 end')
    game.run('gyro.bIsEnginePlaying = true ride(true, 0, "1:0.80:1.00:1")')
    assert game.eval('tick') is True
    assert game.eval('gyro.LightChildActor') is None and game.eval('lamp.HasPower') is True
    assert game.eval('horn') == 1 and game.eval('#trig') == 0      # its Tick has the engine on
    game.run('gyro.Acceleration = 0.77 clock = clock + 0.01 vehicles.frame()')
    assert game.eval('gyro.Acceleration') == 0.8                   # every frame
    game.run('clock = clock + 0.1 ride(false, 0, "1:0.00:0.00:0")')
    assert game.eval('gyro.LightChildActor == lampComp') is True
    assert game.eval('gyro.Acceleration') == 0 and game.eval('horn') == 0


def test_a_forklift_without_fuel_here_is_started_by_hand_and_stopped(game):
    game.run(SETUP + 'start(1, true)' + FORK)
    game.run('ride(true, 0, "1:0.80:0.00:1") clock = clock + 0.3 ride(true, 0, "1:0.80:0.00:1")')
    assert game.eval('#trig') == 0                                 # its Tick may still do it
    game.run('clock = clock + 0.5 ride(true, 0, "1:0.80:0.00:1") clock = clock + 0.1 ride(true, 0, "1:0.80:0.00:1")')
    assert game.eval('table.concat(trig, ",")') == "Startup"
    game.run('clock = clock + 0.1 ride(false, 0, "0:0.00:0.00:0")')
    assert game.eval('table.concat(trig, ",")') == "Startup,Shutdown"
