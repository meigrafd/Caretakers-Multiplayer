"""A chest the host built and carried below deck fell through the hull wherever
it was set down: the game had turned collision between it and the boat off and
not back on (user 2026-12-10). Turned back on for every boat on release."""
from test_props_stuck import SETUP

FAKES = '''
calls = {}
local boats = { { name = "a" }, { name = "b" } }
package.loaded.boat.list = function() return boats end
local ps = { IsValid = function() return true end,
    EnableCollisionsBetweenActors = function(_, x, b, on) calls[#calls + 1] = x.name .. ">" .. b.name .. ":" .. tostring(on) end }
FindFirstOf = function(cls) if cls == "VoyagePersistentSubsystem" then return ps end end
chest = { name = "chest", IsValid = function() return true end }
comp = { GetOwner = function() return chest end }
'''


def test_collision_with_every_boat_is_turned_back_on(game):
    game.run(SETUP + FAKES)
    assert game.eval("props.collideWithBoats(comp)") == 2
    assert game.eval("table.concat(calls, ',')") == "chest>a:true,chest>b:true"


def test_without_the_subsystem_nothing_happens(game):
    game.run(SETUP + FAKES + "FindFirstOf = function() return nil end")
    assert game.eval("props.collideWithBoats(comp)") == 0
    assert game.eval("#calls") == 0
