"""main.lua, deckPosition: what the own pawn stands on is asked of a character
only. The camera drone is a vehicle pawn without a CharacterMovement; asked
all the same, the lookup failed and wrote an error line (host's log
2026-12-20, 00:40:28: "pcall error main.lua:336: attempt to call a
TrivialObject value (method 'GetMovementBase')").

main.lua cannot be loaded outside the game, so the lines themselves are taken
from its source and run here."""
import re

import pytest
from conftest import SCRIPTS


def _lookup():
    src = (SCRIPTS / "main.lua").read_text(encoding="utf-8")
    # On one line (as it was) or over several.
    m = re.search(r"    local okB, base = pcall\(function\(\)[^\n]*end\)\n", src) \
        or re.search(r"    local okB, base = pcall\(function\(\)\n.*?\n    end\)\n", src, re.S)
    assert m, "the movement base lookup is no longer where this test looks for it"
    return "function lookup(pawn)\n" + m.group(0) + "    return okB, base\nend\n"


SETUP = '''
CHARACTER = { IsValid = function() return true end }
function StaticFindObject(path) if path == "/Script/Engine.Character" then return CHARACTER end end
FLOOR = { IsValid = function() return true end }
-- The player's character: its movement component tells the floor.
BODY = { CharacterMovement = { GetMovementBase = function() return FLOOR end } }
function BODY:IsA(c) return c == CHARACTER end
-- The camera drone: a vehicle pawn. A field it does not have reads as a value
-- that cannot be called (UE4SS's TrivialObject).
DRONE = setmetatable({}, { __index = function(_, k)
    if k == "IsA" then return function(_, c) return false end end
    return setmetatable({}, { __index = function() return setmetatable({}, { __call = function()
        error("attempt to call a TrivialObject value (method 'GetMovementBase')") end }) end })
end })
failed = 0
local raw = pcall
pcall = function(f, ...)
    local r = table.pack(raw(f, ...))
    if not r[1] then failed = failed + 1 end
    return table.unpack(r, 1, r.n)
end
'''


@pytest.fixture
def g(game):
    game.run(SETUP + _lookup())
    return game


def test_a_character_is_asked_for_its_floor(g):
    g.run("ok, base = lookup(BODY)")
    assert g.eval("ok") is True and g.eval("base == FLOOR") is True
    assert g.eval("failed") == 0


def test_the_drone_is_asked_nothing(g):
    g.run("ok, base = lookup(DRONE)")
    assert g.eval("ok") is True and g.eval("base") is None
    assert g.eval("failed") == 0
