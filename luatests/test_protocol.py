"""Guard on the wire protocol: the message kinds the mod sends and handles.

Two games only talk when their lobby.VERSION is the same (handshake, beacon,
presence, greyed out hosts). What nobody remembers is to raise VERSION when a
kind is added, removed or changes delivery. This test reads every kind out of
Scripts/*.lua (and coopnet's unreliable STATE_KINDS), hashes the sorted list
and compares it with lobby.lua's M.WIRE_SIG.

luatests/wire_kinds.txt holds the list the signature was taken from, so a
failure can say which kinds came and went; the hash alone could not. After a
change: raise M.VERSION, then run

    COOPSYNC_UPDATE_WIRE=1 python -m pytest luatests/test_protocol.py

which rewrites wire_kinds.txt and prints the new M.WIRE_SIG to put into
lobby.lua. It is refused when the kinds differ from those of the release tag
(v*) that has the same VERSION (published: raise VERSION), and when
wire_kinds.txt was taken for a VERSION never released (raised twice before a
release: keep the unreleased one). An unreleased VERSION may be taken again
as often as the kinds change.

Fail-closed: a kind read or sent in a form the extractor does not follow
(another name for msg or net, a kind built with .., a kind used as an index
into a table not in KIND_TABLES) fails here; a known exception is listed.

Only reads source text: no Lua runs here, so a kind sent from a code path no
test reaches is still seen.
"""
import hashlib
import os
import pathlib
import re
import subprocess

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "mod" / "CoopSync" / "Scripts"
SESSION = ROOT / "coopnet" / "session.py"
SNAPSHOT = pathlib.Path(__file__).resolve().parent / "wire_kinds.txt"
UPDATE_ENV = "COOPSYNC_UPDATE_WIRE"

# Tables keyed by kind. Most of them only steer local handling, but a kind
# may be named nowhere else on the receiving side (dropped, kept, counted),
# and a table that is renamed or removed must fail here, not go unread.
KIND_TABLES = {
    "inbox.lua": ("EARLY_SKIP", "EARLY_ENDS", "FRAME_KINDS", "COUNTED"),
    "net.lua": ("LOCAL_ONLY", "QUIET_ALLOWED", "GUARD_KEY", "CLOSES", "CARRY_ENDS", "STREAM_KEEP", "STREAM_FENCE"),
    "bugreport.lua": ("NAME_FIELD",),
}

# Sends whose kind is not a literal at the call. Their kinds are literals
# elsewhere (the caller's argument, a queued entry) and are handled under the
# same name, so the receiving side covers them. A new one must be looked at
# and added here: its kinds might otherwise be missing from the signature.
DYNAMIC_SENDS = {
    ("machines.lua", "net.send(kind"),
    ("props.lua", "net.sendTo(e.slot, e.kind"),
}

# Calls named like net's sends on something else (a module's own send, a
# function passed as a value). A parameter or local that is net under another
# name would look the same, so each one is listed after a look.
FOREIGN_SENDS = {
    ("main.lua", "drone.send"),
    ("main.lua", "anim.send"),
    ("menu.lua", "bugreport.send"),
    ("pausemenu.lua", "bugreport.send"),
    ("power.lua", "FLOW.send"),
}

# The first field of something other than msg compared with a literal: a
# message under another name would look the same. Looked at and listed.
OTHER_FIRST_READS = {
    ("inbox.lua", "m[1]"),          # fromLeaver: onback, handled by name elsewhere
    ("mods.lua", "fields[1]"),      # a line of a mod's state file
    ("net.lua", "fields[1]"),       # coopnet's own lines (rotate, steam: LOCAL_ONLY)
    ("power.lua", "side[1]"),       # a cable end
}

# A literal followed by .. is only the start of a kind, not a kind.
KIND = r'"([A-Za-z_][A-Za-z0-9_]*)"(?!\s*\.\.)'
NET_SENDS = r"(?:send|sendSure|sendHost|sendTo|sendToSure)"
# One argument: anything up to the next comma or closing paren, with one
# level of parentheses inside (tonumber(x), f(a, b)).
ARG = r'(?:[^,()"]|\([^()]*\))+'
SEND = r"net\.send(?:Host|Sure)?"
SEND_TO = r"net\.sendTo(?:Sure)?"
CMP = r"\s*[=~]=\s*"
# local kind = msg[1], also as the first of several: local kind, id = msg[1], msg[2].
LOCAL_KIND = r"\blocal\s+([A-Za-z_]\w*)\s*(?:,\s*[A-Za-z_]\w*\s*)*=\s*msg\[1\]"


