"""The timed save reads the inventories over several turns: in one go it took
30-50 ms of a tick at the guests (reports 20261214). What was read is written
only if nothing changed meanwhile; a forced save still reads in one go."""

from test_inv_flush import INV

# Every look at the clock is 3 ms later: an inventory uses up the turn's time.
SLOW = INV + '''
put(PACK, 0, IRON, 40) put(EQUIP, 1, CLOTH, 1)
writef("guest_inventory_k1.txt", "WeightInventory|0|/Game/Items/Iron.Iron|40|0|1|\\nEquipmentComponent|1|/Game/Items/Cloth.Cloth|1|0|1|\\n")
tick()
local ms = 0
os.clock = function() ms = ms + 3 return T + ms / 1000 end
reads = {}
for _, inv in ipairs({ PACK, EQUIP }) do
    local get = inv.GetAllItems
    function inv:GetAllItems() reads[#reads + 1] = self.name return get(self) end
end
function file() return readf("guest_inventory_k1.txt") end
'''


def test_one_inventory_a_turn_and_the_file_at_the_end(game):
    game.run(SLOW)
    game.run('put(PACK, 2, CLOTH, 5) before = file() tick(21)')
    assert game.eval('#reads') == 1
    assert game.eval('file() == before')                    # nothing written yet
    game.run('tick(21.1)')
    assert game.eval('#reads') == 2
    assert "WeightInventory|2|/Game/Items/Cloth.Cloth|5" in game.eval('file()')
    # Done: the next turn reads nothing.
    game.run('tick(21.2)')
    assert game.eval('#reads') == 2


def test_a_change_while_reading_throws_the_pass_away(game):
    game.run(SLOW)
    game.run('put(PACK, 2, CLOTH, 5) before = file() tick(21)')
    # Moved from one inventory to the other between the two reads: the lines
    # read would hold the cloth twice.
    game.run('PACK.slots[2] = nil put(EQUIP, 3, CLOTH, 5) tick(21.1)')
    assert game.eval('file() == before')
    # Read again from the start at once, not 20 s later.
    game.run('tick(21.2) tick(21.3)')
    text = game.eval('file()')
    assert text.count("Cloth.Cloth|5") == 1 and "EquipmentComponent|3|" in text


def test_after_two_passes_thrown_away_it_is_read_in_one_go(game):
    game.run(SLOW)
    game.run('n = 5 put(PACK, 2, CLOTH, n) tick(21)')
    for t in (21.1, 21.2, 21.3):
        game.run('n = n + 1 put(PACK, 2, CLOTH, n) tick(%s)' % t)
    game.run('n = n + 1 put(PACK, 2, CLOTH, n) r0 = #reads tick(21.4)')
    assert game.eval('#reads - r0') == 2                    # both in this turn
    assert "Cloth.Cloth|%d" % game.eval('n') in game.eval('file()')


def test_a_forced_save_reads_in_one_go(game):
    game.run(SLOW)
    game.run('put(PACK, 2, CLOTH, 5) tick(21)')
    assert game.eval('#reads') == 1
    game.run('inv.flush("leaving")')
    assert "WeightInventory|2|/Game/Items/Cloth.Cloth|5" in game.eval('file()')
