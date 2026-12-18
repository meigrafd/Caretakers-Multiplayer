"""boat.lua, who moves a boat (audit #52): the round and slot rule of adopt
(higher round wins, the lower slot with the same round), whatever order the
lines are handled in; the round carried by states (field 21), bclaim and bhp;
the owner telling a sender with an old round (own.correct); a guest believing
the host over a silent owner (own.hostSays); M.claim; and M.peerLeft, where
only the host takes a gone player's boat.

The real module is loaded; what it keeps per boat is read through
debug.getupvalue (owner, own, remote), so a rename of those breaks the test.
Paths that need the boat actor (hull physics, holds) are not run here."""
import itertools

import pytest

from conftest import table

SETUP = '''
package.preload.UEHelpers = function() return {} end
function LoopInGameThreadWithDelay() end
clock = 100
logs, sent = {}, {}
net = { HOST = 1 }
function net.send(...) sent[#sent + 1] = table.concat({ "all", ... }, "|") end
function net.sendTo(slot, ...) sent[#sent + 1] = table.concat({ slot, ... }, "|") end
boat = require("boat")
function upval(fn, name)
    local i = 1
    while true do
        local n, v = debug.getupvalue(fn, i)
        if not n then return nil end
        if n == name then return v, i end
        i = i + 1
    end
end
function start(me, host)
    net.me = me
    boat.reset()
    boat.init(net, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end, function() return {} end,
        function() return clock end, host)
    sent = {}
end
function round(key) local o = upval(boat.handle, "owner")[key] return o and o.epoch or 0 end
function claim(from, key, e) boat.handle({ "bclaim", "1", key, tostring(e), from = from }) end
function bhp(from, key, e) boat.handle({ "bhp", "1", key, "500", tostring(e), from = from }) end
-- A state line (boat): fields 4-13 the pose and speeds, 16 the sender's
-- clock, 21 the round (nil: a sender from before rounds, round 0).
seq = 0
function state(from, key, e, st)
    seq = seq + 1
    local m = { "boat", tostring(seq), key, "100", "200", "0", "0", "90", "0", "0", "0", "0", "0", "0", "0",
        string.format("%.3f", st or clock), "0", "0", "0", "", e and tostring(e) or nil, "0", from = from }
    if not e then m[22] = nil end
    boat.handle(m)
end
'''

KEY = "id77"


def _start(game, me=1, host=True):
    game.run(SETUP)
    game.run(f'start({me}, {"true" if host else "false"})')


def _sent(game):
    return table(game.eval('sent'))


def _owner(game, key=KEY):
    return game.eval(f'boat.controller("{key}")'), game.eval(f'round("{key}")')


def test_before_anyone_drove_the_host_moves_the_boat(game):
    _start(game, me=4, host=False)
    assert _owner(game) == (1, 0)
    assert game.eval(f'boat.peerControls("{KEY}")') is True


def test_the_higher_round_wins_and_the_lower_slot_within_a_round(game):
    _start(game)
    game.run(f'claim(5, "{KEY}", 1)')
    assert _owner(game) == (5, 1)
    game.run(f'claim(3, "{KEY}", 1)')
    assert _owner(game) == (3, 1)
    game.run(f'claim(7, "{KEY}", 1)')            # same round, higher slot
    assert _owner(game) == (3, 1)
    game.run(f'claim(8, "{KEY}", 2)')            # a round up
    assert _owner(game) == (8, 2)
    game.run(f'state(2, "{KEY}", 1)')            # an older round, even from a lower slot
    assert _owner(game) == (8, 2)
    # The host does not own it: it tells nobody anything.
    assert _sent(game) == []


CLAIMS = [(6, 1), (3, 1), (7, 2), (4, 2)]


