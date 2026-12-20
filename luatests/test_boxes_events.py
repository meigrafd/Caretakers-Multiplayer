"""boxes.lua: a container's own events (contents changed, lid moved), heard
through the DLL, have it looked at in that tick; the poll stays for what has
no event."""
import pytest

lupa = pytest.importorskip("lupa.lua54")

from conftest import SCRIPTS
from test_boxes_rebase import FAKES, X, Y, BOX_ID

HOOKS = r'''
hooked, order = {}, {}
local n = require("native")
n.hooks = function() return DLL end
n.onCall = function(path, fn)
    local name = path:match(":(.+)$")
    hooked[name] = (hooked[name] or 0) + 1
    order[#order + 1] = fn
    return true
end
local find = StaticFindObject
StaticFindObject = function(path)
    if path:find(":", 1, true) and path:find("/Containers/", 1, true) then
        return { IsValid = function() return true end, GetAddress = function() return path end }
    end
    return find(path)
end
function sent(kind)
    local c = 0
    for _, m in ipairs(outbox) do if m.kind == kind then c = c + 1 end end
    return c
end
function event(i, o) order[i](o or owner) end
'''


def _game(slot=1, dll=True):
    lua = lupa.LuaRuntime(unpack_returned_tuples=True)
    path = str(SCRIPTS).replace("\\", "/")
    lua.execute(f'package.path = "{path}/?.lua;" .. package.path')
    g = lua.globals()
    g.ME, g.X, g.Y, g.BOX_ID, g.BOXCAP, g.DLL = slot, X, Y, BOX_ID, None, dll
    lua.execute(FAKES)
    lua.execute(HOOKS)
    lua.execute(f'box.c["{X}"] = 3 tick() tick()')      # scanned and seen once by the poll
    return lua


def test_every_event_is_hooked_once(tmp_path):
    lua = _game()
    assert lua.eval('hooked["Inventory Changed"]') == 1
    assert lua.eval('hooked["PlayerInteraction"]') == 2      # both container families
    assert lua.eval('hooked["PlayerInteractionRelease"]') == 2
    assert lua.eval('#order') == 6
    lua.execute('for i = 1, 30 do tick() end boxes.reset() for i = 1, 30 do tick() end')
    assert lua.eval('#order') == 6                           # the next world: the same functions


def test_without_the_dll_nothing_is_hooked_and_the_poll_goes_on():
    lua = _game(dll=False)
    assert lua.eval('#order') == 0
    lua.execute(f'outbox = {{}} box.c["{X}"] = 2 tick()')
    assert lua.eval('sent("boxs")') == 1


def test_a_change_is_sent_in_the_tick_of_its_event_and_once():
    lua = _game()
    # The clock stands: no poll is due.
    lua.execute(f'outbox = {{}} box.c["{X}"] = 2 boxes.tick()')
    assert lua.eval('sent("boxs")') == 0
    lua.execute('event(1)')
    assert lua.eval('sent("boxs")') == 1
    lua.execute('event(1) tick() tick()')                    # the poll finds nothing new
    assert lua.eval('sent("boxs")') == 1


def test_the_lid_is_sent_with_its_event():
    lua = _game()
    lua.execute('outbox = {} owner.IsClosed = false event(2)')
    assert lua.eval('sent("boxlid")') == 1
    lua.execute('tick() tick()')
    assert lua.eval('sent("boxlid")') == 1


def test_an_event_of_something_not_watched_does_nothing():
    lua = _game()
    lua.execute('''
        outbox = {}
        other = { IsValid = function() return true end, GetAddress = function() return "elsewhere" end }
        event(1, other)
        -- Another object at this container's address (freed, address used again).
        again = { IsValid = function() return true end, GetAddress = function() return BOX_ID end }
        function box:GetOwner() return { IsValid = function() return true end, GetAddress = function() return "new" end,
            K2_GetActorLocation = function() return { X = 0, Y = 0, Z = 0 } end } end
        box.c[X] = 1
        event(1, again)
    ''')
    assert lua.eval('#outbox') == 0


def test_a_container_out_of_range_waits_for_the_poll():
    lua = _game()
    lua.execute(f'outbox = {{}} pawn.K2_GetActorLocation = function() return {{ X = 5000, Y = 0, Z = 0 }} end box.c["{X}"] = 1 event(1)')
    assert lua.eval('#outbox') == 0
