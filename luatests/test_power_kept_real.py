"""power.lua: the "kept real" mark (audit #4). A cable from the save is real in
every game until one game pulls an end out or moves it: the others then swap
theirs for a copy, and only that game holds the real cable. It marks the cable
(NP.keptReal), so NP.laidHere counts it as its own: it hands the cable over
when another player removes their copy, and does not swap its real cable for a
copy when the copy's unplug message comes first. Mocks from test_power_gate.py
plus props.isCopy, props.suppressGone, the cable class and a destroy recorder."""

from test_power_gate import SETUP

EXTRA = '''
reeled, destroyed, released, suppressed = {}, {}, {}, {}
propsCopies = {}
byId = {}
fakeProps.isCopy = function(id) return propsCopies[tostring(id)] == true end
fakeProps.suppressGone = function(id) suppressed[#suppressed + 1] = id end
fakeProps.findById = function(id) return byId[tostring(id)] end
cableClass = obj("/Script/Voyage.ModulesConnectCable")
LoadAsset = function() end

-- Lookups by save id (resolve), sockets by class (findSocket), and what the
-- game does to a cable: reel it in, destroy it, release an end.
local function findable(a, id)
    a.pc.GetOwner = function() return a end
    byId[tostring(id)] = a.pc
end
for _, m in ipairs({ m1, m2 }) do
    findable(m, m.pc.PersistentUniqueId)
    function m:GetClass() return { GetFName = function() return name("BP_Module_Tank_C") end } end
    function m:K2_GetComponentsByClass()
        local t = {}
        for _, s in pairs(self.sockets) do t[#t + 1] = s end
        return t
    end
end
for _, s in pairs(m1.sockets) do function s:ReleaseSocketCable() released[#released + 1] = self.path end end
for _, s in pairs(m2.sockets) do function s:ReleaseSocketCable() released[#released + 1] = self.path end end
s7 = addSocket(m2, "Socket_7")
function s7:ReleaseSocketCable() released[#released + 1] = self.path end
for _, c in ipairs({ c1, c2, c3 }) do
    findable(c, c.pc.PersistentUniqueId)
    function c:IsA(cls) return cls == cableClass end
    function c:StartCableReelIn() reeled[#reeled + 1] = self.path return true end
    function c:K2_DestroyActor() destroyed[#destroyed + 1] = self.path self.gone = true end
end

-- This game is slot `me`, the others are `others`.
function players(me, others)
    fakeNet.me = me
    guests = {}
    for _, s in ipairs(others) do guests[s] = true end
    power.init(fakeNet, function() end, function() return { Pawn = pawn } end, function() return clock end, fakeProps,
        function() end, me == 1, nil)
end

-- A cable line from another player (from: its slot).
function cableFrom(from, key, a, b)
    clock = clock + 0.1
    power.handle({ "cable", tostring(from), key, "/Game/Cable.BP_ModuleCable_Electric_C", a, b,
        "1000.0", "500.0", "0", "", "", "", "", "", from = from })
end
'''


def _setup(game, me=3, others=(1, 2)):
    game.run(SETUP)
    game.run(EXTRA)
    game.run(f'players({me}, {{ {", ".join(str(s) for s in others)} }})')
    game.run('poll() poll()')                          # the baseline
    return game.lua.globals()


def _kept(game, key="i101"):
    return bool(game.eval(f'power.NP.keptReal["{key}"] == true'))


def _n(game, name):
    return int(game.eval(f'#{name}'))


# --- when the mark is set ---------------------------------------------------

def test_pulling_an_end_out_with_the_other_in_marks_it(game):
    _setup(game)
    game.run('c1.socks.B = nil poll()')
    assert game.eval('sent[#sent][2]').startswith("cable|i101|")
    assert _kept(game)
    assert not _kept(game, "i102") and not _kept(game, "i103")


def test_moving_an_end_to_another_socket_marks_it(game):
    _setup(game)
    game.run('c1.socks.B = s7 poll()')
    assert game.eval('sent[#sent][2]').startswith("cable|i101|")
    assert _kept(game)


def test_no_change_no_mark(game):
    _setup(game)
    game.run('poll() poll()')
    assert not _kept(game)


def test_plugging_a_loose_end_in_does_not_mark(game):
    # Both games still have the real cable with the loose end: the one
    # plugging it in must not become a second real holder.
    game.run(SETUP)
    game.run(EXTRA)
    game.run('players(3, { 1, 2 }) c1.socks.B = nil poll() poll()')
    game.run('c1.socks.B = s2 poll()')
    assert game.eval('sent[#sent][2]').startswith("cable|i101|")
    assert not _kept(game)


def test_both_ends_out_does_not_mark(game):
    _setup(game)
    game.run('c1.socks.A, c1.socks.B = nil, nil poll()')
    assert not _kept(game)


def test_a_copy_is_not_marked(game):
    _setup(game)
    game.run('propsCopies["101"] = true c1.socks.B = nil poll()')
    assert not _kept(game)


