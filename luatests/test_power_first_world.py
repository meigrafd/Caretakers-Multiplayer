"""power.lua: what M.reset() sets up for the next world is there for the first
one too. NP.savedSaid was made by the reset alone: until a world had been left
once, every cable that came back with the player ended in an error, and none
was made what the others had meanwhile (two copies on one PC, 2026-12-19)."""
import pathlib
import re

POWER = pathlib.Path(__file__).parent.parent / "mod/CoopSync/Scripts/power.lua"


def _tables_made_by_reset():
    text = POWER.read_text(encoding="utf-8")
    body = re.search(r"^function M\.reset\(\)\n(.*?)^end$", text, re.S | re.M).group(1)
    names = []
    for line in body.splitlines():
        m = re.match(r"\s+([\w., ]+?) = (.*)$", line)
        if not m:
            continue
        left = [x.strip() for x in m.group(1).split(",")]
        right = [x.strip() for x in m.group(2).split("--")[0].split(",")]
        names += [n for n, v in zip(left, right) if re.match(r"(NP|CS)\.\w+$", n) and v == "{}"]
    return names


def test_every_table_the_reset_makes_is_there_from_the_start(game):
    names = _tables_made_by_reset()
    assert "NP.savedSaid" in names and len(names) > 20
    game.run('StaticFindObject = function() end power = require("power") NP, CS = power.NP, power.CS')
    missing = [n for n in names if game.eval(f"type({n})") != "table"]
    assert missing == []
