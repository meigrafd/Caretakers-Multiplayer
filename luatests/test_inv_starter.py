"""A guest with nothing saved started with an empty inventory: no head light
while the host had one, and emptying destroyed the worn head light's actor
just before both guests' games crashed on their first join (players' report
2026-12-10). It now keeps the start kit from the host's character in the
save where it is, and gets a head light the save has not got."""

from test_inv_flush import INV

HL = "/Game/Data/Assets/Equipment/Head/DA_Equipment_HeadLight.DA_Equipment_HeadLight"
RT = "/Game/Data/Assets/Equipment/Hands/DA_Equipment_RepairTool.DA_Equipment_RepairTool"
KIT = INV + '''
HL = item(%r)
RT = item(%r)
''' % (HL, RT)


def test_start_kit_stays_where_it_is_and_the_rest_goes(game):
    game.run(KIT)
    game.run('''
        put(EQUIP, 1, HL, 1) put(EQUIP, 2, CLOTH, 1)
        put(PACK, 0, IRON, 40) put(PACK, 3, RT, 1) put(PACK, 4, HL, 1)
        tick()
    ''')
    # The worn head light was never emptied out of its slot.
    assert game.eval('EQUIP.cleared') is None
    assert game.eval('EQUIP.slots[1].item == HL')
    assert game.eval('EQUIP.slots[2]') is None
    assert game.eval('PACK.slots[3].item == RT')
    # One of each: the second head light and the host's iron are gone.
    assert game.eval('PACK.slots[0] == nil and PACK.slots[4] == nil')
    assert any("starting with the start kit" in l for l in game.eval('logs').values())


def test_inventory_without_kit_items_is_emptied_as_before(game):
    game.run(KIT)
    game.run('put(EQUIP, 1, HL, 1) put(PACK, 0, IRON, 40) tick()')
    assert game.eval('PACK.cleared') is True
    assert game.eval('EQUIP.cleared') is None


def test_missing_head_light_is_given_and_worn(game):
    game.run(KIT)
    game.run('put(PACK, 0, IRON, 40) tick() T = T + 2 tick()')
    assert game.eval('EQUIP.slots[1] and EQUIP.slots[1].item == HL')
    assert game.eval('next(PACK.slots)') is None
    # Written as the guest's own from then on.
    game.run('tick(21)')
    assert HL in game.eval('readf("guest_inventory_k1.txt")')


def test_a_start_kit_that_does_not_load_is_not_carried_or_kept_aside(game):
    game.run(INV)
    game.run('put(PACK, 0, IRON, 40) tick() tick(21)')
    assert game.eval('readf("guest_inventory_k1.txt")') == "\n"
    assert game.eval('readf("guest_inventory_k1.missing.txt")') is None


def test_a_saved_file_still_empties_everything(game):
    game.run(KIT)
    game.run('''
        put(EQUIP, 1, HL, 1)
        writef("guest_inventory_k1.txt", "WeightInventory|0|/Game/Items/Iron.Iron|40|0|1|\\n")
        tick()
    ''')
    assert game.eval('EQUIP.cleared') is True
    assert game.eval('EQUIP.slots[1]') is None
    assert game.eval('PACK.slots[0].item == IRON')


BODY = '''
PM = { amount = 40, max = 100 }
function PM:GetResourceAmount() return self.amount end
function PM:GetMaxResourceAmount() return self.max end
function PM:AddResource(_, n) self.amount = self.amount + n return n end
function PM:RemoveResource(_, n) self.amount = self.amount - n end
SURVIVAL = { health = 3 }
function SURVIVAL:HasAttribute() return true end
function SURVIVAL:GetAttributeMaxValue(_, o) o.OutValue = 10 return true end
function SURVIVAL:SetAttributeValue(_, v) self.health = v end
PAWN.PlayerModuleComponent = PM
function PAWN:GetComponentByClass() return SURVIVAL end
'''


def test_a_new_guest_starts_with_full_battery_and_health(game):
    """The guests had the host's battery and health from the host's save
    (user 2026-12-10)."""
    game.run(KIT + BODY)
    game.run('put(PACK, 0, IRON, 40) tick()')
    assert game.eval('PM.amount') == 100
    assert game.eval('SURVIVAL.health') == 10


def test_a_guest_with_its_body_saved_gets_its_own_values(game):
    game.run(KIT + BODY)
    game.run('''
        writef("guest_inventory_k1.txt", "#body|70.000|6.000\\nWeightInventory|0|/Game/Items/Iron.Iron|40|0|1|\\n")
        tick()
    ''')
    assert game.eval('PM.amount') == 70
    assert game.eval('SURVIVAL.health') == 6


def test_a_guest_file_without_its_body_gives_full_values(game):
    """Guest files written before 0.3.28 had no body line."""
    game.run(KIT + BODY)
    game.run('''
        writef("guest_inventory_k1.txt", "WeightInventory|0|/Game/Items/Iron.Iron|40|0|1|\\n")
        tick()
    ''')
    assert game.eval('PM.amount') == 100
    assert game.eval('SURVIVAL.health') == 10


def test_a_guest_saves_its_body(game):
    game.run(KIT + BODY)
    game.run('''
        function SURVIVAL:GetAttributeValue(_, o) o.OutValue = self.health end
        function SURVIVAL:IsDead() return false end
        put(PACK, 0, IRON, 40) tick() tick(21)
    ''')
    assert "#body|100.000|10.000" in game.eval('readf("guest_inventory_k1.txt")')


def test_a_body_line_written_until_0_3_30_is_still_read(game):
    # The line was "#kropp|battery|health" then.
    game.run(KIT + BODY)
    game.run('''
        writef("guest_inventory_k1.txt", "#kropp|70.000|6.000\\nWeightInventory|0|/Game/Items/Iron.Iron|40|0|1|\\n")
        tick()
    ''')
    assert game.eval('SURVIVAL.health') == 6
