"""The player limit: read from the mod's Scripts/maxplayers.lua, the one place it is set.

coopnet ships next to the mod's scripts (<mod>/coopnet/coopnet.exe beside
<mod>/Scripts), and in the source tree coopnet/ sits beside mod/CoopSync/Scripts.
Without the file coopnet does not start: a second number here would let the
helper and the mod disagree about who may join.
"""
import pathlib
import re
import sys

NAME = "maxplayers.lua"
# The wire names a slot with one digit (session.DESTS).
CEILING = 9


def candidates():
    here = pathlib.Path(__file__).resolve().parent
    exe = pathlib.Path(sys.argv[0]).resolve().parent if sys.argv and sys.argv[0] else here
    return (
        here.parent / "Scripts" / NAME,                        # built: <mod>/coopnet/
        exe.parent / "Scripts" / NAME,                         # built, by the exe's place
        here.parent / "mod" / "CoopSync" / "Scripts" / NAME,   # source tree
    )


def parse(text):
    m = re.search(r"^\s*return\s+(\d+)\s*$", text, re.M)
    if not m:
        raise ValueError(f"{NAME}: no 'return <number>' line")
    n = int(m.group(1))
    if not 2 <= n <= CEILING:
        raise ValueError(f"{NAME}: {n} players; must be 2..{CEILING}")
    return n


def read(paths=None):
    tried = []
    for p in paths or candidates():
        try:
            return parse(pathlib.Path(p).read_text(encoding="utf-8"))
        except OSError:
            tried.append(str(p))
    raise RuntimeError(f"{NAME} not found (looked in: {', '.join(tried)})")


MAX_PLAYERS = read()
