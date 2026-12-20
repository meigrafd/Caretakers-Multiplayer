"""power.lua: the log line for a word about something that is not in this
game. A guest rode two elevators while the host stood in the portal room: the
host wrote 14 warnings "does not exist here" in two minutes, and every one of
those states was kept and applied when the area loaded (report 20261220). A
warning is for what ought to be here: a word from a player in this game's own
area. From a player in another area it is a debug line."""

from test_power_wish import SETUP

LOGS = '''
WARN, DEBUG = {}, {}
local log = require("log")
log.debugOn = true
log.sink = function(level, fmt, ...) if level == "debug" then DEBUG[#DEBUG + 1] = string.format(fmt, ...) end end
power.init(fakeNet, function(fmt, ...) WARN[#WARN + 1] = string.format(fmt, ...) end, function() return { Pawn = pawn } end,
    function() return clock end, fakeProps, function(cmd) consoles[#consoles + 1] = cmd end, true, nil)
-- zone.lua: player 2 leads an area of its own, or is in this game's.
function area(own)
    package.loaded.zone = { mate = function(slot) return not own end, leaderOf = function(slot) return own and slot or 1 end }
end
function has(list, text)
    for _, l in ipairs(list) do if l:find(text, 1, true) then return true end end
    return false
end
'''

CASES = [
    ("mstate", 'msg("mstate", "2", "i5", "1")', "machine i5"),
    ("switch", 'msg("switch", "2", "i6", "1")', "switch i6"),
]


def _setup(game, own):
    game.run(SETUP + LOGS)
    game.run('area(%s)' % ("true" if own else "false"))
    return game.lua.globals()


def test_a_word_from_a_player_in_this_area_is_a_warning(game):
    _setup(game, False)
    for kind, send, what in CASES:
        game.run(send)
        assert game.eval('has(WARN, "%s does not exist here")' % what) is True
        assert game.eval('wish("%s", "%s") ~= nil' % (kind, what.split()[1])) is True


def test_a_word_from_a_player_in_another_area_is_no_warning(game):
    _setup(game, True)
    for kind, send, what in CASES:
        game.run(send)
        assert game.eval('has(DEBUG, "%s is not loaded here, player 2 is in another area")' % what) is True
        # Kept all the same, and applied when the area loads.
        assert game.eval('wish("%s", "%s") ~= nil' % (kind, what.split()[1])) is True
    assert game.eval('#WARN') == 0


def test_without_areas_it_is_a_warning_as_before(game):
    game.run(SETUP + LOGS)
    game.run('package.loaded.zone = nil msg("mstate", "2", "i5", "1")')
    assert game.eval('has(WARN, "machine i5 does not exist here")') is True


def test_a_wish_tried_again_writes_no_line(game):
    _setup(game, False)
    game.run('msg("mstate", "2", "i5", "1")')
    n = game.eval('#WARN')
    game.run('pass() clock = clock + 5 step() pass() clock = clock + 5 step()')
    assert game.eval('#WARN') == n
