"""A ram shark the players never saw was the likeliest cause of a stop at sea
(user 2026-12-10): the jolt line names the creatures near the hull."""


def test_near_lists_creatures_within_the_radius_nearest_first(game):
    game.run(r'''
npc = require("npc")
local function shark(cls, x, z)
    return { IsValid = function() return true end,
        K2_GetActorLocation = function() return { X = x, Y = 0, Z = z } end,
        GetClass = function() return { GetFName = function() return { ToString = function() return cls end } end } end }
end
npc.testSet({ a = shark("BP_NPC_RamShark_C", 1500, -300), b = shark("BP_NPC_Shark_C", 900, 0),
    c = shark("BP_NPC_Angel_C", 9000, 0) })
''')
    s = game.eval('npc.near({ X = 0, Y = 0, Z = 0 }, 4000)')
    assert s == "Shark 9 m (z +0 m), RamShark 15 m (z -3 m)"
    assert game.eval('npc.near({ X = 50000, Y = 0, Z = 0 }, 4000)') == "-"