def strip_comments(src):
    """The Lua source with every comment blanked (newlines kept), strings
    untouched: a kind named in a comment is not on the wire."""
    out, i, n = [], 0, len(src)
    while i < n:
        c = src[i]
        if c in "\"'":
            j = i + 1
            while j < n and src[j] != c and src[j] != "\n":
                j += 2 if src[j] == "\\" else 1
            out.append(src[i:j + 1])
            i = j + 1
        elif c == "[" and re.match(r"\[=*\[", src[i:]):
            eq = re.match(r"\[(=*)\[", src[i:]).group(1)
            j = src.find("]" + eq + "]", i)
            j = n if j < 0 else j + len(eq) + 2
            out.append(src[i:j])
            i = j
        elif src.startswith("--", i):
            m = re.match(r"--\[(=*)\[", src[i:])
            if m:
                close = "]" + m.group(1) + "]"
                j = src.find(close, i)
                j = n if j < 0 else j + len(close)
            else:
                j = src.find("\n", i)
                j = n if j < 0 else j
            out.append(re.sub(r"[^\n]", " ", src[i:j]))
            i = j
        else:
            out.append(c)
            i += 1
    return "".join(out)


def blank_strings(code):
    """code (comments already gone) with the inside of every string blanked,
    same length: where a match starts there must be code, not text in a log
    line that happens to read net.send("x")."""
    def blank(m):
        s = m.group(0)
        return s[0] + " " * (len(s) - 2) + s[-1]
    return re.sub(r'"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|\[(=*)\[.*?\]\1\]', blank, code, flags=re.S)


def code_matches(pattern, code, blanked):
    """pattern's matches in code that start in code, not inside a string
    (there the first character is blanked)."""
    if isinstance(pattern, str):
        pattern = re.compile(pattern)
    return [m for m in pattern.finditer(code) if blanked[m.start()] == code[m.start()]]


def concat_before(code, pos):
    """Whether a .. comes right before pos: the literal there ends a built kind."""
    return re.search(r"\.\.\s*$", code[max(0, pos - 16):pos]) is not None


