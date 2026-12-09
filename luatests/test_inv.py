"""Audit #20: inv.lua with fake inventories. A line the guest's restore could
neither put back nor lay down (an item that does not load, AddToSlot giving
0, no free slot) was gone from the file with the first write 20 s later. It
is now carried on in both guest files (WeightInventory lines into a free
slot, "ledig") and tried again at every load. The snapshot's line format is
checked against restore's pattern by a round trip."""

from test_inv_flush import INV, IRON40

GONE = "WeightInventory|1|/Game/Items/Gone.Gone|2|0|1|\n"
GONE_LEDIG = "WeightInventory|ledig|/Game/Items/Gone.Gone|2|0|1|\n"


def test_round_trip_keeps_count_flags_and_state(game):
    game.run(INV)
    game.run('''
        tick()                      -- nothing saved yet: starts empty
        put(PACK, 0, IRON, 40) put(PACK, 4, LAMP, 1, { 7, 0, 255 }) PACK.slots[4].flags = 3
        put(EQUIP, 2, CLOTH, 1)
        tick(21)
        PACK.slots, EQUIP.slots = {}, {}
        inv.reset() tick() tick(2)
    ''')
    assert game.eval('PACK.slots[0].item == IRON and PACK.slots[0].count == 40')
    assert game.eval('PACK.slots[4].item == LAMP and PACK.slots[4].flags == 3')
    assert list(game.eval('PACK.slots[4].bytes').values()) == [7, 0, 255]
    # The worn cloth went through the backpack back to its own slot.
    assert game.eval('EQUIP.slots[2].item == CLOTH')
    game.run('tick(21)')
    text = game.eval('readf("guest_inventory_k1.txt")')
    assert "WeightInventory|4|/Game/Items/Lamp.Lamp|1|3|1|7,0,255" in text
    assert "EquipmentComponent|2|/Game/Items/Cloth.Cloth|1|0|1|" in text


def test_item_that_does_not_load_is_carried_in_both_files(game):
    game.run(INV)
    game.run('writef("guest_inventory_k1.txt", %r) tick() tick(21)' % (IRON40 + GONE))
    assert game.eval('readf("guest_inventory_k1.txt")') == IRON40 + GONE_LEDIG
    assert game.eval('readf("guest_inventory_n1.txt")') == IRON40 + GONE_LEDIG
    # Still there after the next load and write.
    game.run('inv.reset() tick() tick(21)')
    assert game.eval('readf("guest_inventory_k1.txt")') == IRON40 + GONE_LEDIG


def test_add_to_slot_zero_is_carried(game):
    game.run(INV)
    game.run('writef("guest_inventory_k1.txt", %r) PACK.refuse = true tick() tick(21)' % IRON40)
    assert game.eval('readf("guest_inventory_k1.txt")') == IRON40.replace("|0|", "|ledig|", 1)


def test_carried_item_that_loads_later_is_there_exactly_once(game):
    game.run(INV)
    game.run('writef("guest_inventory_k1.txt", %r) tick() tick(21)' % (IRON40 + GONE))
    game.run('item("/Game/Items/Gone.Gone") inv.reset() tick() tick(21)')
    assert game.eval('readf("guest_inventory_k1.txt")') == IRON40 + GONE


def test_no_free_slot_carries_without_adding(game):
    game.run(INV)
    game.run('''
        writef("guest_inventory_k1.txt", %r)
        ADDS = 0
        local add = PACK.AddToSlot
        PACK.AddToSlot = function(...) ADDS = ADDS + 1 return add(...) end
        PACK.full = true
        tick() tick(21)
    ''' % (IRON40 + GONE_LEDIG.replace("Gone.Gone", "Cloth.Cloth").replace("Items/Gone", "Items/Cloth")))
    assert game.eval('ADDS') == 1                                   # the iron only
    assert game.eval('readf("guest_inventory_k1.txt")') == IRON40 + "WeightInventory|ledig|/Game/Items/Cloth.Cloth|2|0|1|\n"


def test_other_lines_are_carried_unchanged(game):
    game.run(INV)
    odd = "HotbarInventory|3|/Game/Items/Iron.Iron|1|0|1|\nnot a line\n"
    worn = "EquipmentComponent|2|/Game/Items/Gone.Gone|1|0|1|\n"
    game.run('writef("guest_inventory_k1.txt", %r) tick() tick(21)' % (IRON40 + odd + worn))
    assert game.eval('readf("guest_inventory_k1.txt")') == IRON40 + odd + worn


