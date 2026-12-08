"""peers.toggleShowAll (F6): every player's dot with name and distance
however far, and back to the dot within MARKER_RANGE."""
from test_peers_frame import SETUP


def test_f6_widens_every_marker_and_back(game):
    game.run(SETUP)
    game.run('''
    function fakeMarker()
        local m = { properties = { Config = {} } }
        function m:IsValid() return true end
        return m
    end
    for id = 2, 3 do peers.ensure(id).marker = fakeMarker() end
    peers.ensure(4)                         -- no puppet yet: nothing to change
    ''')
    on = game.eval("peers.toggleShowAll()")
    assert on is True
    assert game.eval("peers.list[2].marker.properties.Config.VisibilityRange.Y") >= 1e7
    assert game.eval("peers.list[3].marker.properties.Config.ShowDistanceInHud") == 0
    assert any("markörer: alla spelare på (2 markörer)" in l for l in game.eval("logs").values())
    assert game.eval("peers.toggleShowAll()") is False
    assert game.eval("peers.list[2].marker.properties.Config.VisibilityRange.Y") == 30000


def test_f6_reads_nothing_beyond_the_config_it_writes(game):
    # The first F6 used to dump every property of the boat's locator and a
    # player's marker (ForEachProperty, member probes on structs): unproven
    # reads on a path every player takes. Only Config is written now.
    game.run(SETUP)
    game.run('''
    finds, probes = 0, {}
    local realFind = FindObjects
    FindObjects = function(...) finds = finds + 1 return realFind(...) end
    StaticFindObject = function() finds = finds + 1 return nil end
    function fakeMarker(id)
        local cfg = {}
        local props = setmetatable({ Config = cfg }, { __index = function(_, k) probes[#probes + 1] = id .. ":" .. tostring(k) end })
        local m = setmetatable({ properties = props }, { __index = function(_, k) probes[#probes + 1] = id .. ":" .. tostring(k) end })
        rawset(m, "IsValid", function() return true end)
        return m
    end
    for id = 2, 8 do peers.ensure(id).marker = fakeMarker(id) end
    ''')
    assert game.eval("peers.toggleShowAll()") is True
    assert game.eval("peers.toggleShowAll()") is False
    assert game.eval("finds") == 0
    assert list(game.eval("probes").values()) == []
    logs = list(game.eval("logs").values())
    assert not any("diagnos" in l for l in logs)
    assert any("markörer: alla spelare på (7 markörer)" in l for l in logs)
