"""power.lua, the levels of a vehicle's own module (user 2026-12-20, report
20261220-214115): a guest landed the gyro on a rock, got in again to take off,
and the engine went out with the rotor still turning and 71 l of petrol in the
tank. His log has one RemoveResource on the gyro's module 16 s after he got
in; no blueprint of the game makes that call on a vehicle, and in the mod
only power.lua's setLevel does: the host's word about its own copy, set in
the gyro he was flying.
  - a vehicle's engine energy is no level: not told, not set, not sent back
    (the host's log: "type 5 from player 2: 3458.3 -> 0.0", five times)
  - while this player drives it, the host's word takes nothing out of the
    vehicle's module; this game's amount goes back instead
Mocks from test_power_chargeback.py."""
from test_power_chargeback import GUEST
from test_power_p17 import SETUP
from conftest import table

ENGINE = 5      # EModuleResourceType::PhysicalEnergy
PETROL = 1

VEHICLE = '''
isVehicle, driving = true, false
package.loaded.vehicles = {
    ofModule = function(k) return isVehicle and k == "iT1" and "vT1" or nil end,
    drives = function(k) return isVehicle and driving and k == "iT1" end,
}
power.NP.vehMod = nil
'''


def _guest(game, driving=False):
    game.run(SETUP)
    game.run(GUEST)
    game.run(VEHICLE)
    game.run(f'driving = {"true" if driving else "false"}')


# --- the engine's energy ----------------------------------------------------------

def test_the_hosts_copy_does_not_empty_the_engine_of_the_one_who_flies(game):
    _guest(game, driving=True)
    game.run(f'tank.level = 3458 charge({ENGINE}, 0)')
    assert game.eval('tank.level') == 3458
    for _ in range(10):
        game.run(f'clock = clock + 2 charge({ENGINE}, 0)')
    assert game.eval('tank.level') == 3458 and game.eval('#backs') == 0


def test_nor_does_a_copy_with_its_engine_off_tell_its_nothing_back(game):
    """The same report, an hour before, the other way round: 'level ... type 5
    from player 2: 3458.3 -> 0.0' four times in the host's log."""
    _guest(game)                                         # the gyro stands here, another flies it
    game.run(f'tank.level = 100 charge({ENGINE}, 100) tank.level = 0 clock = clock + 2 charge({ENGINE}, 100)')
    assert game.eval('#backs') == 0 and game.eval('tank.level') == 0


def test_the_host_does_not_take_a_vehicles_engine_energy_from_a_guest(game):
    game.run(SETUP)
    game.run(GUEST.replace("function() return clock end, idsStub, function() end, false, nil)",
                           "function() return clock end, idsStub, function() end, true, nil)"))
    game.run(VEHICLE)
    assert game.eval('power.isHost ~= false')            # the init above made a host
    game.run(f'tank.level = 3458 power.handle({{ "chargeback", "1", "iT1={ENGINE}:0.0", from = 2 }})')
    assert game.eval('tank.level') == 3458
    game.run(f'power.handle({{ "chargeback", "1", "iT1={PETROL}:71.0", from = 2 }})')     # its petrol it does
    assert game.eval('tank.level') == 71


def test_the_host_tells_a_vehicles_tank_without_the_engine_energy(game):
    _guest(game)
    game.run(f'e = {{ key = "iT1", types = {{ 0, {PETROL}, {ENGINE} }} }} s = power.NP.storesOf(e)')
    assert table(game.eval('s')) == [0, PETROL]
    assert game.eval('power.NP.storesOf(e) == s')        # the list is made once
    # Any other module keeps all it has (a boat engine's amount goes on as before).
    game.run(f'o = {{ key = "iT2", types = {{ 0, {ENGINE} }} }}')
    assert game.eval('power.NP.storesOf(o) == o.types')


def test_on_any_other_module_the_hosts_amount_is_set_as_before(game):
    _guest(game)
    game.run(f'isVehicle = false tank.level = 280 charge({ENGINE}, 0)')
    assert game.eval('tank.level') == 0


def test_a_boat_engines_energy_never_goes_back_to_the_host(game):
    """Report 20261220-220348: 'level ci.../ChildActor type 5 changed here:
    279.5 -> 103.1 (host 279.5), sending' in the guest's log, and the host's
    engine was cut to 103.1 under way."""
    _guest(game)
    game.run(f'isVehicle = false tank.level = 279.5 charge({ENGINE}, 279.5)')
    game.run(f'tank.level = 103.1 clock = clock + 2 charge({ENGINE}, 279.5)')
    assert game.eval('#backs') == 0
    assert game.eval('tank.level') == 279.5              # the host's, set here


