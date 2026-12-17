"""The Settings page's colour and marker rows (user 2026-12-16): the square in
the row, taken colours not offered, a change shown at the next look at the
pointer and not once a second."""
from conftest import SCRIPTS

WIN = (SCRIPTS / "mpwindow.lua").read_text(encoding="utf-8")

# The window's own functions, cut out of the file: the page itself needs the game.
PICK = '''
marks, colors, T = require("marks"), require("colors"), function(k, ...) return k .. table.concat({ ... }, ",") end
require("store").init("main", function() end) marks.init(function() end)
lobby = { players = { [1] = { name = "Host", colour = 1 }, [2] = { name = "Anna", colour = 2 } } }
FText = function(s) return s end
'''


def _cut(name):
    start = WIN.index("local function %s(" % name)
    return WIN[start:WIN.index("\nend\n", start) + 5]


def _setup(game):
    body = "\n".join(_cut(n) for n in ("setOptions", "colourHolder"))
    body += '''
local hostset = { DEFAULTS = {} }
local function keeper(key) return marks end
local function valueText(key, v) return tostring(v) .. (v > 0 and colourHolder(v) and "taken" or "") end
'''
    body += "\n".join(_cut(n) for n in ("stepIndex", "stepsOf", "stepTexts", "widgetValue", "refreshColours"))
    game.run(PICK + 'function mySlot() return 1 end\n' + body + '''
steps, refreshC = stepsOf, refreshColours
box = { opts = {}, i = 0, fills = 0 }
function box:ClearOptionsK2() self.opts = {} self.fills = self.fills + 1 end
function box:AddOptionK2(t) self.opts[#self.opts + 1] = t end
function box:SetSelectedIndexK2(i) self.i = i end
function box:GetSelectedIndex() return self.i end
S = { set = { mycolour = { w = box, kind = "choice", steps = steps("mycolour"), texts = "" } } }
refreshC(S)
''')


def _steps(game):
    return [int(x) for x in game.eval('table.concat(steps("mycolour"), ",")').split(",")]


def test_a_taken_colour_is_not_offered(game):
    _setup(game)
    assert _steps(game) == [0, 1, 3, 4, 5, 6, 7, 8]      # the own one is


def test_the_offer_follows_the_players_and_keeps_the_choice(game):
    _setup(game)
    game.run('box.i = 4 refreshC(S) n = box.fills refreshC(S)')       # colour 5 chosen
    assert game.eval('box.fills == n') is True
    game.run('lobby.players[3] = { name = "Bo", colour = 4 } refreshC(S)')
    assert game.eval('box.opts[box.i + 1]') == "5"
    game.run('lobby.players[3].colour = 5 refreshC(S)')
    assert game.eval('box.i') == 0                        # taken meanwhile: automatic


def test_the_colour_already_asked_for_stays(game):
    _setup(game)
    game.run('marks.setMany({ mycolour = 2 })')
    assert 2 in _steps(game)


def test_the_square_is_in_the_row_and_choices_show_at_once():
    row = WIN[WIN.index("function ui.row("):WIN.index("function ui.toggle(")]
    assert row.count("ui.inRow(") == 2 and "AddChildToHorizontalBox(ui.boxed(sq" not in row
    assert "small:SetVisibility(HIT_TEST_INVISIBLE)" in WIN       # clicks reach the row
    loop = _cut("hoverLoop")
    assert 'page(W).id == "settings" and drawPreviews(W)' in loop