@pytest.mark.parametrize("me,host", [(1, True), (5, False), (2, False)])
def test_every_order_of_the_same_lines_ends_with_the_same_owner(game, me, host):
    # Whatever order the frame and tick paths hand them over: the highest
    # round, the lowest slot in it. The own slot sends nothing to itself.
    _start(game, me=me, host=host)
    claims = [c for c in CLAIMS if c[0] != me]
    for order in itertools.permutations(claims):
        game.run(f'start({me}, {"true" if host else "false"})')
        for slot, e in order:
            game.run(f'claim({slot}, "{KEY}", {e})')
        assert _owner(game) == (4, 2), order
    # Mixed kinds: a state, a bclaim and a bhp carry the same round.
    for order in itertools.permutations(["state(6, K, 3)", "claim(3, K, 3)", "bhp(8, K, 3)", "state(4, K, 2)"]):
        game.run(f'start({me}, {"true" if host else "false"}) K = "{KEY}"')
        for line in order:
            game.run(line)
        assert _owner(game) == (3, 3), order


def test_a_state_makes_its_sender_the_owner_by_its_round_only(game):
    _start(game)
    game.run(f'state(4, "{KEY}", 1)')
    assert _owner(game) == (4, 1)
    assert game.eval(f'upval(boat.handle, "remote")["{KEY}"].from') == 4
    # Field 21 missing: round 0, refused; the stream kept is still slot 4's.
    game.run(f'clock = 100.1 state(2, "{KEY}", nil)')
    assert _owner(game) == (4, 1)
    assert game.eval(f'upval(boat.handle, "remote")["{KEY}"].from') == 4


def test_the_owner_tells_a_sender_with_an_old_round_once_a_second(game):
    _start(game)
    # The host owns the boat (round 0); a guest that joined sends as owner
    # with the same round and a higher slot: refused and told.
    game.run(f'state(3, "{KEY}", 0)')
    assert _owner(game) == (1, 0)
    assert _sent(game) == [f"3|bclaim|{KEY}|0"]
    game.run(f'clock = 100.5 state(3, "{KEY}", 0, 100.5)')
    assert len(_sent(game)) == 1
    game.run(f'clock = 101.2 state(3, "{KEY}", 0, 101.2)')
    assert _sent(game)[1:] == [f"3|bclaim|{KEY}|0"]
    # Told per sender: another one is told at once.
    game.run(f'claim(6, "{KEY}", 0)')
    assert _sent(game)[2:] == [f"6|bclaim|{KEY}|0"]
    # Nothing of the refused sender's stream is kept.
    assert game.eval(f'upval(boat.handle, "remote")["{KEY}"]') is None


def test_a_guest_believes_the_host_only_over_a_silent_owner(game):
    _start(game, me=5, host=False)
    game.run(f'claim(3, "{KEY}", 4)')
    assert _owner(game) == (3, 4)
    # The host sends with a lower round while slot 3 is heard: refused.
    game.run(f'claim(1, "{KEY}", 1)')
    assert _owner(game) == (3, 4)
    # Slot 3 silent longer than own.SILENT: the round here is of another world.
    game.run(f'local own = upval(boat.handle, "own") own.quiet["{KEY}"] = own.SILENT + 1')
    game.run(f'claim(6, "{KEY}", 1)')            # only the host is believed
    assert _owner(game) == (3, 4)
    game.run(f'claim(1, "{KEY}", 1)')
    assert _owner(game) == (1, 1)
    assert any("is silent and host steers" in l for l in table(game.eval('logs')))
    # A guest that does not own the boat tells nobody.
    assert _sent(game) == []


def test_the_host_never_takes_a_lower_round_from_itself(game):
    # hostSays is a guest's rule: the host itself refuses an old round.
    _start(game)
    game.run(f'claim(3, "{KEY}", 4) local own = upval(boat.handle, "own") own.quiet["{KEY}"] = 99')
    game.run(f'claim(2, "{KEY}", 1)')
    assert _owner(game) == (3, 4)


CLAIM_SETUP = '''
ACTOR = { thr = 0 }
function ACTOR:IsValid() return true end
function ACTOR:GetThrottleActual() return self.thr end
upval(boat.claim, "boats")[K] = ACTOR
-- Moored, with a hold already: the take holds the boat without a game call.
-- (Which line holds which boat: test_boat_lines.py.) The mod's own mooring
-- hold (before 2026-12-14); with the game mooring: test_boat_game_moors.py.
boat.gameMoors = false
boat.moored = true
function boat.linesOf() return { "line" } end
upval(upval(boat.claim, "own").takeNow, "hold")[K] = { x = 0 }
states = 0
local _, i = upval(upval(boat.claim, "own").takeNow, "sendState")
debug.setupvalue(upval(boat.claim, "own").takeNow, i, function() states = states + 1 end)
'''


