"""weather.lua, guest (audit #43): a guest whose world has just loaded gets the
host's list (wvols) before the lines of every volume in it (wvol: only
changed ones, or every VOL_REFRESH s). mirror() took "no state for this key"
for "the host has no such volume" and destroyed the volumes from the shared
save, summoning copies of them seconds later. A listed volume now stays."""

SETUP = '''
clock = 100
destroyed, moved, summons = false, nil, {}
local function v3(x, y, z) return { X = x, Y = y, Z = z } end
local persist = { IsValid = function() return true end, PersistentUniqueId = 42 }
local comp = { Radius = 1, Height = 1, InterpolationRange = 1, Priority = 1, WeatherMask = 0, Multiplier = 1 }
volume = { CurrentTime = 10, CurveLengthSeconds = 500, CurveMultiplier = 1, Dynamic = true, X = 1000 }
function volume:IsValid() return true end
function volume:GetAddress() return 4242 end
function volume:GetFullName() return "WeatherVolumeActor_C /Game/W.W:Vol1" end
function volume:GetClass() return { GetFullName = function() return "Class /Game/W.WeatherVolumeActor_C" end,
    GetFName = function() return { ToString = function() return "WeatherVolumeActor_C" end } end } end
function volume:K2_GetActorLocation() return v3(self.X, 2000, 0) end
function volume:K2_GetActorRotation() return { Yaw = 0 } end
function volume:K2_SetActorLocationAndRotation(l) moved = l.X self.X = l.X end
function volume:K2_DestroyActor() destroyed = true end
function volume:GetComponentByClass(cls)
    if cls == "PERSIST" then return persist end
    return comp
end
StaticFindObject = function(path)
    if path == "/Script/Voyage.VoyagePersistentActorComponent" then return "PERSIST" end
    if path == "/Script/Voyage.VoyageWeatherVolume" then return "VOL" end
    return nil
end
LoadAsset = function() end
Rot = function(p, y, r) return { Pitch = p, Yaw = y, Roll = r } end
FindObjects = function(_, cls)
    if cls == "WeatherVolumeActor_C" and not destroyed then return { volume } end
    return {}
end
local fakeNet = { HOST = 1 }
function fakeNet.send() end
local props = { suppressGone = function() end }
weather = require("weather")
weather.init(fakeNet, function() end, function() end, function() return clock end, props,
    function(cmd) summons[#summons + 1] = cmd end, false)
function wvols(keys) weather.handle({ "wvols", "1", keys, from = 1 }) end
function wvol(key, x)
    weather.handle({ "wvol", "1", key, "/Game/W.WeatherVolumeActor_C", tostring(x), "2000", "0", "0",
        "10", "500", "1.000", "-", "-", "1", "1", "1", "1.000", "0", "1.000", from = 1 })
end
function tick(s) clock = clock + s weather.tick() end
'''


def test_a_listed_volume_without_its_line_yet_is_not_destroyed(game):
    game.run(SETUP)
    game.run('wvols("42") tick(1.5)')
    assert game.eval("destroyed") is False
    assert game.eval("#summons") == 0


def test_a_volume_the_host_does_not_list_is_still_destroyed(game):
    game.run(SETUP)
    game.run('wvols("7") tick(1.5)')
    assert game.eval("destroyed") is True


def test_the_later_line_moves_the_save_volume_without_a_summon(game):
    game.run(SETUP)
    game.run('wvols("42") tick(1.5)')
    game.run('wvol("42", 5000) wvols("42") tick(1.5)')
    assert game.eval("destroyed") is False
    assert game.eval("moved") == 5000
    assert game.eval("#summons") == 0


def test_a_reset_forgets_the_list(game):
    game.run(SETUP)
    game.run('wvols("42") weather.reset() tick(1.5)')
    assert game.eval("destroyed") is False      # nothing listed: mirror waits
    game.run('wvols("7") tick(1.5)')
    assert game.eval("destroyed") is True
