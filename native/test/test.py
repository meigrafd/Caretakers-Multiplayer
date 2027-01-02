"""Runs the built main.dll outside the game, with UE4SS' own Lua layer.

    py -3 test/test.py <RE-UE4SS source at v4.0.0> <fmt 11.2.0 source>

Builds out/main.dll first (against the test's own UE4SS.dll, which has the
same exports), then checks the edges of the ring and the real net.lua against
the real coopnet Bridge.
"""
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path[:0] = [str(HERE.parent), str(ROOT / "coopnet")]
import build  # noqa: E402
import coopnet  # noqa: E402
import ring  # noqa: E402

OUT = build.OUT / "test"
DLL = build.DLL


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
    flags = [f for f in build.FLAGS if f != "/WX"]
    build.run("cl", *flags, "/W0", "/LD", "/DFMT_HEADER_ONLY", "/DRC_LUA_MADE_SIMPLE_EXPORTS", "/DRC_LUA_RAW_BUILD_STATIC",
              "/DRC_HELPERS_BUILD_STATIC", *includes, HERE / "fake_ue4ss.cpp", *(first / "LuaMadeSimple/src").glob("*.cpp"),
              *[p.with_suffix(".obj").name for p in lua], "/Fe:UE4SS.dll", "/link", "/implib:fake.lib", cwd=OUT)
    build.run("cl", *flags, HERE / "host.cpp", "/Fe:host.exe", "/link", "fake.lib", cwd=OUT)
    missing = set(build.wanted()) - build.exports(OUT / "UE4SS.dll")
    assert not missing, f"the test's UE4SS.dll lacks {missing}"
    build.build(OUT / "UE4SS.dll")


def host(script, cwd=OUT):
    return subprocess.Popen([OUT / "host.exe", DLL, script], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=cwd)


class Echo:
    """A peer that sends back what the game wrote, to be stopped at will."""

    def __init__(self, name):
        self.mem, self.go = ring.Shared(name), True
        self.thread = threading.Thread(target=self.loop)
        self.thread.start()

    def loop(self):
        while self.go:
            self.mem.wait(50)
            data = self.mem.to_peer.read()
            while data and self.go and not self.mem.to_game.write(data):
                pass

    def stop(self):
        self.go = False
        self.thread.join()
        self.mem.close()


def check_limits():
    echo, lines = None, []
    run = host(HERE / "limits.lua")
    for line in run.stdout:
        lines.append(line.strip())
        if lines[-1].startswith("name "):
            echo = Echo(lines[-1][5:])
        if lines[-1] == "full":
            echo.stop()
    assert run.wait() == 0 and lines[-1] == "done", "\n".join(lines)
    print(f"ok  ring: bad names, every offset, full size, full ring; {lines[2]}")


def check_link():
    """net.lua in the host, coopnet's Bridge here: each line comes back as player 2's."""
    game = OUT / "game"
    shutil.rmtree(game, ignore_errors=True)
    io_dir = game / "ue4ss/Mods/CoopSync/io/main"
    io_dir.mkdir(parents=True)
    bridge = coopnet.Bridge(str(io_dir), coopnet.UdpLink(0), str(OUT / "save"))
    stop = threading.Event()

    def loop():
        while not stop.is_set():
            bridge.try_ring(time.monotonic())
            lines = bridge.read_lua()
            if lines:
                bridge.to_lua([b"2>" + line for line in lines])
            bridge.sleep(0.002)
    side = threading.Thread(target=loop)
    side.start()
    script = OUT / "link_run.lua"
    script.write_text(f"SCRIPTS = [[{(ROOT / 'mod/CoopSync/Scripts').as_posix()}]]\n"
                      f"dofile([[{(HERE / 'link.lua').as_posix()}]])\n")
    text = host(script, cwd=game).communicate()[0]
    stop.set()
    side.join()
    on_ring = bridge.ring_in and bridge.ring_out
    bridge.leave_ring()
    bridge.link.sock.close()
    for f in (bridge.out_file, bridge.in_file):
        if f:
            f.close()
    assert "done 3000" in text, text
    assert on_ring, "coopnet did not end on the memory"
    print("ok  net.lua and coopnet: files, then the memory, 3000 lines in order")


def check_objects():
    """objects.hpp: handles, FindFirstOf kept, the setters' parameter blocks."""
    text = host(HERE / "objects.lua").communicate()[0]
    assert text.rstrip().endswith("done"), text
    cost = next((l for l in text.splitlines() if l.startswith("set:")), "")
    print(f"ok  objects: handles, gone objects, layouts refused, FindFirstOf kept; {cost}")


def check_created():
    """created.hpp: the engine's listener, the watched class, the last ones kept."""
    text = host(HERE / "created.lua").communicate()[0]
    assert text.rstrip().endswith("done"), text
    cost = next((l for l in text.splitlines() if l.startswith("created:")), "")
    print(f"ok  created: listener in and out, one class, other thread, gone left out; {cost}")


def check_live():
    """live.hpp: the live objects of watched classes, made and gone."""
    text = host(HERE / "live.lua").communicate()[0]
    assert text.rstrip().endswith("done"), text
    cost = next((l for l in text.splitlines() if l.startswith("live:")), "")
    print(f"ok  live: subclasses, defaults left out, other threads, gone by address, lost; {cost}")


def check_fields():
    """fields.hpp: new objects and changed fields of a class, told once."""
    text = host(HERE / "fields.lua").communicate()[0]
    assert text.rstrip().endswith("done"), text
    cost = next((l for l in text.splitlines() if l.startswith("fields:")), "")
    print(f"ok  fields: made, changed, a part's field, gone, lost; {cost}")


