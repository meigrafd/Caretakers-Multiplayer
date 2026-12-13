"""Audit #20: inv.lua with fake inventories. A line the guest's restore could
neither put back nor lay down (an item that does not load, AddToSlot giving
0, no free slot) was gone from the file with the first write 20 s later. It
is now carried on in both guest files (WeightInventory lines into a free
slot, "free") and tried again at every load. The snapshot's line format is
checked against restore's pattern by a round trip."""

from test_inv_flush import INV, IRON40

GONE = "WeightInventory|1|/Game/Items/Gone.Gone|2|0|1|\n"
GONE_FREE = "WeightInventory|free|/Game/Items/Gone.Gone|2|0|1|\n"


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
    assert game.eval('readf("guest_inventory_k1.txt")') == IRON40 + GONE_FREE
    assert game.eval('readf("guest_inventory_n1.txt")') == IRON40 + GONE_FREE
    # Still there after the next load and write.
    game.run('inv.reset() tick() tick(21)')
    assert game.eval('readf("guest_inventory_k1.txt")') == IRON40 + GONE_FREE


def test_add_to_slot_zero_is_carried(game):
    game.run(INV)
    game.run('writef("guest_inventory_k1.txt", %r) PACK.refuse = true tick() tick(21)' % IRON40)
    assert game.eval('readf("guest_inventory_k1.txt")') == IRON40.replace("|0|", "|free|", 1)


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
    ''' % (IRON40 + GONE_FREE.replace("Gone.Gone", "Cloth.Cloth").replace("Items/Gone", "Items/Cloth")))
    assert game.eval('ADDS') == 1                                   # the iron only
    assert game.eval('readf("guest_inventory_k1.txt")') == IRON40 + "WeightInventory|free|/Game/Items/Cloth.Cloth|2|0|1|\n"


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
    assert game.eval('readf("guest_inventory_k1.txt")') == IRON40 + GONE_FREE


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


def test_a_file_under_the_old_name_key_is_renamed_and_read(game):
    # Until 0.3.30 the key by the host's player name began with namn_.
    game.run(INV)
    game.run('KEY, NAMEKEY = "k9", "name_Al_W"')
    game.run('writef("guest_inventory_namn_Al_W.txt", %r) writef("guest_inventory_namn_Al_W.missing.txt", "x\\n") tick() tick(21)' % IRON40)
    assert game.eval('readf("guest_inventory_namn_Al_W.txt")') is None
    assert game.eval('readf("guest_inventory_namn_Al_W.missing.txt")') is None
    assert game.eval('readf("guest_inventory_name_Al_W.txt")') == IRON40
    assert game.eval('PACK.slots[0].item == IRON and PACK.slots[0].count == 40')


def test_a_file_from_before_0_3_28_under_the_old_name_key_is_renamed_too(game):
    game.run(INV)
    game.run('KEY, NAMEKEY = "k9", "name_Al_W"')
    game.run('writef("inv_namn_Al_W.txt", %r) tick() tick(21)' % IRON40)
    assert game.eval('readf("inv_namn_Al_W.txt")') is None
    assert game.eval('readf("guest_inventory_name_Al_W.txt")') == IRON40


# The host says what the player holds at M.CHECK_AT seconds after the load ----


def after_load_lines(game):
    """The log's "s after the load" holdings lines."""
    return [l for l in game.eval("logs").values() if "after the load" in l]


def test_the_host_says_what_the_player_holds_after_the_load(game):
    game.run(INV)
    game.run('''
        ROLE = "host"
        VAULT = newInv("PlayerVault") VAULT.Type = 2
        PAWN.K2_GetComponentsByClass = function() return { PACK, EQUIP, VAULT } end
        put(PACK, 0, IRON, 40) put(PACK, 1, CLOTH, 2)
        put(EQUIP, 0, LAMP, 1) put(VAULT, 0, IRON, 5)
        tick() tick(1) tick(4)
    ''')
    held = "WeightInventory 2, EquipmentComponent 1, PlayerVault 1"
    lines = after_load_lines(game)
    assert len(lines) == 2
    assert any(l == "player: 1 s after the load (before the restore check): " + held for l in lines)
    assert any(l == "player: 5 s after the load (before the restore check): " + held for l in lines)


def test_each_mark_is_said_once(game):
    game.run(INV)
    game.run('ROLE = "host" tick() for i = 1, 4 do tick(1) end')
    assert len([l for l in game.eval("logs").values() if "1 s after the load" in l]) == 1


def test_after_the_restore_check_the_lines_say_so(game):
    game.run(INV)
    game.run('ROLE = "host" tick() tick(21) for i = 1, 4 do tick(1) end')
    lines = [l for l in game.eval("logs").values() if "25 s after the load" in l]
    assert len(lines) == 1
    assert "after the restore check" in lines[0]


def test_a_new_world_starts_the_marks_again(game):
    game.run(INV)
    game.run('ROLE = "host" tick() tick(1)')
    assert len([l for l in game.eval("logs").values() if "1 s after the load" in l]) == 1
    game.run('inv.reset() logs = {} tick() tick(1)')
    assert after_load_lines(game) == [
        "player: 1 s after the load (before the restore check): WeightInventory 0, EquipmentComponent 0"]


def test_a_guest_says_nothing_of_this(game):
    game.run(INV)
    game.run('put(PACK, 0, IRON, 40) tick() tick(21) tick(30)')
    assert after_load_lines(game) == []
