"""power.lua: the game's ConnectCable writes past its own memory when the cable
has more points than the way between the sockets has segments (both crashes of
2026-12-16, 21:32 and 21:44, read from the dumps and the game's code). The mock
here counts as the game does. Copies got the sender's length before they were
plugged in, so every copy with both ends in was such a cable."""
import pytest

from test_power_game_plug import LIB
from test_power_kept_real import EXTRA, SETUP

GAME = '''
overflow, connects = 0, 0
-- Sockets apart, spheres that can be moved, and cables with points as in the game.
function place(s, x) s.x = x function s:K2_GetComponentLocation() return { X = self.x, Y = 0, Z = 0 } end end
place(s1, 0) place(s2, 1900)
for _, c in ipairs({ c1, c2, c3 }) do
    c.Cable.NumSegments, c.Cable.Particles = 8, {}
    for i = 1, 9 do c.Cable.Particles[i] = {} end
    c.Cable.CableLength, c.CableSegmentLength = 160, 20
    function c:AddSegments(_, n)
        -- As measured in the game (2026-12-19): a segment has 20 cm, and the
        -- length is then that of the segments there.
        local k = self.Cable
        k.NumSegments = k.NumSegments + n
        for _ = 1, n do k.Particles[#k.Particles + 1] = {} end
        for _ = 1, -n do k.Particles[#k.Particles] = nil end
        k.CableLength = (#k.Particles - 1) * 20
    end
    c.moved = 0
    local function sphere() return { IsValid = function() return true end,
        K2_GetComponentLocation = function() return { X = 0, Y = 0, Z = 0 } end,
        K2_SetWorldLocation = function() c.moved = c.moved + 1 end } end
    c.SphereA, c.SphereB = sphere(), sphere()
    function c:TryEstablishConnection() self.tried = (self.tried or 0) + 1 return false end
end
function lib:ConnectCable(cable, a, b)
    connects = connects + 1
    local k = cable.Cable
    local need = math.floor(math.abs(a:K2_GetComponentLocation().X - b:K2_GetComponentLocation().X) * 0.05)
    k.NumSegments = need
    if need - 1 > 0 then
        local room = need + (need - 1) + 1
        overflow = math.max(overflow, #k.Particles + (need - 1) - room)
        k.NumSegments = need + need - 1
        while #k.Particles < room do k.Particles[#k.Particles + 1] = {} end
        while #k.Particles > room do k.Particles[#k.Particles] = nil end
    end
    k.CableLength = need * 20
    cable.socks = { A = a, B = b }
end
for _, s in ipairs({ s1, s2 }) do
    s.EstablishConnection = function() linked = (linked or 0) + 1 end
    s.IsSocketConnected = function() return true end
end
c1.socks = {}
power.NP.copies["101"] = 2
function line(len)
    clock = clock + 0.1
    power.handle({ "cable", "2", "i101", "/Game/Cable.BP_ModuleCable_Electric_C", "i11#Socket_1", "i12#Socket_1",
        "0.0", tostring(len), "0", "", "", "", "", "", from = 2 })
end
'''


@pytest.fixture
def cable(game):
    game.run(SETUP)
    game.run(EXTRA)
    game.run(LIB)
    game.run('players(1, { 2 })')
    game.run(GAME)
    return game


def test_a_copy_is_plugged_in_before_it_gets_its_length(cable):
    # 19 m between the sockets, a 30 m cable: lengthened first it had 246 points
    # for 191 places.
    cable.run('line(3000)')
    assert cable.eval('connects') == 1
    assert cable.eval('overflow') <= 0
    assert cable.eval('c1.socks.B == s2') is True
    assert cable.eval('c1.Cable.CableLength') == 3000
    assert cable.eval('#c1.Cable.Particles') == 151


def test_a_cable_with_too_many_points_is_never_given_to_connect_cable(cable):
    cable.run('c1:AddSegments(0, 145)')
    assert cable.eval('power.plugBoth(c1, "i11#Socket_1", "i12#Socket_1")') is False
    assert cable.eval('connects') == 0


