"""A gyrocopter a guest built turned the host's boat round until everyone was
thrown off (user 2026-12-18): build.lua welded the vehicle into the hull, and
placed.lua sent its light (a child actor its parent makes in every game)."""
from test_build import WORLD, GHOSTS
from test_placed import SETUP as PLACED


def test_a_pawn_is_a_vehicle_and_a_module_is_not(game):
    game.run(WORLD)
    game.run(GHOSTS)
    game.run('''
        PAWN = { IsValid = function() return true end }
        local find0 = StaticFindObject
        StaticFindObject = function(p) if p == "/Script/Engine.Pawn" then return PAWN end return find0(p) end
        gyro = { IsA = function(_, c) return c == PAWN end }
        solar = { IsA = function() return false end }
    ''')
    assert game.eval('build.isVehicle(gyro)') is True
    assert game.eval('build.isVehicle(solar)') is False


def test_a_child_actor_is_not_sent(game):
    game.run(PLACED)
    game.run('''
        light = { GetClass = function() return { GetFName = function() return { ToString = function() return "BP_GyroLight_C" end } end } end,
            GetParentActor = function() return { IsValid = function() return true end } end,
            IsA = function() return false end, GetComponentByClass = function() return nil end }
    ''')
    assert game.eval('placed.skip(light)') == "child actor"
