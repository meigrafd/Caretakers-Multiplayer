"""peerinv.lua end to end (audit #29): every player is a Lua state with the
real peerinv.lua and boxes.lua, its own backpack and a box of every other
player's backpack on that player's puppet (made by the mod's own makeBox
through fakes of the summon). The lines go through a router. What must hold:
no item is made or lost, whatever two players do to the same backpack.
"""
import pytest

lupa = pytest.importorskip("lupa.lua54")

from test_peerinv_refund import FAKES, IRON, STEEL, SUIT, Player

BATTERY = IRON   # any item; named for the race

BOXFAKES = r'''
FName = function(s) return s end
FText = function(s) return s end
Rot = function(p, y, r) return { Pitch = p, Yaw = y, Roll = r } end
local INV_CLASS = "/Script/Voyage.VoyageBaseInventoryComponent"
local BOX_CLASS = "/Game/Blueprints/Interactives/Containers/BP_Inventory_PlayerBox_Small.BP_Inventory_PlayerBox_Small_C"
INVCLS = { IsValid = function() return true end }
BOXCLS = { IsValid = function() return true end }
WORLD = {}
local byPath = {}
local nBoxes = 0
local function newBox()
    nBoxes = nBoxes + 1
    local path = "/Game/Map.Map:PersistentLevel.BP_Inventory_PlayerBox_Small_C_" .. nBoxes
    local inv = inventory(path .. ".Inventory", 100000)
    local a = { inv = inv, path = path, addr = 5000 + nBoxes }
    -- The actor's Tags (TArray<FName>; FName is the string here).
    a.Tags = setmetatable({}, { __index = { ForEach = function(self, f)
        for i, v in ipairs(self) do f(i, { get = function() return { ToString = function() return v end } end }) end
    end } })
    function inv:GetOwner() return a end
    function inv:SetInventoryName() end
    function inv:SetMaxWeightLimit() end
    function inv:SetAllowNearbyQueries() end
    function a:IsValid() return true end
    function a:GetFullName() return "BP_Inventory_PlayerBox_Small_C " .. self.path end
    function a:GetAddress() return self.addr end
    function a:GetClass()
        return { GetFName = function() return { ToString = function() return "BP_Inventory_PlayerBox_Small_C" end } end }
    end
    function a:GetComponentByClass(cls) if cls == INVCLS then return self.inv end return nil end
    function a:K2_GetComponentsByClass() return {} end
    function a:SetActorHiddenInGame() end
    function a:K2_AttachToActor(p)
        self.parent = { IsValid = function() return true end, GetOwner = function() return p end }
    end
    function a:K2_AttachToComponent(c) self.parent = c end
    a.RootComponent = {
        SetSimulatePhysics = function() end,
        K2_SetRelativeLocationAndRotation = function(_, l) a.rel = l end,
        GetAttachParent = function() return a.parent end,
    }
    byPath[path] = a
    return a
end
StaticFindObject = function(path)
    if items[path] then return items[path] end
    if path == INV_CLASS then return INVCLS end
    if path == BOX_CLASS then return BOXCLS end
    return byPath[path]
end
FindAllOf = function() return WORLD end
FindObjects = function()
    local out = {}
    for _, a in ipairs(WORLD) do out[#out + 1] = a.inv end
    return out
end
PUPPETS = {}
for s = 1, 8 do
    local p = { slot = s, IsValid = function() return true end, GetAddress = function() return 9000 + s end }
    -- The old mesh puppet's body (anim.mesh while not pawnMode).
    p.SkeletalMeshComponent = { IsValid = function() return true end, GetOwner = function() return p end }
    PUPPETS[s] = p
end
peers.each = function(fn)
    for s = 1, 8 do if PRESENT[s] then fn(s, PUPPETS[s]) end end
end
function boxOf(slot)
    for _, a in ipairs(WORLD) do
        if a.parent and a.parent:GetOwner() == PUPPETS[slot] then return a.inv end
    end
end
peerinv.init(net, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end, function() return pc end,
    function() return clock end, boxes, function(cmd)
        if cmd == "summon BP_Inventory_PlayerBox_Small_C" then WORLD[#WORLD + 1] = newBox() end
    end)
function tick() clock = clock + 1 peerinv.tick() end
'''


class P(Player):
    def __init__(self, slot, backpack=None, cap=1000, others=range(1, 9)):
        super().__init__(slot, backpack, cap, others)
        self.lua.execute(BOXFAKES)

    def box(self, owner, p):
        return int(self.lua.eval(f'(boxOf({owner}).c["{p}"] or 0)'))

    def box_set(self, owner, p, n):
        self.lua.execute(f'boxOf({owner}).c["{p}"] = {n}')

    def handle(self, kind, fields, sender):
        parts = ['"%s"' % kind, '"0"'] + ['"%s"' % f for f in fields]
        return self.lua.eval('peerinv.handle({ %s, from = %d })' % (", ".join(parts), sender))


def route(players, sender, keep=None):
    """Delivers what `sender` sent; keep(dest, kind) -> False holds a line back
    (returned)."""
    held = []
    for dest, kind, fields in players[sender].take_out():
        targets = [s for s in players if s != sender] if dest == "all" else [int(dest)]
        for t in targets:
            if t not in players:
                continue
            if keep and not keep(t, kind):
                held.append((t, kind, fields, sender))
            else:
                players[t].handle(kind, fields, sender)
    return held