@pytest.mark.parametrize("way", [0, 30, 45, 60, 100, 159, 160, 161, 179, 180, 500, 1900, 9000])
def test_no_way_between_two_sockets_writes_past_the_end(cable, way):
    cable.run(f'place(s2, {way}) power.plugBoth(c1, "i11#Socket_1", "i12#Socket_1")')
    assert cable.eval('overflow') <= 0
    # A fresh copy (9 points) goes in through the game from 1.6 m on.
    assert cable.eval('connects') == (1 if way < 40 or way >= 160 else 0)


def test_a_socket_not_in_place_yet_is_waited_for(cable):
    # Its zone just loading, one socket was 13.9 km from the other; the copy of
    # a 12 m cable became that long and the length went out to everyone.
    cable.run('place(s2, 1387940) line(1200)')
    assert cable.eval('connects') == 0 and cable.eval('c1.moved') == 0
    assert cable.eval('c1.tried') is None and cable.eval('linked') is None
    assert cable.eval('c1.gone') is None
    cable.run('place(s2, 1200) line(1200)')
    assert cable.eval('connects') == 1 and cable.eval('overflow') <= 0
    assert cable.eval('c1.Cable.CableLength') == 1200


def test_a_long_cable_is_no_mistake(cable):
    # 90 m cables are laid in real games (user report 2026-12-07).
    cable.run('place(s2, 9000) line(9000)')
    assert cable.eval('connects') == 1 and cable.eval('c1.socks.B == s2') is True


def test_a_copy_already_lengthened_with_no_end_in_is_made_anew(cable):
    cable.run('''
    power.NP.copies["101"] = 2
    c1:AddSegments(0, 145) power.NP.longer[c1.path] = true
    line(1900)
    ''')
    assert cable.eval('connects') == 0
    assert cable.eval('#destroyed') == 1


def test_a_copy_is_not_made_anew_while_a_socket_of_it_is_not_here(cable):
    # User 2026-12-19: the new copy is made at the own player; with the
    # other end's module not here it hung there and was removed again.
    cable.run('''
    power.NP.copies["101"] = 2
    c1:AddSegments(0, 145) power.NP.longer[c1.path] = true
    kept = byId["12"] byId["12"] = nil
    line(1900)
    clock = clock + 7                     -- past the wait for a module just being built
    line(1900)
    ''')
    assert cable.eval('kept ~= nil') is True
    assert cable.eval('#destroyed') == 0


# --- report 20261218-222839: the host's short cables at three wind turbines ---

DRAWN = '''
broken, ended = {}, {}
place(s2, 140)                                  -- 1.4 m: 9 points do not fit ConnectCable
for i, s in ipairs({ s1, s2 }) do
    s.other = nil
    function s:GetAddress() return 500 + i end
    s.EstablishConnection = function(self, o) self.other, o.other = o, self end
    s.IsSocketConnected = function(self) return self.other ~= nil end
    s.GetConnectedSocket = function(self) return self.other end
    s.BreakConnection = function(self) broken[#broken + 1] = i if self.other then self.other.other = nil end self.other = nil end
end
package.loaded.native.watchEnd = function(actor, fn) ended[#ended + 1] = fn return #ended end
package.loaded.native.unwatchEnd = function(tag) ended[tag] = false end
function plugs(a, b)
    clock = clock + 0.1
    power.handle({ "cable", "2", "i101", "/Game/Cable.BP_ModuleCable_Electric_C", a, b,
        "0.0", "160", "0", "", "", "", "", "", from = 2 })
end
'''


def test_a_copy_too_short_to_plug_is_kept_with_its_sockets_joined(cable):
    cable.run(DRAWN)
    cable.run('plugs("i11#Socket_1", "i12#Socket_1")')
    assert cable.eval('connects') == 0
    assert cable.eval('s1.other == s2') is True
    assert cable.eval('power.NP.joined["i101"].drawn') is True


def test_sockets_joined_for_a_copy_are_parted_when_it_is_unplugged_at_the_other(cable):
    cable.run(DRAWN)
    cable.run('plugs("i11#Socket_1", "i12#Socket_1")')
    cable.run('plugs("-", "i12#Socket_1")')
    assert cable.eval('#broken') == 1
    assert cable.eval('s1.other') is None and cable.eval('s2.other') is None
    assert cable.eval('power.NP.joined["i101"]') is None