def _claim_setup(game, me, host):
    _start(game, me=me, host=host)
    game.run(f'K = "{KEY}"')
    game.run(CLAIM_SETUP)


def test_a_claim_takes_the_boat_one_round_up_and_tells_everyone(game):
    _claim_setup(game, 5, False)
    game.run(f'claim(6, K, 2)')
    game.run('boat.claim("mooring")')
    assert _owner(game) == (5, 3)
    assert _sent(game) == [f"all|bclaim|{KEY}|3"]
    assert game.eval('states') == 1
    # The same round from a higher slot: kept, and that player is told.
    game.run('claim(7, K, 3)')
    assert _owner(game) == (5, 3)
    assert _sent(game)[1:] == [f"7|bclaim|{KEY}|3"]
    # The same round from a lower slot: given up.
    game.run('claim(3, K, 3)')
    assert _owner(game) == (3, 3)
    assert game.eval('boat.peerControls(K)') is True


def test_no_claim_while_another_drives_or_with_throttle_left(game):
    _claim_setup(game, 5, False)
    game.run('state(4, K, 1) remote = upval(boat.handle, "remote") remote[K].driving = true')
    game.run('boat.claim("mooring")')
    assert _owner(game) == (4, 1)
    game.run('clock = 101.5 ACTOR.thr = 0.3 boat.claim("mooring")')
    assert _owner(game) == (4, 1)
    assert _sent(game) == []
    game.run('ACTOR.thr = 0 boat.claim("mooring")')
    assert _owner(game) == (5, 2)


def test_a_player_that_leaves_hands_its_boat_to_the_host(game):
    _start(game)
    game.run(f'state(4, "{KEY}", 2) claim(6, "id88", 1) state(3, "id99", 0)')
    assert game.eval('upval(boat.handle, "own").corrected["id99/3"]') is not None
    game.run('sent = {}')
    game.run('boat.peerLeft(4)')
    assert _owner(game) == (1, 3)
    assert _sent(game) == [f"all|bclaim|{KEY}|3"]
    # Not here (no actor): pinned once it turns up.
    assert game.eval(f'upval(boat.handle, "own").forced["{KEY}"]') == "pending"
    assert game.eval(f'upval(boat.handle, "remote")["{KEY}"]') is None
    assert _owner(game, "id88") == (6, 1)
    # The told-once mark of the gone slot goes too: its next joiner is told.
    game.run('boat.peerLeft(3)')
    assert game.eval('upval(boat.handle, "own").corrected["id99/3"]') is None


def test_a_guest_keeps_the_owner_it_knows_until_the_host_says(game):
    _start(game, me=5, host=False)
    game.run(f'state(4, "{KEY}", 2)')
    game.run('boat.peerLeft(4)')
    assert _owner(game) == (4, 2)
    assert game.eval(f'upval(boat.handle, "remote")["{KEY}"]') is None
    assert _sent(game) == []
    # The host's take-over (a round up) reaches it.
    game.run(f'claim(1, "{KEY}", 3)')
    assert _owner(game) == (1, 3)


def test_a_world_change_forgets_the_old_worlds_mooring(game):
    # power.lua's cable pass sets these; a world change left the boat "moored"
    # for the next world, where it held a boat no line held and counted a
    # take-over as no load (LH.taken).
    _start(game)
    game.run('boat.moored, boat.mooringLines, boat.mooringCables = true, "1:2:300", { "/Game/L.L:Cable_1" }')
    game.run('boat.reset()')
    assert game.eval('boat.moored') is False
    assert game.eval('boat.mooringLines') == ""
    assert game.eval('#boat.mooringCables') == 0