def test_nor_does_the_host_take_one_from_a_guest_of_an_older_build(game):
    game.run(SETUP)
    game.run(GUEST.replace("function() return clock end, idsStub, function() end, false, nil)",
                           "function() return clock end, idsStub, function() end, true, nil)"))
    game.run(VEHICLE)
    game.run(f'isVehicle = false tank.level = 279.5 power.handle({{ "chargeback", "1", "iT1={ENGINE}:103.1", from = 2 }})')
    assert game.eval('tank.level') == 279.5


# --- the module of the vehicle this player drives -----------------------------------

def test_the_hosts_lower_level_is_not_taken_out_of_the_vehicle_i_drive(game):
    """The case of the report: no line for two minutes, then the host's
    amount, less than this game's."""
    _guest(game, driving=True)
    game.run(f'tank.level = 80 charge({PETROL}, 80)')
    game.run('removed = 0 local rm = tank.RemoveResource function tank:RemoveResource(t, d, how) removed = removed + 1 rm(self, t, d) end')
    game.run('local add = tank.AddResource function tank:AddResource(t, d) if d < 0 then removed = removed + 1 end add(self, t, d) end')
    game.run(f'clock = clock + 120 charge({PETROL}, 40)')
    assert game.eval('tank.level') == 80 and game.eval('removed') == 0
    assert table(game.eval('backs')) == ["chargeback|iT1=1:80.0"]
    assert len([l for l in table(game.eval('logs')) if "not taken out" in l]) == 1
    # Each round until the host has it; written once.
    game.run(f'clock = clock + 2 charge({PETROL}, 40)')
    assert game.eval('#backs') == 2 and game.eval('tank.level') == 80
    assert len([l for l in table(game.eval('logs')) if "not taken out" in l]) == 1
    game.run(f'clock = clock + 2 charge({PETROL}, 80)')
    assert game.eval('#backs') == 2


def test_nor_its_electricity(game):
    _guest(game, driving=True)
    game.run('tank.level = 50 charge(0, 50) clock = clock + 2 charge(0, 0)')
    assert game.eval('tank.level') == 50
    assert table(game.eval('backs')) == ["chargeback|iT1=0:50.0"]


def test_what_someone_fills_in_at_the_host_is_still_put_in(game):
    _guest(game, driving=True)
    game.run(f'tank.level = 108 charge({PETROL}, 108)')
    game.run(f'tank.level = 107 clock = clock + 2 charge({PETROL}, 158)')
    assert game.eval('tank.level') == 158 and game.eval('#backs') == 0


def test_what_the_driver_used_still_goes_back_as_before(game):
    _guest(game, driving=True)
    game.run(f'tank.level = 108 charge({PETROL}, 108)')
    game.run(f'tank.level = 70 clock = clock + 2 charge({PETROL}, 108)')
    assert game.eval('tank.level') == 70
    assert table(game.eval('backs')) == ["chargeback|iT1=1:70.0"]


def test_out_of_the_seat_the_hosts_lower_level_counts_again(game):
    _guest(game, driving=True)
    game.run(f'tank.level = 80 charge({PETROL}, 80)')
    game.run(f'driving = false clock = clock + 120 charge({PETROL}, 40)')
    assert game.eval('tank.level') == 40 and game.eval('#backs') == 0


def test_another_module_is_lowered_while_i_drive_something(game):
    _guest(game, driving=True)
    game.run(f'isVehicle = false tank.level = 80 charge({PETROL}, 80) clock = clock + 120 charge({PETROL}, 40)')
    assert game.eval('tank.level') == 40 and game.eval('#backs') == 0


def test_a_set_in_a_vehicles_module_is_written(game):
    _guest(game)
    game.run('dbg = {} local L = require("log") L.debugOn = true L.sink = function(_, fmt, ...) dbg[#dbg + 1] = string.format(fmt, ...) end')
    game.run(f'tank.level = 80 charge({PETROL}, 80) clock = clock + 120 charge({PETROL}, 40)')
    out = [l for l in game.eval('dbg').values() if "set in a vehicle's module" in l]
    game.run('require("log").debugOn = false')
    assert len(out) == 1 and "type 1" in out[0] and "80.0 -> 40.0" in out[0], out


# --- vehicles.lua: which module is whose ----------------------------------------------

def test_a_module_key_names_its_vehicle():
    import re
    from pathlib import Path
    src = (Path(__file__).resolve().parent.parent / "mod" / "CoopSync" / "Scripts" / "vehicles.lua").read_text(encoding="utf-8")
    body = src[src.index("function M.ofModule"):src.index("function M.anchorOf")]
    assert 'moduleKey:match("^i([^~#|]+)")' in body and 'vehicles[key]' in body
    assert re.search(r'function M\.drives\(moduleKey\)\s+return driving ~= nil and M\.ofModule\(moduleKey\) == driving', body)