def test_sockets_joined_for_a_copy_are_parted_when_the_copy_is_gone(cable):
    cable.run(DRAWN)
    cable.run('plugs("i11#Socket_1", "i12#Socket_1")')
    assert cable.eval('#ended') == 1
    cable.run('ended[1]()')                     # the DLL: the copy's actor ended
    assert cable.eval('#broken') == 1
    assert cable.eval('power.NP.joined["i101"]') is None


def test_a_socket_joined_otherwise_by_now_is_left_alone(cable):
    cable.run(DRAWN)
    cable.run('plugs("i11#Socket_1", "i12#Socket_1")')
    cable.run('s1.other = { IsValid = function() return true end, GetAddress = function() return 999 end }')
    cable.run('ended[1]()')
    assert cable.eval('#broken') == 0


def test_a_copy_kept_drawn_gets_the_others_shape(cable):
    cable.run(DRAWN)
    cable.run('''
        for i = 1, 9 do c1.Cable.Particles[i] = { position = { X = 0, Y = 0, Z = 0 }, OldPosition = { X = 0, Y = 0, Z = 0 } } end
        function c1.Cable:WakeUp() woke = true end
        function c1.Cable:IsVisible() return false end
    ''')
    pts = '{ { X = 0, Y = 0, Z = 0 }, { X = 70, Y = 0, Z = -30 }, { X = 140, Y = 0, Z = 0 } }'
    # Not kept drawn: no end in, no shape.
    assert cable.eval('power.NP.applyShape("i101", %s)' % pts) is False
    cable.run('plugs("i11#Socket_1", "i12#Socket_1")')
    assert cable.eval('power.NP.applyShape("i101", %s)' % pts) is True
    assert cable.eval('c1.Cable.Particles[5].position.X') == 70
    assert cable.eval('c1.Cable.Particles[5].position.Z') == -30
    assert cable.eval('woke') is True


# --- report 20261218-232741: hoses at the Lazarus racks, re-plugged by one player ---

# A hose every game has from the save (no copy), laid in a curve: 61 points for
# a way of 57 segments. Its end B is in, its end A was taken out with the
# other's and is to go in again.
OWN = DRAWN + '''
power.NP.copies["101"] = nil
place(s2, 1157)
c1:AddSegments(0, 52)
c1.socks = { B = s2 }
homePart = { IsValid = function() return true end,
    GetFullName = function() return "SceneComponent /Game/L.L:Cable101.Root" end }
local find = StaticFindObject
StaticFindObject = function(path)
    if path == "/Game/L.L:Cable101.Root" then return homePart end
    if path == c1.path then return c1 end
    return find(path)
end
function c1:GetAddress() return 4242 end
for _, side in ipairs({ "SphereA", "SphereB" }) do
    local sp = c1[side]
    sp.parent, sp.sim, sp.did = homePart, true, {}
    function sp:GetAttachParent() return self.parent end
    -- As in the game: asked without a bone name it throws (live 2026-12-19).
    function sp:IsSimulatingPhysics(bone)
        if bone == nil then error("UFunction expected 1 parameters, received 0") end
        return self.sim
    end
    function sp:SetSimulatePhysics(on) self.sim = on end
    function sp:K2_AttachToComponent(to) self.parent = to self.did[#self.did + 1] = "attach" end
    function sp:K2_DetachFromComponent() self.parent = nil self.did[#self.did + 1] = "detach" end
end
'''


def test_a_cable_of_this_game_the_game_cannot_plug_keeps_its_join(cable):
    cable.run(OWN)
    cable.run('plugs("i11#Socket_1", "i12#Socket_1")')
    assert cable.eval('connects') == 0                      # 61 points never go to ConnectCable
    assert cable.eval('s1.other == s2') is True             # water runs: the sockets are joined
    assert cable.eval('power.NP.joined["i101"].drawn') is True
    assert cable.eval('c1.SphereA.parent == s1') is True    # and the end hangs at its socket
    assert cable.eval('c1.SphereA.sim') is False
    assert cable.eval('#c1.SphereB.did') == 0               # the end the game has in is the game's
    assert cable.eval('c1.gone') is None


