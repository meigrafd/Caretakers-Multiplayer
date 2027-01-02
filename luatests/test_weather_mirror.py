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


# Audit #52: the guest takes weather and time from the host only, the host
# takes none of it, and a volume the host has and this game lacks is summoned.
CLOCK = '''
worldClock = { WorldTime = 1000 }
function worldClock:IsValid() return true end
function worldClock:GetFullName() return "BP_PersistentWorldTime_C /Game/L.L:Time" end
local findVols = FindObjects
FindObjects = function(_, cls)
    if cls == "BP_PersistentWorldTime_C" then return { worldClock } end
    return findVols(_, cls)
end
function wtime(t, from) weather.handle({ "wtime", "1", tostring(t), from = from or 1 }) end
'''


def test_a_guest_takes_no_weather_line_from_another_guest(game):
    game.run(SETUP)
    game.run('weather.handle({ "wvols", "1", "7", from = 3 }) tick(1.5)')
    assert game.eval("destroyed") is False           # no list: nothing mirrored
    game.run('wvols("42") tick(1.5)')
    game.run('weather.handle({ "wvol", "1", "42", "/Game/W.WeatherVolumeActor_C", "9000", "2000", "0", "0", '
             '"10", "500", "1.000", "-", "-", "1", "1", "1", "1.000", "0", "1.000", from = 3 }) tick(1.5)')
    assert game.eval("moved") is None
    game.run('wvol("42", 5000) tick(1.5)')
    assert game.eval("moved") == 5000


def test_the_host_mirrors_nothing(game):
    game.run(SETUP)
    game.run('weather.init({ HOST = 1, send = function() end }, function() end, function() end, '
             'function() return clock end, { suppressGone = function() end }, '
             'function(cmd) summons[#summons + 1] = cmd end, true)')
    assert game.eval('weather.handle({ "wvols", "1", "7", from = 1 })') is True
    game.run('wvol("42", 5000) tick(1.5)')
    assert game.eval("destroyed") is False and game.eval("moved") is None


def test_the_world_time_jumps_on_a_big_gap_and_closes_a_small_one_by_half(game):
    game.run(SETUP)
    game.run(CLOCK)
    game.run('wtime(1100)')
    assert game.eval("worldClock.WorldTime") == 1100
    game.run('wtime(1104)')
    assert game.eval("worldClock.WorldTime") == 1102
    game.run('wtime(1102.3)')                        # within the nudge: left alone
    assert game.eval("worldClock.WorldTime") == 1102
    game.run('wtime(5000, 4)')                       # another guest's clock
    assert game.eval("worldClock.WorldTime") == 1102


def test_a_volume_the_host_has_and_this_game_lacks_is_summoned_once(game):
    game.run(SETUP)
    game.run('wvols("42,55") wvol("42", 1000)')
    game.run('''weather.handle({ "wvol", "1", "55", "/Game/W.WeatherVolumeActor_C", "300", "400", "0", "0",
        "10", "500", "1.000", "-", "-", "1", "1", "1", "1.000", "0", "1.000", from = 1 })''')
    game.run('tick(1.5) tick(1.5)')
    assert game.eval("#summons") == 1
    assert game.eval("summons[1]") == "summon WeatherVolumeActor_C"
    assert game.eval("destroyed") is False


# What is left of a copy when the host's volume is over.
COPIES = SETUP + '''
gone, SPAWNED = {}, nil
local base = volume
FindObjects = function(_, cls) if cls == "WeatherVolumeActor_C" and SPAWNED and not gone.copy then return { SPAWNED } end return {} end
function copy(len) SPAWNED = setmetatable({ CurrentTime = 0, CurveLengthSeconds = len, CurveMultiplier = 1 }, { __index = base })
    function SPAWNED:GetAddress() return 77 end
    function SPAWNED:GetFullName() return "WeatherVolumeActor_C /Game/W.W:Copy1" end
    function SPAWNED:K2_DestroyActor() gone.copy = true end end
local find = StaticFindObject
StaticFindObject = function(p) if p == "/Game/W.W:Copy1" then return SPAWNED and not gone.copy and SPAWNED or nil end return find(p) end
function line(key, time) weather.handle({ "wvol", "1", key, "/Game/W.WeatherVolumeActor_C", "5000", "2000", "0", "0",
    tostring(time), "500", "1.000", "-", "-", "1", "1", "1", "1.000", "0", "1.000", from = 1 }) end
'''


def test_a_volume_nearly_over_at_the_host_gets_no_copy(game):
    game.run(COPIES)
    game.run('line("9", 490) wvols("9") tick(1.5) tick(1.5)')
    assert game.eval("#summons") == 0
    game.run('line("9", 300) tick(1.5)')
    assert game.eval("#summons") == 1


def test_a_copy_that_comes_when_the_hosts_is_over_goes_at_once(game):
    game.run(COPIES)
    game.run('line("9", 300) wvols("9") tick(1.5) copy(0) wvols("") tick(1.5)')
    assert game.eval("#summons") == 1 and game.eval("gone.copy") is True


def test_a_copy_that_has_run_out_goes_with_the_hosts(game):
    game.run(COPIES)
    game.run('line("9", 300) wvols("9") tick(1.5) copy(0) tick(1.5) K = gone.copy wvols("9") tick(1.5) L = gone.copy SPAWNED.CurveLengthSeconds, SPAWNED.CurrentTime = 0, 0 wvols("") tick(1.5)')
    assert game.eval("K") is None and game.eval("L") is None     # the host still has it
    assert game.eval("gone.copy") is True