def sent_kinds(name, code):
    """(kinds sent with a literal kind, send sites without one)."""
    kinds, dynamic = set(), set()
    blanked = blank_strings(code)
    pats = (
        # net.send("kind", ...), net.sendHost(...), net.sendSure(...)
        re.compile(SEND + r"\s*\(\s*" + KIND),
        # net.sendTo(slot, "kind", ...), net.sendToSure(...)
        re.compile(SEND_TO + r"\s*\(\s*" + ARG + r",\s*" + KIND),
        # Passed on as a function: gate.emit(g, net.send, "pos", ...),
        # pcall(net.send, "worldname", ...), pcall(net.sendTo, slot, "x").
        re.compile(SEND + r"\s*,\s*" + KIND),
        re.compile(SEND_TO + r"\s*,\s*" + ARG + r",\s*" + KIND),
        # Chosen first, called after: (sure and net.sendSure or net.send)("charge", ...)
        re.compile(r"net\.send\w*\s*\)\s*\(\s*(?:" + ARG + r",\s*)?" + KIND),
    )
    matched = set()
    for p in pats:
        for m in code_matches(p, code, blanked):
            if concat_before(code, m.start(1) - 1):
                continue
            kinds.add(m.group(1))
            matched.add(m.start())
    # Chosen into a local, called below it in the same top-level function:
    # local send = sure and net.sendSure or net.send ... send("prop", ...).
    alias = re.compile(r"\blocal\s+([A-Za-z_]\w*)\s*=([^\n]*)")
    for m in code_matches(alias, code, blanked):
        # Only a plain choice of names (no call, no string): the whole line
        # is words and dots.
        if "net.send" not in m.group(2) or not re.fullmatch(r"[\w.\s]+", m.group(2)):
            continue
        for r in re.finditer(r"net\.send\w*", m.group(2)):
            matched.add(m.start(2) + r.start())
        to = any(r.startswith("net.sendTo") for r in re.findall(r"net\.send\w*", m.group(2)))
        end = re.compile(r"^end\b", re.M).search(code, m.end())
        body = code[m.end():end.start() if end else len(code)]
        body_blanked = blank_strings(body)
        # The alias as a call of its own: not a field (x.send) or a method
        # (x:send) of the same name.
        head = r"(?<![\w.:])" + re.escape(m.group(1)) + r"\s*\("
        call = re.compile(head + r"\s*" + (ARG + r",\s*" if to else "") + KIND)
        for c in code_matches(head, body, body_blanked):
            lit = call.match(body, c.start())
            if lit:
                kinds.add(lit.group(1))
                continue
            # Called with a kind that is no literal: a dynamic site like any
            # other, or its kinds would be missing without a word.
            slot = r"\s*" + ARG + r",\s*" if to else r"\s*"
            site = re.match(slot + r"[^,)]*", body[c.end():])
            text = body[c.start():c.end()] + (site.group(0) if site else "")
            dynamic.add((name, re.sub(r"\s+", " ", text).strip()))
    for m in code_matches(r"net\.send\w*\b", code, blanked):
        if m.start() in matched:
            continue
        rest = code[m.end():]
        # Only read for a choice ("sure and net.sendSure or net.send"): the
        # call after it is the last pattern above.
        if re.match(r"\s+(?:or|and)\b", rest):
            continue
        # Up to the kind argument (after the slot for sendTo), as the site's name.
        slot = r"\s*" + ARG + r",\s*" if m.group(0).startswith("net.sendTo") else r"\s*"
        site = re.match(r"\s*[(,]" + slot + r"[^,)]*", rest)
        text = m.group(0) + (site.group(0) if site else rest[:20])
        dynamic.add((name, re.sub(r"\s+", " ", text).strip()))
    return kinds, dynamic


def handled_kinds(name, code):
    """Kinds a handler compares msg[1] (or a local holding it) with."""
    kinds = set()
    blanked = blank_strings(code)
    cmp_ = CMP

    def find(pattern, text, text_blanked):
        kinds.update(m.group(1) for m in code_matches(pattern, text, text_blanked)
                     if not concat_before(text, m.start(1) - 1))

    find(r"msg\[1\]" + cmp_ + KIND, code, blanked)
    find(KIND + cmp_ + r"msg\[1\]", code, blanked)
    # local kind = msg[1]: that name compared up to the end of the top-level
    # function (an "end" in column 0). Only there: drone.lua and gear.lua
    # compare a mesh "kind" too ("K"), which is no message kind.
    for m in code_matches(LOCAL_KIND, code, blanked):
        var = re.escape(m.group(1))
        end = re.compile(r"^end\b", re.M).search(code, m.end())
        stop = end.start() if end else len(code)
        body, body_blanked = code[m.end():stop], blanked[m.end():stop]
        find(r"\b" + var + cmp_ + KIND, body, body_blanked)
        find(KIND + cmp_ + r"\b" + var + r"\b", body, body_blanked)
    return kinds


