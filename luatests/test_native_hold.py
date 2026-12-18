"""native.hold/held/unhold: game objects kept across ticks through the DLL's weak pointers."""

STUB = '''
held, byAddr, nextH, dropped = {}, {}, 0, {}
CoopNativeHold = function(addr) nextH = nextH + 1 held[nextH] = addr return nextH end
CoopNativeAlive = function(h) local a = held[h] return a ~= nil and byAddr[a] ~= nil end
CoopNativeDrop = function(h) dropped[#dropped + 1] = h held[h] = nil end
function obj(addr)
    local o = { addr = addr }
    function o:IsValid() if not byAddr[self.addr] then error("read a freed object") end return true end
    function o:GetAddress() return self.addr end
    byAddr[addr] = o
    return o
end
package.loaded.native = nil
native = require("native")
'''


def test_a_held_object_is_handed_out_while_it_lives(game):
    game.run(STUB)
    game.run('a = obj(100) k = native.hold(a)')
    assert game.eval('native.held(k) == a') is True


def test_a_freed_object_answers_nil_without_being_touched(game):
    game.run(STUB)
    game.run('a = obj(100) k = native.hold(a) byAddr[100] = nil')   # freed: IsValid would raise
    assert game.eval('native.held(k) == nil') is True
    assert game.eval('#dropped') == 1
    assert game.eval('native.held(k) == nil') is True
    assert game.eval('#dropped') == 1


def test_an_address_used_again_by_another_object_is_gone(game):
    game.run(STUB)
    game.run('a = obj(100) k = native.hold(a) held[1] = nil b = obj(100)')   # DLL: serial differs
    assert game.eval('native.held(k) == nil') is True


def test_nothing_is_held_of_an_object_not_there(game):
    game.run(STUB)
    assert game.eval('native.hold(nil) == nil') is True
    game.run('b = obj(200) byAddr[200] = nil')
    assert game.eval('native.hold(b) == nil') is True


def test_unhold_lets_the_handle_go(game):
    game.run(STUB)
    game.run('a = obj(100) k = native.hold(a) native.unhold(k)')
    assert game.eval('#dropped') == 1
    assert game.eval('native.held(k) == nil') is True


def test_a_held_map_reads_and_walks_only_the_live_ones(game):
    game.run(STUB)
    game.run('m = native.heldMap() a = obj(100) b = obj(200) m.x = a m.y = b byAddr[200] = nil')
    assert game.eval('m.x == a and m.y == nil') is True
    game.run('n = 0 for k, v in pairs(m) do n = n + 1 assert(v == a) end')
    assert game.eval('n') == 1
    game.run('m.x = nil')
    assert game.eval('m.x == nil and next(dropped) ~= nil') is True
