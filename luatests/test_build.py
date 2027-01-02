"""build.lua with other players (audit #55): another player's blueprint is a
ghost here, removed by its bpgone, replaced by the module on built (paired
with the builder's id), and gone with its player; a key that two games made
is not removed by the other one's messages; materials are asked of one
player near the blueprint at a time, in turn; and a player asking for its
own gives nothing to a higher slot meanwhile.

The world is test_build_guess.py's; the materials cases use
test_build_mat.py's inventory. The guessing of a vanished blueprint is in
test_build_guess.py / test_build_gone.py."""
from conftest import table
from test_build_guess import WORLD
from test_build_mat import SETUP as MAT

GHOSTS = '''
aliases = {}
props.alias = function(theirs, ours) aliases[#aliases + 1] = theirs .. "=" .. ours end
build.learn("/Game/Items/Item_Solar.Item_Solar", "/Game/Modules/BP_Module_Solar.BP_Module_Solar_C")
ghostN = 0
-- The console's summon makes the module in front of the player.
build.init(net, function(...) logged[#logged + 1] = string.format(...) end, function() return clock end, props,
    function(cmd) ghostN = ghostN + 1 module(L .. "Ghost" .. ghostN, 0, nil) end,
    function() return { Pawn = PAWN0 } end)
leaves = {}
build.peers = { onLeave = function(fn) leaves[#leaves + 1] = fn end, onPuppet = function() end, each = function() end }
tick()
function leave(slot) for _, fn in ipairs(leaves) do fn(slot) end end
function bp(key, from, x)
    build.handle({ "bp", "x", key, "/Game/Items/Item_Solar.Item_Solar", tostring(x or 100), "0", "0", "0",
        "-", "0", "0", "0", "0", "0", "0", from = from })
end
function ghostOf(key) local _, g = build.ledger() return g[key] end
function alive(path) return path ~= nil and actors[path] ~= nil and actors[path].alive end
'''


def _start(game):
    game.run(WORLD)
    game.run(GHOSTS)


def test_another_players_blueprint_is_a_ghost_until_its_bpgone(game):
    _start(game)
    game.run('bp("2:7", 2)')
    g = game.eval('ghostOf("2:7")')
    assert g == "/Game/Map.Map:PersistentLevel.Ghost1"
    assert game.eval(f'alive("{g}")') is True
    # Without its save component: never saved as a free module.
    assert game.eval(f'actors["{g}"].noPersist') is True
    game.run('bp("2:7", 2)')                         # sent again: one ghost
    assert game.eval('ghostN') == 1
    game.run('build.handle({ "bpgone", "x", "2:7", from = 2 })')
    assert game.eval(f'alive("{g}")') is False and game.eval('ghostOf("2:7")') is None


def test_a_built_blueprint_becomes_the_module_paired_with_the_builders(game):
    _start(game)
    game.run('bp("2:7", 2, 300)')
    g = game.eval('ghostOf("2:7")')
    game.run('''build.handle({ "built", "x", "2:7", "/Game/Modules/BP_Module_Solar.BP_Module_Solar_C",
        "300", "0", "0", "0", "0", "0", "2:600", "/Game/Items/Item_Solar.Item_Solar",
        "-", "0", "0", "0", "0", "0", "0", from = 2 })''')
    assert game.eval(f'alive("{g}")') is False
    made = game.eval('actors[L .. "Spawned_1"]')
    assert made is not None and game.eval('actors[L .. "Spawned_1"].loc.X') == 300
    game.run('runDelayed()')
    assert table(game.eval('aliases')) == ["2:600=771"]
    # This game made it: the module that stood up there is no news to send.
    assert game.eval('build.claimedNear({ X = 300, Y = 0, Z = 0 })') is True


COLLISION = '''
collision, PRIM = {}, { IsValid = function() return true end }
actors["/Script/Engine.PrimitiveComponent"] = PRIM
local spawn = LIB.SpawnRuntimeActorFromClass
function LIB:SpawnRuntimeActorFromClass(world, c, t)
    local a = spawn(self, world, c, t)
    function a:SetActorEnableCollision(on) collision[#collision + 1] = on end
    function a:K2_GetComponentsByClass(k)
        if k ~= PRIM then return {} end
        return { { get = function() return { IsSimulatingPhysics = function() return false end } end },
                 { get = function() return { IsSimulatingPhysics = function() return LOOSE end } end } }
    end
    return a
end
build.handle({ "built", "x", "2:7", "/Game/Modules/BP_Module_Solar.BP_Module_Solar_C",
    "300", "0", "0", "0", "0", "0", "2:600", "/Game/Items/Item_Solar.Item_Solar",
    "-", "0", "0", "0", "0", "0", "0", from = 2 })
'''


