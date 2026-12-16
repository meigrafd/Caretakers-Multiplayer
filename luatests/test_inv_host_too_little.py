"""The host loaded with only the photo drone the game gives on its own: the
mod's copy (lamp, pistol, backpack) was not put back because the count was not
0, and 20 s later the near empty player was written over it (user 2026-12-10)."""

from test_inv_flush import INV

COPY = ("#body|10.000|100.000\n"
        "EquipmentComponent|1|/Game/Items/Lamp.Lamp|1|1|30|\n"
        "WeightInventory|1|/Game/Items/Iron.Iron|3|0|1|\n"
        "WeightInventory|2|/Game/Items/Cloth.Cloth|3|0|1|\n"
        "WeightInventory|3|/Game/Items/Pistol.Pistol|1|0|1|\n"
        "VaultInventory|4|/Game/Items/Lamp.Lamp|1|0|30|\n")


def test_only_carried_lines_count(game):
    game.run(INV)
    game.run('writef("copy.txt", %r)' % COPY)
    assert game.eval('inv.carriedLines(DIR .. "copy.txt")') == 4


def test_a_drone_alone_is_too_little(game):
    game.run(INV)
    assert game.eval("inv.loadedTooLittle(1, 4)") is True
    assert game.eval("inv.loadedTooLittle(0, 1)") is True
    assert game.eval("inv.loadedTooLittle(0, 0)") is False
    # A few things used up or dropped since: no restore.
    assert game.eval("inv.loadedTooLittle(3, 4)") is False
    assert game.eval("inv.loadedTooLittle(1, 2)") is False


def test_the_host_is_never_put_back(game):
    """User 2026-12-13: put back at every load, the vault part failed each time
    and a save right after the load held the near empty player again. The
    game alone keeps the host's things; the copy stays as a backup."""
    game.run(INV)
    game.run('ROLE = "host"')
    game.run('writef("host_inventory_W.txt", %r)' % COPY)
    game.run('for _ = 1, 30 do tick(1) end')
    assert game.eval('next(PACK.slots) == nil') is True
    assert game.eval('next(EQUIP.slots) == nil') is True
    # Not written over with the near empty player, later either.
    game.run('for _ = 1, 5 do tick(30) end')
    assert game.eval('readf("host_inventory_W.txt")') == COPY
    assert game.eval('readf("host_inventory_W.txt.bak")') == COPY



def test_a_save_without_the_player_character_gets_the_copy_back(game):
    """User 2026-12-14: a world saved after a death and the mod's respawn
    held no player character (the game's NotPersistent tag); the load gave a
    new, empty player and prog.lua added the skills again. The game has none
    of the things then: the carried ones go back, the vault does not."""
    game.run(INV)
    game.run('ROLE = "host"')
    game.run('package.loaded.prog = { playerMissing = true }')
    game.run('writef("host_inventory_W.txt", %r)' % COPY)
    game.run('for _ = 1, 30 do tick(1) end')
    assert game.eval('next(PACK.slots) ~= nil') is True
    assert game.eval('readf("host_inventory_W.txt.putback")') is None
    assert any("held no player character" in l for l in game.eval("logs").values())
