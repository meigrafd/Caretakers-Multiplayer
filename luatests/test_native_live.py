"""native.all: the live objects of a class kept from the DLL's made/gone
changes (native/src/live.hpp), FindObjects / FindAllOf as the fallback. The
DLL is faked here; the real one is tested in native/test (live.lua)."""

SETUP = '''
function obj(addr)
    return { addr = addr, GetAddress = function(self) return self.addr end, IsValid = function() return true end }
end
world = { obj(1), obj(2) }
finds, allOfs, tracks = 0, 0, 0
FindObjects = function(n, cls, name, req, banned, exact)
    finds = finds + 1
    lastBanned = banned
    local t = {}
    for i, o in ipairs(world) do t[i] = o end
    return t
end
FindAllOf = function(cls) allOfs = allOfs + 1 return { obj(99) } end
EFindName = { FNAME_Find = 0 }
known = { Comp = 102 }
FName = function(s) return { GetComparisonIndex = function() return known[s] or 0 end } end
StaticFindObject = function(path) return obj(5000) end
-- The fake DLL: changes in order, each { kind, value }; mark = their count.
changes, slotsFull, lostOnce = {}, false, false
CoopNativeTrack = function(name, idx, anchor)
    tracks = tracks + 1
    if slotsFull then return nil end
    return 0, #changes
end
CoopNativeEvents = function(slot, mark)
    if lostOnce then lostOnce = false return #changes, true end
    local out = {}
    local upTo = mark
    for m = mark + 1, math.min(#changes, mark + 6) do
        out[#out + 1] = changes[m][1]
        out[#out + 1] = changes[m][2]
        upTo = m
    end
    return upTo, false, table.unpack(out)
end
package.loaded.native = nil
native = require("native")
function addrs(list)
    local t = {}
    for i, o in ipairs(list) do t[i] = o.addr end
    table.sort(t)
    return table.concat(t, ",")
end
'''


def test_the_first_ask_takes_the_world_then_only_changes(game):
    game.run(SETUP)
    assert game.eval('addrs(native.all("Comp", 0x30))') == "1,2"
    assert game.eval('finds') == 1 and game.eval('tracks') == 1
    # Unchanged: no FindObjects again.
    assert game.eval('addrs(native.all("Comp", 0x30))') == "1,2"
    assert game.eval('finds') == 1
    # Made and gone, more than one call's worth.
    game.run('for i = 10, 19 do changes[#changes + 1] = { 1, obj(i) } end')
    game.run('changes[#changes + 1] = { 2, 1 } changes[#changes + 1] = { 2, 15 }')
    assert game.eval('addrs(native.all("Comp", 0x30))') == "2,10,11,12,13,14,16,17,18,19"
    assert game.eval('finds') == 1


def test_a_new_object_already_in_the_list_is_not_doubled(game):
    game.run(SETUP)
    game.run('native.all("Comp", 0x30) changes[1] = { 1, world[1] }')
    assert game.eval('#native.all("Comp", 0x30)') == 2


def test_the_answer_is_a_copy(game):
    game.run(SETUP)
    game.run('a = native.all("Comp", 0x30) a[1] = nil changes[1] = { 1, obj(7) }')
    assert game.eval('#native.all("Comp", 0x30)') == 3


def test_lost_starts_the_class_anew(game):
    game.run(SETUP)
    game.run('native.all("Comp", 0x30) lostOnce = true')
    game.run('world[3] = obj(3)')
    assert game.eval('addrs(native.all("Comp", 0x30))') == "1,2,3"
    assert game.eval('finds') == 2 and game.eval('tracks') == 2


def test_fallbacks(game):
    game.run(SETUP)
    # A class whose name is not known yet: FindObjects with the caller's flags, tried again later.
    game.run('native.all("Later", 0x10)')
    assert game.eval('lastBanned') == 0x10 and game.eval('tracks') == 0
    # FindAllOf callers (no flags) keep FindAllOf.
    assert game.eval('addrs(native.all("Later"))') == "99"
    # All slots taken: FindObjects every time, no new try at a slot.
    game.run('slotsFull = true known.Full = 7 native.all("Full", 0x30) native.all("Full", 0x30)')
    assert game.eval('tracks') == 1 and game.eval('finds') == 3


def test_a_refused_class_is_an_error_line_once(game):
    # The DLL had 32 slots and the mod asked for more: the last classes were
    # walked with FindObjects for good and nothing told of it (2026-12-20).
    game.run(SETUP)
    game.run('lines = {} log = require("log") oldSink = log.sink'
             ' log.sink = function(level, fmt, ...) lines[#lines + 1] = level .. " " .. string.format(fmt, ...) end')
    game.run('native.all("Comp", 0x30)')
    assert game.eval('#lines') == 0
    game.run('slotsFull = true known.Full = 7 native.all("Full", 0x30) native.all("Full", 0x30) f = native.follow("Full")')
    assert game.eval('f == nil') and game.eval('#lines') == 1
    assert game.eval('lines[1]') == ("error native: the DLL does not watch Full (no slot left),"
                                     " its objects are walked or not heard of")
    game.run('known.More = 8 f2 = native.follow("More") f3 = native.follow("More")')
    assert game.eval('f2 == nil and f3 == nil') and game.eval('#lines') == 2
    game.run('log.sink = oldSink')


def test_without_the_dll_it_is_findobjects(game):
    game.run(SETUP)
    game.run('CoopNativeTrack, CoopNativeEvents = nil, nil package.loaded.native = nil native = require("native")')
    game.run('native.all("Comp", 0x30) native.all("Comp", 0x30)')
    assert game.eval('finds') == 2


def test_reset_drops_the_lists(game):
    game.run(SETUP)
    game.run('native.all("Comp", 0x30) native.reset() native.all("Comp", 0x30)')
    assert game.eval('finds') == 2 and game.eval('tracks') == 2


def test_the_version_changes_only_when_the_class_does(game):
    game.run(SETUP)
    game.run('_, v1 = native.all("Comp", 0x30) _, v2 = native.all("Comp", 0x30)')
    assert game.eval('v1 ~= nil and v1 == v2')
    game.run('changes[#changes + 1] = { 1, obj(10) } _, v3 = native.all("Comp", 0x30)')
    assert game.eval('v3 ~= v1')
    game.run('changes[#changes + 1] = { 2, 10 } _, v4 = native.all("Comp", 0x30)')
    assert game.eval('v4 ~= v3 and v4 ~= v1')
    # Lost changes: the list is started anew, as another version.
    game.run('lostOnce = true _, v5 = native.all("Comp", 0x30)')
    assert game.eval('v5 ~= v4')
    # Without a list there is no version.
    game.run('slotsFull = true _, v6 = native.all("Other", 0x30)')
    assert game.eval('v6 == nil')