def test_a_mooring_line_is_not_marked(game):
    _setup(game)
    game.run('c1.bMooringCable = true c1.socks.B = nil poll()')
    assert not _kept(game)


# --- when it is cleared -----------------------------------------------------

def test_reset_clears_the_mark(game):
    _setup(game)
    game.run('c1.socks.B = nil poll()')
    assert _kept(game)
    game.run('power.reset()')
    assert not _kept(game)


def test_a_joiner_clears_the_mark_a_respawned_puppet_does_not(game):
    _setup(game)
    game.run('power.NP.newcomer(1) power.NP.newcomer(2)')   # the players already here
    game.run('c1.socks.B = nil poll()')
    assert _kept(game)
    game.run('power.NP.newcomer(2)')                         # puppet made again
    assert _kept(game)
    game.run('power.NP.newcomer(4)')                         # loads the save: real cable
    assert not _kept(game)


def test_a_player_who_left_and_came_back_clears_the_mark(game):
    _setup(game)
    game.run('power.NP.newcomer(2)')
    game.run('c1.socks.B = nil poll()')
    game.run('power.NP.left(2) power.NP.newcomer(2)')
    assert not _kept(game)


# --- what the mark does -----------------------------------------------------

def test_three_players_the_holder_hands_over_when_slot_2_removes_its_copy(game):
    # Host and guest 2 swapped theirs for copies; guest 3 holds the only real
    # cable. Guest 2 removes its copy: guest 3 must give, though slot 1 is lower.
    _setup(game, me=3, others=(1, 2))
    game.run('c1.socks.B = s7 poll()')
    assert game.eval('fakeProps.goneHook(c1, "101", 2)') is True
    assert _n(game, 'reeled') == 1 and _n(game, 'destroyed') == 0


def test_three_players_unmarked_cable_still_follows_the_slot_rule(game):
    # Without a change of ours (real everywhere), slot 1 hands it over, not us.
    _setup(game, me=3, others=(1, 2))
    assert game.eval('fakeProps.goneHook(c1, "101", 2)') is False
    assert _n(game, 'reeled') == 0


def test_the_copys_unplug_message_does_not_swap_the_last_real_cable(game):
    # The copy's "-|x" comes before its gone: the marked real cable is handed
    # over, not destroyed and replaced by a copy.
    _setup(game, me=3, others=(1, 2))
    game.run('c1.socks.B = s7 poll()')
    game.run('cableFrom(2, "i101", "-", "i12#Socket_7")')
    assert _n(game, 'destroyed') == 0
    assert _n(game, 'reeled') == 1


def test_two_players_the_copys_unplug_message_does_not_swap(game):
    _setup(game, me=2, others=(1,))
    game.run('c1.socks.B = s7 poll()')
    game.run('cableFrom(1, "i101", "-", "i12#Socket_7")')
    assert _n(game, 'destroyed') == 0
    assert _n(game, 'reeled') == 1


def test_unmarked_real_cable_is_still_swapped_for_a_copy(game):
    # Somebody else pulled the end of the save cable: ours becomes a copy.
    _setup(game, me=2, others=(1,))
    game.run('cableFrom(1, "i101", "i11#Socket_1", "-")')
    assert _n(game, 'destroyed') == 1
    assert _n(game, 'reeled') == 0


# --- a vehicle's anchor line (user 2026-12-18, report 024525) ---------------------

ANCHOR = '''
claims = {}
package.loaded.boat.claim = function(why) claims[#claims + 1] = why end
c1.bMooringCable = true
package.loaded.vehicles = { anchorOf = function(a, b)
    if (a == "-") == (b == "-") then return nil end
    return "v1"
end }
'''


def test_an_anchor_line_the_game_lets_go_of_is_not_sent_and_takes_no_boat(game):
    # At a guest's join both gyro lines came out in its game: sent, they were
    # removed in every game, and the boat went to that guest.
    _setup(game)
    game.run(ANCHOR + 'c1.socks.B = nil poll() n = #sent claims = {}')
    game.run('c1.socks.A = nil poll()')
    assert game.eval('#sent') == game.eval('n')
    assert game.eval('#claims') == 0


def test_an_anchor_line_taken_out_by_hand_is_sent_but_takes_no_boat(game):
    _setup(game)
    game.run(ANCHOR + 'c1.socks.B = nil poll() n = #sent claims = {}')
    game.run('''
        local grab = { IsValid = function() return true end, IsGrabbing = function() return true end,
            GrabbedComponent = { Get = function() return { IsValid = function() return true end, GetOwner = function() return c1 end } end } }
        pawn = pawn or {}
        pawn.GetComponentByClass = function() return grab end
        objects["/Script/Voyage.PhysicsGrabComponent"] = obj("/Script/Voyage.PhysicsGrabComponent")
        c1.socks.A = nil poll()
    ''')
    assert game.eval('#sent') > game.eval('n')
    assert game.eval('#claims') == 0
