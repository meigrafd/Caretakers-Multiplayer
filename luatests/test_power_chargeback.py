"""power.lua, a guest's levels against the host's (audit #33): the guest
sends its own level back (chargeback) only when it changed the tank more
than the host did since the last level both had. That level ages: after
NP.AGREED_SECONDS without a charge line for the tank (the guest was away,
out of CHARGE_RADIUS) it is not trusted, and the host's level counts. A
guest who came back no longer overwrote what the host had filled in."""
from test_power_p17 import SETUP
from conftest import table

GUEST = '''
backs = {}
function fakeNet.sendHost(kind, line) backs[#backs + 1] = kind .. "|" .. line end
fakeNet.me = 2
logs = {}
tank = { level = 100 }
function tank:IsValid() return true end
function tank:GetTotalResourcesAmountForType(t) return self.level end
function tank:ForceAddResource(t, d) self.level = self.level + d end
function tank:AddResource(t, d) self.level = self.level + d end
function tank:RemoveResource(t, d) self.level = self.level - d end
local actor = { IsValid = function() return true end, GetComponentByClass = function() return tank end,
    GetClass = function() return { IsValid = function() return true end, GetFullName = function() return "Class /Game/BP_Tank.BP_Tank_C" end } end }
function tank:GetOwner() return actor end
local pc = { GetOwner = function() return actor end }
idsStub = { wire = function(s) return s end, findById = function(id) if id == "T1" then return pc end end }
power.init(fakeNet, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end, function() return { Pawn = nil } end,
    function() return clock end, idsStub, function() end, false, nil)
function charge(t, v)
    power.handle({ "charge", "1", string.format("iT1=%d:%.1f", t, v), from = 1 })
end
'''


def _guest(game):
    game.run(SETUP)
    game.run(GUEST)


def test_a_stale_baseline_lets_the_hosts_level_count(game):
    _guest(game)
    game.run('charge(1, 100)')                 # both at 100
    # Away for ten minutes: this game burnt 60, the host filled in 50.
    game.run('tank.level = 40 clock = clock + 600 charge(1, 90)')
    assert game.eval('tank.level') == 90
    assert game.eval('#backs') == 0


def test_a_fresh_baseline_still_sends_the_guests_change(game):
    _guest(game)
    game.run('charge(1, 100)')
    # Pumped out here within one charge round.
    game.run('tank.level = 40 clock = clock + 2 charge(1, 99)')
    assert game.eval('tank.level') == 40
    assert game.eval('#backs') == 1 and "iT1=1:40.0" in game.eval('backs[1]')
    # Each line renews the baseline: a change after many rounds still goes back.
    for _ in range(20):
        game.run('clock = clock + 2 charge(1, 40)')
    game.run('tank.level = 10 clock = clock + 2 charge(1, 40)')
    assert game.eval('tank.level') == 10 and game.eval('#backs') == 2


def test_a_far_level_is_the_hosts_word_and_no_baseline(game):
    _guest(game)
    game.run('charge(1, 100) tank.level = 40 clock = clock + 2')
    game.run('power.handle({ "charge", "1", "iT1=1:90.0", "f", from = 1 }) power.NP.wishStep()')
    assert game.eval('tank.level') == 90 and game.eval('#backs') == 0
    # Back at the tank, the first near line still decides alone.
    game.run('tank.level = 20 clock = clock + 2 charge(1, 88)')
    assert game.eval('tank.level') == 88 and game.eval('#backs') == 0


def _missing(game, missing):
    game.run('idsStub.findById = function(id) looks = (looks or 0) + 1 %s end' % (
        "" if missing else 'if id == "T1" then return { GetOwner = function() return actorT end } end'))


def test_levels_of_a_module_not_here_yet_are_set_once_it_is(game):
    # A drained tank over there, its module not streamed in here: the 0 is said
    # once and must not be lost; nor may it keep the near lines out.
    _guest(game)
    game.run('actorT = idsStub.findById("T1"):GetOwner() tank.level = 500')
    _missing(game, True)
    game.run('power.handle({ "charge", "1", "iT1=1:80.0,2:5.0", "f", from = 1 }) power.NP.wishStep()')
    game.run('clock = clock + 1 power.handle({ "charge", "1", "iT1=1:0.0", "f", from = 1 })')
    _missing(game, False)
    for _ in range(40):
        game.run('clock = clock + 1 power.NP.wishStep()')
    assert game.eval('tank.level') == 5                  # 1 -> 0, then 2 -> 5 (one mock tank for both)
    assert game.eval('next(power.NP.wish)') is None
    # Close to a missing one: the newest near line counts soon after it loads.
    _missing(game, True)
    for i in range(40):
        game.run(f'clock = clock + 2 charge(1, {100 + i}) power.NP.wishStep()')
    _missing(game, False)
    for i in range(8):
        game.run('clock = clock + 2 charge(1, 50) power.NP.wishStep()')
    assert game.eval('tank.level') == 50


def test_far_levels_of_missing_modules_are_looked_up_ever_less_often(game):
    _guest(game)
    _missing(game, True)
    for i in range(300):
        game.run(f'clock = clock + 1 if {i} % 10 == 0 then power.handle({{ "charge", "1", "iT1=1:{i}.0", "f", from = 1 }}) end looks = looks or 0 power.NP.wishStep()')
    assert 3 <= game.eval('looks') <= 12


def test_electricity_without_own_cable_is_always_the_hosts(game):
    _guest(game)
    game.run('charge(0, 100) tank.level = 40 clock = clock + 2 charge(0, 99)')
    assert game.eval('tank.level') == 99 and game.eval('#backs') == 0


def test_after_reset_the_first_line_is_taken(game):
    _guest(game)
    game.run('charge(1, 100) power.reset() tank.level = 40 clock = clock + 2 charge(1, 90)')
    assert game.eval('tank.level') == 90 and game.eval('#backs') == 0