def test_the_join_of_a_cable_of_this_game_outlasts_the_retries(cable):
    cable.run(OWN)
    cable.run('plugs("i11#Socket_1", "i12#Socket_1")')
    cable.run('for i = 1, 8 do clock = clock + 2 power.tick() end')
    assert cable.eval('s1.other == s2') is True
    assert cable.eval('#broken') == 0


def test_an_end_pinned_for_a_join_is_given_back_when_the_other_unplugs(cable):
    cable.run(OWN)
    cable.run('plugs("i11#Socket_1", "i12#Socket_1")')
    cable.run('plugs("-", "i12#Socket_1")')
    assert cable.eval('#broken') == 1 and cable.eval('s1.other') is None
    assert cable.eval('c1.SphereA.parent == homePart') is True      # back on the part it hung on
    assert cable.eval('c1.SphereA.sim') is True                     # with its physics


def test_the_state_before_the_pin_is_kept_when_the_plugs_are_told_again(cable):
    cable.run(OWN)
    cable.run('plugs("i11#Socket_1", "i12#Socket_1") plugs("i11#Socket_1", "i12#Socket_1")')
    assert cable.eval('power.NP.joined["i101"].pins.SphereA.home') == "/Game/L.L:Cable101.Root"
    assert cable.eval('power.NP.joined["i101"].pins.SphereA.sim') is True


# The game's own plug for a second end (NP.plugLoose), live 2026-12-19: the
# socket that holds the cable is told the free socket and the end to put there.
GAMEPLUG = OWN + '''
plugCalls = {}
for i, s in ipairs({ s1, s2 }) do
    s.valid = true
    function s:IsSocketConnectedOrHasCable() return self.other ~= nil or self.taken == true end
    function s:IsValidConnection(o) return self.valid end
    function s:SetCableConnection(o, side)
        plugCalls[#plugCalls + 1] = { on = i, side = side }
        if self.refuses then return end
        c1.socks[side == 1 and "A" or "B"] = o
        self.other, o.other = o, self
    end
end
'''


def test_a_loose_end_of_a_cable_of_this_game_is_plugged_by_the_game(cable):
    cable.run(GAMEPLUG)
    cable.run('plugs("i11#Socket_1", "i12#Socket_1")')
    assert cable.eval('#plugCalls') == 1
    assert cable.eval('plugCalls[1].on') == 2               # asked of the socket that holds the cable
    assert cable.eval('plugCalls[1].side') == 1             # end A is the one to put in
    assert cable.eval('c1.socks.A == s1') is True
    assert cable.eval('power.NP.joined["i101"]') is None    # no join of the mod's own, nothing pinned
    assert cable.eval('#c1.SphereA.did') == 0
    assert cable.eval('connects') == 0


def test_the_other_end_loose_is_plugged_as_end_b(cable):
    cable.run(GAMEPLUG)
    cable.run('c1.socks = { A = s1 } plugs("i11#Socket_1", "i12#Socket_1")')
    assert cable.eval('plugCalls[1].on') == 1 and cable.eval('plugCalls[1].side') == 2
    assert cable.eval('c1.socks.B == s2') is True


def test_a_taken_socket_is_not_plugged_into_by_the_game(cable):
    cable.run(GAMEPLUG)
    cable.run('s1.taken = true plugs("i11#Socket_1", "i12#Socket_1")')
    assert cable.eval('#plugCalls') == 0                    # the game would throw out what sits there


def test_a_connection_the_game_calls_invalid_is_not_asked_for(cable):
    cable.run(GAMEPLUG)
    cable.run('s2.valid = false plugs("i11#Socket_1", "i12#Socket_1")')
    assert cable.eval('#plugCalls') == 0


def test_a_plug_the_game_did_not_take_falls_back_to_the_join(cable):
    cable.run(GAMEPLUG)
    cable.run('s2.refuses = true plugs("i11#Socket_1", "i12#Socket_1")')
    assert cable.eval('#plugCalls') == 1
    assert cable.eval('power.NP.joined["i101"].drawn') is True      # as before: sockets joined, end kept there
    assert cable.eval('c1.SphereA.parent == s1') is True


