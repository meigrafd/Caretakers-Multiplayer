"""power.lua's giveAway (audit #34): the game that hands a removed cable over
destroys its real cable and sends the remover the cable's own ItemsConsumed.
It used to unplug the cable into its own inventory and send, 3 s later,
whatever that inventory had grown by: two removers within 3 s got both
refunds in one give, and a cable the player reeled in meanwhile went too.
Without a recipient or a readable amount the old way stays. Mocks from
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


def test_nothing_consumed_falls_back_to_unplugging(game):
    _setup(game)
    game.run('c1.ItemsConsumed = 0')
    game.run('fakeProps.goneHook(c1, "101", 2)')
    assert game.eval('gives()') == ""
    assert _n(game, 'released') > 0 and _n(game, 'destroyed') == 0
    assert _n(game, 'delayed') == 1


def test_unknown_recipient_falls_back_and_keeps_the_cable_here(game):
    _setup(game)
    game.run('c1.ItemsConsumed = 4')
    game.run('fakeProps.goneHook(c1, "101", 5)')
    assert _n(game, 'released') > 0 and _n(game, 'destroyed') == 0
    game.run('inv.n = inv.n + 4 for _, fn in ipairs(delayed) do fn() end')
    assert game.eval('gives()') == "" and _n(game, 'removed') == 0


def test_unplugged_through_the_copy_destroys_and_lets_the_gone_go_out(game):
    # applyCable's path: both ends out at the remover's copy. The removal
    # here is sent as gone on purpose (props.lua), so it is not suppressed.
    _setup(game)
    game.run('c1.ItemsConsumed = 5')
    game.run('cableFrom(2, "i101", "-", "-")')
    assert game.eval('gives()') == "2|give|/Game/Items/Cable.Cable|5"
    assert _n(game, 'destroyed') == 1 and _n(game, 'suppressed') == 0
    assert _n(game, 'released') == 0


def test_a_mooring_line_is_never_given(game):
    _setup(game)
    game.run('c1.ItemsConsumed, c1.bMooringCable = 4, true')
    game.run('fakeProps.goneHook(c1, "101", 2)')
    assert game.eval('gives()') == "" and _n(game, 'destroyed') == 1


def test_the_fallback_refunds_the_rest_of_the_length_to_the_remover_only(game):
    # Upstream 0.2.45: the game's unplug gives back a stub of the cable; the
    # rest of its length (CableLength, cm) is sent too, to the player who
    # removed it, never to the others.
    _setup(game)
    game.run('c1.ItemsConsumed = 0')
    game.run('c1.Cable = c1.Cable or {} c1.Cable.CableLength = 1500')
    game.run('fakeProps.goneHook(c1, "101", 2)')
    game.run('inv.n = inv.n + 4 for _, fn in ipairs(delayed) do fn() end')
    assert game.eval('gives()') == "2|give|/Game/Items/Cable.Cable|4;2|give|/Game/Items/Cable.Cable|11"


def test_the_fallback_without_a_pawn_before_sends_the_length_and_takes_nothing(game):
    # Measuring needs the same inventories before and after: with no pawn at
    # "before", its whole stock looked like growth 3 s later and was taken
    # from this player and sent. Now the cable's length goes instead.
    _setup(game)
    game.run('c1.ItemsConsumed = 0')
    game.run('c1.Cable = c1.Cable or {} c1.Cable.CableLength = 1500')
    game.run('realPawn = pawn pawn = nil fakeProps.goneHook(c1, "101", 2) pawn = realPawn')
    game.run('inv.n = inv.n + 4 for _, fn in ipairs(delayed) do fn() end')
    assert _n(game, 'removed') == 0
    assert game.eval('gives()') == "2|give|/Game/Items/Cable.Cable|15"