def test_what_falls_has_its_collision_at_once(game):
    """A portable battery another player built fell through the deck into the
    sea: half a second without collision (test copies, 2026-12-19)."""
    _start(game)
    game.run("LOOSE = true" + COLLISION)
    assert table(game.eval("collision")) == [False, True]


def test_what_stands_by_itself_gets_it_a_moment_later(game):
    _start(game)
    game.run("LOOSE = false" + COLLISION)
    assert table(game.eval("collision")) == [False]
    game.run("runDelayed()")
    assert table(game.eval("collision")) == [False, True]


def test_a_leaving_player_takes_only_its_own_ghosts(game):
    _start(game)
    game.run('bp("2:7", 2) bp("3:8", 3, 900)')
    g2, g3 = game.eval('ghostOf("2:7")'), game.eval('ghostOf("3:8")')
    game.run('leave(3)')
    assert game.eval(f'alive("{g3}")') is False and game.eval('ghostOf("3:8")') is None
    assert game.eval(f'alive("{g2}")') is True and game.eval('ghostOf("2:7")') == g2


def test_a_key_two_games_made_is_not_removed_by_the_other_ones_lines(game):
    _start(game)
    game.run('blueprint(L .. "FabBat", 200, "102") tick() took()')
    game.run('bp("102", 2)')                         # another game made the same key
    assert game.eval('ghostOf("102")') is None
    assert any("with my key 102" in l for l in table(game.eval('logged')))
    game.run('build.handle({ "bpgone", "x", "102", from = 2 })')
    assert game.eval('alive(L .. "FabBat")') is True
    assert any("is kept" in l for l in table(game.eval('logged')))


ASK = '''
asked = {}
net.sendTo = function(slot, kind, key) asked[#asked + 1] = kind .. " " .. key .. " " .. slot end
others = {}
build.peers.each = function(fn) for _, o in ipairs(others) do fn(o.slot, o.actor) end end
function player(slot, x)
    others[#others + 1] = { slot = slot, actor = { K2_GetActorLocation = function() return { X = x, Y = 0, Z = 0 } end } }
end
-- The blueprint needs two plates; nothing in the inventory.
PLATE = actor("/Game/Items/Plate.Plate", "/Script/Voyage.Item", 0, nil, false)
local f = blueprint(L .. "FabMine", 0, "103")
LACKS = { [PLATE] = 2 }
f.GetMissingRequirements = function(_, _, out) out.OutRequirements = LACKS end
f.VoyageFabricator = { CalculateFabricationRequirements = function(_, item, r)
    r.Result = { ItemsRequired = { [PLATE] = 2 }, MaterialsRequired = {}, LocalItems = {} } end }
tick() took()
'''


def test_materials_are_asked_of_one_player_near_at_a_time_in_turn(game):
    _start(game)
    game.run(ASK)
    game.run('player(2, 400) player(3, 500) player(4, 9000)')   # 4 is too far to give
    for _ in range(8):             # a round every NEED_SECONDS (2 s), ticks 1.5 s apart
        game.run('tick()')
    got = table(game.eval('asked'))
    assert all(a.startswith("needmat 103 ") for a in got)
    assert [a.split()[2] for a in got] == ["2", "3", "2", "3"]


def test_nothing_is_asked_for_a_blueprint_that_is_paid_and_being_built(game):
    """Test rig 2027-01-02: the whole recipe was asked again while it was being built, and
    came over from the other player's backpack."""
    _start(game)
    game.run(ASK)
    game.run('LACKS = {} player(2, 400) tick() tick() tick()')
    assert table(game.eval('asked')) == []


def test_nobody_near_is_asked_nothing(game):
    _start(game)
    game.run(ASK)
    game.run('player(2, 5000) tick() tick()')
    assert table(game.eval('asked')) == []


