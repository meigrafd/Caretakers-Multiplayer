"""nullguard.lua: GetFName, GetClass and GetSuperStruct on UE4SS's wrapper
around nothing raise a Lua error instead of reading address 0x18."""

WORLD = '''
crashes, calls = 0, 0
local function kind()
    local t = { IsValid = function(o) return o.addr ~= 0 end, GetAddress = function(o) return o.addr end }
    for _, n in ipairs({ "GetFName", "GetClass", "GetSuperStruct" }) do
        t[n] = function(o) calls = calls + 1 if o.addr == 0 then crashes = crashes + 1 end return n end
    end
    return t
end
object, class, actor, world = kind(), kind(), kind(), kind()
function new(t, addr) return setmetatable({ addr = addr }, { __index = t }) end
local at = {
    ["/Script/CoreUObject.Default__Object"] = new(object, 1), ["/Script/CoreUObject.Object"] = new(class, 2),
    ["/Script/Engine.Default__Actor"] = new(actor, 3), ["/Script/Engine.Default__World"] = new(world, 4),
}
StaticFindObject = function(p) return at[p] or new(object, 0) end
functions = function(o) return getmetatable(o).__index end
debug.getuservalue = function(o, n) if n == 3 then return functions(o) end end
package.loaded.nullguard = nil
guard = require("nullguard")
'''


def test_nothing_is_never_asked(game):
    game.run(WORLD)
    assert game.eval('guard.arm()') is True
    for t in ("object", "class", "actor", "world"):
        for n in ("GetFName", "GetClass", "GetSuperStruct"):
            assert game.eval(f'(pcall(function() return new({t}, 0):{n}() end))') is False
    assert game.eval('crashes') == 0


def test_an_object_that_is_there_answers_as_before(game):
    game.run(WORLD)
    game.run('guard.arm() guard.arm()')
    assert game.eval('new(actor, 9):GetFName()') == "GetFName"
    assert game.eval('calls') == 1


def test_another_ue4ss_is_left_alone(game):
    game.run(WORLD)
    game.run('debug.getuservalue = function() return nil end before = object.GetFName')
    assert game.eval('guard.arm()') is False
    assert game.eval('object.GetFName == before') is True
    assert game.eval('guard.done') is True
