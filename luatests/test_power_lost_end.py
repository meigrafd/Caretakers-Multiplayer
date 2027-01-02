"""power.lua (NP.LOST): an end the save has in a socket and the game leaves out
when it loads. The host plugs it in and tells everybody, or the machine behind it
has no power (upstream 0.2.99). Never an end a player pulled out.
Mocks from test_power_load_plug.py; the sockets and AddSegments as in
test_power_plug_memory.py."""
import pytest

from test_power_load_plug import _start

LOST = '''
-- c1: a 520 cm cable with end A in (its battery) and end B out, whose socket s2
-- (number 12, on the module at address 7002) is 610 cm away.
plugs, paid = 0, 0
modules_ = {}
for i, s in ipairs({ s1, s2, s3, s4 }) do
    s.SocketId, s.x = 10 + i, 0
    modules_[i] = { ModuleAddressCached = 7000 + i }
    s.ModuleOwner = { Get = function() return modules_[i] end }
    function s:K2_GetComponentLocation() return { X = self.x, Y = 0, Z = 0 } end
    function s:IsSocketConnectedOrHasCable()
        if self.taken then return true end
        for _, c in ipairs({ c1, c2, c3 }) do for _, v in pairs(c.socks) do if v == self then return true end end end
        return false
    end
    function s:IsValidConnection() return true end
    function s:SetCableConnection(o, side)
        plugs = plugs + 1
        if refuses then return end
        for _, c in ipairs({ c1, c2 }) do
            if c.socks.A == self or c.socks.B == self then
                c.socks[side == 1 and "A" or "B"] = o
                if side == 1 then c.bDisconnectedA = false else c.bDisconnectedB = false end
            end
        end
    end
end
s2.x, s4.x = 610, 610
sockets, looks = { s1, s2, s3, s4 }, 0
do
    local find = FindObjects
    FindObjects = function(a, cls, ...)
        if cls == "ModuleSocketComponent" then looks = looks + 1 return sockets end
        return find(a, cls, ...)
    end
end
for _, c in ipairs({ c1, c2 }) do
    c.CableSegmentLength, c.MaxLength, c.MaxLengthBase, c.at = 20, 0, 2000, 0
    c.Cable = { CableLength = 520, NumSegments = 26, Particles = {} }
    for i = 1, 27 do c.Cable.Particles[i] = {} end
    function c:AddSegments(_, n)
        paid = paid + n
        local k = self.Cable
        for _ = 1, n do k.Particles[#k.Particles + 1] = {} end
        k.NumSegments = #k.Particles - 1
        k.CableLength = k.NumSegments * 20
    end
    for _, side in ipairs({ "SphereA", "SphereB" }) do
        c[side].K2_GetComponentLocation = function() return { X = c.at, Y = 0, Z = 0 } end
    end
end
-- As the world loads it: seen for the first time with end A in.
function half(c, a, idA, idB, modB)
    loaded(c, idA, idB)
    c.socks, c.bDisconnectedA = { A = a }, false
    c.ModuleIDA, c.ModuleIDB = 7000 + idA - 10, modB or 7000 + idB - 10
end
-- Nobody has seen a cable in this world yet.
function newWorld(me, others)
    power.reset()
    sent = {}
    players(me, others)
    power.init(fakeNet, function(fmt, ...) said[#said + 1] = string.format(fmt, ...) end,
        function() controller.Pawn = pawn return controller end, function() return clock end, fakeProps, function() end, me == 1, nil)
    born = clock
    clock = clock + 1
end
function lines(key)
    local n = 0
    for _, s in ipairs(sent) do if s[2]:find("cable|" .. key .. "|", 1, true) == 1 then n = n + 1 end end
    return n
end
function run(s) for _ = 1, s * 4 do clock = clock + 0.25 require("slots").tick() power.tick() end end
said = {}
'''


@pytest.fixture
def world(game):
    _start(game)
    game.run(LOST)
    game.run('newWorld(1, { 2, 3, 4 }) half(c1, s1, 11, 12)')
    return game


def _in(game, c="c1"):
    return game.eval(f"{c}.socks.B ~= nil")


