"""boxes.modulesNamed: the walk over every module of the world is done again
only when the list of module components changed (native.all's version)."""
import pytest

lupa = pytest.importorskip("lupa.lua54")

from test_boxes_budget import _guest

SETUP = r'''
calls = 0
function module(cls, path)
    local owner = {}
    function owner:IsValid() return not self.gone end
    function owner:GetFullName() return cls .. " " .. path end
    function owner:GetClass()
        calls = calls + 1
        return { GetFName = function() return { ToString = function() return cls end } end }
    end
    local c = { owner = owner }
    function c:IsValid() return true end
    function c:GetOwner() return self.owner end
    return c
end
comps = { module("BP_SUModule_Recycler_C", "/Game/M.A:R1"), module("BP_SUModule_Oxygen_C", "/Game/M.A:O1"),
          module("BP_SUModule_Recycler_C", "/Game/M.A:R2") }
version = 1
local native = require("native")
native.all = function() local t = {} for i, c in ipairs(comps) do t[i] = c end return t, version end
function named() return #boxes.modulesNamed("Recycler") end
'''


def test_the_walk_is_kept_while_the_list_is_the_same():
    lua = _guest()
    lua.execute(SETUP)
    assert lua.eval("named()") == 2
    walked = lua.eval("calls")
    assert walked == 3
    for _ in range(5):
        assert lua.eval("named()") == 2
    assert lua.eval("calls") == walked
    # A module made: another version, walked again.
    lua.execute('comps[#comps + 1] = module("BP_SUModule_Recycler_C", "/Game/M.A:R3") version = 2')
    assert lua.eval("named()") == 3
    assert lua.eval("calls") == walked + 4


def test_a_kept_module_that_is_gone_is_left_out():
    lua = _guest()
    lua.execute(SETUP)
    assert lua.eval("named()") == 2
    lua.execute("comps[1].owner.gone = true")
    assert lua.eval("named()") == 1


def test_nothing_is_kept_without_a_version():
    lua = _guest()
    lua.execute(SETUP)
    lua.execute("version = nil")
    lua.eval("named()")
    lua.eval("named()")
    assert lua.eval("calls") == 6


def test_an_owner_not_there_yet_is_asked_again_without_a_walk():
    # The list's version does not change when the owner comes. In the first
    # session one such component kept the whole answer from being kept.
    lua = _guest()
    lua.execute(SETUP)
    lua.execute("late = comps[3].owner comps[3].owner = nil")
    assert lua.eval("named()") == 1
    assert lua.eval("calls") == 2
    assert lua.eval("named()") == 1
    assert lua.eval("calls") == 2                   # no walk: only the one without an owner asked
    lua.execute("comps[3].owner = late")
    assert lua.eval("named()") == 2
    assert lua.eval("calls") == 3
    assert lua.eval("named()") == 2
    assert lua.eval("calls") == 3
