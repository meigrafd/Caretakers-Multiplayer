"""savedump.lua: the DLL's argument and the run on request (no DLL, no
character: nothing loaded). The walk itself is tested in native/test."""


def test_the_argument_is_two_decimal_integers(game):
    game.run('package.loaded.UEHelpers = {} sd = require("savedump")')
    assert game.eval('sd.arg(2462343167616, -9223372029316353054)') == "2462343167616|-9223372029316353054"


def test_without_the_dll_nothing_is_loaded(game):
    game.run('package.loaded.UEHelpers = {} CoopNativeSaveDump = nil sd = require("savedump")')
    assert game.eval('sd.run({ "Coop/Slot1" }, {})') is False


def test_without_a_character_nothing_is_loaded(game):
    game.run('''
        package.loaded.UEHelpers = { GetGameplayStatics = function() error("loaded") end }
        CoopNativeSaveDump = function() return "x" end
        StaticFindObject = function() return {} end
        pawn = { IsValid = function() return true end, GetComponentByClass = function() return nil end }
        sd = require("savedump")
    ''')
    assert game.eval('sd.run({ "Coop/Slot1" }, pawn)') is False


def test_each_slot_is_loaded_and_dumped(game):
    game.run('''
        dumped = {}
        local save = { IsValid = function() return true end, GetAddress = function() return 4096 end }
        package.loaded.UEHelpers = { GetGameplayStatics = function()
            return { LoadGameFromSlot = function(_, slot) dumped[#dumped + 1] = slot return save end } end }
        CoopNativeSaveDump = function(arg) dumped[#dumped + 1] = arg return "ok" end
        StaticFindObject = function() return {} end
        local comp = { IsValid = function() return true end, PersistentUniqueId = -42 }
        pawn = { IsValid = function() return true end, GetComponentByClass = function() return comp end }
        sd = require("savedump")
    ''')
    assert game.eval('sd.run({ "A", "B" }, pawn)') is True
    assert [game.eval('dumped[%d]' % i) for i in range(1, 5)] == ["A", "4096|-42", "B", "4096|-42"]


def test_name_tokens_become_text(game):
    game.run('package.loaded.UEHelpers = {} sd = require("savedump")')
    game.run('''
        names = { [5] = "PersistentLevel", [7] = "InventorySubsystem" }
        out = sd.names("in {n:5:0} and {n:7:3} and {n:9:0}", function(i) return names[i] or error("no") end)
    ''')
    assert game.eval('out') == "in PersistentLevel and InventorySubsystem_2 and #9"


def test_classes_are_picked_by_name_pattern(game):
    game.run('package.loaded.UEHelpers = {} sd = require("savedump")')
    game.run('''
        names = { [3] = "BP_Boat_Barge_C", [4] = "BP_SUModule_Battery_C", [5] = "BP_Rock_C" }
        local p = sd.pick("{n:5:0}=900\\n{n:4:0}=7\\n{n:3:0}=1\\n", { "Boat", "SUModule" }, function(i) return names[i] end)
        out = p[1].name .. "=" .. p[1].count .. "," .. p[1].index .. " " .. p[2].name .. "=" .. p[2].count .. " " .. #p
    ''')
    assert game.eval('out') == "BP_Boat_Barge_C=1,3 BP_SUModule_Battery_C=7 2"