def test_the_end_the_game_left_out_goes_in_and_everybody_is_told_once(world):
    world.run('run(15)')
    assert not _in(world) and world.eval('plugs') == 0            # the game's turn first
    world.run('run(15)')
    assert world.eval('c1.socks.B == s2') is True
    world.run('run(30)')
    assert world.eval('plugs') == 1
    assert world.eval('lines("i101")') == 1                       # one line, to all
    assert world.eval('sent[#sent][1]') == "*"
    assert "|i11#Socket_1|i12#Socket_1|" in [s[2] for s in world.eval('sent').values() if s[2].startswith("cable|")][0]


def test_too_short_for_the_way_it_is_made_longer_first(world):
    world.run('run(30)')
    # 610 cm and a tenth more: 34 segments of 20 cm, it had 26.
    assert world.eval('paid') == 8
    assert world.eval('c1.Cable.CableLength') == 680


def test_long_enough_it_keeps_its_length(world):
    world.run('s2.x = 500 run(30)')
    assert _in(world) and world.eval('paid') == 0


def test_never_longer_than_the_cable_may_get(world):
    world.run('s2.x = 1950 run(30)')
    assert _in(world) and world.eval('c1.Cable.CableLength') == 2000


def test_farther_than_its_longest_it_is_left_as_it_is(world):
    world.run('s2.x = 2010 run(120)')
    assert not _in(world)
    assert world.eval('paid') == 0 and world.eval('plugs') == 0
    assert world.eval('lines("i101")') == 0
    assert world.eval('looks') == world.eval('power.NP.LOST.TRIES')          # then given up, said once
    said = [s for s in world.eval('said').values() if "stays out" in s]
    assert len(said) == 1 and "20.1 m away, the cable gets 20.0 m long at most" in said[0]


def test_a_socket_that_comes_into_place_later_is_not_given_up(world):
    world.run('s2.x = 1390000 run(30)')
    assert not _in(world)
    world.run('s2.x = 610 run(10)')
    assert _in(world)


def test_a_save_before_it_is_in_does_not_lose_it(world):
    # A guest joins at once: the world is saved, and the loose end's number is 0 from
    # then on. It must not go into a socket without a number either.
    world.run('run(6) c1.SocketIDB = 0 s4.SocketId = 0 modules_[4].ModuleAddressCached = 7002')
    world.run('power.NP.gameDone[c1.path] = true run(60)')
    assert world.eval('c1.socks.B == s2') is True and world.eval('plugs') == 1


def test_guests_never_start_it(world):
    world.run('newWorld(3, { 1, 2, 4 }) run(60)')
    assert world.eval('plugs') == 0 and world.eval('looks') == 0


def test_an_end_a_player_pulled_out_stays_out(world):
    # In when first seen; pulled out, the cable keeps the save's number.
    world.run('c1.socks.B, c1.bDisconnectedB = s2, false run(6)')
    world.run('c1.socks.B, c1.bDisconnectedB = nil, true run(60)')
    assert world.eval('plugs') == 0


def test_nor_when_the_world_has_unloaded_the_cable_and_made_it_again(world):
    # The game's part is open again then (NP.gameDone); that a player pulled
    # the end is still known, also one the others were not told of (NP.ver).
    world.run('c1.socks.B, c1.bDisconnectedB = s2, false run(6) c1.socks.B, c1.bDisconnectedB = nil, true run(2)')
    world.run('power.NP.gameDone[c1.path], power.NP.ver = nil, {} power.NP.LOST.made(c1.path) run(60)')
    assert world.eval('plugs') == 0


def test_nor_one_whose_other_end_a_player_has_moved(world):
    world.run('run(6) c1.socks.A, c1.bDisconnectedA = nil, true run(2) c1.socks.A, c1.bDisconnectedA = s3, false run(2)')
    world.run('power.NP.ver = {} run(60)')
    assert world.eval('plugs') == 0


def test_nor_one_whose_plugs_another_player_changed(world):
    world.run('run(6) power.NP.ver["i101"] = { n = 1, by = 3, at = clock } run(60)')
    assert world.eval('plugs') == 0


def test_nor_one_in_the_hand(world):
    world.run('run(6) power.NP.grabbing = function() return true end run(60)')
    assert world.eval('plugs') == 0


