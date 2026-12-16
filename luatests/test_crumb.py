"""crumb.lua: the unbuffered crash-crumb file (needle idea 1)."""
import pathlib

PATH = "ue4ss/Mods/CoopSync/coopsync_main.crumb.log"


def _crumb(game):
    c = game.require("crumb")
    c.init(PATH)
    return c


def _lines(game, name="coopsync_main.crumb.log"):
    p = pathlib.Path(game.root) / "ue4ss" / "Mods" / "CoopSync" / name
    return [l.rstrip(" ") for l in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def test_start_rotates_last_run_to_prev(game):
    mod = pathlib.Path(game.root) / "ue4ss" / "Mods" / "CoopSync"
    (mod / "coopsync_main.crumb.log").write_text("12.00 rx boxd from 2 n=5\n", encoding="utf-8")
    (mod / "coopsync_main.crumb.prev.log").write_text("older\n", encoding="utf-8")
    (mod / "coopsync_main.crumb.old.log").write_text("rolled\n", encoding="utf-8")
    _crumb(game)
    assert (mod / "coopsync_main.crumb.prev.log").read_text(encoding="utf-8") == "12.00 rx boxd from 2 n=5\n"
    assert not (mod / "coopsync_main.crumb.old.log").exists()
    assert _lines(game)[0].startswith("-- startad ")


def test_written_before_the_handler_without_a_flush(game):
    c = _crumb(game)
    c.rx("boxd", 3, 6)
    # On disk now, before any done or close: the handler may never return.
    assert _lines(game)[-1].endswith("rx boxd from 3 n=6")
    c.done("tick")
    assert _lines(game)[-1] == "ok tick"


def test_stream_kinds_are_only_counted(game):
    c = _crumb(game)
    before = _lines(game)
    for _ in range(100):
        c.count("pos")
    c.done("bildruta")
    # No crumb, no "ok": a frame of streams writes nothing.
    assert _lines(game) == before
    game.clock += 1.0
    c.count("npc")
    c.done("tick")
    last = _lines(game)[-1]
    assert last.startswith("-- ") and "counted: npc 1, pos 100" in last


def test_done_only_after_a_crumb(game):
    c = _crumb(game)
    n = len(_lines(game))
    c.done("tick")
    c.done("tick")
    assert len(_lines(game)) == n
    c.at("del npc")
    c.done("tick")
    c.done("tick")
    out = _lines(game)[n:]
    assert len(out) == 2 and out[0].endswith(" del npc") and out[1] == "ok tick"


def test_burst_limit_per_tick(game):
    c = _crumb(game)
    n = len(_lines(game))
    for i in range(120):
        c.rx("onback", 2, 4)
    c.done("tick")
    out = _lines(game)[n:]
    assert len(out) == c.BURST + 2
    assert "burst" in out[c.BURST]
    assert out[-1] == "ok tick (+70 without a crumb)"
    # The next tick starts a new allowance.
    c.rx("boxd", 2, 4)
    assert _lines(game)[-1].endswith("rx boxd from 2 n=4")


def test_rolls_past_the_size_limit(game):
    c = _crumb(game)
    c.ROLL = 2000
    for i in range(100):
        c.at("del anim %d" % i)
        c.done("tick")
    mod = pathlib.Path(game.root) / "ue4ss" / "Mods" / "CoopSync"
    assert (mod / "coopsync_main.crumb.old.log").exists()
    assert (mod / "coopsync_main.crumb.log").stat().st_size < 2000
    assert _lines(game)[-2:][0].endswith("del anim 99") and _lines(game)[-1] == "ok tick"


def test_failed_rename_starts_the_file_over_once(game):
    # A scanner holding the file: the rename fails. The file must not be
    # rolled again on every following write (2026-12-04 stutter).
    c = _crumb(game)
    c.ROLL = 2000
    game.run("""
        _G.renames = 0
        os.rename = function() _G.renames = _G.renames + 1 return nil, "in use" end
    """)
    for i in range(300):
        c.at("del anim %d" % i)
        c.done("tick")
    mod = pathlib.Path(game.root) / "ue4ss" / "Mods" / "CoopSync"
    assert not (mod / "coopsync_main.crumb.old.log").exists()
    assert (mod / "coopsync_main.crumb.log").stat().st_size < 2000
    # ~300 crumbs of ~20 bytes plus "ok" lines: a handful of rolls, not one per write.
    assert game.eval("_G.renames") < 15
    assert _lines(game)[-2].endswith("del anim 299") and _lines(game)[-1] == "ok tick"


def _main_src(name="main.lua"):
    root = pathlib.Path(__file__).resolve().parent.parent
    return (root / "mod" / "CoopSync" / "Scripts" / name).read_text(encoding="utf-8")


def _inbox_src():
    # The kind tables and counted() live in inbox.lua (audit #58).
    return _main_src("inbox.lua")


def _set(src, name):
    import re
    body = re.search(r"local " + name + r" = \{(.*?)\}", src, re.S).group(1)
    return set(re.findall(r"(\w+) = true", body))


def test_every_state_stream_is_only_counted_in_main():
    # A stream kind crumbed line by line would write dozens of lines a second.
    import re
    root = pathlib.Path(__file__).resolve().parent.parent
    main = _inbox_src()
    session = (root / "coopnet" / "session.py").read_text(encoding="utf-8")
    state = set(re.findall(r'b"(\w+)"', re.search(r"STATE_KINDS = frozenset\(\((.*?)\)\)", session).group(1)))
    counted = _set(main, "FRAME_KINDS") | _set(main, "COUNTED")
    # zap: counted but for its header line (checked in counted()).
    assert 'kind == "zap" and msg[3] ~= "H"' in main
    assert state and state <= counted | {"zap"}, state - counted


def test_one_off_effects_get_a_crumb():
    # Sent again for the loading queue (EARLY_SKIP) but engine work here:
    # spawned effects and montages must leave a line, not only a count.
    main = _inbox_src()
    counted = _set(main, "FRAME_KINDS") | _set(main, "COUNTED")
    for kind in ("fx", "wfx", "amon", "zap"):
        assert kind not in counted, kind


def test_a_closed_part_is_not_the_suspect(game):
    # A crumbed part, then parts that write nothing: the last line must not
    # leave the crumbed part open, or a crash after it would be blamed on it.
    c = _crumb(game)
    assert c.at("del drops") is True
    c.close("del drops")
    assert _lines(game)[-1] == "klar del drops"
    assert c.rx("boxd", 3, 4) is True
    c.close()
    assert _lines(game)[-1] == "klar"
    c.done("tick")
    assert _lines(game)[-1] == "ok tick"


def test_closed_past_the_burst_only_when_written(game):
    c = _crumb(game)
    for _ in range(c.BURST):
        assert c.rx("onback", 2, 4) is True
    assert c.rx("onback", 2, 4) is False
    assert "burst" in _lines(game)[-1]


def test_main_closes_its_crumbs():
    main = _main_src()
    # timed(): the crumbed part closed when its pcall returns.
    t = main[main.index("local function timed("):]
    t = t[:t.index("\nend")]
    assert "crumb.at(tag)" in t and "crumb.close(tag)" in t
    assert t.index("pcall(fn") < t.index("crumb.close(tag)")
    # pumpNet: the handler's crumb closed after it.
    p = main[main.index("local function pumpNet("):]
    p = p[:p.index("\nend\n")]
    assert p.index("crumb.rx(") < p.index("pcall(handle") < p.index("crumb.close()")


def test_frame_line_is_written_over_in_place(game):
    c = _crumb(game)
    n = len(_lines(game))
    for _ in range(100):
        c.frameIn()
        assert _lines(game)[-1] == "bildruta: inne"
        c.frameOut()
        assert _lines(game)[-1] == "bildruta: klar"
    # One line for a hundred frames.
    assert len(_lines(game)) == n + 1


def test_a_crash_in_the_frame_leaves_it_open(game):
    c = _crumb(game)
    c.frameIn()
    c.frameOut()
    c.at("del npc")
    c.close("del npc")
    c.done("tick")
    c.frameIn()
    # The game dies here: the frame hook is the suspect.
    out = _lines(game)
    assert out[-1] == "bildruta: inne" and out[-2] == "ok tick"


def test_a_frame_with_crumbs_closes_with_ok(game):
    c = _crumb(game)
    c.frameIn()
    c.at("drone is built for player 2")
    c.close()
    c.frameOut()
    out = _lines(game)
    assert out[-4:] == ["bildruta: inne", out[-3], "klar", "ok bildruta"]
    assert out[-3].endswith("drone is built for player 2")
    # The next frame starts a new frame line after them.
    c.frameIn()
    assert _lines(game)[-1] == "bildruta: inne" and len(_lines(game)) == len(out) + 1


def test_frame_line_survives_a_summary(game):
    c = _crumb(game)
    c.frameIn()
    c.frameOut()
    game.clock += 1.0
    c.count("pos")
    c.frameIn()
    c.frameOut()
    out = _lines(game)
    assert out[-1].startswith("-- ") and "pos 1" in out[-1]
    c.frameIn()
    assert _lines(game)[-1] == "bildruta: inne"


def test_boat_marks_every_frame():
    root = pathlib.Path(__file__).resolve().parent.parent
    boat = (root / "mod" / "CoopSync" / "Scripts" / "boat.lua").read_text(encoding="utf-8")
    f = boat[boat.index("local function onFrame("):]
    f = f[:f.index("\nend\n")]
    assert f.index("M.crumb.frameIn()") < f.index("pcall(followAll)")
    # Closed outside the dt < 1 test: a frame after a hitch is closed too.
    last = f.rstrip().splitlines()[-1].strip()
    assert last == "M.crumb.frameOut()"


def test_never_throws_without_a_file(game):
    c = game.require("crumb")
    # Not started: everything is a no-op.
    c.at("x")
    c.rx("boxd", 2, 3)
    c.count("pos")
    c.done("tick")
    # A folder that does not exist: the open fails, nothing throws.
    c.init("no/such/dir/coopsync_main.crumb.log")
    c.at("x")
    c.rx(None, None, None)
    c.done("tick")
    game.clock += 10
    c.at("y")
    c.done("tick")


def test_hook_line_is_written_over_in_place(game):
    c = _crumb(game)
    c.frameIn()
    c.frameOut()
    n = len(_lines(game))
    for _ in range(50):
        c.hookIn("OnTakeAnyDamageHandler")
        assert _lines(game)[-1] == "hook OnTakeAnyDamageHandler: inne"
        c.hookOut("OnTakeAnyDamageHandler")
        assert _lines(game)[-1] == "hook OnTakeAnyDamageHandler: klar"
        c.frameIn()
        c.frameOut()
        assert _lines(game)[-1] == "bildruta: klar"
    # Hooks and frames share the one line.
    assert len(_lines(game)) == n


def test_a_crash_in_a_hook_names_it(game):
    c = _crumb(game)
    c.frameIn()
    c.frameOut()
    c.hookIn("K2_DestroyActor")
    assert _lines(game)[-1] == "hook K2_DestroyActor: inne"


def test_a_hook_inside_the_frame_gives_the_frame_back(game):
    c = _crumb(game)
    c.frameIn()
    c.hookIn("BlueprintUpdateAnimation")
    assert _lines(game)[-1] == "hook BlueprintUpdateAnimation: inne"
    c.hookOut("BlueprintUpdateAnimation")
    assert _lines(game)[-1] == "bildruta: inne"
    c.frameOut()
    assert _lines(game)[-1] == "bildruta: klar"


def test_a_hook_during_a_tick_part(game):
    c = _crumb(game)
    c.at("del npc")
    c.hookIn("K2_DestroyActor")
    c.hookOut("K2_DestroyActor")
    c.close("del npc")
    c.done("tick")
    out = _lines(game)
    assert out[-4:] == [out[-4], "hook K2_DestroyActor: klar", "klar del npc", "ok tick"]
    assert out[-4].endswith("del npc")


def test_a_long_name_keeps_the_width(game):
    c = _crumb(game)
    c.hookIn("x" * 200)
    c.hookOut("x" * 200)
    c.frameIn()
    p = pathlib.Path(game.root) / PATH
    raw = p.read_text(encoding="utf-8").splitlines()
    assert len(raw[-1]) == game.eval("require('crumb').SLOT_WIDTH")


def test_main_wraps_every_hook():
    root = pathlib.Path(__file__).resolve().parent.parent
    main = (root / "mod" / "CoopSync" / "Scripts" / "main.lua").read_text(encoding="utf-8")
    w = main[main.index("local function crumbed("):]
    w = w[:w.index("RegisterHook = function(")]
    assert w.index("hookIn(tag)") < w.index("pcall(fn, ...)") < w.index("hookOut(tag)") < w.index("error(r[2], 0)")
    r = main[main.index("RegisterHook = function("):]
    r = r[:r.index("\nend\n")]
    assert "crumbed(short, fn)" in r and "crumbed(short .. \" (after)\", post)" in r