def settle(players, rounds=12):
    for _ in range(rounds):
        for p in players.values():
            p.lua.execute('tick()')
        for s in list(players):
            route(players, s)


def world(n, backpacks, caps=None):
    slots = list(range(1, n + 1))
    players = {s: P(s, backpacks.get(s, {}), (caps or {}).get(s, 1000), others=slots) for s in slots}
    settle(players)
    return players


def total(players, p):
    return sum(pl.count(p) + int(pl.eval('backpackInv.wornCount or 0') if p == SUIT else 0)
               for pl in players.values())


def test_the_crate_on_a_puppet_is_never_taken_apart():
    """User 2026-12-20 (report 20261220-211952): the host walked past a guest
    who was working with the dismantle tool. The tool took the hidden crate on
    the host's puppet apart (BP_Container_Base_C:DoDismantle in the guest's
    log), and the copy of the host's backpack, 50 stacks, lay on the ground in
    both games. Every crate the mod hangs on a puppet wears the game's own
    mark for what is never taken apart (persist.keepWhole)."""
    players = world(3, {1: {IRON: 5}, 2: {STEEL: 2}})
    for me in players:
        for other in players:
            if other != me:
                tags = players[me].lua.eval(f'table.concat(boxOf({other}):GetOwner().Tags, ",")')
                assert tags == "NoRecycle", (me, other, tags)


@pytest.mark.parametrize("n", [3, 8])
def test_two_takers_of_the_last_battery_one_gets_it(n):
    players = world(n, {3: {BATTERY: 1}})
    a, b, c = players[2], players[n if n > 3 else 1], players[3]
    assert a.box(3, BATTERY) == 1 and b.box(3, BATTERY) == 1
    # Both take it out of their box of player 3 before either line arrives.
    for t in (a, b):
        t.box_set(3, BATTERY, 0)
        t.set(BATTERY, 1)
        t.lua.execute('tick()')
    ta, tb = a.slot, b.slot
    route(players, ta)
    route(players, tb)
    back = [(dest, kind) for dest, kind, _ in c.take_out() if kind == "pinvr"]
    # take_out above cleared C's outbox: replay what matters by hand.
    assert back == [(tb, "pinvr")]
    players[tb].handle("pinvr", ["%s=-1" % BATTERY, str(tb)], 3)
    assert total(players, BATTERY) == 1
    assert c.count(BATTERY) == 0 and a.count(BATTERY) == 1 and b.count(BATTERY) == 0


def test_lines_for_another_slot_are_ignored():
    players = world(3, {3: {STEEL: 5}})
    c = players[3]
    c.handle("pinvd", ["%s=-2" % STEEL, "", "2"], 1)       # meant for slot 2's backpack
    assert c.count(STEEL) == 5
    c.handle("pinvr", ["%s=-2" % STEEL, "2"], 1)            # meant for slot 2
    assert c.count(STEEL) == 5
    assert [k for _, k, _ in c.take_out() if k == "pinvr"] == []


@pytest.mark.parametrize("n", [2, 8])
def test_a_full_owner_backpack_gives_the_rest_back(n):
    players = world(n, {1: {IRON: 90}, 2: {STEEL: 30}}, caps={1: 100})
    a = players[2]
    a.box_set(1, STEEL, 30)
    a.set(STEEL, 0)
    settle(players)
    assert total(players, STEEL) == 30
    assert players[1].count(STEEL) == 10 and a.count(STEEL) == 20
    assert a.box(1, STEEL) == 10                  # the box shows the owner's backpack


@pytest.mark.parametrize("n", [2, 8])
def test_equipment_put_on_at_once_is_not_doubled(n):
    players = world(n, {2: {SUIT: 1}})
    players[1].run(f'backpackInv.worn["{SUIT}"] = true')
    a = players[2]
    a.box_set(1, SUIT, 1)
    a.set(SUIT, 0)
    settle(players)
    assert total(players, SUIT) == 1
    assert a.count(SUIT) == 0


@pytest.mark.parametrize("n", [2, 8])
def test_a_swap_one_for_one_is_sent_before_the_owners_contents(n):
    """Taking one item and putting another in within one poll keeps the
    fingerprint (total:slots): the swap was never sent and the owner's next
    pinv set the box back, the taken item doubled and the put one gone."""
    players = world(n, {1: {IRON: 1}, 2: {STEEL: 1}})
    owner, a = players[1], players[2]
    a.box_set(1, IRON, 0)
    a.box_set(1, STEEL, 1)
    a.set(IRON, 1)
    a.set(STEEL, 0)
    # The owner's backpack changes on its own (an unrelated item): its pinv
    # comes before the taker's next poll.
    owner.set(SUIT, 1)
    owner.lua.execute('tick()')
    route(players, 1)
    settle(players)
    assert total(players, IRON) == 1 and total(players, STEEL) == 1
    assert owner.count(STEEL) == 1 and owner.count(IRON) == 0
    assert a.count(IRON) == 1 and a.count(STEEL) == 0


def test_a_swap_with_no_pinv_is_found_by_the_count_check():
    players = world(2, {1: {IRON: 1}, 2: {STEEL: 1}})
    owner, a = players[1], players[2]
    a.box_set(1, IRON, 0)
    a.box_set(1, STEEL, 1)
    a.set(IRON, 1)
    a.set(STEEL, 0)
    for _ in range(11):
        a.lua.execute('tick()')
    lines = [(d, k) for d, k, _ in a.take_out() if k == "pinvd"]
    assert lines == [(1, "pinvd")]
