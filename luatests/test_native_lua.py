"""native.lua: the per-frame setters through the DLL (objects.hpp), with the
Lua call as the fallback. Fake CoopNative* functions here; the DLL itself is
tested in native/test (objects.lua)."""

SETUP = '''
calls = {}
alive = {}
nextH = 0
CoopNativeHold = function(addr) nextH = nextH + 1 alive[nextH] = addr return nextH end
CoopNativeAlive = function(h) return alive[h] ~= nil end
CoopNativeDrop = function(h) alive[h] = nil end
CoopNativeSet = function(h, setter, ...)
    if not alive[h] then return nil end
    if setter == 4 and refuseRot then return false end
    calls[#calls + 1] = { h = h, setter = setter, args = { ... } }
    return true
end
function obj(addr)
    return { addr = addr, valid = true,
        GetAddress = function(self) return self.addr end,
        IsValid = function(self) return self.valid end }
end
package.loaded.native = nil
native = require("native")
'''


def test_set_goes_through_the_dll_with_one_handle(game):
    game.run(SETUP)
    game.run('a = obj(100) r1 = native.set(a, "actor", 1, 2, 3, 4, 5, 6, true) r2 = native.set(a, "actor", 1, 2, 3, 4, 5, 6, true)')
    assert game.eval('r1') is True and game.eval('r2') is True
    assert game.eval('nextH') == 1
    assert game.eval('calls[1].setter') == 1 and game.eval('calls[1].args[9]') is None
    assert game.eval('calls[1].args[7]') is True


def test_the_setter_names(game):
    game.run(SETUP)
    game.run('a = obj(100) native.set(a, "relative", 0,0,0,0,0,0) native.set(a, "world", 0,0,0,0,0,0) native.set(a, "relativeRotation", 0,0,0,0,0,0)')
    assert [game.eval(f'calls[{i}].setter') for i in (1, 2, 3)] == [2, 3, 4]
    assert game.eval('calls[1].args[7]') is False


def test_without_the_dll_the_caller_does_it(game):
    game.run(SETUP)
    game.run('CoopNativeSet = nil package.loaded.native = nil native = require("native")')
    assert game.eval('native.set(obj(100), "actor", 0,0,0,0,0,0, true)') is False


def test_a_refused_setter_falls_back(game):
    game.run(SETUP)
    game.run('refuseRot = true')
    assert game.eval('native.set(obj(100), "relativeRotation", 0,0,0,0,0,0, true)') is False


def test_an_invalid_object_gets_no_handle(game):
    game.run(SETUP)
    game.run('a = obj(100) a.valid = false')
    assert game.eval('native.set(a, "actor", 0,0,0,0,0,0, true)') is False
    assert game.eval('nextH') == 0


def test_a_gone_object_lets_its_handle_go_and_a_new_one_at_the_address_gets_a_new(game):
    game.run(SETUP)
    game.run('a = obj(100) native.set(a, "actor", 0,0,0,0,0,0, true) alive[1] = nil')
    assert game.eval('native.set(a, "actor", 0,0,0,0,0,0, true)') is None    # gone: not to be touched from Lua either
    game.run('b = obj(100)')
    assert game.eval('native.set(b, "actor", 0,0,0,0,0,0, true)') is True
    assert game.eval('nextH') == 2


def test_gone_handles_are_swept(game):
    game.run(SETUP)
    game.run('''
        native.SWEEP_EVERY = 3
        native.set(obj(1), "actor", 0,0,0,0,0,0) native.set(obj(2), "actor", 0,0,0,0,0,0)
        alive[1], alive[2] = nil, nil
        dropped = 0
        local d = CoopNativeDrop
        CoopNativeDrop = function(h) dropped = dropped + 1 d(h) end
        native.set(obj(3), "actor", 0,0,0,0,0,0)
    ''')
    assert game.eval('dropped') == 2


def test_first_uses_the_dll_or_falls_back(game):
    game.run(SETUP)
    game.run('CoopNativeFirst = function(n) return "kept " .. n end')
    assert game.eval('native.first("X")') == "kept X"
    game.run('CoopNativeFirst = nil FindFirstOf = function(n) return obj(5) end')
    assert game.eval('native.first("X").addr') == 5
