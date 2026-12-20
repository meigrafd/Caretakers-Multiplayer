"""levelmade.lua: what a level actor makes once per world (a cable ready wired
in a room) has another save id in every game, and its builder keeps that id.
It goes by the builder's name, the same in every game. Report 20261220-011746:
two players went through a portal into a room with 16 such cables; each game
made its own 16, took them for cables its player had laid and sent them."""

SETUP = '''
package.loaded.log = setmetatable({ debug = function() end, error = function(...) errors[#errors + 1] = string.format(...) end },
    { __call = function() end })
errors, builders, told, named, walks = {}, {}, {}, {}, 0
FindObjects = function(_, cls)
    if cls == "VoyagePersistentRuntimeActorComponent" then walks = walks + 1 return builders end
    return {}
end
native = require("native")
watching = true
function native.fields(class, names) return watching and class:find("PersistentRuntimeActorComponent", 1, true) and names == "SpawnedId" and "builders" or nil end
function native.changed(w, fn)
    local list = told
    told = {}
    for _, c in ipairs(list) do fn(c, true) end
end
function builder(path, id)
    local owner = { IsValid = function() return true end, GetFullName = function() return "BP_CableBuilder_C " .. path end }
    local comp = { SpawnedId = id, IsValid = function() return true end, GetOwner = function() return owner end }
    builders[#builders + 1] = comp
    return comp
end
lm = require("levelmade")
lm.onNamed = function(id, name) named[#named + 1] = id .. "=" .. name end
ROOM = "/Game/Maps/W/_Generated_/CELL.W:PersistentLevel.BP_CableBuilder_C_UAID_AA_1"
'''


def test_what_a_builder_has_made_goes_by_the_builders_name(game):
    game.run(SETUP)
    game.run('builder(ROOM, -9001) lm.pump(0)')
    assert game.eval('lm.nameOf("-9001")') == "L/Game/Maps/W/_Generated_/CELL.W:PersistentLevel.BP_CableBuilder_C_UAID_AA_1"
    assert game.eval('named[1]') == "-9001=L/Game/Maps/W/_Generated_/CELL.W:PersistentLevel.BP_CableBuilder_C_UAID_AA_1"
    assert game.eval('lm.isName(lm.nameOf("-9001"))') is True
    assert game.eval('lm.isName("h-9001")') is False and game.eval('lm.isName("-9001")') is False


def test_the_name_is_the_same_whatever_number_the_boats_level_has(game):
    game.run(SETUP)
    game.run('''
    builder("/Game/Maps/Boats/Barge_LevelInstance_3.Barge:PersistentLevel.BP_CableBuilder_C_UAID_BB_2", -9002)
    lm.pump(0)
    ''')
    assert game.eval('lm.nameOf("-9002")') == "L/Game/Maps/Boats/Barge_LevelInstance_#.Barge:PersistentLevel.BP_CableBuilder_C_UAID_BB_2"


def test_a_builder_that_has_made_nothing_yet_names_nothing_until_it_has(game):
    # The first time a place loads: the builder is there, then it makes its cable.
    game.run(SETUP)
    game.run('lm.pump(0) b = builder(ROOM, 0) told = { b } lm.pump(1)')
    assert game.eval('#named') == 0
    game.run('b.SpawnedId = -9003 told = { b } lm.pump(2)')
    assert game.eval('#named') == 1 and game.eval('lm.nameOf("-9003") ~= nil') is True
    # Told once: nothing new in a builder that is heard of again.
    game.run('told = { b } lm.pump(3)')
    assert game.eval('#named') == 1
    assert game.eval('walks') == 1          # the walk at the start, none after it


def test_only_a_builder_placed_in_the_level_names_anything(game):
    # One made at run time has another name in every game.
    game.run(SETUP)
    game.run('builder("/Game/Maps/W.W:PersistentLevel.BP_CableBuilder_C_2147480001", -9004) lm.pump(0)')
    assert game.eval('lm.nameOf("-9004")') is None


def test_without_the_dlls_watch_the_builders_are_walked_when_asked_and_not_too_often(game):
    game.run(SETUP)
    game.run('watching = false native.fieldsOn = false lm.pump(0)')
    assert game.eval('walks') == 1
    game.run('builder(ROOM, -9005)')
    assert game.eval('lm.nameOf("-9005", 1)') is None           # walked a second ago
    assert game.eval('walks') == 1
    assert game.eval('lm.nameOf("-9005", 2.5) ~= nil') is True
    assert game.eval('walks') == 2
    assert game.eval('lm.nameOf("-1", 2.6)') is None and game.eval('walks') == 2


def test_a_builder_that_cannot_be_read_stops_nothing(game):
    game.run(SETUP)
    game.run('''
    bad = builder(ROOM, -9006) bad.GetOwner = function() error("gone") end
    builder(ROOM:gsub("_1$", "_2"), -9007)
    lm.pump(0)
    ''')
    assert game.eval('lm.nameOf("-9007") ~= nil') is True
    assert game.eval('#errors') == 1


def test_a_new_world_knows_nothing_of_the_last(game):
    game.run(SETUP)
    game.run('builder(ROOM, -9008) lm.pump(0) lm.reset() builders = {}')
    assert game.eval('lm.nameOf("-9008")') is None
    game.run('lm.pump(1)')
    assert game.eval('walks') == 2