def unknown_kind_reads(name, code, tables=None):
    """msg[1] read in a form handled_kinds does not follow: a comparison with
    a literal (not built with ..), local kind[, ...] = msg[1][, ...], or an
    index into a table of KIND_TABLES (tables). Any other form (a kind
    passed on as a parameter, compared with a variable, the index of another
    table, also through the local) could hide handled kinds, so it must fail
    rather than shrink the signature as if the protocol had changed. So must
    the first field of another name compared with a literal (m[1] == "x"),
    unless OTHER_FIRST_READS lists it."""
    # Any file's kind table (main.lua reads net.STREAM_KEEP[kind]).
    tables = set(t for ts in KIND_TABLES.values() for t in ts) if tables is None else set(tables)
    blanked = blank_strings(code)
    read = r"msg\[1\]"
    known = set()
    out = set()

    def unknown(pos):
        line = code.count("\n", 0, pos) + 1
        out.add((name, line, code.splitlines()[line - 1].strip()))

    # Each pattern ends right after the msg[1] it accounts for.
    for p in (read + r"(?=" + CMP + KIND + ")", KIND + CMP + read, LOCAL_KIND):
        for m in code_matches(p, code, blanked):
            if p.startswith(KIND) and concat_before(code, m.start()):
                continue
            known.add(m.end() - len("msg[1]"))
    index = r"([A-Za-z_]\w*)\s*\[\s*"
    for m in code_matches(index + read + r"(?=\s*\])", code, blanked):
        if m.group(1) in tables:
            known.add(m.end() - len("msg[1]"))
    for m in code_matches(read, code, blanked):
        if m.start() not in known:
            unknown(m.start())
    # The local holding the kind as an index into a table that is no kind table.
    for m in code_matches(LOCAL_KIND, code, blanked):
        end = re.compile(r"^end\b", re.M).search(code, m.end())
        stop = end.start() if end else len(code)
        body, body_blanked = code[m.end():stop], blanked[m.end():stop]
        for t in code_matches(index + re.escape(m.group(1)) + r"\s*\]", body, body_blanked):
            if t.group(1) not in tables:
                unknown(m.end() + t.start())
    # Another name's first field compared with a literal.
    other = r"(?<![\w.:])((?!msg\b)[A-Za-z_]\w*)\[1\]"
    lit = r'"(?:\\.|[^"\\\n])*"'
    for p in (other + r"(?=" + CMP + lit + ")", lit + CMP + other):
        for m in code_matches(p, code, blanked):
            if (name, m.group(1) + "[1]") not in OTHER_FIRST_READS:
                unknown(m.start())
    return out


def foreign_sends(name, code):
    """(file, "x.send") for every call or value named like one of net's sends
    on something that is not net: net under another name would hide its
    kinds. Definitions (function x.send) are not calls."""
    blanked = blank_strings(code)
    out = set()
    pat = r"(?<![\w.:])([A-Za-z_]\w*)\.(" + NET_SENDS + r")\b"
    for m in code_matches(pat, code, blanked):
        if m.group(1) == "net":
            continue
        if re.search(r"\bfunction\s+$", code[max(0, m.start() - 12):m.start()]):
            continue
        out.add((name, m.group(1) + "." + m.group(2)))
    return out


def net_aliases(name, code):
    """net put under another name (local N = net, N = require("net")): its
    sends would not be seen. A field named net (net = net) is the same name."""
    blanked = blank_strings(code)
    out = set()
    pat = r"(?<![\w.:])([A-Za-z_]\w*)\s*=(?!=)\s*(?:net|require\s*\(?\s*\"net\"\s*\)?)(?![\w.:\[(])"
    for m in code_matches(pat, code, blanked):
        if m.group(1) != "net":
            line = code.count("\n", 0, m.start()) + 1
            out.add((name, line, code.splitlines()[line - 1].strip()))
    return out


def table_kinds(name, code, table):
    m = re.search(r"^(?:local\s+|M\.)" + table + r"\s*=\s*\{", code, re.M)
    assert m, "%s: the kind table %s is gone; update KIND_TABLES in %s" % (name, table, __file__)
    depth, i, body = 1, m.end(), []
    while depth:
        c = code[i]
        depth += c == "{"
        depth -= c == "}"
        if depth:
            body.append(c)
        i += 1
    keys = re.findall(r"(?:^|[{,\s])([A-Za-z_]\w*)\s*=(?!=)", "".join(body))
    keys += re.findall(r"\[\s*" + KIND + r"\s*\]\s*=", "".join(body))
    return set(keys)


def state_kinds():
    """coopnet's kinds that go unreliable: a change there is a wire change."""
    src = SESSION.read_text(encoding="utf-8")
    m = re.search(r"^STATE_KINDS\s*=\s*frozenset\(\((.*?)\)\)", src, re.M | re.S)
    assert m, "coopnet/session.py: STATE_KINDS not found"
    return set(re.findall(r'b"([A-Za-z_]\w*)"', m.group(1)))


