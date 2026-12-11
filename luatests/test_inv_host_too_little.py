"""The host loaded with only the photo drone the game gives on its own: the
mod's copy (lamp, pistol, backpack) was not put back because the count was not
0, and 20 s later the near empty player was written over it (user 2026-12-10)."""

from test_inv_flush import INV

COPY = ("#kropp|10.000|100.000\n"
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
