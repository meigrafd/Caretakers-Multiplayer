"""power.lua's giveAway (audit #34): the game that hands a removed cable over
destroys its real cable and sends the remover what it cost: the cable's own
ItemsConsumed, or a piece a metre for one that says none. (It used to unplug
the cable into its own inventory and send, 3 s later, whatever that had grown
by: two removers within 3 s got both refunds in one give; and a cable without a
cost was never reeled in and stayed behind loose.) Mocks from
test_power_kept_real.py."""
from test_power_gate import SETUP
from test_power_kept_real import EXTRA

GIVE = '''
delayed = {}
ExecuteInGameThreadWithDelay = function(ms, fn) delayed[#delayed + 1] = fn end
logs = {}
cableItem = obj("/Game/Items/Cable.Cable")
utils = obj("/Script/Voyage.Default__VoyageInventoryUtils")
function utils:FindItemForActor() return cableItem end
power.peers.find = function(slot) return guests[slot] end
-- This player's inventory: it changes on its own (the player reels in a
-- cable of the same kind) while a refund is under way.
removed = {}
inv = obj("/Game/L.L:Inv_1", { n = 10 })
function inv:get() return self end
function inv:GetNumItems() return self.n end
function inv:GetFName() return name("Inv_1") end
function inv:RemoveItem(it, k) removed[#removed + 1] = k self.n = self.n - k return k end
function pawn:K2_GetComponentsByClass() return { inv } end
function gives()
    local out = {}
    for _, s in ipairs(sent) do if s[2]:sub(1, 5) == "give|" then out[#out + 1] = s[1] .. "|" .. s[2] end end
    return table.concat(out, ";")
end
'''


def _setup(game, me=1, others=(2, 3)):
    game.run(SETUP)
    game.run(EXTRA)
    game.run(f'players({me}, {{ {", ".join(str(s) for s in others)} }})')
    game.run('poll() poll()')
    game.run(GIVE)
    return game.lua.globals()


def _n(game, name):
    return int(game.eval(f'#{name}'))


def test_two_removers_each_get_their_own_cable_at_once(game):
    _setup(game)
    game.run('c1.ItemsConsumed, c2.ItemsConsumed = 4, 6')
    assert game.eval('fakeProps.goneHook(c1, "101", 2)') is True
    game.run('inv.n = inv.n + 3')                 # this player reels in one of its own
    assert game.eval('fakeProps.goneHook(c2, "102", 3)') is True
    assert game.eval('gives()') == "2|give|/Game/Items/Cable.Cable|4;3|give|/Game/Items/Cable.Cable|6"
    assert _n(game, 'destroyed') == 2 and _n(game, 'released') == 0 and _n(game, 'reeled') == 0
    assert _n(game, 'delayed') == 0 and _n(game, 'removed') == 0


def test_a_fractional_amount_is_sent_whole(game):
    _setup(game)
    game.run('c1.ItemsConsumed = 4.7')
    game.run('fakeProps.goneHook(c1, "101", 2)')
    assert game.eval('gives()') == "2|give|/Game/Items/Cable.Cable|4"


def test_a_cable_without_a_cost_is_paid_by_its_length_and_goes_too(game):
    _setup(game)
    game.run('c1.ItemsConsumed = 0 c1.Cable = c1.Cable or {} c1.Cable.CableLength = 1500')
    game.run('fakeProps.goneHook(c1, "101", 2)')
    assert game.eval('gives()') == "2|give|/Game/Items/Cable.Cable|15"
    assert _n(game, 'destroyed') == 1 and _n(game, 'reeled') == 0 and _n(game, 'released') == 0


def test_a_remover_who_has_left_leaves_the_cable_to_this_player(game):
    _setup(game)
    game.run('''
    c1.ItemsConsumed = 4 got = {}
    function inv:AddItems(items) for it, n in pairs(items) do got[#got + 1] = it.path .. "|" .. n end end
    function controller:GetInventoryComponent() return inv end
    ''')
    game.run('fakeProps.goneHook(c1, "101", 5)')
    assert _n(game, 'destroyed') == 1
    assert game.eval('gives()') == "" and game.eval('got[1]') == "/Game/Items/Cable.Cable|4"


def test_both_ends_out_at_the_other_is_no_removal(game):
    # The other pulled both ends out: the cable lies there, here as well. Only
    # its gone (picked up for good) hands it over.
    _setup(game)
    game.run('c1.ItemsConsumed = 5')
    game.run('cableFrom(2, "i101", "-", "-")')
    assert game.eval('gives()') == "" and _n(game, 'destroyed') == 0
    assert game.eval('next(c1.socks)') is None
    game.run('fakeProps.goneHook(c1, "101", 2)')
    assert game.eval('gives()') == "2|give|/Game/Items/Cable.Cable|5"
    assert _n(game, 'destroyed') == 1


def test_a_mooring_line_is_never_given(game):
    _setup(game)
    game.run('c1.ItemsConsumed, c1.bMooringCable = 4, true')
    game.run('fakeProps.goneHook(c1, "101", 2)')
    assert game.eval('gives()') == "" and _n(game, 'destroyed') == 1