def _keep_setup(game, me, host):
    game.run(MAT)
    game.run(f'net.me = {me} props.isHost = {"true" if host else "false"} count[PLATE] = 5')
    # This game asked for its own blueprint a moment ago.
    game.run('''local function set(fn, name, v)
            local i = 1
            while true do
                local n, cur = debug.getupvalue(fn, i)
                if not n then return false end
                if n == name then debug.setupvalue(fn, i, v) return true end
                if type(cur) == "function" and set(cur, name, v) then return true end
                i = i + 1
            end
        end
        assert(set(build.handle, "lastAsk", clock - 1))''')


def test_a_player_asking_for_its_own_gives_to_a_lower_slot_only(game):
    _keep_setup(game, 3, False)
    game.run('need(4, PLATE .. "=1")')
    assert game.eval('#sent') == 0 and game.eval('count[PLATE]') == 5
    game.run('need(2, PLATE .. "=1")')
    assert game.eval('lastSent()').startswith("2|givemat|K1|")
    assert game.eval('count[PLATE]') == 4


def test_a_blueprint_item_already_here_as_their_drop_is_not_made_again(game):
    # User 2026-12-18: a decoration table came as a drop and as built with the
    # same id; the two pieces shoved each other off the rock.
    _start(game)
    game.run('bp("3:9", 3, 300)')
    game.run('props.findByIdNow = function(id) if id == "3:777" then return {} end end')
    game.run('''build.handle({ "built", "x", "3:9", "/Game/Blueprints/BP_DynamicMeshActor.BP_DynamicMeshActor_C",
        "300", "0", "0", "0", "0", "0", "3:777", "/Game/Items/Table.Table",
        "-", "0", "0", "0", "0", "0", "0", from = 3 })''')
    assert game.eval('actors[L .. "Spawned_1"]') is None
    assert game.eval('build.madeFor["3:777"]') is None


def test_a_blueprint_item_made_here_is_marked_for_the_drop_sync(game):
    _start(game)
    game.run('bp("3:9", 3, 300)')
    game.run('props.findByIdNow = function() return nil end')
    game.run('''build.handle({ "built", "x", "3:9", "/Game/Modules/BP_Module_Solar.BP_Module_Solar_C",
        "300", "0", "0", "0", "0", "0", "3:777", "/Game/Items/Item_Solar.Item_Solar",
        "-", "0", "0", "0", "0", "0", "0", from = 3 })''')
    assert game.eval('actors[L .. "Spawned_1"]') is not None
    assert game.eval('build.madeFor["3:777"]') is True


PLAIN = '''
STATUE = "/Game/Blueprints/BP_DynamicMeshActor.BP_DynamicMeshActor_C"
STATUE_CLASS = { IsValid = function() return true end, GetFullName = function() return "BlueprintGeneratedClass " .. STATUE end }
actors[STATUE] = STATUE_CLASS
SHELL = { IsValid = function() return true end }        -- the game's base class of everything that looks like its item
actors["/Script/Voyage.VoyageDynamicMeshActor"] = SHELL
made, shells = {}, 0
package.loaded.drops = { makeBuilt = function(from, id, item, loc, rot)
    made[#made + 1] = string.format("%s|%s|%s|%.0f|%.0f", tostring(from), id, item, loc.X, rot.Yaw) return "queued" end }
local spawn = LIB.SpawnRuntimeActorFromClass
function LIB:SpawnRuntimeActorFromClass(world, c, t)
    local a = spawn(self, world, c, t)
    function a:IsA(class) return class == SHELL and c == STATUE_CLASS end
    if c == TILE_CLASS then a.module = false end
    if c == STATUE_CLASS then a.module = false shells = shells + 1 end   -- the game's plain item actor: no module component
    return a
end
function built(key, class, id, item, from)
    build.handle({ "built", "x", key, class, "300", "0", "0", "0", "45", "0", id, item,
        "-", "0", "0", "0", "0", "0", "0", from = from })
end
'''


def test_a_blueprint_that_turned_into_a_plain_item_is_made_from_the_item(game):
    """User 2026-12-19: a statue a guest built was an empty shell at the host
    (no mesh, no item, read live): the mod made its class like a module."""
    _start(game)
    game.run(PLAIN)
    game.run('props.findByIdNow = function() return nil end gone = {} props.suppressGone = function(id) gone[#gone + 1] = id end')
    game.run('bp("3:9", 3, 300) built("3:9", STATUE, "3:777", "/Game/Items/Statue.Statue", 3)')
    assert table(game.eval('made')) == ["3|3:777|/Game/Items/Statue.Statue|300|45"]
    assert game.eval('shells') == 1 and game.eval('actors[L .. "Spawned_1"].alive') is False   # the shell made to look is gone
    assert table(game.eval('gone')) == ["771"]           # and no other game is told of it
    assert game.eval('build.madeFor["3:777"]') is True
    # The class is known now: no shell for the next one.
    game.run('bp("3:10", 3, 500) built("3:10", STATUE, "3:778", "/Game/Items/Statue.Statue", 3)')
    assert game.eval('shells') == 1 and game.eval('#made') == 2


