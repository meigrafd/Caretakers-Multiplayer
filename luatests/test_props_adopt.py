"""props.lua: loose loot without a save id gets one when grabbed and goes out
as a drop, so the others see it carried (user 2026-12-04)."""

SETUP = '''
clock = 100
logs = {}
FName = function(s) return s end
StaticFindObject = function(path) return { path = path } end
RotP = function(r) return r.Pitch end
package.loaded.boat = { list = function() return {} end, find = function() return nil end }
props = require("props")
props.init({ send = function() end, sendSure = function() end }, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end,
    function() return { Pawn = nil } end, function() return clock end)
function loot(id)
    local pc = { PersistentUniqueId = id }
    function pc:IsValid() return true end
    function pc:GetAddress() return 4242 end
    local a = {}
    function a:IsValid() return true end
    function a:GetComponentByClass() return pc end
    function a:GetFullName() return "BP_DynamicMeshActor_C /Game/L.L:BP_DynamicMeshActor_C_2147419479" end
    function a:GetFName() return { ToString = function() return "BP_DynamicMeshActor_C_2147419479" end } end
    a.cls = "BP_DynamicMeshActor_C"
    function a:GetClass() local c = self.cls return { GetFName = function() return { ToString = function() return c end } end } end
    function pc:GetOwner() return a end
    local comp = {}
    function comp:GetOwner() return a end
    return comp, pc
end
adopted = {}
SEND = true
package.loaded.drops = { adopt = function(actor) adopted[#adopted + 1] = actor return SEND end }
'''


def test_an_id_less_item_gets_an_id_out_of_the_games_range_and_is_sent(game):
    game.run(SETUP)
    game.run("comp, pc = loot(0) id = props.adoptLoose(comp)")
    raw = game.eval("pc.PersistentUniqueId")
    assert raw != 0 and game.eval("id") == str(raw)
    # Above the game's own ids (lowest int64 plus a few billion).
    assert raw > -9223372036854775807 + 10 ** 12 and raw < -9223000000000000000
    assert game.eval("#adopted") == 1


def test_an_item_with_an_id_is_left_alone(game):
    game.run(SETUP)
    game.run("comp, pc = loot(-9223372030700706393) id = props.adoptLoose(comp)")
    assert game.eval("id") is None and game.eval("#adopted") == 0
    assert game.eval("pc.PersistentUniqueId") == -9223372030700706393


def test_not_sent_means_no_id(game):
    game.run(SETUP)
    game.run("SEND = false comp, pc = loot(0) id = props.adoptLoose(comp)")
    assert game.eval("id") is None and game.eval("pc.PersistentUniqueId") == 0


def test_a_new_id_from_the_game_keeps_the_name_the_others_know(game):
    # The guest's pallet had a game id two seconds after it was adopted; carried
    # under that id it was unknown to the host and hung in the air (2026-12-04).
    game.run(SETUP)
    game.run("comp, pc = loot(0) id = props.adoptLoose(comp) props.registerOwn(id, pc) old = props.wire(id)")
    assert game.eval("old").endswith(game.eval("id")) and game.eval("old") != game.eval("id")
    # The game renames the actor too when it gives the id.
    game.run("""local a = pc:GetOwner()
        function a:GetFName() return { ToString = function() return "BP_DynamicMeshActor_C-584548612" end } end
        pc.PersistentUniqueId = -9223372033032573732 new = props.stableId(pc)""")
    assert game.eval("new") == "-9223372033032573732"
    assert game.eval("props.wire(new)") == game.eval("old")


def test_another_thing_at_a_freed_address_is_not_linked(game):
    game.run(SETUP)
    game.run("comp, pc = loot(0) id = props.adoptLoose(comp) props.registerOwn(id, pc)")
    game.run("""comp2, pc2 = loot(-9223372031111111111)
        local a2 = {} function a2:IsValid() return true end
        function a2:GetFName() return { ToString = function() return "BP_Other_C_1" end } end
        function a2:GetClass() return { GetFName = function() return { ToString = function() return "BP_Other_C" end } end } end
        function a2:GetFullName() return "BP_Other_C /Game/L.L:BP_Other_C_1" end
        function pc2:GetOwner() return a2 end
        new = props.stableId(pc2)""")
    assert game.eval("props.wire(new)") == "-9223372031111111111"
