"""power.lua, a guest's levels against the host's (audit #33): the guest
sends its own level back (chargeback) only when it changed the tank more
than the host did since the last level both had. That level ages: after
NP.AGREED_SECONDS without a charge line for the tank (the guest was away,
out of CHARGE_RADIUS) it is not trusted, and the host's level counts. A
guest who came back no longer overwrote what the host had filled in."""
from test_power_p17 import SETUP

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
local actor = { IsValid = function() return true end, GetComponentByClass = function() return tank end }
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


def test_electricity_without_own_cable_is_always_the_hosts(game):
    _guest(game)
    game.run('charge(0, 100) tank.level = 40 clock = clock + 2 charge(0, 99)')
    assert game.eval('tank.level') == 99 and game.eval('#backs') == 0


def test_after_reset_the_first_line_is_taken(game):
    _guest(game)
    game.run('charge(1, 100) power.reset() tank.level = 40 clock = clock + 2 charge(1, 90)')
    assert game.eval('tank.level') == 90 and game.eval('#backs') == 0
