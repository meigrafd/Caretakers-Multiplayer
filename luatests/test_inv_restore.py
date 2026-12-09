"""Audit #19: a guest restore that broke off (or found no inventories) was
followed 20 s later by a write over the only copy of the guest's things.
Now a broken restore locks the guest's file until the next world load, and
lines that could not be put back are kept in guest_inventory_<key>.missing.txt."""

from test_inv_flush import INV, IRON40

TWO = IRON40 + "WeightInventory|1|/Game/Items/Cloth.Cloth|3|0|1|\n"


def test_clean_restore_writes_as_before(game):
    game.run(INV)
    game.run('writef("guest_inventory_k1.txt", %r) tick() tick(21)' % TWO)
    assert game.eval('readf("guest_inventory_k1.txt")') == TWO
    assert game.eval('readf("guest_inventory_k1.missing.txt")') is None


def test_broken_restore_keeps_the_file_until_the_next_load(game):
    game.run(INV)
    game.run('writef("guest_inventory_k1.txt", %r) PACK.throwNext = true' % TWO.replace("|1|/Game/Items/Cloth", "|ledig|/Game/Items/Cloth"))
    game.run('tick() tick(21) tick(21) ok = inv.flush("test")')
    assert game.eval('ok') is False
    assert game.eval('readf("guest_inventory_k1.txt")') == TWO.replace("|1|/Game/Items/Cloth", "|ledig|/Game/Items/Cloth")
    assert game.eval('readf("guest_inventory_n1.txt")') is None
    # A new world load tries again.
    game.run('PACK.throwNext = false inv.reset() tick()')
    assert game.eval('PACK.slots[1].item == CLOTH')
    game.run('tick(21)')
    assert game.eval('readf("guest_inventory_k1.txt")') == TWO


def test_no_inventories_locks_the_file(game):
    game.run(INV)
    game.run('writef("guest_inventory_k1.txt", %r) COMPS_THROW = true tick() COMPS_THROW = false' % TWO)
    # The guest still wears the host's things: never written as its own.
    game.run('put(PACK, 0, LAMP, 1) tick(21) tick(21)')
    assert game.eval('readf("guest_inventory_k1.txt")') == TWO


def test_lines_not_put_back_are_kept_aside(game):
    game.run(INV)
    game.run('writef("guest_inventory_k1.txt", %r) PACK.refuse = true tick()' % TWO)
    assert game.eval('readf("guest_inventory_k1.missing.txt")') == TWO
    # A second load that misses them again adds them again.
    game.run('inv.reset() tick()')
    assert game.eval('readf("guest_inventory_k1.missing.txt")') == TWO + TWO


def test_own_origin_vault_lines_neither_lock_nor_go_aside(game):
    game.run(INV)
    game.run('''ORIGIN = "Min"
        writef("host_inventory_Min.txt", "#kropp|50.000|80.000\\nPlayerVault|0|/Game/Items/Iron.Iron|5|0|1|\\n" .. %r)
        tick()''' % IRON40)
    assert game.eval('PACK.slots[0].item == IRON')
    assert game.eval('readf("guest_inventory_k1.missing.txt")') is None
    game.run('tick(21)')
    assert game.eval('readf("guest_inventory_k1.txt")') == IRON40


def test_former_guest_of_the_copys_first_host_gets_its_things_back(game):
    # Audit #22: C in B's copy "A-W" of A's world W, its things in the name
    # file written as A's guest in W.
    game.run(INV)
    game.run('''COPYKEYS = { "namn_A_W", "namn_x_y" }
        writef("guest_inventory_namn_A_W.txt", %r) tick()''' % IRON40)
    assert game.eval('PACK.slots[0].item == IRON')
    assert any("namn_A_W" in l and "kopia" in l for l in [game.eval("logs[%d]" % i) for i in range(1, game.eval("#logs") + 1)])
    game.run('tick(21)')
    assert game.eval('readf("guest_inventory_k1.txt")') == IRON40
    assert game.eval('readf("guest_inventory_namn_A_W.txt")') == IRON40


def test_own_keys_come_before_the_copy_name_keys(game):
    game.run(INV)
    game.run('''COPYKEYS = { "namn_A_W" }
        writef("guest_inventory_namn_A_W.txt", %r)
        writef("guest_inventory_k1.txt", %r) tick()''' % (TWO, IRON40))
    assert game.eval('PACK.slots[0].item == IRON')
    assert game.eval('PACK.slots[1]') is None                  # not the copy key's file
