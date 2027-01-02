"""boxes.lua with several players at one container (needle idea 5).

Each player is its own Lua state with boxes.lua, a fake container (the same
placed box in every game) and a fake backpack; the lines between them go
through a router here that the test lets through when it wants, in order per
sender and receiver (events are reliable and ordered). What must hold: the
items in the host's box plus every player's backpack stay the same, whatever
order the lines come in, and a guest's box never shows an item it has taken.
"""
import pathlib

import pytest

lupa = pytest.importorskip("lupa.lua54")

from conftest import SCRIPTS

BOX_ID = "/Game/Maps/Ship.Ship:PersistentLevel.BP_Inventory_Box_C_UAID_0001"
X = "/Game/Items/DA_Iron.DA_Iron"
Y = "/Game/Items/DA_Copper.DA_Copper"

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
for _, p in ipairs({ X, Y }) do items[p] = item(p) end

-- An inventory: counts per item path, at most cap items in all.
function inventory(path, cap)
    local inv = { c = {}, cap = cap or 1000, path = path }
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
        local added = 0
        for it, n in pairs(t) do
            local room = self.cap - self:GetTotalNumItems()
            local k = math.min(n, room)
            self.c[it.path] = (self.c[it.path] or 0) + k
            added = added + k
        end
        return added
    end
    function inv:RemoveItem(it, n)
        local have = self.c[it.path] or 0
        local k = math.min(have, n)
        self.c[it.path] = have - k
        return k
    end
    return inv
end

box = inventory(BOX_ID .. ".Inventory", BOXCAP)
backpackInv = inventory("Backpack")
owner = { IsClosed = true, InitialLootSpawned = true }
function owner:IsValid() return true end
function owner:GetFullName() return "BP_Inventory_Box_C " .. BOX_ID end
function owner:GetAddress() return BOX_ID end
function owner:GetComponentByClass() return box end
function owner:K2_GetActorLocation() return { X = 0, Y = 0, Z = 0 } end
function owner:GetClass()
    return { GetFName = function() return { ToString = function() return "BP_Inventory_Box_C" end } end }
end
function box:GetOwner() return owner end

StaticFindObject = function(path)
    if items[path] then return items[path] end
    if path == box.path then return box end
    return { IsValid = function() return true end }
end
LoadAsset = function() end
FindObjects = function() return { box } end

pawn = { IsValid = function() return true end, K2_GetActorLocation = function() return { X = 0, Y = 0, Z = 0 } end }
pc = { Pawn = pawn }
function pc:GetInventoryComponent(i) if i == 1 then return backpackInv end end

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

props = {
    findById = function(id)
        if id ~= BOX_ID then return nil end
        return { IsValid = function() return true end, GetOwner = function() return owner end }
    end,
    wire = function(id) return id end,
    parkIfUnsure = function() return false end,
}
boxes = require("boxes")
boxes.init(net, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end,
    function() return pc end, function() return clock end, props, ME == 1)
