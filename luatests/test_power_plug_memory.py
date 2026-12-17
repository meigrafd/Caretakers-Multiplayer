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
    c.Cable.CableLength = 160
    function c:AddSegments(_, n)
        if n <= 0 then return end
        local k = self.Cable
        k.NumSegments = k.NumSegments + n
        for _ = 1, n do k.Particles[#k.Particles + 1] = {} end
        k.CableLength = k.CableLength + 12 * n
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
    assert abs(cable.eval('c1.Cable.CableLength') - 3000) <= 12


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
