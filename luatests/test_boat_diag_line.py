"""boat.lua's diagnosis line (every 5 s, debug): what the own character stands
on, and how far it moved against the boat.

Both were read by the line itself, and only with boat.measure on, which no
game ever has (a per-frame measurement for the test bench). So every diagnosis
line of every log said "base -" and "character vs boat max 0.0 cm/frame": two
values nobody had measured (host's and guests' logs 2026-12-20). Now the base
is what main.lua's deck check found in the tick anyway (boat.standing), and
the movement is in the line only when it was measured.

main.lua cannot be loaded outside the game, so its lines are taken from the
source and run here."""
import re

import pytest
from conftest import SCRIPTS

BOAT = '''
package.preload.UEHelpers = function() return {} end
function LoopInGameThreadWithDelay() end
boat = require("boat")
D = { frames = 300, maxDt = 0.024, slow = 0, luaSum = 99, luaMax = 1, relMax = 3.5 }
'''


def test_the_line_names_the_floor_the_deck_check_found(game):
    game.run(BOAT)
    line = game.eval('boat.diagText(D, false, "BP_Boat_Barge_C/SM_Deck", "following")')
    assert line == ("diagnosis: 300 frames, longest 24 ms, 0 over 25 ms, mod 0.33 ms avg 1.00 max per frame, "
                    "base BP_Boat_Barge_C/SM_Deck, following")


def test_a_movement_nobody_measured_is_not_in_the_line(game):
    game.run(BOAT)
    assert "character vs boat" not in game.eval('boat.diagText(D, false, "none", "steering")')
    assert game.eval('boat.diagText(D, true, "none", "steering")').endswith(
        "per frame, character vs boat max 3.5 cm/frame, base none, steering")


def test_before_the_first_deck_check_the_line_says_so(game):
    game.run(BOAT)
    assert game.eval('boat.standing') is None
    assert game.eval('boat.diagText(D, false, boat.standing, "steering")').endswith("base not read yet, steering")


# --- main.lua: the deck check tells boat.lua -------------------------------

def _deck_lines():
    src = (SCRIPTS / "main.lua").read_text(encoding="utf-8")
    m = re.search(r"    local okB, base = pcall\(function\(\)\n.*?\n    local baseName = [^\n]*\n(    boat\.standing = [^\n]*\n)?", src, re.S)
    assert m, "the movement base lookup is no longer where this test looks for it"
    return "function floorOf(pawn)\n" + m.group(0) + "    return baseName\nend\n"


def _helm_lines():
    src = (SCRIPTS / "main.lua").read_text(encoding="utf-8")
    m = re.search(r"    if boat\.isBoat\(pawn\) then\n(        boat\.standing = [^\n]*\n)?", src)
    assert m, "the helm branch of the deck check is no longer where this test looks for it"
    return "function helm(pawn)\n" + m.group(0) + "    end\nend\n"


MAIN = '''
boat = { isBoat = function(p) return p.isBoat == true end }
CHARACTER = { IsValid = function() return true end }
function StaticFindObject(path) if path == "/Script/Engine.Character" then return CHARACTER end end
package.loaded.alive = { class = function(o) return o and o.cls end }
local function comp(name, owner)
    return { IsValid = function() return true end, GetOwner = function() return owner end,
        GetFName = function() return { ToString = function() return name end } end }
end
DECK = comp("SM_Deck", { cls = "BP_Boat_Barge_C" })
function body(floor)
    local b = { CharacterMovement = { GetMovementBase = function() return floor end } }
    function b:IsA(c) return c == CHARACTER end
    return b
end
DRONE = { IsA = function() return false end }
WHEEL = { isBoat = true }
'''


@pytest.fixture
def g(game):
    game.run(MAIN + _deck_lines() + _helm_lines())
    return game


def test_standing_on_the_deck_is_told_to_the_boat_module(g):
    g.run("floorOf(body(DECK))")
    assert g.eval("boat.standing") == "BP_Boat_Barge_C/SM_Deck"


def test_nothing_underfoot_is_none(g):
    g.run("floorOf(body(DECK)) floorOf(body(nil))")       # jumped off
    assert g.eval("boat.standing") == "none"
    g.run("floorOf(body(DECK)) floorOf(DRONE)")           # the camera drone stands on nothing
    assert g.eval("boat.standing") == "none"


def test_at_the_wheel_it_is_driving(g):
    g.run("floorOf(body(DECK)) helm(WHEEL)")
    assert g.eval("boat.standing") == "driving"
    g.run("helm(body(DECK))")                              # a character is no boat: unchanged
    assert g.eval("boat.standing") == "driving"