def test_before_anyone_drove_a_boat_in_a_far_zone_is_its_leaders(game):
    # User 2026-12-08: the host's game, which loads a far zone's world too,
    # moved the far guest's boat from afar and the guest lagged on it.
    _start(game, me=1, host=True)
    game.run(f'''
        ACTOR = {{ IsValid = function() return true end, K2_GetActorLocation = function() return {{ X = 5, Y = 5, Z = 0 }} end }}
        upval(boat.claim, "boats")["{KEY}"] = ACTOR
        upval(boat.unstuck, "own").DEFAULT_EVERY = 0
        AUTH = 2
        package.loaded.zone = {{ authorityAt = function() return AUTH end }}
    ''')
    assert _owner(game) == (2, 0)
    assert game.eval(f'boat.peerControls("{KEY}")') is True
    game.run('AUTH = 1')
    assert game.eval(f'boat.peerControls("{KEY}")') is False
    # Driven or taken, the round decides as before.
    game.run(f'AUTH = 2 claim(3, "{KEY}", 1)')
    assert _owner(game) == (3, 1)
    game.run('package.loaded.zone = nil')


def test_taken_near_counts_only_a_boat_the_player_took_and_is_close_to(game):
    # peers.streamWanted (user 2026-12-12): the host loads the place around a
    # far guest only while that guest is at a boat it took.
    _start(game)
    game.run(f'''boats = upval(boat.find, "boats")
        boats["{KEY}"] = {{ IsValid = function() return true end, RootComponent = {{ IsValid = function() return true end }},
            K2_GetActorLocation = function() return {{ X = 1000, Y = 0, Z = 0 }} end }}''')
    near, far = "{ X = 0, Y = 0, Z = 0 }", "{ X = 9000, Y = 0, Z = 0 }"
    # Nobody drove it yet: the host's by default, not taken by player 2.
    assert game.eval(f'boat.takenNear(2, {near}, 6000)') is False
    game.run(f'claim(2, "{KEY}", 1)')
    assert game.eval(f'boat.takenNear(2, {near}, 6000)') is True
    assert game.eval(f'boat.takenNear(2, {far}, 6000)') is False
    assert game.eval(f'boat.takenNear(3, {near}, 6000)') is False


# The host takes the boat back from a guest not at the helm (user 2026-12-18:
# a guest who handled the mooring lines kept the boat, and the host's machines
# dropped their output frozen at the outlet).

def _idle(game, seconds, step=1.0):
    n = int(seconds / step)
    game.run(f'for _ = 1, {n} do upval(boat.claim, "own").handBack(K, ACTOR, {step}) end')


def _guest_owns(game, driving=False):
    _claim_setup(game, 1, True)
    game.run('state(4, K, 1) remote = upval(boat.handle, "remote")')
    game.run(f'remote[K].driving = {"true" if driving else "false"} sent = {{}}')


def test_the_host_takes_the_boat_back_from_a_guest_not_at_the_helm(game):
    _guest_owns(game)
    _idle(game, 29)
    assert _owner(game) == (4, 1)
    _idle(game, 1)
    assert _owner(game) == (1, 2)
    assert _sent(game) == [f"all|bclaim|{KEY}|2"]
    assert any("player 4 has not been at the helm for 30 s, I steer now" in l for l in game.eval('logs').values())


def test_a_guest_at_the_helm_keeps_it(game):
    _guest_owns(game, driving=True)
    _idle(game, 60)
    assert _owner(game) == (4, 1)


def test_a_guest_whose_boat_sails_with_throttle_keeps_it(game):
    _guest_owns(game)
    game.run('ACTOR.thr = 0.5')
    _idle(game, 60)
    assert _owner(game) == (4, 1)
    game.run('ACTOR.thr = 0')
    _idle(game, 30)
    assert _owner(game) == (1, 2)


def test_a_new_claim_by_the_guest_counts_anew(game):
    _guest_owns(game)
    _idle(game, 20)
    game.run('state(4, K, 3) remote[K].driving = false')
    _idle(game, 20)
    assert _owner(game) == (4, 3)
    _idle(game, 10)
    assert _owner(game) == (1, 4)