# The game's plug for a first end (NP.plugFirst), tried in two test copies of
# the game 2026-12-19: a free helper socket is told it holds the cable, plugs
# the end and must forget the cable before the second end, or the game crashes.
FIRST = OWN + '''
power.NP.copies["101"] = 2
crashed, firsts = false, {}
for _, side in ipairs({ "SphereA", "SphereB" }) do c1[side].K2_SetWorldLocation = function() end end
body = { IsValid = function() return true end, GetAddress = function() return 900 end }
for i, s in ipairs({ s1, s2, body }) do
    s.num, s.valid = i, true
    function s:IsSocketConnectedOrHasCable() return self.ConnectionCable ~= nil or self.taken == true end
    function s:IsSocketConnected() return self.other ~= nil end
    function s:IsValidConnection(o) return self.valid end
    function s:SetCableConnection(o, side)
        if o.ConnectionCable == self.ConnectionCable then crashed = true error("the game crashes here") end
        firsts[#firsts + 1] = self.num .. ">" .. o.num .. ":" .. side
        if self.refuses then return end
        local cable, free = self.ConnectionCable, side == 1 and "A" or "B"
        cable.socks[free] = o
        o.ConnectionCable = cable
        if cable.socks.A == self or cable.socks.B == self then self.other, o.other = o, self end
    end
end
place(s2, 148)                                  -- the two batteries at the portal
c1.socks = {}
pawn = pawn or {}
pawn.K2_GetComponentsByClass = function() return {} end
realHelper = power.NP.helper
function power.NP.helper(sock, other) if not body.taken then return body end return realHelper(sock, other) end
'''


def test_a_short_copy_is_plugged_in_at_both_ends_by_the_game(cable):
    """Users 2026-12-19: hoses between batteries 1.48 m apart lay loose in the
    other games; only drawn at the sockets, they were loose after a reload."""
    cable.run(FIRST)
    cable.run('c1.Cable.Particles, c1.Cable.NumSegments = {}, 8 for i = 1, 9 do c1.Cable.Particles[i] = {} end')
    cable.run('plugs("i11#Socket_1", "i12#Socket_1")')
    assert cable.eval('crashed') is False
    assert cable.eval('connects') == 0                              # ConnectCable has no room for it
    assert cable.eval('table.concat(firsts, " ")') == "3>1:1 1>2:2"
    assert cable.eval('c1.socks.A == s1 and c1.socks.B == s2') is True
    assert cable.eval('body.ConnectionCable') is None               # the helper forgot it
    assert cable.eval('power.NP.joined["i101"]') is None
    assert cable.eval('c1.gone') is None


def test_one_end_alone_is_really_in(cable):
    cable.run(FIRST)
    cable.run('plugs("-", "i12#Socket_1")')
    assert cable.eval('table.concat(firsts, " ")') == "3>2:2"
    assert cable.eval('c1.socks.B == s2 and c1.socks.A == nil') is True
    assert cable.eval('body.ConnectionCable') is None
    assert cable.eval('#c1.SphereB.did') == 0                       # in through the game, not pinned


def test_the_second_end_goes_in_beside_the_first(cable):
    cable.run(FIRST)
    cable.run('plugs("i11#Socket_1", "-") plugs("i11#Socket_1", "i12#Socket_1")')
    assert cable.eval('crashed') is False
    assert cable.eval('table.concat(firsts, " ")') == "3>1:1 1>2:2"
    assert cable.eval('#destroyed') == 0                            # the same copy, not made anew
    assert cable.eval('s1.other == s2') is True


def test_with_the_body_in_use_the_other_socket_helps_and_forgets(cable):
    cable.run(FIRST)
    cable.run('body.taken = true plugs("i11#Socket_1", "i12#Socket_1")')
    assert cable.eval('crashed') is False
    assert cable.eval('table.concat(firsts, " ")') == "2>1:1 1>2:2"


def test_a_taken_or_unfit_socket_gets_no_first_end(cable):
    cable.run(FIRST)
    cable.run('s2.taken = true plugs("i11#Socket_1", "i12#Socket_1")')
    assert cable.eval('#firsts') == 0
    cable.run('s2.taken = nil s1.valid = false plugs("i11#Socket_1", "i12#Socket_1")')
    assert cable.eval('#firsts') == 0


