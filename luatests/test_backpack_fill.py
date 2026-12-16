"""The fill of a petrol backpack (a guest's Oni Petromax, 2026-12-14) came back
empty at every join. Its fuel is not in the slot's ItemData but in its
ItemDataMap (Comp0, the module state: "EModuleResourceType::Petrol", a 0 byte
and the amount as a double). The guest's inventory file kept only ItemData,
so the map was gone. inv.lua now writes it as a field after the bytes, puts it
back at the restore (again a second later, over the blank one the game gives a
new slot), and for a worn item writes the module's live amount into it.
Lines written before (no map field) still load."""

import struct

from test_inv_flush import INV, IRON40

PETROL = "/Game/Data/Assets/Equipment/Back/DA_Equipment_Back_Petrol_Large.DA_Equipment_Back_Petrol_Large"
PREFIX = b"\x00\x05\x00\x00\x00ab\x00"   # an odd length before the marker: the hex is read on byte bounds


def comp0(amount):
    raw = PREFIX + b"EModuleResourceType::Petrol\x00" + struct.pack("<d", amount) + b"\x00\x00\x00\x00"
    return raw.hex()


FILL = INV + r'''
FString = function(s) return s end
PETROL = item(%r)
-- A TArray<uint8> of the fake: arr[i] = b, ForEach, Empty.
local function arrOf(list)
    return setmetatable({}, {
        __index = function(_, k)
            if k == "ForEach" then
                return function(_, fn) for j, b in ipairs(list) do fn(j, { get = function() return b end }) end end
            elseif k == "Empty" then
                return function() for j = #list, 1, -1 do list[j] = nil end end
            elseif k == "GetArrayNum" then
                return function() return #list end
            end
        end,
        __newindex = function(_, i, b) list[i] = b end,
    })
end
-- The slot's ItemDataMap: s.map is key -> byte list.
local function mapOf(s)
    s.map = s.map or {}
    return {
        ForEach = function(_, fn)
            for k, list in pairs(s.map) do
                fn({ get = function() return { ToString = function() return k end } end },
                   { get = function() return { Data = arrOf(list) } end })
            end
        end,
        Add = function(_, k) s.map[k] = {} end,
    }
end
local function dataOf(s)
    return { ItemCount = s.count, Flags = s.flags or 0, Version = s.version or 1, ItemData = s.bytes, ItemDataMap = mapOf(s) }
end
for _, i in ipairs({ PACK, EQUIP }) do
    function i:GetSlot(n, o)
        local s = self.slots[n]
        if not s then return false end
        -- As in the game: GetSlot's out struct is a plain Lua table, its
        -- ItemDataMap without ForEach (the map is read from inv.Items).
        local d = dataOf(s)
        d.ItemDataMap = {}
        o.OutItemData = { AssetName = { ToString = function() return s.item.short end }, Data = d }
        return true
    end
    local inv = i
    inv.Items = { ForEach = function(_, fn)
        for n, s in pairs(inv.slots) do
            fn({ get = function() return n end }, { get = function() return { Data = dataOf(s) } end })
        end
    end }
end
function hexBytes(h) local l = {} for x in h:gmatch("%%x%%x") do l[#l + 1] = tonumber(x, 16) end return l end
function hexOfList(l) local t = {} for _, b in ipairs(l or {}) do t[#t + 1] = string.format("%%02x", b) end return table.concat(t) end
-- The worn backpack's actor on the player, with its module.
LIVE = nil
MODULE = { IsValid = function() return true end }
function MODULE:GetResourceAmount(t) if t == 1 and LIVE then return LIVE end return 0 end
ACTOR = { IsValid = function() return true end,
    GetFName = function() return { ToString = function() return "BP_Equipment_Back_DA_Equipment_Back_Petrol_Large" end } end,
    GetComponentByClass = function() return MODULE end }
WORN_ON = false
function PAWN:GetAttachedActors(out) if WORN_ON then out[1] = ACTOR end end
''' % PETROL


def line(comp, slot, amount, bytes_="1,2"):
    return "%s|%d|%s|1|3|30|%s|Comp0=%s\n" % (comp, slot, PETROL, bytes_, comp0(amount))


def amount_of(game, expr):
    h = game.eval('hexOfList(%s)' % expr)
    raw = bytes.fromhex(h)
    i = raw.index(b"EModuleResourceType::Petrol\x00") + len(b"EModuleResourceType::Petrol\x00")
    return struct.unpack("<d", raw[i:i + 8])[0]