def check_hooks():
    """hooks.hpp: an actor's end with the calls around it, functions as called."""
    text = host(HERE / "hooks.lua").communicate()[0]
    assert text.rstrip().endswith("done"), text
    text = host(HERE / "hooks2.lua").communicate()[0]
    assert text.rstrip().endswith("done"), text
    cost = next((l for l in text.splitlines() if l.startswith("hooks:")), "")
    print(f"ok  hooks: none without ProcessEvent, ends with their calls, events, recorder, all out at the end; {cost}")


def check_reinstall():
    """main.cpp, stay_loaded: the mod reinstalled while Lua holds its functions."""
    run = host(HERE / "reinstall.lua")
    text = run.communicate()[0]
    assert run.returncode == 0 and text.rstrip().endswith("done"), f"exit {run.returncode:#x}\n{text}"
    print("ok  reinstall: the DLL stays, its functions, hooks, listeners and handles go on, none twice")


def check_gate():
    """gate.hpp: a native function held for single objects, a float that falls with an actor."""
    text = host(HERE / "gate.lua").communicate()[0]
    assert text.rstrip().endswith("done"), text
    print("ok  gate: held for the object only, put back, taken out; the end not heard stops it; the float falls with its actor")


def check_sea():
    """sea.hpp: the switch of the sea's clock found by its name in the host's own program."""
    text = host(HERE / "sea.lua").communicate()[0]
    assert text.rstrip().endswith("done"), text
    print("ok  sea: found by its name, set, the game's own clock again when told and after a silence")


def check_spawn():
    """spawn.hpp: the deferred spawn, settings before the actor is finished."""
    text = host(HERE / "spawn.lua").communicate()[0]
    assert text.rstrip().endswith("done"), text
    print("ok  spawn: place and rotation, settings in before finishing, refused ones make nothing")


def check_persist():
    """persist.hpp: with no save record in the game every call is refused, nothing called."""
    text = host(HERE / "persist.lua").communicate()[0]
    assert text.rstrip().endswith("done"), text
    print("ok  persist: refused without the game's save record, gone objects, bad ids")


def check_save_ids():
    """save_ids.hpp: which record is a thing's, by the game's own id rule (save_ids_test.cpp)."""
    OUT.mkdir(parents=True, exist_ok=True)
    build.run("cl", *build.FLAGS, HERE / "save_ids_test.cpp", "/Fe:save_ids_test.exe", cwd=OUT)
    text = subprocess.run([str(OUT / "save_ids_test.exe")], capture_output=True, text=True).stdout
    assert text.strip() == "ok", text
    print("ok  save ids: pairs read from the game, parts of a thing, others refused")


def check_settings():
    """settings.hpp: saved properties compared in memory, told once, gone actors."""
    text = host(HERE / "settings.lua").communicate()[0]
    assert text.rstrip().endswith("done"), text
    cost = next((l for l in text.splitlines() if l.startswith("settings:")), "")
    print(f"ok  settings: saved ones only, state left out, arrays, round the list, gone, copies freed; {cost}")


def check_proptext():
    """proptext.hpp: values as text and back, a function called with texts, changes told once."""
    text = host(HERE / "proptext.lua").communicate()[0]
    assert text.rstrip().endswith("done"), text
    print("ok  text: read, written, refused whole, UTF-8, called, watched, every value freed")


def check_tube():
    """tube.hpp: the geometry alone (tube_test.cpp), then refused calls in the host."""
    OUT.mkdir(parents=True, exist_ok=True)
    build.run("cl", *build.FLAGS, HERE / "tube_test.cpp", "/Fe:tube_test.exe", cwd=OUT)
    text = subprocess.run([str(OUT / "tube_test.exe")], capture_output=True, text=True).stdout
    assert "tube: ok" in text, text
    text = host(HERE / "tube.lua").communicate()[0]
    assert text.rstrip().endswith("done"), text
    print("ok  tube: made and read back, the game's ring order, the line, refused without the game's mesh")


def check_persist_rec():
    """persist_rec.hpp: where a save record keeps the saved properties (persist_rec_test.cpp)."""
    OUT.mkdir(parents=True, exist_ok=True)
    build.run("cl", *build.FLAGS, HERE / "persist_rec_test.cpp", "/Fe:persist_rec_test.exe", cwd=OUT)
    text = subprocess.run([str(OUT / "persist_rec_test.exe")], capture_output=True, text=True).stdout
    assert text.strip() == "ok", text
    print("ok  persist record: tagged and older layouts, none, cut short")


def check_find():
    """CoopNativeFind: by path through UE4SS' object tables."""
    text = host(HERE / "find.lua").communicate()[0]
    assert text.rstrip().endswith("done"), text
    cost = next((l for l in text.splitlines() if l.startswith("find:")), "")
    print(f"ok  find: found, not there, not answered; {cost}")


def check_savedump():
    """savedump.hpp on a save laid out by hand (savedump_test.cpp)."""
    OUT.mkdir(parents=True, exist_ok=True)
    build.run("cl", *build.FLAGS, HERE / "savedump_test.cpp", "/Fe:savedump_test.exe", cwd=OUT)
    text = subprocess.run([str(OUT / "savedump_test.exe")], capture_output=True, text=True).stdout
    assert "savedump: ok" in text, text
    print("ok  save dump: counts, character, owned records, holes, wrong maps")


if __name__ == "__main__":
    source, fmt = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    check_savedump()
    check_order(source)
    build_host(source, fmt)
    check_limits()
    check_objects()
    check_created()
    check_live()
    check_fields()
    check_hooks()
    check_reinstall()
    check_gate()
    check_sea()
    check_spawn()
    check_persist()
    check_persist_rec()
    check_save_ids()
    check_settings()
    check_proptext()
    check_tube()
    check_find()
    check_link()