def test_worn_item_laid_on_the_ground_is_not_carried(game):
    game.run(INV)
    game.run('''
        SPAWNED = 0
        local find = StaticFindObject
        StaticFindObject = function(p)
            if p == "/Script/Voyage.Default__VoyageInventoryUtils" then
                return { SpawnActorsForItems = function() SPAWNED = SPAWNED + 1 end }
            end
            return find(p)
        end
        PAWN.K2_GetActorLocation = function() return { X = 0, Y = 0, Z = 0 } end
        PAWN.GetActorForwardVector = function() return { X = 1, Y = 0, Z = 0 } end
        PAWN.GetWorld = function() return {} end
        FindObjects = function() return {} end
        PACK.full = true
        writef("guest_inventory_k1.txt", "EquipmentComponent|2|/Game/Items/Lamp.Lamp|1|0|1|\\n")
        tick() tick(21)
    ''')
    assert game.eval('SPAWNED') == 1
    assert game.eval('readf("guest_inventory_k1.txt")') == "\n"


def test_restore_that_throws_keeps_the_file_byte_for_byte(game):
    game.run(INV)
    game.run('''
        writef("guest_inventory_k1.txt", %r)
        local find = StaticFindObject
        StaticFindObject = function(p)
            if p == "/Game/Items/Gone.Gone" and BREAK then error("asset load") end
            return find(p)
        end
        BREAK = true
        tick() put(PACK, 5, LAMP, 1) tick(21) tick(21)
    ''' % (IRON40 + GONE))
    assert game.eval('readf("guest_inventory_k1.txt")') == IRON40 + GONE
    game.run('BREAK = false inv.reset() tick() tick(21)')
    assert game.eval('readf("guest_inventory_k1.txt")') == IRON40 + GONE_LEDIG


def test_vault_line_of_the_own_host_file_is_not_carried(game):
    game.run(INV)
    game.run('''ORIGIN = "Min"
        writef("host_inventory_Min.txt", "PlayerVault|0|/Game/Items/Iron.Iron|5|0|1|\\n" .. %r)
        tick() tick(21)''' % IRON40)
    assert game.eval('readf("guest_inventory_k1.txt")') == IRON40


def test_vehicle_pawn_writes_nothing(game):
    game.run(INV)
    game.run('writef("guest_inventory_k1.txt", %r) tick() PAWN.isChar = false PACK.slots = {} tick(21) tick(21)' % IRON40)
    assert game.eval('readf("guest_inventory_k1.txt")') == IRON40


def test_a_write_that_could_not_open_the_file_is_tried_again(game):
    # Review L11: the fingerprint was taken as written before the file was
    # opened; unchanged, the next writes were skipped for FULL_EVERY s.
    game.run(INV)
    game.run('''
        local open = io.open
        io.open = function(p, mode)
            if FAILW and mode == "w" and p:find("guest_inventory_k1.txt", 1, true) then FAILW = false return nil end
            return open(p, mode)
        end
        tick() put(PACK, 0, IRON, 40)
        FAILW = true tick(21)
    ''')
    assert game.eval('FAILW') is False
    assert game.eval('readf("guest_inventory_k1.txt")') != IRON40
    game.run('tick(21)')
    assert game.eval('readf("guest_inventory_k1.txt")') == IRON40


def test_files_by_their_old_names_are_renamed_and_read(game):
    # Until 0.3.28: inv_<key>.txt (.saknas.txt beside it) and spelare_<world>.txt.
    game.run(INV)
    game.run('writef("inv_k1.txt", %r) writef("inv_k1.saknas.txt", "x\\n") tick() tick(21)' % IRON40)
    assert game.eval('readf("inv_k1.txt")') is None and game.eval('readf("inv_k1.saknas.txt")') is None
    assert game.eval('readf("guest_inventory_k1.txt")') == IRON40
    assert game.eval('readf("guest_inventory_k1.missing.txt")') == "x\n"
    assert game.eval('PACK.slots[0].item == IRON and PACK.slots[0].count == 40')