def test_codec_reads_and_writes_on_byte_bounds(game):
    game.run(FILL)
    enc = "Comp0=" + comp0(106)
    assert game.eval('inv.amountsIn(%r)[1]' % enc) == 106
    out = game.eval('inv.withAmounts(%r, { [1] = 42.5 })' % enc)
    assert out == "Comp0=" + comp0(42.5)
    # Half a byte off: not an amount.
    assert game.eval('next(inv.amountsIn(%r))' % ("Comp0=0" + comp0(106))) is None


def test_backpack_in_the_pack_keeps_its_fill_through_save_and_rejoin(game):
    game.run(FILL)
    game.run('tick() put(PACK, 2, PETROL, 1, { 1, 2 }) PACK.slots[2].map = { Comp0 = hexBytes(%r) } tick(21)' % comp0(106))
    text = game.eval('readf("guest_inventory_k1.txt")')
    assert "WeightInventory|2|%s|1|0|1|1,2|Comp0=%s" % (PETROL, comp0(106)) in text
    game.run('PACK.slots, EQUIP.slots = {}, {} inv.reset() tick()')
    assert game.eval('PACK.slots[2].item == PETROL')
    assert list(game.eval('PACK.slots[2].bytes').values()) == [1, 2]
    assert amount_of(game, 'PACK.slots[2].map.Comp0') == 106
    # The game blanks a new slot's map a moment later: written again.
    game.run('PACK.slots[2].map.Comp0 = {} tick(1)')
    assert amount_of(game, 'PACK.slots[2].map.Comp0') == 106


def test_worn_backpack_saves_the_live_fill_and_wears_it_again(game):
    game.run(FILL)
    game.run('tick() put(EQUIP, 3, PETROL, 1) EQUIP.slots[3].map = { Comp0 = hexBytes(%r) } WORN_ON = true LIVE = 80 tick(21)'
             % comp0(106))
    text = game.eval('readf("guest_inventory_k1.txt")')
    assert "EquipmentComponent|3|%s|1|0|1||Comp0=%s" % (PETROL, comp0(80)) in text
    # Fuel used alone (counts, slots unchanged) is a change worth writing.
    game.run('LIVE = 55 tick(21)')
    assert "Comp0=" + comp0(55) in game.eval('readf("guest_inventory_k1.txt")')
    # Rejoin: through the backpack, a second later on the back with its fill.
    game.run('PACK.slots, EQUIP.slots = {}, {} WORN_ON = false inv.reset() tick()')
    assert game.eval('PACK.slots[0].item == PETROL')
    game.run('PACK.slots[0].map.Comp0 = {} tick(1)')
    assert game.eval('EQUIP.slots[3] ~= nil and EQUIP.slots[3].item == PETROL')
    assert amount_of(game, 'EQUIP.slots[3].map.Comp0') == 55


def test_an_empty_module_keeps_the_slot_amount(game):
    # Just put on, before peerinv.fillWorn filled it: 0 is not the fill.
    game.run(FILL)
    game.run('tick() put(EQUIP, 3, PETROL, 1) EQUIP.slots[3].map = { Comp0 = hexBytes(%r) } WORN_ON = true LIVE = 0 tick(21)'
             % comp0(106))
    assert "Comp0=" + comp0(106) in game.eval('readf("guest_inventory_k1.txt")')


def test_old_lines_without_the_map_still_load(game):
    game.run(FILL)
    old = "WeightInventory|2|%s|1|0|1|7,0,255\n" % PETROL
    game.run('writef("guest_inventory_k1.txt", %r) tick() tick(1) tick(21)' % (IRON40 + old))
    assert game.eval('PACK.slots[0].item == IRON and PACK.slots[2].item == PETROL')
    assert list(game.eval('PACK.slots[2].bytes').values()) == [7, 0, 255]
    assert game.eval('next(PACK.slots[2].map or {})') is None
    assert game.eval('readf("guest_inventory_k1.txt")') == IRON40 + old


def test_flush_waits_for_the_second_write(game):
    game.run(FILL)
    game.run('writef("guest_inventory_k1.txt", %r) tick()' % line("WeightInventory", 2, 106))
    assert game.eval('inv.flush("test")') is False
    game.run('tick(1)')
    assert game.eval('inv.flush("test")') is True
