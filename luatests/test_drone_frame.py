"""drone.lua's frame path (audit #32): a drone that fails every frame is
logged once per player per faults window (faults.fold), not every frame."""

SETUP = '''
clock = 100
logs = {}
package.preload.UEHelpers = function() return {} end
FName = function(s) return s end
StaticFindObject = function(path) return { IsValid = function() return true end, path = path } end
function mklog(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end
faults = require("faults")
faults.init(mklog)
drone = require("drone")
drone.peers = { find = function() return {} end, puppet = function() error("no puppet here") end, onLeave = function() end }
drone.init({ send = function() end, sendSure = function() end }, mklog, function() return {} end, function() return clock end)
function fly(slot)
    drone.handle({ "dronm", "1", "", from = slot })
    drone.handle({ "dron", "2", "0", "0", "0", "0", "0", "0", from = slot })
end
function lines()
    local n = 0
    for _, l in ipairs(logs) do if l:find("drönare-fel", 1, true) then n = n + 1 end end
    return n
end
'''


def _frames(game, n, slots):
    for _ in range(n):
        game.run('clock = clock + 0.016')
        for s in slots:
            game.run(f'drone.handle({{ "dron", "2", "0", "0", "0", "0", "0", "0", from = {s} }})')
        game.run('drone.frame()')


def test_a_failing_drone_is_logged_once_per_window(game):
    game.run(SETUP)
    game.run('fly(2)')
    game.clock = 100.0
    _frames(game, 30, [2])
    assert game.eval('lines()') == 1
    assert "drönare-fel (spelare 2) x" in game.eval('faults.repeats()')
    game.clock = 106.0
    _frames(game, 30, [2])
    assert game.eval('lines()') == 2


def test_two_failing_drones_give_one_line_each(game):
    game.run(SETUP)
    game.run('fly(2) fly(3)')
    game.clock = 100.0
    _frames(game, 30, [2, 3])
    assert game.eval('lines()') == 2
