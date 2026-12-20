"""native.lua: lookups by path (StaticFindObject with one string) answered
from a DLL handle once found; gone, renamed or never-found objects are asked
of the game as before. Fake CoopNative* and StaticFindObject here."""

SETUP = '''
world, looks = {}, {}
nextH, held = 0, {}
CoopNativeSet = function() return true end
CoopNativeHold = function(addr) nextH = nextH + 1 held[nextH] = addr return nextH end
CoopNativeAlive = function(h) local a = held[h] return a ~= nil and byAddr[a] ~= nil end
CoopNativeObject = function(h, samePath)
    local a = held[h]
    local o = a and byAddr[a]
    if o and samePath and o.renamed then return nil end
    return o
end
CoopNativeDrop = function(h) held[h] = nil end
byAddr = {}
function make(path, addr, name)
    local o = { addr = addr, name = name or 1 }
    function o:IsValid() return byAddr[self.addr] == self end
    function o:GetAddress() return self.addr end
    function o:GetFName() local n = self.name return { GetComparisonIndex = function() return n end } end
    world[path], byAddr[addr] = o, o
    return o
end
function kill(path) local o = world[path] world[path] = nil byAddr[o.addr] = nil end
StaticFindObject = function(a, b, c)
    if b ~= nil or c ~= nil then looks.long = (looks.long or 0) + 1 return "long" end
    looks[a] = (looks[a] or 0) + 1
    return world[a]
end
package.loaded.native = nil
native = require("native")
'''


def test_a_found_object_is_answered_from_its_handle(game):
    game.run(SETUP)
    game.run('a = make("/P.A", 100) r1 = StaticFindObject("/P.A") r2 = StaticFindObject("/P.A") r3 = StaticFindObject("/P.A")')
    assert game.eval('looks["/P.A"]') == 1
    assert game.eval('r1 == a and r2 == a and r3 == a') is True


def test_a_gone_object_is_asked_again_and_a_new_one_found(game):
    game.run(SETUP)
    game.run('make("/P.A", 100) StaticFindObject("/P.A") kill("/P.A") r1 = StaticFindObject("/P.A")')
    assert game.eval('r1') is None
    assert game.eval('looks["/P.A"]') == 2
    game.run('b = make("/P.A", 200) r2 = StaticFindObject("/P.A")')
    assert game.eval('r2 == b') is True


def test_a_renamed_object_is_asked_again(game):
    game.run(SETUP)
    game.run('a = make("/P.A", 100, 7) StaticFindObject("/P.A") a.renamed = true world["/P.A"] = nil r = StaticFindObject("/P.A")')
    assert game.eval('r') is None
    assert game.eval('looks["/P.A"]') == 2


def test_never_found_is_asked_each_time(game):
    game.run(SETUP)
    game.run('StaticFindObject("/P.X") StaticFindObject("/P.X")')
    assert game.eval('looks["/P.X"]') == 2


def test_the_long_form_goes_to_the_game(game):
    game.run(SETUP)
    game.run('r = StaticFindObject(1, 2, "x")')
    assert game.eval('r') == "long" and game.eval('looks.long') == 1


def test_gone_handles_are_let_go_in_a_sweep(game):
    game.run(SETUP)
    game.run('native.SWEEP_EVERY = 3 for i = 1, 3 do make("/P." .. i, i) StaticFindObject("/P." .. i) end')
    game.run('kill("/P.1") kill("/P.2") for i = 4, 6 do make("/P." .. i, i) StaticFindObject("/P." .. i) end')
    assert game.eval('held[1]') is None and game.eval('held[2]') is None
    assert game.eval('held[3]') == 3


def test_slow_lookups_are_reported_by_line(game):
    game.run(SETUP)
    game.run('native.SLOW_MS = -1 StaticFindObject("/P.X") StaticFindObject("/P.X") rep = native.lookupReport() rep2 = native.lookupReport()')
    rep = game.eval('rep')
    assert "2x" in rep and "2 not found" in rep and "2 asked of the game" in rep
    assert ".lua:" in rep or "string" in rep or ":" in rep
    assert game.eval('rep2') is None


def test_reset_lets_all_go(game):
    game.run(SETUP)
    game.run('make("/P.A", 100) StaticFindObject("/P.A") native.reset() StaticFindObject("/P.A")')
    assert game.eval('looks["/P.A"]') == 2


def test_without_the_dll_nothing_is_wrapped(game):
    game.run(SETUP)
    game.run('CoopNativeSet = nil orig = function(p) return p end StaticFindObject = orig package.loaded.native = nil native = require("native")')
    assert game.eval('StaticFindObject == orig') is True