function tick() clock = clock + 1 boxes.tick() end
'''


class Player:
    def __init__(self, slot, box, backpack, cap):
        self.slot = slot
        self.lua = lupa.LuaRuntime(unpack_returned_tuples=True)
        path = str(SCRIPTS).replace("\\", "/")
        self.lua.execute(f'package.path = "{path}/?.lua;" .. package.path')
        g = self.lua.globals()
        g.ME, g.X, g.Y, g.BOX_ID, g.BOXCAP = slot, X, Y, BOX_ID, cap
        self.lua.execute(FAKES)
        for p, n in box.items():
            self.lua.execute(f'box.c["{p}"] = {n}')
        for p, n in backpack.items():
            self.lua.execute(f'backpackInv.c["{p}"] = {n}')

    def run(self, src):
        return self.lua.execute(src)

    def box(self, p):
        return self.lua.eval(f'box.c["{p}"] or 0')

    def pack(self, p):
        return self.lua.eval(f'backpackInv.c["{p}"] or 0')

    def take(self, p, n=1):
        """The player moves n from the box to its backpack, as the game does."""
        assert self.box(p) >= n
        self.run(f'box.c["{p}"] = box.c["{p}"] - {n} backpackInv.c["{p}"] = (backpackInv.c["{p}"] or 0) + {n}')

    def put(self, p, n=1):
        assert self.pack(p) >= n
        self.run(f'backpackInv.c["{p}"] = backpackInv.c["{p}"] - {n} box.c["{p}"] = (box.c["{p}"] or 0) + {n}')

    def tick(self):
        self.run('tick()')

    def drain(self):
        g = self.lua.globals()
        msgs = []
        ob = g.outbox
        i = 1
        while ob[i] is not None:
            m = ob[i]
            fields, j = [], 1
            while m[j] is not None:
                fields.append(m[j])
                j += 1
            msgs.append((m.dest, m.kind, fields))
            i += 1
        self.run('outbox = {}')
        return msgs

    def handle(self, frm, kind, fields):
        t = self.lua.table_from([kind, "0"] + list(fields))
        t["from"] = frm
        self.lua.globals().boxes.handle(t)

    def logs(self):
        g = self.lua.globals()
        return [g.logs[i] for i in range(1, int(self.lua.eval('#logs')) + 1)]


class World:
    """Host slot 1 and guests; queues[(from, to)] keep each sender's lines in order."""

    def __init__(self, n, box, packs=None, cap=1000):
        packs = packs or {}
        self.players = {s: Player(s, box, packs.get(s, {}), cap) for s in range(1, n + 1)}
        self.queues = {}

    def __getitem__(self, slot):
        return self.players[slot]

    def collect(self):
        for s, p in self.players.items():
            for dest, kind, fields in p.drain():
                if dest == "all":
                    targets = [t for t in self.players if t != s]
                else:
                    targets = [int(dest)] if int(dest) in self.players and int(dest) != s else []
                for t in targets:
                    self.queues.setdefault((s, t), []).append((kind, fields))

    def deliver(self, frm, to, n=None, kinds=None):
        """Let lines from frm to to through: all of them, or the first n."""
        self.collect()
        q = self.queues.get((frm, to), [])
        k = len(q) if n is None else n
        for _ in range(k):
            if not q:
                break
            kind, fields = q.pop(0)
            self.players[to].handle(frm, kind, fields)

    def drop(self, frm, to, n=1):
        """A line that never arrives (a lost or stale one: what the test needs)."""
        self.collect()
        q = self.queues.get((frm, to), [])
        for _ in range(n):
            if q:
                q.pop(0)

    def pending(self, frm, to):
        self.collect()
        return [k for k, _ in self.queues.get((frm, to), [])]

    def settle(self, rounds=8):
        for _ in range(rounds):
            for p in self.players.values():
                p.tick()
            self.collect()
            for (frm, to) in list(self.queues):
                self.deliver(frm, to)

    def total(self, p):
        return self.players[1].box(p) + sum(pl.pack(p) for pl in self.players.values())

    def leave(self, slot):
        del self.players[slot]
        for key in list(self.queues):
            if slot in key:
                del self.queues[key]
        self.players[1].run(f'boxes.forget({slot})')


def _start(n, box, packs=None, cap=1000, spawned=True):
    w = World(n, box, packs, cap)
    if not spawned:
        for s in w.players:
            w[s].run('owner.InitialLootSpawned = false')
    w.settle(2)
    for s in w.players:
        assert w[s].box(X) == box.get(X, 0)
    return w


def test_two_guests_take_the_last_item():
    """Both take it before either hears of the other: one keeps it."""
    w = _start(3, {X: 1})
    w[2].take(X)
    w[3].take(X)
    w[2].tick()
    w[3].tick()
    w.deliver(2, 1)
    w.deliver(3, 1)
    w.settle()
    assert w.total(X) == 1
    assert w[2].pack(X) + w[3].pack(X) == 1
    for s in w.players:
        assert w[s].box(X) == 0
    assert any("gets back" in line for line in w[1].logs())


def test_stale_contents_do_not_bring_a_taken_item_back():
    """Another guest's change makes the host send its contents before it has
    this guest's take: the box here must not show the item again."""
    w = _start(3, {X: 1}, {3: {Y: 1}})
    w[3].put(Y)
    w[3].tick()
    w.deliver(3, 1)               # host applies G3's put and sends its contents
    w[2].take(X)
    w[2].tick()                   # G2's take is on its way to the host
    w.deliver(1, 2)               # the contents from before the take
    assert w[2].box(X) == 0
    assert w[2].box(Y) == 1
    w.settle()
    assert w.total(X) == 1 and w.total(Y) == 1
    for s in w.players:
        assert (w[s].box(X), w[s].box(Y)) == (0, 1)
    assert w[2].pack(X) == 1


def test_a_ghost_take_is_taken_back():
    """Even if a stale item is taken (a guest without this fix, or anything
    that makes the host short), the taker's backpack gives it back."""
    w = _start(3, {X: 1})
    w[3].take(X)
    w[3].tick()
    w.deliver(3, 1)
    w[2].take(X)                  # G2 had not heard yet
    w[2].tick()
    w.settle()
    assert w.total(X) == 1
    assert w[3].pack(X) == 1 and w[2].pack(X) == 0
    assert any("undo in backpack" in line for line in w[2].logs())


def test_put_in_a_full_box_comes_back():
    w = _start(3, {X: 2}, {2: {Y: 1}, 3: {Y: 1}}, cap=3)
    w[2].put(Y)
    w[3].put(Y)
    w[2].tick()
    w[3].tick()
    w.settle()
    assert w.total(Y) == 2 and w.total(X) == 2
    assert w[1].box(Y) == 1
    assert w[2].pack(Y) + w[3].pack(Y) == 1
    for s in w.players:
        assert w[s].box(Y) == 1


def test_eight_players_at_one_box():
    """Seven guests and the host all take and put in an unlucky order."""
    w = _start(8, {X: 3, Y: 2}, {s: {Y: 1} for s in range(1, 9)})
    for s in range(1, 9):
        if w[s].box(X) > 0 and s % 2 == 0:
            w[s].take(X)
        else:
            w[s].put(Y)
        w[s].tick()
    # Lines in an order no one planned: host first hears the odd ones.
    for s in (3, 5, 7, 2, 4, 6, 8):
        w.deliver(s, 1)
        w.deliver(1, (s % 7) + 2, n=1)
    w.settle()
    assert w.total(X) == 3 and w.total(Y) == 10
    for s in w.players:
        assert (w[s].box(X), w[s].box(Y)) == (w[1].box(X), w[1].box(Y))


def test_own_unacked_take_survives_a_lost_answer():
    """The answer to a take is lost: the next contents (ack is the last seq,
    cumulative) still settle it, without the item coming back meanwhile."""
    w = _start(2, {X: 2})
    w[2].take(X)
    w[2].tick()
    w.deliver(2, 1)
    w.drop(1, 2)                  # the host's answer never comes
    assert w[2].box(X) == 1
    w[1].take(X)                  # the host's own change: new contents, new ack
    w.settle()
    assert w.total(X) == 2
    for s in w.players:
        assert w[s].box(X) == 0


def test_boxnone_undoes_the_change():
    """The host does not have the box for a take: the guest's game takes it
    back into the box at once, and nothing waits to be sent later."""
    w = _start(2, {X: 2})
    w[1].run('realFind = props.findById props.findById = function() return nil end')
    w[2].take(X)
    w[2].tick()
    w.deliver(2, 1)
    assert w.pending(1, 2) == ["boxnone"]
    w.deliver(1, 2)
    assert w[2].lua.eval('#(boxes.outOf(BOX_ID) or {})') == 0
    assert w[2].box(X) == 2 and w[2].pack(X) == 0
    w[1].run('props.findById = realFind')
    w[2].run('clock = clock + 120')
    w.settle()
    assert w.total(X) == 2
    assert w[1].box(X) == 2 and w[2].box(X) == 2 and w[2].pack(X) == 0


def test_a_new_guest_in_a_left_slot_starts_clean():
    """The host's ack for a slot that left must not count for its next player:
    that one's first take would be taken as already in the host's contents."""
    w = _start(3, {X: 3})
    for i in range(4):
        w[3].take(X) if i % 2 == 0 else w[3].put(X)
        w[3].tick()
        w.settle(1)
    w.leave(3)
    assert "3:" not in w[1].lua.eval('boxes.ackField(BOX_ID)')
    w.players[3] = Player(3, {X: w[1].box(X)}, {}, 1000)
    w.settle(2)
    w[2].take(X)
    w[2].tick()
    w.deliver(2, 1)
    w[3].take(X)
    w[3].tick()
    w.deliver(1, 3)               # contents with G2's ack, before G3's take
    assert w[3].pack(X) == 1
    assert w[3].box(X) == w[1].box(X) - 1   # its own take not undone by the old slot's ack
    w.settle()
    assert w.total(X) == 3


def test_reset_and_leaving_forget_the_acks():
    w = _start(2, {X: 2})
    w[2].take(X)
    w[2].tick()
    w.settle()
    assert w[1].lua.eval('boxes.ackField(BOX_ID)') == "2:1"
    w[1].run('boxes.forget()')
    assert w[1].lua.eval('boxes.ackField(BOX_ID)') == ""
    w[2].take(X)
    w[2].tick()
    w.settle()
    assert w[1].lua.eval('boxes.ackField(BOX_ID)') == "2:2"
    w[1].run('boxes.reset()')
    assert w[1].lua.eval('boxes.ackField(BOX_ID)') == ""


def test_an_old_line_without_seq_or_ack_works_as_before():
    """Within this version a line without the new fields is the old one:
    a boxd without seq is applied and not acked, a boxs without ack is the
    host's word."""
    w = _start(2, {X: 2})
    w[1].handle(2, "boxd", [BOX_ID, X + "=-1"])
    assert w[1].box(X) == 1
    assert w[1].lua.eval('boxes.ackField(BOX_ID)') == ""
    w[2].take(X)
    w[2].tick()
    w[2].handle(1, "boxs", [BOX_ID, X + "=2", "1"])
    assert w[2].box(X) == 2
    assert w[2].lua.eval('#(boxes.outOf(BOX_ID) or {})') == 0


def test_two_players_unchanged():
    w = _start(2, {X: 2}, {2: {Y: 1}})
    w[2].take(X)
    w[2].put(Y)
    w[2].tick()
    w.settle()
    w[1].take(X)
    w.settle()
    assert (w[1].box(X), w[1].box(Y)) == (0, 1)
    assert (w[2].box(X), w[2].box(Y)) == (0, 1)
    assert w.total(X) == 2 and w.total(Y) == 1
    assert w.pending(1, 2) == [] and not any("boxr" in k for k in w.pending(1, 2))


def _sent_to(player, slot):
    return [k for dest, k, _ in player.drain() if dest == slot]


def test_boxnone_undoes_only_the_change_it_names():
    """The host does not have the box for the first take, then loads it in
    time for the second: only the first is undone, the second stays applied."""
    w = _start(2, {X: 3})
    w[1].run('realFind = props.findById props.findById = function() return nil end')
    w[2].take(X)
    w[2].tick()
    w.deliver(2, 1)               # answered with boxnone (seq 1), not delivered yet
    w[1].run('props.findById = realFind')
    w[2].take(X)
    w[2].tick()
    w.deliver(2, 1)               # applied, acked 2
    assert w.pending(1, 2) == ["boxnone", "boxs"]
    w.deliver(1, 2)
    w.settle()
    assert w.total(X) == 3
    assert w[1].box(X) == 2 and w[2].box(X) == 2 and w[2].pack(X) == 1


def test_boxnone_from_an_old_host_undoes_every_change():
    """No seq in boxnone (an old host): none of the sent changes was applied."""
    w = _start(2, {X: 3})
    for _ in range(2):
        w[2].take(X)
        w[2].tick()
    assert w[2].box(X) == 1 and w[2].pack(X) == 2
    w[2].handle(1, "boxnone", [BOX_ID])
    assert w[2].box(X) == 3 and w[2].pack(X) == 0
    assert w[2].lua.eval('#(boxes.outOf(BOX_ID) or {})') == 0


def test_boxnone_to_a_question_holds_nothing_back():
    w = _start(2, {X: 2})
    w[2].take(X)
    w[2].tick()
    w[2].handle(1, "boxnone", [BOX_ID, "0"])
    assert w[2].lua.eval('#(boxes.outOf(BOX_ID) or {})') == 1


@pytest.mark.parametrize("left", [True, False])
def test_a_parked_change_of_a_player_who_left_gets_no_answer(left):
    """A boxd parked for the index runs after its sender left: no boxr or ack
    for the slot, where a new player may already be."""
    w = _start(2, {X: 1})
    w[1].run('''
        parked, parking = {}, true
        realFind = props.findById
        props.findById = function(id) if parking then return nil end return realFind(id) end
        props.parkIfUnsure = function(kind, id, fn)
            if not parking then return false end
            parked[#parked + 1] = fn
            return true
        end
    ''')
    w[2].take(X)
    w[2].tick()
    w.deliver(2, 1)
    assert w[1].lua.eval('#parked') == 1
    w[1].run('box.c[X] = 0')      # someone else had the item meanwhile
    if left:
        w[1].run('boxes.forget(2)')
    w[1].run('parking = false parked[1]()')
    sent = _sent_to(w[1], 2)
    ack = w[1].lua.eval('boxes.ackField(BOX_ID)')
    if left:
        assert sent == [] and "2:" not in ack
    else:
        assert sent == ["boxr"] and ack == "2:1"


def test_spawned_loot_that_finds_no_room_is_not_given_to_the_backpack():
    """A guest opening a fresh crate spawns its loot and sends it: with no
    room on the host it is lost, not created in the guest's backpack."""
    w = _start(2, {X: 2}, cap=2, spawned=False)
    w[2].run('box.c[Y] = 1 owner.InitialLootSpawned = true')
    w[2].tick()
    w.settle()
    assert w[2].pack(Y) == 0 and w[2].pack(X) == 0
    assert w[1].box(Y) == 0 and w[2].box(Y) == 0
    assert any("did not fit" in line for line in w[1].logs())


def test_an_old_guests_loot_is_told_by_the_hosts_flag():
    w = _start(2, {X: 2}, cap=2, spawned=False)
    w[1].handle(2, "boxd", [BOX_ID, Y + "=1", "1"])
    assert _sent_to(w[1], 2) == []
    w[1].handle(2, "boxd", [BOX_ID, Y + "=1", "2"])     # flag set now: a put
    assert _sent_to(w[1], 2) == ["boxr"]


# A container the host does not have loaded (audit #1): the guest's game
# would let it be changed, but nothing could ever bring the change to the
# host's save or to other guests. It is undone at once, backpack first.

def _absent(n, box, packs=None, spawned=True):
    """Host slot 1 without the box: not found by id and not in its scan."""
    w = World(n, box, packs)
    w[1].run('realFind, realObjects = props.findById, FindObjects '
             'props.findById = function() return nil end FindObjects = function() return {} end')
    if not spawned:
        for s in w.players:
            w[s].run('owner.InitialLootSpawned = false')
    w.settle(2)
    return w


def _load_on_host(w):
    w[1].run('props.findById, FindObjects = realFind, realObjects')
    for s in w.players:
        w[s].run('clock = clock + 120')


@pytest.mark.parametrize("move", ["take", "put"])
def test_a_change_to_a_box_the_host_has_not_loaded_is_undone(move):
    w = _absent(2, {X: 2}, {2: {Y: 1}})
    assert w.pending(1, 2) == []
    if move == "take":
        w[2].take(X)
    else:
        w[2].put(Y)
    w[2].tick()
    assert (w[2].box(X), w[2].box(Y)) == (2, 0)
    assert (w[2].pack(X), w[2].pack(Y)) == (0, 1)
    assert w.pending(2, 1) == []
    assert w[2].lua.eval('#(boxes.outOf(BOX_ID) or {})') == 0
    w.settle()
    assert (w[2].box(X), w[2].box(Y), w[2].pack(X), w[2].pack(Y)) == (2, 0, 0, 1)


def test_only_boxq_goes_to_the_host_for_a_box_it_has_not_loaded():
    w = _absent(2, {X: 2})
    w.settle(1)
    w[2].run('clock = clock + 120')
    w[2].take(X)
    w[2].tick()
    assert w.pending(2, 1) == ["boxq"]


def test_three_players_at_a_box_the_host_has_not_loaded():
    w = _absent(3, {X: 2}, {2: {Y: 1}, 3: {Y: 1}})
    w[2].take(X)
    w[3].put(Y)
    w[2].tick()
    w[3].tick()
    w.settle()
    for s in (2, 3):
        assert (w[s].box(X), w[s].box(Y)) == (2, 0)
        assert (w[s].pack(X), w[s].pack(Y)) == (0, 1)


def test_nothing_is_held_for_a_world_change():
    """boxes.reset() (world change) has no held change left to lose."""
    w = _absent(2, {X: 2})
    w[2].take(X)
    w[2].tick()
    w[2].run('boxes.reset()')
    assert w[2].box(X) == 2 and w[2].pack(X) == 0


def test_the_box_is_undone_only_by_what_the_backpack_gave_back():
    """The taken item is no longer in the backpack (moved elsewhere): the box
    does not get it back from nothing, and the rest is undone as it comes."""
    w = _absent(2, {X: 2})
    w[2].take(X, 2)
    w[2].run('backpackInv.c[X] = 1 elsewhere = 1')
    w[2].tick()
    assert w[2].box(X) == 1 and w[2].pack(X) == 0
    w[2].run('backpackInv.c[X] = 1 elsewhere = 0')    # the player puts it back in the backpack
    w[2].tick()
    assert w[2].box(X) == 2 and w[2].pack(X) == 0


@pytest.mark.parametrize("flag", ["spawned", "unreadable"])
def test_loot_spawned_in_a_box_the_host_has_not_loaded_is_not_given_out(flag):
    """Opening a fresh crate spawns its loot in this game only: it is taken out
    of the box again and not put in the backpack (an unreadable flag counts
    as loot). The box stays empty until the host has it."""
    w = _absent(2, {}, spawned=False)
    new = "true" if flag == "spawned" else '"?"'
    w[2].run(f'box.c[Y] = 2 owner.InitialLootSpawned = {new}')
    w[2].tick()
    assert w[2].box(Y) == 0 and w[2].pack(Y) == 0
    w[2].run('box.c[X] = 1 backpackInv.c[X] = 0')     # put in later, flag now set: not loot
    w[2].run('owner.InitialLootSpawned = true')
    w[2].tick()
    if flag == "spawned":
        assert w[2].box(X) == 0 and w[2].pack(X) == 1


def test_a_box_the_host_loads_later_is_shared_again():
    w = _absent(2, {X: 2})
    w[2].take(X)
    w[2].tick()
    assert w[2].box(X) == 2
    _load_on_host(w)
    w.settle()
    w[2].take(X)
    w[2].tick()
    w.settle()
    assert w[1].box(X) == 1 and w[2].box(X) == 1 and w[2].pack(X) == 1
    assert w.total(X) == 2


def test_a_guest_leading_its_own_zone_keeps_its_change():
    """Report 20261208-202054: a guest far from the host emptied a buoy out
    at sea, the host did not have it loaded, and each take was undone: the
    buoy never emptied and never sank. In a zone of its own the take stays."""
    w = _start(2, {X: 2})
    w[1].run('props.findById = function() return nil end')
    w[2].run('package.loaded.zone = { isLeader = function() return true end, leader = function() return 2 end }')
    w[2].take(X)
    w[2].tick()
    w.deliver(2, 1)
    w.deliver(1, 2)
    w[2].tick()
    w[2].run('clock = clock + 5')
    w[2].tick()
    assert w[2].box(X) == 1 and w[2].pack(X) == 1
    w[2].run('package.loaded.zone = nil')


def test_a_container_that_comes_to_be_at_the_host_is_told_to_who_asked():
    """A guest built a crate and asked before the host's copy was made: told
    "not here", it waited 60 s to ask again and lost every item it put in
    meanwhile (report 20261218-205845). The host now sends the contents as
    soon as the container is there."""
    w = _start(2, {X: 2})
    w[1].run('realFind = props.findById finds = 0 props.version = 1 '
             'props.findById = function(id) finds = finds + 1 if gone then return nil end return realFind(id) end gone = true')
    w[2].take(X)
    w[2].tick()
    w.deliver(2, 1)
    w.deliver(1, 2)                                   # boxnone: undone, the guest waits
    assert w[2].box(X) == 2
    n = w[1].lua.eval('finds')
    w[1].tick()
    w[1].tick()
    assert w.pending(1, 2) == [] and w[1].lua.eval('finds') == n      # nothing new at props: not looked up
    w[1].run('props.version = 2')
    w[1].tick()
    assert w.pending(1, 2) == [] and w[1].lua.eval('boxes.OW.n') == 1  # looked up, still not here
    w[1].run('gone = false props.version = 3')
    w[1].tick()
    assert w.pending(1, 2) == ["boxs"] and w[1].lua.eval('boxes.OW.n') == 0
    w.deliver(1, 2)
    w[2].take(X)                                      # no 60 s wait: the change counts now
    w[2].tick()
    w.settle()
    assert w[1].box(X) == 1 and w[2].box(X) == 1 and w[2].pack(X) == 1
    assert any("is here now" in l for l in w[1].lua.eval('logs').values())


def test_a_crate_named_after_it_was_asked_for_is_asked_for_again_at_once():
    """Report 20270101-234747: a guest's new crate was asked for by its bare id, then
    named; the host built it by that name only. The question was never answered, and
    for 60 s every item put in went back to the backpack."""
    w = World(2, {}, {2: {Y: 2}})
    w[1].run('props.findById = function() return nil end')
    w[2].tick()
    w.deliver(2, 1)
    w.deliver(1, 2)                                  # not here
    w[1].run('''
        props.findById = function(id)
            if id ~= "g2x" .. BOX_ID then return nil end
            return { IsValid = function() return true end, GetOwner = function() return owner end }
        end
        props.wire = function(id) return "g2x" .. id end
    ''')
    w[2].run('''
        local find = props.findById
        props.findById = function(id) return find((id:gsub("^g2x", ""))) end
        props.wire = function(id) return "g2x" .. id end
    ''')
    w.settle(2)
    w[2].put(Y)
    w.settle(2)
    assert (w[1].box(Y), w[2].box(Y), w[2].pack(Y)) == (1, 1, 1)


def _new_crate(seen_first):
    """A guest builds a crate the host has no copy of yet and puts a thing in at once."""
    w = World(2, {}, {2: {Y: 2}})
    w[1].run('found = props.findById props.findById = function() return nil end')
    if seen_first:
        w[2].tick()
    w[2].run('boxes.built(BOX_ID)')
    w[2].put(Y)
    w[2].tick()
    w.deliver(2, 1)
    w.deliver(1, 2)                                  # not here: nothing goes back to the backpack
    w[2].tick()
    assert (w[2].box(Y), w[2].pack(Y)) == (1, 1)
    w[1].run('props.findById = found props.version = 1')
    return w


@pytest.mark.parametrize("seen_first", [True, False])
def test_what_is_put_into_a_crate_just_built_stays_in_it(seen_first):
    """Test rig 2027-01-02: put in 0.9 s after the crate was built, two parts were gone
    for good; the host's first answer, an empty crate, was taken over."""
    w = _new_crate(seen_first)
    w.settle(3)
    assert (w[1].box(Y), w[2].box(Y), w[2].pack(Y)) == (1, 1, 1)
    w[2].put(Y)
    w.settle(3)
    assert (w[1].box(Y), w[2].box(Y), w[2].pack(Y)) == (2, 2, 0)


@pytest.mark.parametrize("act, left", [("take", 2), ("put", 4)])
def test_a_change_before_the_hosts_first_answer_counts(act, left):
    """Taken out before the host had said what is in it, a thing came back into the
    crate (and was there twice); put in, it was lost."""
    w = World(2, {X: 3}, {2: {X: 5}})
    w[1].tick()
    w[2].tick()                                      # asked, not answered yet
    getattr(w[2], act)(X)
    w.settle(4)
    assert w[1].box(X) == w[2].box(X) == left
    assert w.total(X) == 8


def test_loot_spawned_before_the_hosts_first_answer_is_not_sent():
    w = World(2, {}, {})
    w[2].run('owner.InitialLootSpawned = false')
    w[1].run('box.c[X] = 2')
    w[2].tick()
    w[2].run('owner.InitialLootSpawned = true box.c[Y] = 4')
    w.settle(4)
    assert (w[1].box(X), w[1].box(Y), w[2].box(X), w[2].box(Y)) == (2, 0, 2, 0)


def test_a_player_who_left_is_not_owed_a_containers_contents():
    w = _start(2, {X: 2})
    w[1].run('realFind = props.findById props.version = 1 props.findById = function() return nil end')
    w[2].take(X)
    w[2].tick()
    w.deliver(2, 1)
    assert w[1].lua.eval('boxes.OW.n') == 1
    w[1].run('boxes.forget(2)')
    assert w[1].lua.eval('boxes.OW.n') == 0
    w[1].run('props.findById = realFind props.version = 2')
    w[1].tick()
    assert w.pending(1, 2) == ["boxnone"]


@pytest.mark.parametrize("own, lids", [(True, 1), (False, 0)])
def test_the_lid_of_a_crate_just_built_is_told_again_under_its_new_name(own, lids):
    """Opened in the second before build.lua named it, the crate was told open under a name
    no other game has. One the host's id map renames (own = False) says nothing."""
    w = World(2, {}, {})
    w[2].tick()
    w[2].run('owner.IsClosed = false')
    w[2].tick()
    w[2].run('outbox = {} props.isOwnNew = function() return %s end props.wire = function(id) return "g2x" .. id end'
             % ("true" if own else "false"))
    w[2].tick()
    w[2].tick()
    said = [m for m in w[2].lua.eval('outbox').values() if m["kind"] == "boxlid"]
    assert [m[1] for m in said] == ["g2x" + BOX_ID] * lids
