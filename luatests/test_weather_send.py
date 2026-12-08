"""weather.lua, host: a volume whose line has not changed goes out again only
after VOL_REFRESH s; the list (wvols) and the world time still go every 2 s."""

SETUP = '''
clock = 100
sent = {}
local function v3(x, y, z) return { X = x, Y = y, Z = z } end
local persist = { IsValid = function() return true end, PersistentUniqueId = 42 }
volume = { CurrentTime = 10, CurveLengthSeconds = 500, CurveMultiplier = 1, Dynamic = true, X = 1000 }
function volume:IsValid() return true end
function volume:GetFullName() return "WeatherVolumeActor_C /Game/W.W:Vol1" end
function volume:GetClass() return { GetFullName = function() return "Class /Game/W.WeatherVolumeActor_C" end } end
function volume:K2_GetActorLocation() return v3(self.X, 2000, 0) end
function volume:K2_GetActorRotation() return { Yaw = 0 } end
function volume:GetComponentByClass(cls)
    if cls == "PERSIST" then return persist end
    return { Radius = 1, Height = 1, InterpolationRange = 1, Priority = 1, WeatherMask = 0, Multiplier = 1 }
end
StaticFindObject = function(path)
    if path == "/Script/Voyage.VoyagePersistentActorComponent" then return "PERSIST" end
    return path
end
FindObjects = function(_, cls)
    if cls == "WeatherVolumeActor_C" then return { volume } end
    return {}
end
local fakeNet = { HOST = 1 }
function fakeNet.send(kind, ...) sent[#sent + 1] = table.concat({ kind, ... }, "|") end
weather = require("weather")
weather.init(fakeNet, function() end, function() end, function() return clock end, {}, function() end, true)
'''


def _kinds(game):
    out, i = [], 1
    while game.eval(f"sent[{i}]") is not None:
        out.append(game.eval(f"sent[{i}]").split("|")[0])
        i += 1
    return out


def test_unchanged_volume_is_sent_again_only_after_the_refresh(game):
    game.run(SETUP)
    for i in range(3):                   # 0, 2 and 4 s: a send every 2 s
        game.run(f"clock = {100 + 2 * i} weather.tick()")
    kinds = _kinds(game)
    assert kinds.count("wvols") == 3
    assert kinds.count("wvol") == 1      # the first only
    game.run("clock = 106 weather.tick()")                       # VOL_REFRESH after it
    assert _kinds(game).count("wvol") == 2


def test_changed_volume_goes_out_at_once(game):
    game.run(SETUP)
    game.run("weather.tick()")
    game.run("clock = 102 volume.X = 1500 weather.tick()")
    assert _kinds(game).count("wvol") == 2
    game.run("weather.reset() clock = 104 weather.tick()")      # a new world: sent again
    assert _kinds(game).count("wvol") == 3


def test_a_volume_whose_line_fails_stays_in_the_list(game):
    """A failed field build must not drop the key from wvols: the guest
    destroys a copy whose key is not listed."""
    game.run(SETUP)
    game.run('''
        local get = volume.GetComponentByClass
        function volume:GetComponentByClass(cls)
            if cls == "PERSIST" then return get(self, cls) end
            return nil
        end
    ''')
    game.run("weather.tick()")
    lists = [game.eval(f"sent[{i}]") for i in range(1, 20) if (game.eval(f"sent[{i}]") or "").startswith("wvols|")]
    assert _kinds(game).count("wvol") == 0
    assert len(lists) == 1 and lists[0] != "wvols|" and lists[0].split("|")[1] != ""
