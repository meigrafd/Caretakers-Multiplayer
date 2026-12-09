"""loglang.lua and logtext.lua: the mod's log lines in Swedish or English.

Every log call's format (log, dlog, dbg.log, M.dlog, NP.dlog with a literal
format, the local aliases out/say/report called with one, and main.lua's
pcall line) must have an English entry with the same placeholders in the
same order, or it would stay Swedish in an English log. logwords.lua does
the same for values the code passes into a line.
"""
import re

import pytest

from conftest import SCRIPTS

BS = chr(92)
LIT = '"(?:[^"' + BS + BS + '\n]|' + BS + BS + '.)*"'
CALL = re.compile(r'(?<![A-Za-z_.])(?:log|dlog|dbg\.log|NP\.dlog|M\.dlog)\s*(?:\(|,)\s*(' + LIT + ')'
                  r'|(?<![A-Za-z_.:])(?:out|say|report)\s*\(\s*(' + LIT + ')')
PH = re.compile(r"%[-+ #0]*\d*(?:\.\d+)?[a-zA-Z%]")


def _formats():
    found = {}
    for f in sorted(SCRIPTS.glob("*.lua")):
        if f.name in ("logtext.lua", "logwords.lua"):
            continue
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if line.lstrip().startswith("--"):
                continue
            for m in CALL.finditer(line):
                lit = m.group(1) or m.group(2)
                found.setdefault(lit[1:-1], f"{f.name}:{i}")
    return found


def _table(game, name="logtext"):
    t = game.require(name)
    return {k: v for k, v in t.items()}


def test_every_log_format_has_an_english_entry(game):
    table = _table(game)
    found = _formats()
    assert len(found) > 600
    missing = [f"{at}: {fmt}" for fmt, at in found.items() if fmt not in table]
    assert missing == []


def test_alias_calls_are_found():
    found = _formats()
    assert any(at.startswith("boat.lua") and "%s" in f for f, at in found.items()
               if "bildrutekrok" in f)


@pytest.mark.parametrize("name", ["logtext", "logwords"])
def test_entries_keep_their_placeholders(game, name):
    bad = [k for k, v in _table(game, name).items() if PH.findall(k) != PH.findall(v)]
    assert bad == []


@pytest.mark.parametrize("name", ["logtext", "logwords"])
def test_no_swedish_letters_left_in_english(game, name):
    left = [v for v in _table(game, name).values() if re.search("[åäöÅÄÖ]", v)]
    assert left == []


# Swedish words without å, ä, ö that the letter check above cannot see.
SWEDISH = {"och", "inte", "vid", "med", "till", "inne", "utan", "jag", "ingen", "inget",
           "lugnt", "lutning", "luft", "glider", "spelare", "nu", "gick", "har", "ett", "en"}


@pytest.mark.parametrize("name", ["logtext", "logwords"])
def test_no_common_swedish_words_left_in_english(game, name):
    left = [v for v in _table(game, name).values()
            if SWEDISH & set(re.findall(r"[a-z]+", re.sub(r"%[-+ #0]*\d*(?:\.\d+)?[a-zA-Z%]", "", v.lower())))]
    assert left == []


def test_values_seen_in_a_log_are_english(game):
    game.run('ll = require("loglang") ll.init("main") if not ll.english then ll.toggle() end')
    for sv, en in [
        ("0:0.00 fälla:0.00 lutning:0.00 luft:0.03", "0:0.00 trap:0.00 tilt:0.00 air:0.03"),
        ("lugnt i 5 s", "calm for 5 s"),
        ("inne i SaveGames", "in SaveGames"),
        ("glider vid -1300/784", "sliding at -1300/784"),
        ("3.2 µs (minne +1.5 KB)", "3.2 µs (memory +1.5 KB)"),
        ("BP_luft_C", "BP_luft_C"),
    ]:
        assert game.eval(f'll.args("{sv}")') == en
    game.run("ll.toggle()")


def test_words_keep_leading_and_trailing_space(game):
    bad = [k for k, v in _table(game, "logwords").items()
           if k[:1].isspace() != v[:1].isspace() or k[-1:].isspace() != v[-1:].isspace()]
    assert bad == []


