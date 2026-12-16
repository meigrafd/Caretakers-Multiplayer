"""vehicles.lua, the gyro's anchor (user 2026-12-14): a hook line from one of
the gyro's mooring sockets with its other end loose in the world. power.lua
asks anchorOf to tell it from a boat's mooring line (whose copy is removed when
it never gets into both sockets, and which takes the boat over)."""
from test_vehicle_owner import SETUP


def _start(game):
    game.run(SETUP)
    game.run('start(1, true)')                           # the scan knows v9


def test_a_vehicle_socket_is_known_by_its_id(game):
    _start(game)
    assert game.eval('vehicles.vehicleOfSocket("i9#MooringSocket")') == "v9"
    assert game.eval('vehicles.vehicleOfSocket("i9#MooringSocket1")') == "v9"
    assert game.eval('vehicles.vehicleOfSocket("i77#MooringSocket")') is None   # a boat's
    assert game.eval('vehicles.vehicleOfSocket("@b2#Body")') is None
    assert game.eval('vehicles.vehicleOfSocket("-")') is None
    assert game.eval('vehicles.vehicleOfSocket(nil)') is None


def test_an_anchor_has_one_end_in_a_vehicle_and_one_loose(game):
    _start(game)
    assert game.eval('vehicles.anchorOf("i9#MooringSocket1", "-")') == "v9"
    assert game.eval('vehicles.anchorOf("-", "i9#MooringSocket")') == "v9"
    assert game.eval('vehicles.anchorOf("i9#MooringSocket", "i77#Quay")') is None
    assert game.eval('vehicles.anchorOf("i77#MooringSocket", "-")') is None
    assert game.eval('vehicles.anchorOf("-", "-")') is None


def test_a_tagged_gyro_built_this_session_is_found_too(game):
    # Keyed by props.wire: the socket key carries the same wired id.
    _start(game)
    game.run('upval(vehicles.vehicleOfSocket, "vehicles")["vh-123"] = "/Game/L.L:PersistentLevel.Gyro_2"')
    assert game.eval('vehicles.anchorOf("ih-123#MooringSocket", "-")') == "vh-123"
