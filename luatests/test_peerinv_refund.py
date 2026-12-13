"""peerinv.lua: what is put into another player's backpack box and finds no
room in that player's backpack comes back to the giver as pinvr (audit #28).

Each player is its own Lua state with the real peerinv.lua and boxes.lua and
a fake backpack; the lines between them go through a router here. The giver's
game has already taken the items out of its own backpack (the box took them),
so what the owner could not take must come back, or it is gone everywhere.
"""
import pytest

lupa = pytest.importorskip("lupa.lua54")

from conftest import SCRIPTS

STEEL = "/Game/Items/DA_Steel.DA_Steel"
IRON = "/Game/Items/DA_Iron.DA_Iron"
SUIT = "/Game/Items/DA_Suit.DA_Suit"

FAKES = r'''
clock = 100
logs = {}
function item(path)
    local o = { path = path }
    function o:IsValid() return true end
    function o:GetFullName() return "VoyageItemDefinition " .. path end
    return o
end
items = {}
for _, p in ipairs({ STEEL, IRON, SUIT }) do items[p] = item(p) end

-- A backpack: counts per item path, at most cap items in all. worn: items the
-- game puts on at once (taken, the count does not rise). report: "exact",
-- "less" (says it added less than it did), "nil" (says nothing).
function inventory(path, cap)
    local inv = { c = {}, cap = cap or 1000, path = path, worn = {}, report = "exact", calls = 0 }
    function inv:IsValid() return true end
    function inv:GetFullName() return "VoyageBaseInventoryComponent " .. self.path end
    function inv:GetAddress() return self.path end
    function inv:GetAllItems()
        local out, keys = {}, {}
        for p, n in pairs(self.c) do if n > 0 then keys[#keys + 1] = p end end
        table.sort(keys)
        for _, p in ipairs(keys) do out[#out + 1] = items[p] end
        return out
    end
    function inv:GetNumItems(it) return self.c[it.path] or 0 end
    function inv:GetTotalNumItems()
        local n = 0
        for _, v in pairs(self.c) do n = n + v end
        return n
    end
    function inv:GetNumOccupiedSlots()
        local n = 0
        for _, v in pairs(self.c) do if v > 0 then n = n + 1 end end
        return n
    end
    function inv:AddItems(t)
        self.calls = self.calls + 1
        local added = 0
        for it, n in pairs(t) do
            if self.worn[it.path] then
                self.wornCount = (self.wornCount or 0) + n
                added = added + n
            else
                local room = math.max(0, self.cap - self:GetTotalNumItems())
                local k = math.min(n, room)
                self.c[it.path] = (self.c[it.path] or 0) + k
                added = added + k
            end
        end
        if self.report == "nil" then return nil end
        if self.report == "less" then return math.max(0, added - 1) end
        return added
    end
    function inv:RemoveItem(it, n)
        local have = self.c[it.path] or 0
        local k = math.min(have, n)
        self.c[it.path] = have - k
        return k
    end
    inv.Items = { ForEach = function() end }
    return inv
end

backpackInv = inventory("Backpack", CAP)
HAS_BACKPACK = true

StaticFindObject = function(path)
    if items[path] then return items[path] end
    return nil
end
LoadAsset = function() end
FindObjects = function() return {} end
FindAllOf = function() return nil end

pc = {}
function pc:GetInventoryComponent(i) if i == 1 and HAS_BACKPACK then return backpackInv end end

outbox = {}
local function out(dest, kind, ...)
    local m = { dest = dest, kind = kind }
    for i = 1, select("#", ...) do m[#m + 1] = tostring(select(i, ...)) end
    outbox[#outbox + 1] = m
    return true
end
net = { HOST = 1, me = ME }
function net.send(kind, ...) return out("all", kind, ...) end
function net.sendHost(kind, ...) if ME == 1 then return true end return out(1, kind, ...) end
function net.sendTo(slot, kind, ...) if slot == ME then return true end return out(tonumber(slot), kind, ...) end

PRESENT = {}
peers = {
    find = function(id) return PRESENT[id] end,
    onLeave = function() end,
    each = function() end,
    count = function() local n = 0 for _ in pairs(PRESENT) do n = n + 1 end return n end,
    name = function(id) return "P" .. id end,
}
local function logf(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end
boxes = require("boxes")
boxes.init(net, logf, function() return pc end, function() return clock end,
    { findById = function() return nil end, wire = function(id) return id end, parkIfUnsure = function() return false end },
    ME == 1)
peerinv = require("peerinv")
peerinv.peers = peers
peerinv.init(net, logf, function() return pc end, function() return clock end, boxes, function() end)
'''


class Player:
    def __init__(self, slot, backpack=None, cap=1000, others=range(1, 9)):
        self.slot = slot
        self.lua = lupa.LuaRuntime(unpack_returned_tuples=True)
        path = str(SCRIPTS).replace("\\", "/")
        self.lua.execute(f'package.path = "{path}/?.lua;" .. package.path')
        g = self.lua.globals()
        g.ME, g.STEEL, g.IRON, g.SUIT, g.CAP = slot, STEEL, IRON, SUIT, cap
        self.lua.execute(FAKES)
        for s in others:
            if s != slot:
                self.lua.execute(f'PRESENT[{s}] = true')
        for p, n in (backpack or {}).items():
            self.set(p, n)

    def set(self, p, n):
        self.lua.execute(f'backpackInv.c["{p}"] = {n}')

    def count(self, p):
        return int(self.lua.eval(f'backpackInv.c["{p}"] or 0'))

    def run(self, src):
        return self.lua.execute(src)

    def eval(self, src):
        return self.lua.eval(src)

    def take_out(self):
        """The lines this player sent, as (dest, kind, fields), and clears them."""
        out = []
        n = int(self.lua.eval('#outbox'))
        for i in range(1, n + 1):
            m = self.lua.eval(f'outbox[{i}]')
            fields, j = [], 1
            while m[j] is not None:
                fields.append(m[j])
                j += 1
            out.append((m.dest, m.kind, fields))
        self.lua.execute('outbox = {}')
        return out

    def handle(self, kind, fields, sender):
        lua_fields = ", ".join('"%s"' % f.replace('"', '\\"') for f in fields)
        return self.lua.eval(f'peerinv.handle({{ "{kind}", "0", {lua_fields}, from = {sender} }})')