def collect():
    sent, recv, dynamic = set(), set(), set()
    for path in sorted(SCRIPTS.glob("*.lua")):
        code = strip_comments(path.read_text(encoding="utf-8"))
        k, d = sent_kinds(path.name, code)
        sent |= k
        dynamic |= d
        recv |= handled_kinds(path.name, code)
        for t in KIND_TABLES.get(path.name, ()):
            recv |= table_kinds(path.name, code, t)
    lines = ["send " + k for k in sent] + ["recv " + k for k in recv] + ["state " + k for k in state_kinds()]
    return sorted(lines), dynamic


def signature(lines):
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()[:16]


def lobby_value(field):
    src = (SCRIPTS / "lobby.lua").read_text(encoding="utf-8")
    m = re.search(r'^M\.' + field + r'\s*=\s*"([^"]*)"', src, re.M)
    assert m, "lobby.lua: M.%s not found" % field
    return m.group(1)


def read_snapshot():
    if not SNAPSHOT.exists():
        return None, []
    version, lines = None, []
    for line in SNAPSHOT.read_text(encoding="utf-8").splitlines():
        if line.startswith("# version "):
            version = line[len("# version "):].strip()
        elif line and not line.startswith("#"):
            lines.append(line)
    return version, lines


def write_snapshot(version, lines):
    head = [
        "# The wire kinds lobby.lua's M.WIRE_SIG was taken from (luatests/test_protocol.py).",
        "# Written by the test with %s=1; not by hand." % UPDATE_ENV,
        "# version " + version,
    ]
    SNAPSHOT.write_text("\n".join(head + lines) + "\n", encoding="utf-8", newline="\n")


def parse_batch(out):
    """git cat-file --batch's answer: one entry per asked object, its text
    or None when the object is missing (a tag without wire_kinds.txt)."""
    entries, i = [], 0
    while i < len(out):
        nl = out.index(b"\n", i)
        head = out[i:nl].split()
        i = nl + 1
        if len(head) == 3:
            size = int(head[2])
            entries.append(out[i:i + size].decode("utf-8", "replace"))
            i += size + 1
        else:
            entries.append(None)
    return entries


