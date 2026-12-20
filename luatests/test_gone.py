"""gone.lua: what the game says was destroyed for good is written down, one
line a thing up to a limit and a count per class when the world is left; and
native.onCallArg, the DLL's call hook that hands over the object given."""

SETUP = r'''
logs, hooks, DLL, REFUSE = {}, {}, true, false
package.loaded.native = { hooks = function() return DLL end,
    onCallArg = function(path, fn) if REFUSE then return false end hooks[#hooks + 1] = { path, fn } return true end }
FN_ADDR = 1
StaticFindObject = function(path) return { IsValid = function() return true end, GetAddress = function() return FN_ADDR end } end
G = require("gone")
G.init(function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end)
function said(text) for _, l in ipairs(logs) do if l:find(text, 1, true) then return true end end return false end
'''


def test_a_destroyed_thing_is_written_down_and_counted(game):
    game.run(SETUP)
    game.run('G.tick(1)')
    assert game.eval('hooks[1][1]') == "/Script/Voyage.VoyagePlayerState:OnPersistentActorDestroyed"
    game.run('hooks[1][2]({}, 500, "BP_Cable_C", "/Game/Maps/W.W:PersistentLevel.BP_Cable_C_12")')
    game.run('hooks[1][2]({}, 501, "BP_Cable_C", "/Game/Maps/W.W:PersistentLevel.BP_Cable_C_13")')
    game.run('hooks[1][2]({}, 502, "BP_Crate_C", "/Game/Maps/W.W:PersistentLevel.BP_Crate_C_1")')
    game.run('hooks[1][2]({}, 0, "", "")')          # the game gave no thing: nothing
    assert game.eval('said("BP_Cable_C_12 was destroyed (BP_Cable_C)")') is True
    assert game.eval('#logs') == 3
    game.run('G.reset()')
    assert game.eval('said("destroyed in this world: BP_Cable_C 2, BP_Crate_C 1")') is True
    game.run('logs = {} G.reset()')                # a new world starts at none
    assert game.eval('#logs') == 0


def test_lines_are_limited_and_the_count_is_not(game):
    game.run(SETUP)
    game.run('G.CFG.LINES = 3 G.tick(1) for i = 1, 10 do hooks[1][2]({}, i, "BP_Ore_C", "/P.L:Ore_" .. i) end')
    assert game.eval('#logs') == 3
    game.run('G.reset()')
    assert game.eval('said("BP_Ore_C 10")') is True


def test_hooked_once_over_worlds_and_not_without_the_dll(game):
    game.run(SETUP)
    game.run('G.tick(1) G.tick(2) G.tick(30) G.reset() G.tick(40)')
    assert game.eval('#hooks') == 1
    game.run('FN_ADDR = 2 G.reset() G.tick(60)')   # the function loaded anew
    assert game.eval('#hooks') == 2
    game.run(SETUP)
    game.run('package.loaded.gone = nil DLL = false G = require("gone") G.tick(1) G.tick(30)')
    assert game.eval('#hooks') == 0
    game.run('DLL, REFUSE = true, true G.reset() G.tick(60) G.tick(90)')
    assert game.eval('#hooks') == 0 and game.eval('pcall(G.tick, 120)') is True


def test_a_module_can_be_told_and_its_error_stops_nothing(game):
    game.run(SETUP)
    game.run('got = {} G.on(function() error("x") end) G.on(function(c, p, a) got[#got + 1] = c .. "|" .. p .. "|" .. a end)')
    game.run('G.tick(1) hooks[1][2]({}, 7, "BP_A_C", "/P.L:A_1")')
    assert game.eval('got[1]') == "BP_A_C|/P.L:A_1|7"


NATIVE = r'''
byPath, asked, argq, isObject = {}, {}, {}, true
PropertyTypes = { ObjectProperty = "obj" }
function fnAt(path, addr)
    local f = { IsValid = function() return true end, GetAddress = function() return addr end,
        GetFName = function() return { GetComparisonIndex = function() return 1 end } end }
    function f:ForEachProperty(cb) cb({ IsA = function(_, ty) return isObject and ty == "obj" end }) end
    byPath[path] = f
end
StaticFindObject = function(p) return byPath[p] end
CoopNativeHooks = function() return true end
CoopNativeTrace = function() end
CoopNativeEnded = function() end
CoopNativeFnEvents = function() return 0 end
CoopNativeHookFn = function() return true end
CoopNativeHookArg = function(addr, id) asked[#asked + 1] = { addr, id } return true end
CoopNativeArgEvents = function()
    if #argq == 0 then return 0 end
    local e = table.remove(argq, 1)
    return table.unpack(e)
end
package.loaded.native = nil
native = require("native")
'''


def test_native_hands_over_what_the_function_was_given(game):
    game.run(NATIVE)
    game.run('''
        fnAt("/S.C:OnGone", 700)
        got = {}
        ok = native.onCallArg("/S.C:OnGone", function(o, addr, cls, path) got[#got + 1] = { o, addr, cls, path } end)
        argq[1] = { 0, asked[1][2], "state", 900, "BP_X_C", "/P.L:X_1", asked[1][2], "state", 0, "", "" }
        native.pump()
    ''')
    assert game.eval('ok') is True and game.eval('asked[1][1]') == 700
    assert game.eval('got[1][2]') == 900 and game.eval('got[1][3]') == "BP_X_C" and game.eval('got[1][4]') == "/P.L:X_1"
    assert game.eval('got[2][2]') == 0 and game.eval('#got') == 2


def test_native_refuses_a_function_whose_first_parameter_is_no_object(game):
    game.run(NATIVE)
    game.run('fnAt("/S.C:OnNumber", 701) isObject = false ok = native.onCallArg("/S.C:OnNumber", function() end)')
    assert game.eval('ok') is False and game.eval('#asked') == 0
    game.run('ok2 = native.onCallArg("/S.C:Missing", function() end)')
    assert game.eval('ok2') is False
