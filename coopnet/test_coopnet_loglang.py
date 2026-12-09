"""loglang.py and logtext_en.py: coopnet's log in Swedish or English."""
import ast
import io
import os
import pathlib
import re

import loglang
import logtext_en

HERE = pathlib.Path(__file__).parent
SWEDISH = {"och", "inte", "till", "med", "från", "spelare", "ingen", "inget", "rader", "klar", "skickat"}


def _template(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value.replace("{", "{{").replace("}", "}}")
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value.replace("{", "{{").replace("}", "}}") if isinstance(v, ast.Constant) else "{}"
                       for v in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        a, b = _template(node.left), _template(node.right)
        return a + b if a is not None and b is not None else None
    return None


def _prints():
    found = {}
    for f in sorted(HERE.glob("*.py")):
        if f.name.startswith("test_") or f.name in ("conftest.py", "logtext_en.py"):
            continue
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "print" and node.args:
                found[_template(node.args[0])] = f"{f.name}:{node.lineno}"
    return found


def test_every_print_has_an_english_line():
    found = _prints()
    assert len(found) > 40 and None not in found
    missing = [f"{at}: {t}" for t, at in found.items()
               if t not in logtext_en.LINES and re.search("[åäö]", t)]
    assert missing == []


def test_entries_keep_their_values():
    bad = [k for k, v in logtext_en.LINES.items() if k.count("{}") != v.count("{}")]
    assert bad == []


def test_no_swedish_left_in_english():
    left = [v for v in list(logtext_en.LINES.values()) + list(logtext_en.WORDS.values())
            if re.search("[åäöÅÄÖ]", v) or SWEDISH & set(re.findall("[a-zåäö]+", v.lower()))]
    assert left == []


def test_lines_follow_the_choice_file(tmp_path):
    tr = loglang.Translator(str(tmp_path))
    line = "coopnet: spelare 3 ansluten (lan:127.0.0.1:5), 3/8"
    assert tr.line(line) == line                      # no file: Swedish
    (tmp_path / "state.json").write_text('{\n  "logLanguage": "en"\n}\n')
    tr.checked = float("-inf")
    assert tr.line(line) == "coopnet: player 3 connected (lan:127.0.0.1:5), 3/8"
    assert tr.line("coopnet: Steam SendBufferSize 524288") == "coopnet: Steam SendBufferSize 524288"
    assert tr.line("Traceback (most recent call last):") == "Traceback (most recent call last):"
    assert tr.line("coopnet: okänd rad helt utan post") == "coopnet: okänd rad helt utan post"
    # The particular line, not the general "coopnet: {} ({})".
    assert tr.line("coopnet: spelare 2 sparkas ut av värden (tyst)") == "coopnet: player 2 kicked by the host (tyst)"
    (tmp_path / "state.json").write_text('{"logLanguage": "sv"}')
    tr.checked = float("-inf")
    assert tr.line(line) == line
    # Being rewritten (missing for a moment): the last choice stays.
    (tmp_path / "state.json").write_text('{"logLanguage": "en"}')
    tr.checked = float("-inf")
    tr.line(line)
    (tmp_path / "state.json").unlink()
    tr.checked = float("-inf")
    assert tr.line(line) == "coopnet: player 3 connected (lan:127.0.0.1:5), 3/8"


def test_old_choice_file_still_counts(tmp_path):
    # Before the mod moved it into state.json (0.3.27).
    tr = loglang.Translator(str(tmp_path))
    (tmp_path / "loggsprak.txt").write_text("en\n")
    assert tr.line("coopnet: spelare 3 ansluten (lan:127.0.0.1:5), 3/8") == "coopnet: player 3 connected (lan:127.0.0.1:5), 3/8"


def test_steam_link_line_is_translated_whole():
    import steam
    src = pathlib.Path(steam.__file__).read_text(encoding="utf-8")
    assert "läge {state}, ping {st.ping} ms, takt {st.send_rate} B/s" in src   # the diag() this entry is for
    tr = loglang.Translator(english=True)
    sv = ("coopnet: länk 2: läge 3, ping 41 ms, takt 262144 B/s, väntar 0+0 B, okvitterat 306 B, "
          "kötid 0 ms, ut 109149 B/s")
    assert tr.line(sv) == ("coopnet: link 2: state 3, ping 41 ms, rate 262144 B/s, waiting 0+0 B, "
                           "unacked 306 B, queue time 0 ms, out 109149 B/s")


def test_words_inside_a_line_are_translated():
    tr = loglang.Translator(english=True)
    k = next(k for k in logtext_en.LINES if "{}" in k)
    text = k.replace("{}", "ja", 1).replace("{}", "1")
    assert "yes" in tr.line(text)


def test_stream_translates_whole_lines_only():
    raw = io.StringIO()
    s = loglang.Stream(raw, loglang.Translator(english=True))
    print("coopnet: tog emot", end="", file=s)
    assert raw.getvalue() == ""
    print(" _klient.sav", file=s, flush=True)
    s.write("coopnet: spelet har stängts, avslutar\nrest")
    assert raw.getvalue() == "coopnet: received _klient.sav\ncoopnet: the game has closed, exiting\n"
    assert s.encoding == raw.encoding
