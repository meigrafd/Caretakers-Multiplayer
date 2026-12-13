"""2026-12-12: the hotbar (PlayerState.ActionBar, an inventory whose slots
point at the player's things) is in the world save, so a guest got the
host's bar, order and macro slots. A guest's own is saved beside its
inventory file (.hotbar.txt) and put back after its things."""

from test_inv_flush import INV

BAR = r'''
BAR = newInv("ActionBar")
PC.PlayerState = { ActionBar = BAR }
function BAR:IsValid() return true end
'''


def test_hotbar_saved_and_put_back_in_its_order(game):
    game.run(INV + BAR)
    game.run('writef("guest_inventory_k1.txt", "WeightInventory|0|/Game/Items/Iron.Iron|40|0|1|\\n")')
    # Nothing saved yet: the bar is left alone, saved from then on.
    game.run('put(BAR, 0, LAMP, 1) tick() for i = 1, 3 do tick() end')
    assert game.eval('BAR.cleared') is None
    assert game.eval('table.concat(logs, "\\n")').find("hotbar: nothing saved") >= 0
    # The player orders it anew; the next save writes it.
    game.run('BAR.slots = {} put(BAR, 2, LAMP, 1) put(BAR, 5, IRON, 0) inv.flush("test")')
    text = game.eval('readf("guest_inventory_k1.hotbar.txt")')
    assert text == "2|/Game/Items/Lamp.Lamp|1|0|1\n5|/Game/Items/Iron.Iron|0|0|1\n"
    # Next join: the host's bar again in the world, the guest's put back.
    game.run('inv.reset() BAR.slots = {} BAR.cleared = nil put(BAR, 0, CLOTH, 1) tick() for i = 1, 3 do tick() end')
    assert game.eval('BAR.cleared') is True
    assert game.eval('BAR.slots[2].item == LAMP and BAR.slots[5].item == IRON and BAR.slots[0] == nil')


def test_host_bar_untouched(game):
    game.run(INV + BAR)
    game.run('ROLE = "host" put(BAR, 0, LAMP, 1) for i = 1, 5 do tick() end')
    assert game.eval('BAR.cleared') is None
    assert game.eval('readf("guest_inventory_k1.hotbar.txt")') is None
