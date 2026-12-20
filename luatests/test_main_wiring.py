"""main.lua starts and ticks each module once. mapicons was rewritten with new
parameters (net, lobby, log) and a tick that takes the time, and its old lines
stayed in main.lua: the second init put the log where the lobby belongs, every
tick failed with "attempt to call a nil value (field 'role')", the module was
parked after 294 errors and no map icon was shared (host's log, 2026-12-19,
01:56)."""
import collections
import re
from pathlib import Path

SRC = (Path(__file__).resolve().parent.parent / "mod" / "CoopSync" / "Scripts" / "main.lua").read_text(encoding="utf-8")


def test_no_module_is_started_twice():
    lines = collections.defaultdict(list)
    for n, line in enumerate(SRC.split("\n"), 1):
        for m in re.finditer(r'(?:require\("(\w+)"\)|\b(\w+))\.init\(', line):
            lines[m.group(1) or m.group(2)].append(n)
    assert {k: v for k, v in lines.items() if len(v) > 1} == {}


def test_no_module_is_ticked_both_by_the_list_and_by_its_own_line():
    listed = set(re.findall(r'\{ "(\w+)", function\(\) return \w+\.tick\(', SRC))
    timed = set(re.findall(r'timed\("(\w+)", require\("\w+"\)\.tick', SRC))
    assert listed and timed and listed & timed == set()


def test_no_module_is_offered_a_message_twice():
    seen = collections.Counter(m.group(1) or m.group(2) for m in re.finditer(r'(?:require\("(\w+)"\)|\b(\w+))\.handle\(msg\)', SRC))
    assert len(seen) > 20 and {k: v for k, v in seen.items() if v > 1} == {}


def test_no_reader_takes_the_sequence_number_for_a_field():
    """msg[2] is the line's sequence number, the fields start at msg[3].
    sigsync.lua read msg[2] and msg[3] as key and block: no module setting and
    no sensor reading was ever taken in another game (host's log 2026-12-19,
    "sigsync: 4530 came broken" 69 times). Only a line that builds a message
    anew may hand msg[2] on."""
    bad = []
    for f in sorted((Path(__file__).resolve().parent.parent / "mod" / "CoopSync" / "Scripts").glob("*.lua")):
        for n, line in enumerate(f.read_text(encoding="utf-8").split("\n"), 1):
            code = line.split("--", 1)[0]
            if "msg[2]" in code and not re.search(r'\{ "\w+", msg\[2\],', code):
                bad.append("%s:%d" % (f.name, n))
    assert bad == []
