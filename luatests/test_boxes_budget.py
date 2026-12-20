"""boxes.lua: a poll looks at the containers for at most PB.BUDGET ms and goes
on in the next tick where it stopped. A guest joining at a place full of
containers spent up to 440 ms a tick in this module for half a minute
(report 20261212-210107); every container still gets looked at."""
import pytest

lupa = pytest.importorskip("lupa.lua54")

from conftest import SCRIPTS
from test_boxes_rebase import FAKES, X, Y, BOX_ID

N = 40

# N containers, each its own inventory and owner; os.clock goes on 1 ms with
# every call, so the budget runs out after a few containers.
MANY = r'''
many = {}
for i = 1, N do
    local path = string.format("/Game/Maps/Ship.Ship:PersistentLevel.BP_Inventory_Box_C_UAID_%04d", i)
    local inv = inventory(path .. ".Inventory")
    local o = { IsClosed = true, InitialLootSpawned = true }
    function o:IsValid() return true end
    function o:GetFullName() return "BP_Inventory_Box_C " .. path end
    function o:GetAddress() return path end
    function o:GetComponentByClass() return inv end
    function o:K2_GetActorLocation() return { X = 0, Y = 0, Z = 0 } end
    function o:GetClass()
        return { GetFName = function() return { ToString = function() return "BP_Inventory_Box_C" end } end }
    end
    function inv:GetOwner() return o end
    many[#many + 1] = inv
end
FindObjects = function() return many end
StaticFindObject = function(path)
    for _, inv in ipairs(many) do if inv.path == path then return inv end end
    return { IsValid = function() return false end }
end
local ms = 0
os.clock = function() ms = ms + 1 return ms / 1000 end
function asked()
    local seen, n = {}, 0
    for _, m in ipairs(outbox) do
        if m.kind == "boxq" and not seen[m[1]] then seen[m[1]] = true n = n + 1 end
    end
    return n
end
'''


def _guest():
    lua = lupa.LuaRuntime(unpack_returned_tuples=True)
    path = str(SCRIPTS).replace("\\", "/")
    lua.execute(f'package.path = "{path}/?.lua;" .. package.path')
    g = lua.globals()
    g.ME, g.X, g.Y, g.BOX_ID, g.BOXCAP, g.N = 2, X, Y, BOX_ID, None, N
    lua.execute(FAKES)
    lua.execute(MANY)
    return lua


def test_one_tick_stays_within_the_budget_and_the_rest_follows():
    lua = _guest()
    lua.execute("tick()")
    first = lua.eval("asked()")
    assert 0 < first < N
    for _ in range(N):
        lua.execute("tick()")
    assert lua.eval("asked()") == N


def test_a_cut_short_pass_goes_on_in_the_next_tick_not_a_poll_later():
    lua = _guest()
    lua.execute("tick()")
    first = lua.eval("asked()")
    # The clock stands: still inside POLL_EVERY, the pass goes on anyway.
    lua.execute("boxes.tick()")
    assert lua.eval("asked()") > first


def test_the_poll_keeps_the_inventory_the_scan_found():
    lua = _guest()
    lua.execute('''
        finds = 0
        local find = StaticFindObject
        StaticFindObject = function(path) finds = finds + 1 return find(path) end
        -- The inventory the scan found, still valid: kept, not looked up.
        cand = boxes.candEntry({ path = many[1].path, id = 1, inv = many[1] })
        assert(boxes.invOf(cand) == many[1] and finds == 0)
        -- Gone: looked up once by its path, and the result kept.
        local g = { on = true } function g:IsValid() return self.on end
        cand = boxes.candEntry({ path = many[1].path, id = 1, inv = g }) g.on = false
        assert(boxes.invOf(cand) == many[1] and finds == 1 and cand.inv == many[1])
    ''')
