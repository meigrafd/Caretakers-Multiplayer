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
