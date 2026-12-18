"""Runs the mod's Lua in a real Lua 5.4 (lupa), outside the game.

Only the parts that need no game objects: the link to coopnet (net.lua), the
player registry (peers.lua) and other plain-Lua logic. `pip install lupa`.
"""
import json
import os
import pathlib

import pytest

lupa = pytest.importorskip("lupa.lua54")

SCRIPTS = pathlib.Path(__file__).resolve().parent.parent / "mod" / "CoopSync" / "Scripts"


def wire_sig():
    """M.WIRE_SIG as lobby.lua has it now."""
    import re as _re
    src = (SCRIPTS / "lobby.lua").read_text(encoding="utf-8")
    return _re.search(r'M\.WIRE_SIG = "([0-9a-f]+)"', src).group(1)


def build_id():
    """M.BUILD as lobby.lua reads it: package.py's buildid.lua, "dev" without it."""
    import re as _re
    f = SCRIPTS / "buildid.lua"
    m = f.exists() and _re.search(r'return "(\w+)"', f.read_text(encoding="ascii"))
    return m.group(1) if m else "dev"


class Game:
    """A Lua state whose working directory looks like the game's Win64 folder."""

    def __init__(self, root, io_name="main"):
        self.root = pathlib.Path(root)
        self.io = self.root / "ue4ss" / "Mods" / "CoopSync" / "io" / io_name
        self.io.mkdir(parents=True, exist_ok=True)
        self.lua = lupa.LuaRuntime(unpack_returned_tuples=True)
        path = str(SCRIPTS).replace("\\", "/")
        self.lua.execute(f'package.path = "{path}/?.lua;" .. package.path')
        # A test's own stand-in for native.lua gets native.hold/held/unhold as
        # they are without the DLL (the object kept, IsValid asked), unless it
        # brings its own: the modules keep game objects only through them.
        self.lua.execute('''
            local function hold(o)
                if o == nil then return nil end
                local ok, v = pcall(function() return o:IsValid() end)
                if not (ok and v) then return nil end
                return { o = o }
            end
            local function held(k)
                if not k or k.o == nil then return nil end
                local ok, v = pcall(function() return k.o:IsValid() end)
                if ok and v then return k.o end
                k.o = nil
                return nil
            end
            local function unhold(k) if k then k.o = nil end end
            setmetatable(package.loaded, { __newindex = function(t, k, v)
                if k == "native" and type(v) == "table" then
                    if v.hold == nil then v.hold = hold end
                    if v.held == nil then v.held = held end
                    if v.unhold == nil then v.unhold = unhold end
                    if v.heldMap == nil then v.heldMap = function() return {} end end
                    if v.liveSet == nil then v.liveSet = function() return nil end end
                    if v.any == nil then v.any = function(m) for _ in pairs(m) do return true end return false end end
                    if v.heldFields == nil then v.heldFields = function() return function(t) return t end end end
                end
                rawset(t, k, v)
            end })
        ''')
        self.clock = 100.0
        g = self.lua.globals()
        # The mod reads wall time through os.clock; tests move it by hand.
        g.os.clock = lambda: self.clock

    def require(self, name):
        # In parentheses: Lua 5.4's require also returns where it found the module.
        return self.lua.eval(f'(require("{name}"))')

    def eval(self, src):
        return self.lua.eval(src)

    def run(self, src):
        return self.lua.execute(src)

    def write_in(self, text, name="in.log"):
        # "@WIRE@": lobby.lua's WIRE_SIG and BUILD, which hello and welcome carry last.
        if "@WIRE@" in text:
            text = text.replace("@WIRE@", wire_sig() + "|" + build_id())
        with open(self.io / name, "ab") as f:
            f.write(text.encode("utf-8"))

    def state(self):
        """This game's state.json (store.lua) as a dict; {} when there is none."""
        p = self.io / "state.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}

    def write_state(self, data):
        (self.io / "state.json").write_text(json.dumps(data), encoding="utf-8")

    def out_lines(self, name="out.log"):
        # net.lua buffers what it writes: out to the file first, as the
        # game's frame and tick do.
        self.lua.execute('local n = package.loaded.net if n and n.flush then n.flush() end')
        p = self.io / name
        return p.read_text(encoding="utf-8").splitlines() if p.exists() else []


@pytest.fixture
def game(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    return Game(tmp_path)


def table(t):
    """A Lua array as a Python list (1-based, until the first nil)."""
    out, i = [], 1
    while t[i] is not None:
        out.append(t[i])
        i += 1
    return out
