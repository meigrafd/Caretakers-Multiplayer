"""props.lua: what the game destroyed in play is told to the others however
many things it was. More than 25 removals in a tick count as the game unloading
its things and are not sent; the host picked up 208 scraps in two seconds, 30
to 49 a tick, and for the guests the scrap lay there still (report
20261221-002611); a crate thrown into the recycler spilled 74 stacks that the
recycler took in, 40 and 64 a tick, and at the guests they hung in the air
(report 20261221-005049). The game's own calls, heard through the DLL, mark
them: an item's Collect, and the save system's "destroyed for good"."""
from conftest import table
from test_loose_match import PROPS

COLLECT = "/Script/Voyage.VoyageItemInterface:Collect"
DESTROYED = "/Script/Voyage.VoyageScatterSubsystem:OnPersistentActorDestroyed"

# The DLL's side: hooks asked for, and the events of a pump.
DLL = '''
selfFns, argFns, argQueue = {}, {}, {}
PropertyTypes = { ObjectProperty = "obj" }
CoopNativeHooks = function() return true end
CoopNativeTrace = function() end
CoopNativeEnded = function() end
CoopNativeFnEvents = function() return 0 end
CoopNativeHookArg = function(addr, id) argFns[#argFns + 1] = { addr, id } return true end
-- lost, then id, object (nil: gone), address, class, path for each; six at most.
CoopNativeArgEvents = function()
    local out, n = { 0 }, 1
    for _ = 1, math.min(6, #argQueue) do
        local e = table.remove(argQueue, 1)
        out[n + 1], out[n + 2], out[n + 3], out[n + 4], out[n + 5] = e[1], e[3], e[2], "BP_DynamicMeshActor_C", "/Game/Map.Map:X"
        n = n + 5
    end
    return table.unpack(out, 1, n)
end
'''
SELF = '''
CoopNativeHookSelf = function(addr, id) selfFns[#selfFns + 1] = { addr, id } return true end
'''

HEAP = '''
local native = require("native")
do
    local fns = {}
    local function fnAt(path, addr)
        local f = { IsValid = function() return true end, GetAddress = function() return addr end }
        function f:ForEachProperty(cb) cb({ IsA = function(_, ty) return ty == "obj" end }) end
        fns[path] = f
    end
    fnAt("%s", 7700)
    fnAt("%s", 7800)
    local real = StaticFindObject
    local function find(path) return fns[path] or real(path) end
    for _, f in ipairs({ native.onCallSelf, native.onCallArg }) do
        for i = 1, 20 do
            local n = debug.getupvalue(f, i)
            if not n then break end
            if n == "rawFind" then debug.setupvalue(f, i, find) end
        end
    end
end
SCATTER = {}
-- n pieces with save ids, removed in one tick. how: "took" (the game called
-- Collect on each, and its save system said destroyed), "destroyed" (the save
-- system alone, as for what the recycler takes in), nil (neither).
function removeHeap(n, how, from)
    for i = 1, n do
        local a, pc = iron(-9223372031000001000 - (from or 0) - i, 50 + i)
        if how then argQueue[#argQueue + 1] = { argFns[1] and argFns[1][2] or 0, a:GetAddress(), SCATTER } end
        if how == "took" then argQueue[#argQueue + 1] = { selfFns[1] and selfFns[1][2] or 0, a:GetAddress() } end
        ends(pc, 0)
    end
end
function tick() native.pump() return gones() end
function said(text) local n = 0 for _, l in ipairs(logs) do if l:find(text, 1, true) then n = n + 1 end end return n end
''' % (COLLECT, DESTROYED)


def _game(game, dll=True, self_hook=True):
    game.run((DLL + (SELF if self_hook else '') if dll else '') + PROPS + HEAP)
    game.run('local L = require("log") L.debugOn = true L.sink = function(_, fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end')
    # The first flush asks for the hooks.
    game.run('tick() sentLines = {}')


def test_both_calls_are_asked_for_once_and_named(game):
    _game(game)
    game.run('tick() clock = clock + 6 tick()')
    assert game.eval('#selfFns') == 1 and game.eval('selfFns[1][1]') == 7700
    assert game.eval('#argFns') == 1 and game.eval('argFns[1][1]') == 7800
    assert game.eval('said("the game\'s pick-ups are heard through the DLL")') == 1
    assert game.eval('said("the game\'s things destroyed for good are heard through the DLL")') == 1
    assert game.eval('said("not heard from the game")') == 0


