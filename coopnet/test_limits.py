"""The player limit has one source, the mod's Scripts/maxplayers.lua (limits.py)."""
import pathlib
import re

import pytest

import lan
import limits
import session

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "mod" / "CoopSync" / "Scripts"


def test_coopnet_reads_the_mods_number():
    text = (SCRIPTS / "maxplayers.lua").read_text(encoding="utf-8")
    assert limits.MAX_PLAYERS == limits.parse(text)
    assert session.MAX_PLAYERS == limits.MAX_PLAYERS


def test_slot_digits_follow_the_limit():
    digits = bytes(sorted(session.SLOT_DIGITS))
    assert digits == b"123456789"[:limits.MAX_PLAYERS]
    assert session.DESTS == session.SLOT_DIGITS | {ord("*")}


def test_lan_announces_the_limit_before_hosting():
    assert lan.LanLink.__init__.__code__.co_names.count("MAX_PLAYERS") == 1


def test_built_layout_is_found(tmp_path):
    # <mod>/coopnet/coopnet.exe beside <mod>/Scripts.
    (tmp_path / "Scripts").mkdir()
    (tmp_path / "Scripts" / "maxplayers.lua").write_text("-- note\nreturn 6\n", encoding="utf-8")
    assert limits.read([tmp_path / "missing.lua", tmp_path / "Scripts" / "maxplayers.lua"]) == 6


def test_missing_file_stops_coopnet(tmp_path):
    with pytest.raises(RuntimeError, match="maxplayers.lua not found"):
        limits.read([tmp_path / "nope.lua"])


@pytest.mark.parametrize("text", ["return 1\n", "return 10\n", "return x\n", "-- return 8\n"])
def test_bad_values_are_refused(text):
    with pytest.raises(ValueError):
        limits.parse(text)


# The literal forms the player count had before it moved to maxplayers.lua.
# A new one would make the mod and coopnet disagree after a change of the limit.
LUA_FORMS = [
    r"slot\s*[<>]=?\s*8\b", r"id\s*[<>]=?\s*8\b", r"\b[12],\s*8\s+do\b",
    r"max\s*=\s*8\b", r"MAX_\w*\s*=.*\b8\s*$", r"%\s*8\)",
    # The slot digit as a byte: "1" is 49, "8" is 56.
    r"\b49\b.*[<>]=?\s*5[0-7]\b",
]
PY_FORMS = [r"MAX_PLAYERS\s*=\s*\d", r"b\"\*?12345678\"", r"<=\s*56\b", r"players\s*=\s*\(1,\s*8\)"]


def _hits(files, forms):
    out = []
    for f in files:
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            code = line.split("--", 1)[0] if f.suffix == ".lua" else line.split("#", 1)[0]
            if any(re.search(p, code) for p in forms):
                out.append(f"{f.name}:{n}: {line.strip()}")
    return out


def test_no_player_count_outside_the_one_place():
    lua = [f for f in SCRIPTS.glob("*.lua") if f.name != "maxplayers.lua"]
    py = [f for f in (ROOT / "coopnet").glob("*.py") if not f.name.startswith("test_")]
    assert _hits(lua, LUA_FORMS) == []
    assert _hits(py, PY_FORMS) == []


def test_lua_modules_take_it_from_maxplayers():
    for name in ("bugreport", "drift", "hostset", "latency", "lobby", "net", "overview", "peers"):
        src = (SCRIPTS / f"{name}.lua").read_text(encoding="utf-8")
        assert 'local MAX_PLAYERS = require("maxplayers")' in src, name
