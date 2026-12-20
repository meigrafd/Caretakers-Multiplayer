"""power.lua: cables plugged and unplugged through the game (stock-take
2026-12-14): ConnectCable for both ends, DisconnectCableFromSocket for an end
another player pulled out, of a copy or of this game's own cable. Before, the ends were moved
onto the sockets and TryEstablishConnection hoped to catch them, and a cable
with one end pulled was destroyed and made anew. Mocks from
test_power_kept_real.py."""

from test_power_kept_real import SETUP, EXTRA

LIB = '''
function upval(fn, name)
    local i = 1
    while true do
        local n, v = debug.getupvalue(fn, i)
        if not n then return nil end
        if n == name then return v end
        i = i + 1
    end
end
plugsOf = upval(power.plugBoth, "plugsOf")
libCalls = {}
lib = obj("/Script/Voyage.Default__VoyageMiscBlueprintFunctionLibrary")
function lib:ConnectCable(cable, a, b) libCalls[#libCalls + 1] = "connect" cable.socks = { A = a, B = b } end
function lib:DisconnectCableFromSocket(s, destroy)
    libCalls[#libCalls + 1] = "disconnect " .. tostring(destroy)
    for k, v in pairs(c1.socks) do if v == s then c1.socks[k] = nil end end
end
'''


def _start(game):
    game.run(SETUP)
    game.run(EXTRA)
    game.run(LIB)


def test_both_ends_are_plugged_through_the_game(game):
    _start(game)
    game.run('a, b = plugsOf(c1) c1.socks = {}')
    assert game.eval('(plugsOf(c1))') == "-"
    assert game.eval('power.plugBoth(c1, a, b)') is True
    assert game.eval('libCalls[1]') == "connect"
    assert game.eval('select(2, plugsOf(c1)) == b')


def test_a_cable_already_in_place_is_left(game):
    _start(game)
    game.run('a, b = plugsOf(c1)')
    assert game.eval('power.plugBoth(c1, a, b)') is True
    assert game.eval('#libCalls') == 0


def test_one_end_only_is_not_for_connect_cable(game):
    _start(game)
    game.run('a, b = plugsOf(c1)')
    assert game.eval('power.plugBoth(c1, a, "-")') is False
    assert game.eval('#libCalls') == 0


def test_without_the_library_the_old_way_stays(game):
    _start(game)
    game.run('a, b = plugsOf(c1) c1.socks = {} objects["/Script/Voyage.Default__VoyageMiscBlueprintFunctionLibrary"] = nil')
    assert game.eval('power.plugBoth(c1, a, b)') is False


def test_an_end_pulled_out_is_unplugged_and_the_cable_kept(game):
    _start(game)
    game.run('a, b = plugsOf(c1)')
    assert game.eval('power.NP.takeOut(c1, a, "-")') is True
    assert game.eval('libCalls[1]') == "disconnect false"     # not destroyed
    assert game.eval('select(2, plugsOf(c1))') == "-"
    assert game.eval('c1.gone') is None


def test_with_the_plugs_right_nothing_is_taken_out(game):
    _start(game)
    game.run('a, b = plugsOf(c1)')
    assert game.eval('power.NP.takeOut(c1, a, b)') is True
    assert game.eval('#libCalls') == 0


def test_a_socket_that_keeps_its_cable_is_told_to_let_go(game):
    _start(game)
    game.run('''
    a, b = plugsOf(c1) broke = 0
    function lib:DisconnectCableFromSocket() end
    s2 = c1.socks.B function s2:BreakConnection() broke = broke + 1 c1.socks.B = nil end
    ''')
    assert game.eval('power.NP.takeOut(c1, a, "-")') is True
    assert game.eval('broke') == 1


def test_an_end_comes_out_of_a_module_not_listed_yet(game):
    # Just back with the player: the cable knows its socket, the mod's list of
    # things does not know the module (two copies on one PC, 2026-12-19).
    _start(game)
    game.run('a, b = plugsOf(c1) for k in pairs(byId) do byId[k] = nil end')
    assert game.eval('power.findSocket(b)') is None
    assert game.eval('power.NP.takeOut(c1, a, "-")') is True
    assert game.eval('select(2, plugsOf(c1))') == "-"