def test_values_are_translated_in_english_only(game):
    game.run('ll = require("loglang") ll.init("main")')
    game.run('function L(...) return string.format(ll.format("%s: %s"), ll.args(...)) end')
    assert game.eval('L("styr", "ingen båt")') == "styr: ingen båt"
    game.run("ll.toggle()")
    # A whole word, a sub-format with a word inside, a tail glued on, a
    # value that is not in the table, and non-string values.
    assert game.eval('ll.args("ingen båt")') == "no boat"
    assert game.eval('ll.args("max 3 aktiva 2 radie 500/-20 runt spelaren styr")') ==         "max 3 active 2 radius 500/-20 around the player " + game.eval('ll.args("styr")')
    assert game.eval('ll.args("x, förtöjd med 2 linor")') == "x, moored with 2 lines"
    assert game.eval('ll.args("BP_Boat_C_1")') == "BP_Boat_C_1"
    # Pieces of a value joined by the code: each known word replaced, but
    # not inside a name.
    trap, tilt = game.eval('ll.args("fälla")'), game.eval('ll.args("lutning")')
    assert game.eval('ll.args("nät:0.1 fälla:0.2 lutning:0.3")') ==         f"{game.eval('ll.args(\"nät\")')}:0.1 {trap}:0.2 {tilt}:0.3"
    assert game.eval('ll.args("boat 0.1/2, tunga skanningar 1 tagna, 0 uppskjutna, 0 tvingade, längst 3 tick")') ==         "boat 0.1/2, heavy scans 1 taken, 0 deferred, 0 forced, longest 3 ticks"
    assert game.eval('ll.args("BP_fälla_C")') == "BP_fälla_C"
    assert game.eval('select("#", ll.args(1, nil, true))') == 3
    assert game.eval('L("100%", "på")') == "100%: " + game.eval('ll.args("på")')
    game.run("ll.toggle()")


def test_swedish_by_default_english_when_chosen_and_kept(game):
    game.run('ll = require("loglang") ll.init("main")')
    fmt = "spelare %d ansluten (%s)"
    assert game.eval(f'll.format("{fmt}")') == fmt
    assert game.eval("ll.toggle()") is True
    assert game.eval(f'll.format("{fmt}")') == "player %d connected (%s)"
    assert game.eval('ll.format("finns inte i tabellen %s")') == "finns inte i tabellen %s"
    assert game.state()["logLanguage"] == "en"
    # The next start reads the choice back.
    game.run('package.loaded.loglang, package.loaded.store = nil, nil ll = require("loglang") ll.init("main")')
    assert game.eval("ll.english") is True
    game.run("ll.toggle()")
    assert game.state()["logLanguage"] == "sv"


def test_every_language_has_the_menu_row():
    src = (SCRIPTS / "text.lua").read_text(encoding="utf-8")
    assert src.count("log_lang = ") == src.count("joining = ") >= 13


def test_folded_frame_error_labels_are_english(game):
    # Audit #32: the frame paths' errors go through faults.fold, whose line is
    # "%s: %s" with the label as a value; test_every_log_format_has_an_english_entry
    # cannot see a missing label.
    game.run('ll = require("loglang") ll.init("main") if not ll.english then ll.toggle() end')
    for sv, en in [
        ("anim-fel (docka 3)", "anim error (puppet 3)"),
        ("anim-sändfel", "anim send error"),
        ("bildrute-fel", "frame error"),
        ("blixt-fel", "lightning error"),
        ("drönare-fel", "drone error"),
        ("drönare-fel (spelare 4)", "drone error (player 4)"),
        ("däck-fel", "deck error"),
        ("skott-fel", "shot error"),
        ("vapeneffekt-fel", "weapon effect error"),
    ]:
        assert game.eval(f'll.args("{sv}")') == en
    game.run("ll.toggle()")


def test_the_old_choice_file_moves_into_state_json(game):
    (game.io / "loggsprak.txt").write_text("en\n")
    game.run('ll = require("loglang") ll.init("main")')
    assert game.eval("ll.english") is True
    assert game.state()["logLanguage"] == "en" and not (game.io / "loggsprak.txt").exists()