def test_a_heap_collected_in_one_tick_is_told_piece_by_piece(game):
    _game(game)
    game.run('removeHeap(49, "took")')
    out = table(game.eval('tick()'))
    assert len(out) == 49 and len(set(out)) == 49
    assert game.eval('said("49 removals at once, 49 of them destroyed by the game in play (49 collected): all sent")') == 1


def test_what_the_recycler_takes_in_at_once_is_told(game):
    # No Collect there: the save system's "destroyed" alone.
    _game(game)
    game.run('removeHeap(64, "destroyed")')
    assert len(table(game.eval('tick()'))) == 64
    assert game.eval('said("64 removals at once, 64 of them destroyed by the game in play (0 collected): all sent")') == 1


def test_a_heap_the_game_removes_without_saying_so_is_not_told(game):
    _game(game)
    game.run('removeHeap(49)')
    assert table(game.eval('tick()')) == []
    assert game.eval('said("49 removals at once are not sent (unloading)")') == 1


def test_destroyed_pieces_among_a_mass_unload_are_told_the_rest_not(game):
    _game(game)
    game.run('removeHeap(30) removeHeap(12, "took", 500)')
    out = table(game.eval('tick()'))
    assert len(out) == 12
    assert game.eval('said("42 removals at once: 12 destroyed by the game in play (12 collected) are sent, 30 are not (unloading)")') == 1


def test_a_few_removals_are_told_as_before_marked_or_not(game):
    _game(game)
    game.run('removeHeap(3) removeHeap(2, "took", 500)')
    assert len(table(game.eval('tick()'))) == 5
    assert game.eval('said("removals at once")') == 0


def test_marked_ones_do_not_count_towards_the_unload(game):
    _game(game)
    game.run('removeHeap(40, "destroyed") removeHeap(20, nil, 500)')
    assert len(table(game.eval('tick()'))) == 60


def test_a_mark_nobody_took_is_dropped_and_speaks_for_no_later_piece(game):
    _game(game)
    # A thing destroyed whose removal is not this game's to tell, or a
    # Collect that took a part of a stack: no removal follows.
    game.run('a, pc = iron(-9223372031000002000, 50)')
    game.run('argQueue[1] = { argFns[1][2], a:GetAddress(), SCATTER } argQueue[2] = { selfFns[1][2], a:GetAddress() } tick()')
    game.run('clock = clock + 3 tick()')
    # Later the game removes 30 pieces at once, one of them at that address.
    game.run('removeHeap(29, nil, 700) ends(pc, 0)')
    assert table(game.eval('tick()')) == []


def test_a_mark_is_good_for_a_removal_a_moment_later(game):
    _game(game)
    game.run('a, pc = iron(-9223372031000002000, 50) argQueue[1] = { argFns[1][2], a:GetAddress(), SCATTER } tick()')
    game.run('clock = clock + 1 removeHeap(29, nil, 700) ends(pc, 0)')
    assert table(game.eval('tick()')) == ["gone|-9223372031000002000"]


def test_a_destroyed_told_without_a_thing_speaks_for_nothing(game):
    _game(game)
    # Address 0: the call was given no thing. A piece whose address reads as
    # 0 here must not be taken for marked by it.
    game.run('argQueue[1] = { argFns[1][2], 0, SCATTER } tick()')
    game.run('a, pc = iron(-9223372031000002000, 50) function a:GetAddress() return 0 end')
    game.run('removeHeap(29, nil, 700) ends(pc, 0)')
    assert table(game.eval('tick()')) == []


def test_with_an_older_dll_the_destroyed_is_heard_and_the_rest_said_once(game):
    # The DLL before 0.3.37 has no CoopNativeHookSelf.
    _game(game, self_hook=False)
    game.run('removeHeap(64, "destroyed")')
    assert len(table(game.eval('tick()'))) == 64
    game.run('clock = clock + 6 tick() clock = clock + 6 tick()')
    assert game.eval('said("not heard from the game (no DLL hooks, or an older DLL): pick-ups;")') == 1
    assert game.eval('#argFns') == 1


def test_without_the_dlls_hooks_it_is_as_before_and_said_once(game):
    _game(game, dll=False)
    game.run('removeHeap(49) tick() clock = clock + 6 tick()')
    assert table(game.eval('gones()')) == []
    assert game.eval('said("not heard from the game (no DLL hooks, or an older DLL): pick-ups, things destroyed for good;")') == 1
