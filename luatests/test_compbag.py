"""compbag.lua: what a companion wears and carries is the same in every game."""
import pytest

SETUP = r'''
CLOCK, SENT, STATE, ROLE = 1, {}, {}, "host"
function str(s) return { ToString = function() return s end } end
function item(p) return { path = p, IsValid = function() return true end, GetFullName = function() return "Item " .. p end } end
ITEMS = {}
StaticFindObject = function(p) if p:find("^/Game/I%.") then ITEMS[p] = ITEMS[p] or item(p) return ITEMS[p] end end
LoadAsset = function() end
-- An inventory of slots: index -> { path, n }.
function inventory()
    local inv = { s = {}, next = 0 }
    local function slot(e) return { get = function() return { AssetName = str("X:" .. e.path:match("[^%.]+$")), Data = { Flags = 0,
        ItemData = { GetArrayNum = function() return 0 end, ForEach = function() end }, ItemDataMap = { ForEach = function() end } } } end } end
    inv.Items = { ForEach = function(_, fn)
        local keys = {}
        for k in pairs(inv.s) do keys[#keys + 1] = k end
        for _, k in ipairs(keys) do fn({ get = function() return k end }, slot(inv.s[k])) end
    end }
    function inv:GetAllItems() local out = {} for _, e in pairs(self.s) do out[#out + 1] = StaticFindObject(e.path) end return out end
    function inv:GetNumItems(it) local n = 0 for _, e in pairs(self.s) do if e.path == it.path then n = n + e.n end end return n end
    function inv:GetTotalNumItems() local n = 0 for _, e in pairs(self.s) do n = n + e.n end return n end
    function inv:GetNumOccupiedSlots() local n = 0 for _ in pairs(self.s) do n = n + 1 end return n end
    function inv:AddItems(t) local all = 0 for it, n in pairs(t) do self.next = self.next + 1 self.s[self.next] = { path = it.path, n = n } all = all + n end return all end
    function inv:RemoveItem(it, n)
        local left = n
        for k, e in pairs(self.s) do
            if e.path == it.path and left > 0 then local m = math.min(left, e.n) e.n, left = e.n - m, left - m if e.n == 0 then self.s[k] = nil end end
        end
        return n - left
    end
    return inv
end
function teddy(addr)
    local a = { WeightInventory = inventory(), OutputInventory = inventory(), EquipmentComponent = inventory() }
    function a:IsValid() return true end
    function a:GetAddress() return addr end
    function a:TakeOff(slot, inv) local e = self.EquipmentComponent.s[slot] self.EquipmentComponent.s[slot] = nil inv:AddItems({ [StaticFindObject(e.path)] = 1 }) end
    function a:Wear(inv, slot) self.EquipmentComponent.s[5], inv.s[slot] = inv.s[slot], nil end
    return a
end
T1, RUNS = teddy(1), true
local npc = require("npc")
npc.eachCompanion = function(fn) fn("id7", T1, RUNS) end
npc.copyFor = function() return T1 end
local boxes, bag = require("boxes"), require("peerinv")
bag.init({}, function() end, function() end, function() return CLOCK end, boxes, nil, nil)
CB = require("compbag")
CB.init({ send = function(k, key, v) SENT[#SENT + 1] = v STATE[key] = v end, stateValue = function(_, key) return STATE[key] end },
    { role = function() return ROLE end }, function() end)
function tick() CLOCK = CLOCK + 1 CB.tick(CLOCK) end
IRON, HAT = "/Game/I.Iron", "/Game/I.Hat"
function add(inv, p, n) inv:AddItems({ [StaticFindObject(p)] = n }) end
'''


@pytest.fixture
def g(game):
    game.run(SETUP)
    return game


def test_what_is_put_in_reaches_the_other_game_once(g):
    g.run('tick() add(T1.WeightInventory, IRON, 3) add(T1.EquipmentComponent, HAT, 1) tick() tick()')
    assert g.eval("#SENT") == 1
    # The same word at another player's empty copy.
    g.run('T1, RUNS, SENT = teddy(2), false, {} tick() tick()')
    assert g.eval("T1.WeightInventory:GetNumItems(StaticFindObject(IRON))") == 3
    assert g.eval("T1.EquipmentComponent:GetNumItems(StaticFindObject(HAT))") == 1
    assert g.eval("T1.WeightInventory:GetNumItems(StaticFindObject(HAT))") == 0
    assert g.eval("#SENT") == 0                         # not sent back


def test_what_is_taken_off_and_out_goes_everywhere(g):
    g.run('tick() STATE["id7"] = IRON .. "=2####5=" .. HAT .. "=" tick() STATE["id7"] = IRON .. "=1####" tick() tick()')
    assert g.eval("T1.WeightInventory:GetNumItems(StaticFindObject(IRON))") == 1
    assert g.eval("T1.WeightInventory:GetNumItems(StaticFindObject(HAT))") == 0
    assert g.eval("T1.EquipmentComponent:GetTotalNumItems()") == 0
    assert g.eval("#SENT") == 0


def test_only_the_game_it_runs_in_tells_what_was_there_from_the_start(g):
    g.run('RUNS = false add(T1.WeightInventory, IRON, 3) tick() tick()')
    assert g.eval("#SENT") == 0
    g.run('CB.reset() RUNS = true tick() tick()')
    assert g.eval("#SENT") == 1


def test_alone_nothing_is_sent(g):
    g.run('ROLE = nil add(T1.WeightInventory, IRON, 3) tick()')
    assert g.eval("#SENT") == 0
