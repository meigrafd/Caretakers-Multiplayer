"""build.lua, a piece placed on a mount: physics is only turned off on a root
that can simulate. A blueprint's root is a plain scene component; asking it
threw, and the game's log got an error line for every blueprint placed on a
mount (2026-12-18)."""
from test_build import _start

MOUNT = '''
PRIM = { IsValid = function() return true end }
do
    local sfo = StaticFindObject
    StaticFindObject = function(p) if p == "/Script/Engine.PrimitiveComponent" then return PRIM end return sfo(p) end
end
DECK = actor("/Game/Map.Map:PersistentLevel.Deck", "/Game/X.Deck_C", 0, "5")
asked, simOff = 0, 0
-- The next ghost made here gets a root of the given kind.
function rootKind(primitive)
    local make = module
    module = function(...)
        local a = make(...)
        a.RootComponent.SetMobility = function() end
        a.RootComponent.IsA = function(_, c) return primitive and c == PRIM end
        a.RootComponent.SetSimulatePhysics = function(_, on)
            asked = asked + 1
            if not primitive then error("attempt to call a TrivialObject value") end
            if on == false then simOff = simOff + 1 end
        end
        a.RootComponent.K2_SetRelativeLocationAndRotation = function() end
        function a:K2_AttachToActor(p) self.parent = p end
        function a:GetAttachParentActor() return self.parent end
        return a
    end
end
function bpOn(key, from)
    build.handle({ "bp", "x", key, "/Game/Items/Item_Solar.Item_Solar", "100", "0", "0", "0",
        "p/Game/Map.Map:PersistentLevel.Deck", "1", "2", "3", "0", "0", "0", from = from })
end
'''


def test_a_scene_root_is_not_asked_to_stop_simulating(game):
    _start(game)
    game.run(MOUNT)
    game.run('rootKind(false) bpOn("2:7", 2)')
    assert game.eval('ghostOf("2:7") ~= nil') is True
    assert game.eval("asked") == 0


def test_a_primitive_root_stops_simulating_before_the_attach(game):
    _start(game)
    game.run(MOUNT)
    game.run('rootKind(true) bpOn("2:7", 2)')
    assert game.eval("simOff") == 1
    assert game.eval('actors[ghostOf("2:7")].parent == DECK') is True
