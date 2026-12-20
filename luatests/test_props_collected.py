"""props.lua: what this player collected is told to the others however many
pieces it was. More than 25 removals in a tick count as the game unloading its
things and are not sent; the host picked up 208 scraps in two seconds, 30 to 49
a tick, and for the guests the scrap lay there still (report 20261221-002611).
The game's Collect call on each piece, heard through the DLL, marks them."""
from conftest import table
from test_loose_match import PROPS

DLL = '''
selfFns, argQueue = {}, {}
CoopNativeHooks = function() return true end
CoopNativeTrace = function() end
CoopNativeHookSelf = function(addr, id) selfFns[#selfFns + 1] = { addr, id } return true end
CoopNativeEnded = function() end
CoopNativeFnEvents = function() return 0 end
-- lost, then id, object (nil: gone), address, class, path for each; six at most.
CoopNativeArgEvents = function()
    local out, n = { 0 }, 1
    for _ = 1, math.min(6, #argQueue) do
        local e = table.remove(argQueue, 1)
        out[n + 1], out[n + 2], out[n + 3], out[n + 4], out[n + 5] = e[1], nil, e[2], "BP_DynamicMeshActor_C", "/Game/Map.Map:X"
        n = n + 5
    end
    return table.unpack(out, 1, n)
end
'''

HEAP = '''
local native = require("native")
COLLECT_FN = { IsValid = function() return true end, GetAddress = function() return 7700 end }
do
    local real = StaticFindObject
    StaticFindObject = function(path)
        if path == "/Script/Voyage.VoyageItemInterface:Collect" then return COLLECT_FN end
        return real(path)
    end
    for i = 1, 10 do
        local n, v = debug.getupvalue(native.onCallSelf, i)
        if not n then break end
        if n == "rawFind" then debug.setupvalue(native.onCallSelf, i, StaticFindObject) end
    end
end
heap = {}
-- n pieces of scrap with save ids, removed in one tick; collected: the game
-- called Collect on each (told by the DLL at the next pump).
function removeHeap(n, collected, from)
    for i = 1, n do
        local a, pc = iron(-9223372031000001000 - (from or 0) - i, 50 + i)
        heap[#heap + 1] = a
        if collected then argQueue[#argQueue + 1] = { selfFns[1] and selfFns[1][2] or 0, a:GetAddress() } end
        ends(pc, 0)
    end
end
function tick() native.pump() return gones() end
function said(text) local n = 0 for _, l in ipairs(logs) do if l:find(text, 1, true) then n = n + 1 end end return n end
'''


def _game(game, dll=True):
    game.run((DLL if dll else '') + PROPS + HEAP)
    game.run('local L = require("log") L.debugOn = true L.sink = function(_, fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end')
    # The first flush asks for the hook.
    game.run('tick() sentLines = {}')


def test_the_hook_is_asked_for_once_and_named(game):
    _game(game)
    game.run('tick() tick()')
    assert game.eval('#selfFns') == 1 and game.eval('selfFns[1][1]') == 7700
    assert game.eval('said("pick-ups are heard through the DLL")') == 1


def test_a_heap_collected_in_one_tick_is_told_piece_by_piece(game):
    _game(game)
    game.run('removeHeap(49, true)')
    out = table(game.eval('tick()'))
    assert len(out) == 49 and len(set(out)) == 49
    assert game.eval('said("49 removals at once, 49 of them collected by this player: all sent")') == 1


def test_a_heap_the_game_removes_by_itself_is_not_told(game):
    _game(game)
    game.run('removeHeap(49, false)')
    assert table(game.eval('tick()')) == []
    assert game.eval('said("49 removals at once are not sent (unloading)")') == 1


def test_collected_pieces_among_a_mass_unload_are_told_the_rest_not(game):
    _game(game)
    game.run('removeHeap(30, false) removeHeap(12, true, 500)')
    out = table(game.eval('tick()'))
    assert len(out) == 12
    assert game.eval('said("42 removals at once: 12 collected by this player are sent, 30 are not (unloading)")') == 1


def test_a_few_removals_are_told_as_before_collected_or_not(game):
    _game(game)
    game.run('removeHeap(3, false) removeHeap(2, true, 500)')
    assert len(table(game.eval('tick()'))) == 5
    assert game.eval('said("removals at once")') == 0


def test_collected_ones_do_not_count_towards_the_unload(game):
    _game(game)
    game.run('removeHeap(40, true) removeHeap(20, false, 500)')
    assert len(table(game.eval('tick()'))) == 60


def test_a_mark_nobody_took_is_dropped_and_speaks_for_no_later_piece(game):
    _game(game)
    # Collect took a part of a stack and left the piece: no removal follows.
    game.run('a, pc = iron(-9223372031000002000, 50) argQueue[1] = { selfFns[1][2], a:GetAddress() } tick()')
    game.run('clock = clock + 3 tick()')
    # Later the game removes 30 pieces at once, one of them at that address.
    game.run('removeHeap(29, false, 700) ends(pc, 0)')
    assert table(game.eval('tick()')) == []


def test_a_mark_is_good_for_a_removal_a_moment_later(game):
    _game(game)
    game.run('a, pc = iron(-9223372031000002000, 50) argQueue[1] = { selfFns[1][2], a:GetAddress() } tick()')
    game.run('clock = clock + 1 removeHeap(29, false, 700) ends(pc, 0)')
    assert table(game.eval('tick()')) == ["gone|-9223372031000002000"]


def test_without_the_dlls_hook_it_is_as_before_and_said_once(game):
    _game(game, dll=False)
    game.run('removeHeap(49, false) tick() clock = clock + 6 tick()')
    assert table(game.eval('gones()')) == []
    assert game.eval('said("pick-ups are not heard")') == 1