def test_a_set_that_does_not_take_is_not_sent_back_as_a_change(game):
    # User 2026-12-18: the host filled the gyro, the guest's tank did not take
    # the host's level and sent its 0 back every round; the host's tank was
    # emptied as it was filled and saved empty.
    _guest(game)
    game.run('tank.level = 0 charge(1, 0)')
    game.run('function tank:ForceAddResource() end')     # does not take here
    for v in (44, 106, 120, 56):
        game.run('clock = clock + 2 charge(1, %d)' % v)
    assert game.eval('#backs') == 0
    assert [l for l in table(game.eval('logs')) if "not sent back" in l]


def test_electricity_going_out_at_the_host_is_written_with_what_this_game_had(game):
    """Power out for the host, 30 s later for the guests, and no log said
    when which game had what (report 20261218-222501)."""
    _guest(game)
    game.run('dbg = {} local L = require("log") L.debugOn = true L.sink = function(_, fmt, ...) dbg[#dbg + 1] = string.format(fmt, ...) end')
    game.run('tank.level = 80 charge(0, 80) charge(0, 0)')
    assert game.eval('tank.level') == 0
    out = [l for l in game.eval('dbg').values() if "electricity out at the host" in l]
    assert len(out) == 1 and "here 80.0" in out[0] and "now 0.0" in out[0]
    game.run('charge(0, 0) charge(0, 55)')
    lines = list(game.eval('dbg').values())
    assert len([l for l in lines if "electricity out at the host" in l]) == 1     # not every round
    assert len([l for l in lines if "electricity back at the host" in l]) == 1
    game.run('require("log").debugOn = false')


def test_a_trickle_here_with_none_at_the_host_is_written_once(game):
    """Report 20261218-232741: doors and lifts got a trickle of electricity in
    a guest's game each round with none at the host, and the line was written
    every two seconds, 1783 times in one evening."""
    _guest(game)
    game.run('dbg = {} local L = require("log") L.debugOn = true L.sink = function(_, fmt, ...) dbg[#dbg + 1] = string.format(fmt, ...) end')
    game.run('tank.level = 80 charge(0, 80)')
    for _ in range(5):
        game.run('clock = clock + 2 tank.level = 0.04 charge(0, 0)')
    out = [l for l in game.eval('dbg').values() if "electricity out at the host" in l]
    game.run('require("log").debugOn = false')
    assert len(out) == 1, out


def _fed(game, state='true|@jag#ElectricSocket|iT1#In'):
    game.run('power.NP.cableStates = function() return { c1 = "%s" } end' % state)


def test_a_module_fed_from_my_body_goes_back_though_the_host_is_silent(game):
    """Read in the code, 2026-12-19: the host says a 0 once. A guest who
    charged an empty device from the cable on its body never told the host:
    its own change is only found when a line comes."""
    _guest(game)
    _fed(game)
    game.run('tank.level = 0 charge(0, 0)')              # the host's one word: empty
    game.run('tank.level = 30 clock = clock + 2 power.NP.fedBack()')
    assert game.eval('#backs') == 0                      # one round without a line is not silence
    game.run('clock = clock + 4 power.NP.fedBack()')
    assert table(game.eval('backs')) == ["chargeback|iT1=0:30.0"]
    game.run('clock = clock + 6 power.NP.fedBack()')     # unchanged since: not again
    assert game.eval('#backs') == 1
    game.run('tank.level = 55 clock = clock + 6 power.NP.fedBack()')
    assert game.eval('#backs') == 2 and game.eval('backs[2]') == "chargeback|iT1=0:55.0"


def test_while_the_hosts_lines_come_the_look_stays_out(game):
    _guest(game)
    _fed(game)
    game.run('tank.level = 50 charge(0, 50)')
    for _ in range(5):
        game.run('clock = clock + 2 tank.level = tank.level + 5 charge(0, 50) n = #backs power.NP.fedBack()')
        assert game.eval('#backs == n')                  # what NP.levels sent, nothing on top
    assert game.eval('#backs') >= 1


def test_a_module_my_body_does_not_feed_is_not_looked_at(game):
    _guest(game)
    _fed(game, 'true|iT9#Out|iT1#In')                      # a cable between two modules
    game.run('tank.level = 0 charge(0, 0) tank.level = 30 clock = clock + 10 power.NP.fedBack()')
    assert game.eval('#backs') == 0
    _fed(game, 'true|@jag#ElectricSocket|iT9#In')         # my cable, another module
    game.run('clock = clock + 10 power.NP.fedBack()')
    assert game.eval('#backs') == 0


def test_the_look_runs_once_a_charge_round_and_starts_over_after_reset(game):
    _guest(game)
    _fed(game)
    game.run('tank.level = 0 charge(0, 0) clock = clock + 10 power.NP.fedBack()')
    game.run('tank.level = 30 clock = clock + 1 power.NP.fedBack()')
    assert game.eval('#backs') == 0                      # within the round
    game.run('power.reset() clock = clock + 10 power.NP.fedBack()')
    assert game.eval('#backs') == 0                      # nothing heard in the new world
    assert game.eval('next(power.NP.fedKeys)') is None


def test_a_guest_looks_each_tick_and_the_host_does_not():
    import re
    from pathlib import Path
    src = (Path(__file__).resolve().parent.parent / "mod" / "CoopSync" / "Scripts" / "power.lua").read_text(encoding="utf-8")
    assert re.search(r'if isHost and together then\s+local okC, errC = part\("charging", sendCharges\)[^\n]*\n[^\n]*\n\s+elseif together then\s+'
                     r'local okF, errF = part\("fed levels", NP\.fedBack\)', src)