def test_a_thing_without_a_module_but_with_its_own_look_is_made_by_its_class(game):
    """Build test over all items, 2026-12-19: Update 8's corner and stair tiles,
    the wireless sockets and the mounted cables have no module. Taken for item
    shells they were never linked to the builder's, who then had two."""
    _start(game)
    game.run(PLAIN)
    game.run('''
        local path = "/Game/Blueprints/Tile.BP_Eden_Tile_8x8_Corner_C"
        TILE_CLASS = { IsValid = function() return true end, GetFullName = function() return "BlueprintGeneratedClass " .. path end }
        actors[path] = TILE_CLASS
        props.findByIdNow = function() return nil end
        bp("3:9", 3, 300) built("3:9", path, "3:777", "/Game/Items/Tile.Tile", 3)''')
    assert game.eval('#made') == 0 and game.eval('actors[L .. "Spawned_1"].alive') is True
    assert game.eval('next(build.plain) == nil') is True


def test_a_module_is_still_made_by_its_class(game):
    _start(game)
    game.run(PLAIN)
    game.run('props.findByIdNow = function() return nil end')
    game.run('bp("3:9", 3, 300) built("3:9", "/Game/Modules/BP_Module_Solar.BP_Module_Solar_C", "3:777", "/Game/Items/Item_Solar.Item_Solar", 3)')
    assert game.eval('#made') == 0 and game.eval('actors[L .. "Spawned_1"].alive') is True


# A module whose component names its item, and items the game knows.
ITEM = '''
local plainItem = function(path, kind) local i = actor(path, kind, 0, nil, false)
    function i:IsA(c) return c == KIND and kind == "/Script/Voyage.VoyageItem" end return i end
KIND = { IsValid = function() return true end }
actors["/Script/Voyage.VoyageItem"] = KIND
STOCK = plainItem("/Game/Items/Item_Solar.Item_Solar", "/Script/Voyage.VoyageItem")
BIG = plainItem("/Game/Items/NWG/Item_Solar20.Item_Solar20", "/Script/Voyage.VoyageItem")
PATTERN = plainItem("/Game/Items/Pattern_Solar.Pattern_Solar", "/Script/Voyage.VoyagePattern")
COMP = { IsValid = function() return true end, ItemAsset = STOCK }
local spawn = LIB.SpawnRuntimeActorFromClass
function LIB:SpawnRuntimeActorFromClass(world, c, t)
    local a = spawn(self, world, c, t)
    local get = a.GetComponentByClass
    function a:GetComponentByClass(k) if k == MODCOMP then return COMP end return get(self, k) end
    return a
end
function built(item)
    build.handle({ "built", "x", "2:7", "/Game/Modules/BP_Module_Solar.BP_Module_Solar_C",
        "300", "0", "0", "0", "0", "0", "2:600", item, "-", "0", "0", "0", "0", "0", "0", from = 2 })
    return COMP.ItemAsset.path
end
'''


def test_a_built_module_carries_the_item_it_was_built_from(game):
    """A mod's bigger cable extenders are the game's own class and told apart
    only by the item: they stood in the other games as plain 4 port ones, and
    no cable fitted their other ports (NWG Extender Pack, 2026-12-30)."""
    _start(game)
    game.run(ITEM)
    assert game.eval('built("/Game/Items/NWG/Item_Solar20.Item_Solar20")') == "/Game/Items/NWG/Item_Solar20.Item_Solar20"


def test_a_pattern_or_an_unknown_item_leaves_the_modules_own(game):
    _start(game)
    game.run(ITEM)
    own = "/Game/Items/Item_Solar.Item_Solar"
    assert game.eval('built("/Game/Items/Item_Solar.Item_Solar")') == own
    assert game.eval('built("/Game/Items/Pattern_Solar.Pattern_Solar")') == own
    assert game.eval('built("/Game/Items/Gone/Item_Nowhere.Item_Nowhere")') == own
    assert "is not in this game" in "\n".join(table(game.eval("logged")))