def test_a_mooring_line_with_one_end_is_left_as_it_was(cable):
    cable.run(FIRST)
    cable.run('c1.bMooringCable = true c1.SphereA.K2_GetComponentLocation = function() return { X = 0, Y = 0, Z = 0 } end plugs("-", "i12#Socket_1")')
    assert cable.eval('#firsts') == 0


def test_the_helper_is_never_the_socket_itself_nor_a_taken_one(cable):
    cable.run(FIRST)
    assert cable.eval('realHelper(s1, s2) == s2') is True
    assert cable.eval('realHelper(s1, s1)') is None
    cable.run('s2.taken = true')
    assert cable.eval('realHelper(s1, s2)') is None


def test_the_games_word_tells_which_end_is_in(cable):
    # Both ends lying at the socket, the distance named the wrong one.
    cable.run('c1.GetSocket = function() return s1 end c1.bDisconnectedA, c1.bDisconnectedB = true, false')
    assert cable.eval('(power.NP.plugsOf(c1))') == "-"
    cable.run('c1.bDisconnectedA, c1.bDisconnectedB = false, true')
    assert cable.eval('select(2, power.NP.plugsOf(c1))') == "-"


def test_a_copy_with_few_segments_after_the_plug_still_gets_the_whole_length(cable):
    # What the game leaves after ConnectCable (two copies, 2026-12-19): the
    # length of the way, with a third of the segments for it. Counted by the
    # length, a cable of 24.4 m came out 15 m long.
    cable.run('''
    c1.Cable.Particles, c1.Cable.NumSegments = {}, 33
    for i = 1, 34 do c1.Cable.Particles[i] = {} end
    c1.Cable.CableLength = 1940
    power.NP.setLength(c1, 0, 2440)
    ''')
    assert cable.eval('#c1.Cable.Particles') == 123
    assert cable.eval('c1.Cable.CableLength') == 2440


SAVES = '''
power.NP.copies["101"] = nil

fakeProps.isOwnNew = function(id) return MINE == true and id == "101" end
c1.socks, c1.ItemsConsumed = { A = s1, B = s2 }, 2
c1:AddSegments(0, 92 - 8)
function moved(len, paid, plugB)
    clock = clock + 5
    n = (n or 5) + 1
    power.handle({ "cable", tostring(n), "i101", "/Game/Cable.BP_ModuleCable_Electric_C", "i11#Socket_1", plugB or "i12#Socket_1",
        "0.0", tostring(len), "0", "", "", "", tostring(paid), "", from = 2 })
end
'''


def test_a_cable_of_the_save_is_as_long_as_at_the_one_who_moved_it(cable):
    # 280 cm at the one who put it elsewhere, 160 in the host's game and save.
    cable.run(SAVES)
    cable.run('moved(2080, 5)')
    assert cable.eval("#c1.Cable.Particles") == 105 and cable.eval("c1.ItemsConsumed") == 5
    cable.run('moved(1000, 3)')
    assert cable.eval("#c1.Cable.Particles") == 51 and cable.eval("c1.ItemsConsumed") == 3
    cable.run('moved(1000, 0)')                 # one that says nothing was paid: not known there
    assert cable.eval("c1.ItemsConsumed") == 3


def test_this_players_own_cable_only_gets_more(cable):
    cable.run(SAVES + "MINE = true")
    cable.run('moved(1000, 1)')
    assert cable.eval("#c1.Cable.Particles") == 93 and cable.eval("c1.ItemsConsumed") == 2
    cable.run('moved(2080, 5)')
    assert cable.eval("#c1.Cable.Particles") == 105 and cable.eval("c1.ItemsConsumed") == 5


def test_one_not_plugged_as_there_yet_waits_with_its_length(cable):
    # More segments first, and the game's ConnectCable has no room for it.
    cable.run(SAVES)
    cable.run('power.NP.takeLength(c1, "i101", "i11#Socket_1", "i77#Socket_1", 4000)')
    assert cable.eval("#c1.Cable.Particles") == 93


def test_a_mooring_lines_length_is_left_alone(cable):
    cable.run(SAVES + "c1.bMooringCable = true")
    cable.run('power.NP.takeLength(c1, "i101", "i11#Socket_1", "i12#Socket_1", 4000)')
    assert cable.eval("#c1.Cable.Particles") == 93