def deliver(players, sender):
    """Every line `sender` sent goes to its destination(s); returns them."""
    lines = players[sender].take_out()
    for dest, kind, fields in lines:
        targets = [s for s in players if s != sender] if dest == "all" else [int(dest)]
        for t in targets:
            if t in players:
                players[t].handle(kind, fields, sender)
    return lines


def put_in(players, giver, owner, d):
    """giver puts the items of d into its box of owner's backpack: they leave
    its own backpack (the box took them) and a pinvd goes to the owner."""
    g = players[giver]
    for p, n in d.items():
        g.set(p, g.count(p) - n)
    enc = ";".join("%s=%d" % (p, n) for p, n in sorted(d.items()))
    players[owner].handle("pinvd", [enc, "", str(owner)], giver)


def refunds(lines):
    return [(int(dest), fields[0]) for dest, kind, fields in lines if kind == "pinvr"]


def test_a_full_backpack_sends_back_what_found_no_room():
    a = Player(2, {STEEL: 30})
    b = Player(3, {IRON: 90}, cap=100)
    players = {2: a, 3: b}
    put_in(players, 2, 3, {STEEL: 30})
    lines = deliver(players, 3)
    assert refunds(lines) == [(2, "%s=20" % STEEL)]
    assert b.count(STEEL) == 10
    assert a.count(STEEL) == 20           # came back
    assert a.count(STEEL) + b.count(STEEL) == 30


def test_equipment_put_on_at_once_is_not_sent_back():
    a = Player(2, {SUIT: 1})
    b = Player(3)
    b.run(f'backpackInv.worn["{SUIT}"] = true')
    put_in({2: a, 3: b}, 2, 3, {SUIT: 1})
    assert refunds(b.take_out()) == []
    assert b.eval('backpackInv.wornCount') == 1


def test_additems_saying_less_than_it_added_sends_nothing_back():
    a = Player(2, {STEEL: 5})
    b = Player(3)
    b.run('backpackInv.report = "less"')
    put_in({2: a, 3: b}, 2, 3, {STEEL: 5})
    assert refunds(b.take_out()) == []
    assert b.count(STEEL) == 5


def test_additems_saying_nothing_sends_nothing_back():
    a = Player(2, {STEEL: 30})
    b = Player(3, {IRON: 100}, cap=100)
    b.run('backpackInv.report = "nil"')
    put_in({2: a, 3: b}, 2, 3, {STEEL: 30})
    assert refunds(b.take_out()) == []


def test_removals_go_back_as_before():
    a = Player(2, {STEEL: 0})
    b = Player(3, {STEEL: 1})
    players = {2: a, 3: b}
    # A took 2 out of its box of B; B had only 1 left.
    a.set(STEEL, 2)
    b.handle("pinvd", ["%s=-2" % STEEL, "", "3"], 2)
    lines = deliver(players, 3)
    assert refunds(lines) == [(2, "%s=-1" % STEEL)]
    assert a.count(STEEL) == 1 and b.count(STEEL) == 0


def test_an_owner_without_a_backpack_sends_nothing():
    a = Player(2, {STEEL: 30})
    b = Player(3)
    b.run('HAS_BACKPACK = false')
    put_in({2: a, 3: b}, 2, 3, {STEEL: 30})
    assert refunds(b.take_out()) == []


def test_a_giver_without_a_backpack_logs_the_lost_refund():
    a = Player(2)
    a.run('HAS_BACKPACK = false')
    a.handle("pinvr", ["%s=20" % STEEL, "2"], 3)
    logs = list(a.eval('logs').values())
    assert any("no backpack here" in s for s in logs), logs


def test_a_full_giver_backpack_only_logs():
    a = Player(2, {IRON: 10}, cap=10)
    a.handle("pinvr", ["%s=5" % STEEL, "2"], 3)
    assert a.count(STEEL) == 0
    logs = list(a.eval('logs').values())
    assert any("did not work" in s for s in logs), logs


def test_a_pinvd_from_a_player_who_left_gets_no_refund():
    a = Player(2, {STEEL: 30})
    b = Player(3, {IRON: 100}, cap=100)
    b.run('PRESENT[2] = nil')
    put_in({2: a, 3: b}, 2, 3, {STEEL: 30})
    assert refunds(b.take_out()) == []


def test_eight_players_each_get_their_own_rest():
    host = Player(1, {IRON: 85}, cap=100)
    givers = {s: Player(s, {STEEL: 5}) for s in range(2, 9)}
    players = {1: host, **givers}
    for s in range(2, 9):
        put_in(players, s, 1, {STEEL: 5})
    lines = deliver(players, 1)
    back = refunds(lines)
    # 15 fit: the first three givers' all, the rest go back to each sender.
    assert back == [(s, "%s=5" % STEEL) for s in range(5, 9)]
    assert host.count(STEEL) == 15
    assert sum(g.count(STEEL) for g in givers.values()) + host.count(STEEL) == 35