def test_nor_one_another_player_had_in_the_hand(world):
    # Let go of again it lies where that player put it, and its plugs are as they were.
    world.run('run(6) cableFrom(3, "i101", "i11#Socket_1", "-") upval(power.NP.LOST.ready, "looseInfo").i101 = { held = true, from = 3 }')
    world.run('run(30) upval(power.NP.LOST.ready, "looseInfo").i101 = { held = false, pos = { X = 300, Y = 0, Z = 0 }, from = 3 } run(60)')
    assert world.eval('plugs') == 0


def test_nor_one_saved_loose_a_mooring_line_or_a_copy(world):
    world.run('c1.SocketIDB = 0 run(60)')
    assert world.eval('plugs') == 0
    world.run('newWorld(1, { 2 }) half(c1, s1, 11, 12) c1.bMooringCable = true run(60)')
    assert world.eval('plugs') == 0
    world.run('newWorld(1, { 2 }) half(c1, s1, 11, 12) c1.bMooringCable = false upval(power.NP.isCopy, "copies")["101"] = 2 run(60)')
    assert world.eval('plugs') == 0


def test_a_taken_socket_is_left_alone(world):
    world.run('s2.taken = true run(120)')
    assert world.eval('plugs') == 0 and world.eval('paid') == 0


def test_the_same_number_on_another_module_is_not_its_socket(world):
    world.run('modules_[2].ModuleAddressCached = 9999 run(120)')
    assert world.eval('plugs') == 0


def test_one_the_game_refuses_is_tried_twelve_times(world):
    world.run('refuses = true run(150)')
    assert world.eval('plugs') == 12
    assert world.eval('lines("i101")') == 0


def test_not_with_every_player_far_from_it_and_a_guest_near_is_enough(world):
    world.run('c1.at = 50000 run(90)')
    assert world.eval('looks') == 0
    world.run('''power.peers.each = function(fn)
        fn(4, { K2_GetActorLocation = function() return { X = 49000, Y = 0, Z = 0 } end }) end run(10)''')
    assert _in(world)


def test_two_of_them_go_in_one_after_the_other(world):
    world.run('half(c2, s3, 13, 14) run(17)')
    assert world.eval('plugs') == 0
    world.run('steps = {} for i = 1, 40 do local n = plugs run(0.25) if plugs > n then steps[#steps + 1] = { clock, plugs - n } end end')
    assert _in(world) and _in(world, "c2")
    assert world.eval('#steps') == 2 and world.eval('steps[1][2]') == 1 and world.eval('steps[2][2]') == 1
    assert world.eval('steps[2][1] - steps[1][1]') >= 0.5
    assert world.eval('lines("i101")') == 1 and world.eval('lines("i102")') == 1


def test_it_waits_until_the_games_own_load_is_done(world):
    world.run('loadedWorld = false run(60)')
    assert world.eval('plugs') == 0
    world.run('loadedWorld = true run(3)')
    assert _in(world)


def test_a_new_world_forgets_them(world):
    world.run('run(6)')
    assert world.eval('next(power.NP.LOST.wait) ~= nil') is True
    world.run('power.reset()')
    assert world.eval('next(power.NP.LOST.wait) == nil and next(power.NP.LOST.had) == nil') is True


def test_the_dlls_list_is_walked_again_only_when_it_has_changed(world):
    world.run('''T = { walks = 0, version = 7, id = 99, nat = upval(power.NP.LOST.look, "native") }
    s2.SocketId = nil
    setmetatable(s2, { __index = function(_, k) if k == "SocketId" then T.walks = T.walks + 1 return T.id end end })
    T.all = T.nat.all
    T.nat.all = function(cls, ...)
        if cls == "ModuleSocketComponent" then return sockets, T.version end
        return T.all(cls, ...)
    end
    run(120)''')
    assert world.eval('T.walks') == 2                             # not once every 5 s, and not given up
    world.run('T.id, T.version = 12, 8 run(10)')
    assert _in(world)


@pytest.mark.parametrize("line", ['c1.bMooringCable = true', 'require("vehicles").anchorOf = function() return "v1" end'])
def test_a_line_known_as_an_anchors_only_later_stays_out(world, line):
    world.run('was = require("vehicles").anchorOf')
    world.run(f'run(6) {line} run(60)')
    world.run('require("vehicles").anchorOf = was')
    assert world.eval('plugs') == 0 and world.eval('paid') == 0