def released_versions(cwd=ROOT):
    """{lobby VERSION: its wire kind lines, or None without wire_kinds.txt} of
    the release tags (v*), the newest tag for each VERSION; None when git or
    the tags cannot be read. One git cat-file for all tags."""
    try:
        tags = subprocess.run(["git", "tag", "--list", "v*", "--sort=-creatordate"], cwd=cwd,
                              capture_output=True, check=True).stdout.decode().split()
        if not tags:
            return None
        ask = "".join("%s:mod/CoopSync/Scripts/lobby.lua\n%s:luatests/wire_kinds.txt\n" % (t, t) for t in tags)
        out = subprocess.run(["git", "cat-file", "--batch"], cwd=cwd, input=ask.encode(),
                             capture_output=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    entries = parse_batch(out)
    if len(entries) != 2 * len(tags):
        return None
    released = {}
    for k in range(len(tags)):
        lobby, snap = entries[2 * k], entries[2 * k + 1]
        m = lobby and re.search(r'^M\.VERSION\s*=\s*"([^"]*)"', lobby, re.M)
        if not m or m.group(1) in released:
            continue
        released[m.group(1)] = (sorted(l for l in snap.splitlines() if l and not l.startswith("#"))
                                if snap is not None else None)
    return released


UNRELEASED = "-unreleased"


def update_refusal(version, lines, snap_version, released):
    """Why wire_kinds.txt may not be taken again for version with these kind
    lines (None: it may). released: released_versions(). The rule (lobby.lua):
    VERSION is raised once per release in which the kinds change."""
    if released is None:
        return ("the release tags (v*) could not be read with git, so it is not known whether %s "
                "was published; fetch the tags first." % version)
    if version in released:
        kinds = released[version]
        if kinds is None:
            return "%s was released before wire_kinds.txt existed: raise M.VERSION." % version
        if kinds != lines:
            return ("%s has been released with other wire kinds: raise M.VERSION first.\n%s"
                    % (version, diff_text(kinds, lines)))
        return None
    base = snap_version[:-len(UNRELEASED)] if snap_version and snap_version.endswith(UNRELEASED) else snap_version
    if base and base != version and base not in released:
        return ("wire_kinds.txt was taken for %s, which was never released: keep M.VERSION at %s "
                "instead of raising it again." % (snap_version, base))
    return None


def diff_text(old, new):
    added = sorted(set(new) - set(old))
    removed = sorted(set(old) - set(new))
    out = []
    out += ["  + " + k for k in added]
    out += ["  - " + k for k in removed]
    return "\n".join(out) or "  (no kinds changed)"


def test_the_extractor_sees_every_send_and_handler_form():
    code = strip_comments(
        'net.send("a", 1) net.sendHost( "b" ) net.sendSure("c")\n'
        'net.sendTo(msg.from, "d", x) net.sendToSure(tonumber(s, 10), "e")\n'
        'gate.emit(g, net.send, "f", send) pcall(net.sendTo, slot, "g")\n'
        '(b.sure and net.sendSure or net.send)("h", line)\n'
        '-- net.send("comment") is not on the wire\n'
        'log("net.send(\\"x\\") in a string") --[[ net.send("block") ]]\n'
        'net.send(kind, 1) net.sendTo(e.slot, e.kind)\n'
    )
    kinds, dynamic = sent_kinds("x.lua", code)
    assert kinds == set("abcdefgh")
    assert dynamic == {("x.lua", "net.send(kind"), ("x.lua", "net.sendTo(e.slot, e.kind")}
    # An alias: literal calls are kinds, a call with a variable kind is a
    # dynamic site (not silently skipped), a field of the same name is neither.
    code = strip_comments(
        'local function f(k, sure)\n'
        '    local s = sure and net.sendSure or net.send\n'
        '    s("i", 1) s(k, 2) x.s(k) x:s(k)\n'
        'end\n'
        'local function g(slot, k)\n'
        '    local to = net.sendToSure\n'
        '    to(slot, "j") to(slot, k)\n'
        'end\n'
    )
    kinds, dynamic = sent_kinds("x.lua", code)
    assert kinds == {"i", "j"}
    assert dynamic == {("x.lua", "s(k"), ("x.lua", "to(slot, k")}
    code = strip_comments(
        'function M.handle(msg)\n'
        '    if msg[1] == "p" or "q" == msg[1] then end\n'
        '    local kind = msg[1]\n'
        '    if kind ~= "r" and kind == "s" then end\n'
        '    log("msg[1] == \\"t\\" is no handler")\n'
        '    if FAST[msg[1]] then end\n'
        'end\n'
        'function M.other(msg)\n'
        '    local k, id = msg[1], msg[2]\n'
        '    if k == "u" then end\n'
        'end\n'
        'local function mesh(kind) if kind == "K" then end end\n'
    )
    assert handled_kinds("x.lua", code) == set("pqrsu")
    assert unknown_kind_reads("x.lua", code, tables={"FAST"}) == set()
    # FAST is no kind table of the file: its index hides kinds.
    assert {line for _, line, _ in unknown_kind_reads("x.lua", code)} == {6}
    code = strip_comments(
        'function M.handle(msg)\n'
        '    local id, kind = msg[2], msg[1]\n'
        '    dispatch(msg[1], msg)\n'
        '    if msg[1] == other then end\n'
        'end\n'
    )
    assert {line for _, line, _ in unknown_kind_reads("x.lua", code)} == {2, 3, 4}
    assert foreign_sends("x.lua", 'function M.send(k) end') == set()
    assert table_kinds("x.lua", 'local T = { a = true, ["b"] = 1, c = { d = 2 } }', "T") == {"a", "b", "c", "d"}


def test_the_extractor_fails_closed_on_forms_it_does_not_follow():
    # Audit #49: each of these hid kinds without a word.
    # Another name for the message: m[1] == "x".
    code = strip_comments('function M.handle(m)\n    if m[1] == "x" or "y" ~= m[1] then end\nend\n')
    assert handled_kinds("x.lua", code) == set()
    assert {line for _, line, _ in unknown_kind_reads("x.lua", code)} == {2}
    # net under another name: a local, a require, a parameter.
    code = strip_comments(
        'local N = net\nlocal R = require("net")\nlocal net = require("net")\n'
        'local t = { net = net }\nlocal s = net.send\n'
        'local function f(n) n.send("x") N.sendTo(2, "y") end\n'
    )
    assert {line for _, line, _ in net_aliases("x.lua", code)} == {1, 2}
    assert foreign_sends("x.lua", code) == {("x.lua", "n.send"), ("x.lua", "N.sendTo")}
    # A kind built with ..: no kind, a dynamic site and an unknown read.
    code = strip_comments(
        'net.send("base" .. s, 1) net.sendTo(slot, "pre" .. k) (sure and net.sendSure or net.send)("c" .. x)\n'
        'function M.handle(msg)\n    if msg[1] == "a" .. b or x .. "z" == msg[1] then end\n'
        '    local kind = msg[1]\n    if kind == "q" .. r then end\nend\n'
    )
    kinds, dynamic = sent_kinds("x.lua", code)
    assert kinds == set()
    sites = sorted(d for _, d in dynamic)
    assert len(sites) == 3 and sites[0] == 'net.send("base" .. s' and sites[2] == 'net.sendTo(slot, "pre" .. k'
    assert sites[1].startswith('net.send)("c" .. x)')
    assert handled_kinds("x.lua", code) == set()
    assert {line for _, line, _ in unknown_kind_reads("x.lua", code)} == {3}
    # The local kind as an index into a table that is no kind table.
    code = strip_comments(
        'function M.handle(msg)\n    local kind = msg[1]\n    local h = HANDLERS[kind]\n'
        '    if FAST[kind] then end\nend\n'
    )
    assert {line for _, line, _ in unknown_kind_reads("x.lua", code, tables={"FAST"})} == {3}
    # The direct call through another table is seen as a send.
    assert sent_kinds("x.lua", strip_comments('Coop.net.send("x")'))[0] == {"x"}


def test_every_send_through_another_name_is_known():
    foreign, aliases = set(), set()
    for path in sorted(SCRIPTS.glob("*.lua")):
        code = strip_comments(path.read_text(encoding="utf-8"))
        foreign |= foreign_sends(path.name, code)
        aliases |= net_aliases(path.name, code)
    assert not aliases, "net under another name; call net.send* by that name:\n%s" % \
        "\n".join("  %s:%d: %s" % a for a in sorted(aliases))
    new, gone = sorted(foreign - FOREIGN_SENDS), sorted(FOREIGN_SENDS - foreign)
    assert not new and not gone, (
        "Calls named like net's sends on another name changed.\n"
        "New (if it is not net under another name, add it to FOREIGN_SENDS):\n%s\n"
        "Gone (remove from FOREIGN_SENDS):\n%s" % ("\n".join("  %s: %s" % d for d in new) or "  -",
                                                 "\n".join("  %s: %s" % d for d in gone) or "  -"))


def test_update_lock_decisions():
    kinds = ["recv a", "send a"]
    more = kinds + ["send b"]
    released = {"0.5-mp8": kinds, "0.4": None}
    # Unreleased, taken before for the same VERSION: may be taken again (8eb362a).
    assert update_refusal("0.5.1-mp8", more, "0.5.1-mp8", released) is None
    assert update_refusal("0.5.1-mp8", more, "0.5.1-mp8-unreleased", released) is None
    # Raised once since the release: fine; also with wire_kinds.txt deleted.
    assert update_refusal("0.5.1-mp8", more, "0.5-mp8", released) is None
    assert update_refusal("0.5.1-mp8", more, None, released) is None
    # Released with other kinds, or before the snapshot existed: raise first.
    assert "raise M.VERSION" in update_refusal("0.5-mp8", more, "0.5-mp8", released)
    assert "raise M.VERSION" in update_refusal("0.5-mp8", more, None, released)
    assert "raise M.VERSION" in update_refusal("0.4", kinds, "0.4", released)
    # Released with the same kinds: taking it again changes nothing.
    assert update_refusal("0.5-mp8", kinds, "0.5-mp8", released) is None
    # Raised a second time before the release: keep the unreleased one.
    assert "never released" in update_refusal("0.5.2-mp8", more, "0.5.1-mp8", released)
    # Without the tags nothing is known: refused.
    assert "could not be read" in update_refusal("0.5.1-mp8", more, "0.5.1-mp8", None)


def test_release_tags_are_read_in_one_batch():
    a, b = b'M.VERSION = "0.5-mp8"\nx = 1\n', b"# version 0.5-mp8\nsend a\n"
    out = (b"aaa blob %d\n%s\nbbb blob %d\n%s\nv0.2.41:luatests/wire_kinds.txt missing\n"
           % (len(a), a, len(b), b))
    assert parse_batch(out) == [a.decode(), b.decode(), None]
    # The repository's own tags: a dict, or None without git or tags (as in
    # a shallow checkout).
    released = released_versions()
    assert released is None or isinstance(released, dict)


def test_every_send_site_without_a_literal_kind_is_known():
    _, dynamic = collect()
    new = sorted(dynamic - DYNAMIC_SENDS)
    gone = sorted(DYNAMIC_SENDS - dynamic)
    assert not new and not gone, (
        "Send sites whose kind is not a literal changed.\n"
        "New (check that each kind they send is a literal somewhere else, then add it to DYNAMIC_SENDS):\n%s\n"
        "Gone (remove from DYNAMIC_SENDS):\n%s" % ("\n".join("  %s: %s" % d for d in new) or "  -",
                                                 "\n".join("  %s: %s" % d for d in gone) or "  -"))


def test_every_kind_read_is_in_a_form_the_extractor_follows():
    unknown = set()
    for path in sorted(SCRIPTS.glob("*.lua")):
        unknown |= unknown_kind_reads(path.name, strip_comments(path.read_text(encoding="utf-8")))
    assert not unknown, (
        "msg[1] is read in a form handled_kinds does not follow, so the kinds handled there are not in "
        "the signature. Compare msg[1] (or local kind = msg[1]) with literals, or teach handled_kinds "
        "the new form:\n%s" % "\n".join("  %s:%d: %s" % u for u in sorted(unknown)))


def test_the_well_known_kinds_are_found():
    # If these go missing, the extractor broke rather than the protocol.
    lines = set(collect()[0])
    for line in ("send hello", "recv hello", "send welcome", "recv welcome", "send pos", "recv pos",
                 "send ping", "recv ping", "send pong", "recv pong", "send pings", "recv pings",
                 "send boxd", "recv boxr", "send charge", "send worldname", "recv steam", "state pos"):
        assert line in lines, line


def test_wire_signature_matches_lobby_version():
    lines, _ = collect()
    sig = signature(lines)
    version = lobby_value("VERSION")
    snap_version, snap_lines = read_snapshot()
    if os.environ.get(UPDATE_ENV) == "1":
        why = update_refusal(version, lines, snap_version, released_versions())
        if why:
            raise AssertionError("wire_kinds.txt not taken again: " + why)
        write_snapshot(version, lines)
        snap_lines = lines
        print("\nwire_kinds.txt written for %s; set in lobby.lua:  M.WIRE_SIG = \"%s\"" % (version, sig))
    else:
        assert snap_lines == lines, (
            "The wire kinds changed (luatests/wire_kinds.txt was taken for %s):\n%s\n"
            "Raise M.VERSION in lobby.lua and update M.WIRE_SIG: run with %s=1, which rewrites "
            "wire_kinds.txt and prints the new signature." % (snap_version, diff_text(snap_lines, lines), UPDATE_ENV))
        assert snap_version == version, (
            "wire_kinds.txt was taken for %s, lobby.lua's M.VERSION is %s: run with %s=1 to take it again."
            % (snap_version, version, UPDATE_ENV))
    assert lobby_value("WIRE_SIG") == sig, (
        "lobby.lua's M.WIRE_SIG is not the signature of the kinds in the code (%s). Raise M.VERSION if the "
        "kinds changed, then set M.WIRE_SIG = \"%s\"." % (diff_text(snap_lines, lines) if snap_lines != lines
                                                         else "kinds as in wire_kinds.txt", sig))
