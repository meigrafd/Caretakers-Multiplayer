"""Runs the built main.dll outside the game, with UE4SS' own Lua layer.

    py -3 test/test.py <RE-UE4SS source at v4.0.0> <fmt 11.2.0 source>
"""
import re
import subprocess
import sys
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parent / "probe")]
import build  # noqa: E402
from ring import Bridge  # noqa: E402

OUT = build.OUT / "test"
DLL = build.OUT / "main.dll"


def virtuals(text):
    """The virtual functions in order, names of parameters and types evened out."""
    text = text[text.index("class CppUserModBase\n"):]
    found = re.findall(r"virtual auto (\w+)\((.*?)\)\s*->", text, re.S)
    kinds = ("vector", "StringViewType", r"Lua\*", "Lua&")
    return [(name, [next(k for k in kinds if re.search(k, p)) for p in args.split(",") if p.strip()])
            for name, args in found]


def check_order(source):
    real = virtuals((source / "UE4SS/include/Mod/CppUserModBase.hpp").read_text(encoding="utf-8"))
    ours = virtuals((HERE.parent / "src/ue4ss_abi.hpp").read_text(encoding="utf-8"))
    assert len(real) == 15 and real == ours, f"order of the virtual functions differs:\n{real}\n{ours}"
    print("ok  virtual functions in UE4SS' order")


def build_host(source, fmt):
    OUT.mkdir(parents=True, exist_ok=True)
    first = source / "deps/first"
    lua = [p for p in (first / "LuaRaw/src").glob("*.c") if p.name not in ("lua.c", "luac.c")]
    build.run("cl", "/nologo", "/c", "/O2", "/MD", "/W0", f"/I{first / 'LuaRaw/include'}", "/DRC_LUA_RAW_BUILD_STATIC", *lua, cwd=OUT)
    includes = [f"/I{first / d / 'include'}" for d in ("LuaMadeSimple", "LuaRaw", "Helpers", "String")] + [f"/I{fmt / 'include'}"]
    build.run("cl", *build.FLAGS, "/W0", "/LD", "/DFMT_HEADER_ONLY", "/DRC_LUA_MADE_SIMPLE_EXPORTS", "/DRC_LUA_RAW_BUILD_STATIC",
              "/DRC_HELPERS_BUILD_STATIC", *includes, HERE / "fake_ue4ss.cpp", *(first / "LuaMadeSimple/src").glob("*.cpp"),
              *[p.with_suffix(".obj").name for p in lua], "/Fe:UE4SS.dll", "/link", "/implib:fake.lib", cwd=OUT)
    build.run("cl", *build.FLAGS, HERE / "host.cpp", "/Fe:host.exe", "/link", "fake.lib", cwd=OUT)
    missing = set(build.wanted()) - build.exports(OUT / "UE4SS.dll")
    assert not missing, f"the test's UE4SS.dll lacks {missing}"


def host(script):
    return subprocess.Popen([OUT / "host.exe", DLL, script], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=OUT)


class Echo:
    """peer.py's loop, to be stopped and started at will."""

    def __init__(self):
        self.bridge, self.go = Bridge(), True
        self.thread = threading.Thread(target=self.loop)
        self.thread.start()

    def loop(self):
        while self.go:
            self.bridge.wait(50)
            data = self.bridge.from_game.read()
            while data and self.go and not self.bridge.to_game.write(data):
                pass

    def stop(self):
        self.go = False
        self.thread.join()
        self.bridge.close()


def check_limits():
    echo, lines = Echo(), []
    run = host(HERE / "limits.lua")
    for line in run.stdout:
        lines.append(line.strip())
        if lines[-1] == "full":
            echo.stop()
    assert run.wait() == 0 and lines[-1] == "done", "\n".join(lines)
    print(f"ok  ring: every offset, full size, full ring ({lines[2]}); {lines[1]}")


def probe(name, ticks, during=None):
    script = OUT / f"{name}.lua"
    main = build.MOD / "Scripts/main.lua"
    script.write_text(f"PROBE, TICKS = [[{main.as_posix()}]], {ticks}\ndofile([[{(HERE / 'shim.lua').as_posix()}]])\n")
    run = host(script)
    if during:
        during()
    text = run.communicate()[0]
    assert run.returncode == 0, text
    assert (build.MOD / "native.log").exists(), "the probe wrote no log"
    (build.MOD / "native.log").unlink()
    return text


def peer(seconds):
    return subprocess.Popen([sys.executable, build.MOD / "peer.py", str(seconds)], stdout=subprocess.PIPE, text=True)


def check_probe():
    side = peer(120)
    for start in (1, 2):  # the game starts twice, the peer stays
        text = probe("probe", 1300)
        assert "FAILED" not in text and "no peer" not in text and text.count("] ok:") >= 2, text
        assert "lost 0, wrong 0, buffer full 0" in text and "call from a hook: ok" in text, text
    print("ok  probe, game started twice\n" + text)

    def swap():
        side.kill()
        side.wait()
        swap.side = peer(60)
    text = probe("restart", 1300, swap)
    assert "FAILED" not in text and "no peer" not in text, text
    print("ok  peer killed and started again")
    swap.side.kill()
    swap.side.wait()
    text = probe("alone", 700)
    assert "no peer" in text and "FAILED" not in text, text
    print("ok  no peer at all")


if __name__ == "__main__":
    source, fmt = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    check_order(source)
    build_host(source, fmt)
    check_limits()
    check_probe()
