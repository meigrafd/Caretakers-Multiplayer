"""faults.lua: folded error lines and parked modules (needle idea 2)."""


def _faults(game):
    f = game.require("faults")
    game.run("FAULT_LOG = {}")
    game.run('package.loaded.faults.init(function(fmt, ...) FAULT_LOG[#FAULT_LOG + 1] = string.format(fmt, ...) end)')
    return f


def _log(game):
    return list(game.eval("FAULT_LOG").values())


def test_fifty_same_errors_give_one_line_and_one_count(game):
    f = _faults(game)
    for _ in range(50):
        f.fold("power", "power error", "power.lua:10: attempt to index nil")
        game.clock += 0.05
    assert _log(game) == ["power error: power.lua:10: attempt to index nil"]
    assert f.repeats() == "power error x49"
    # Counted once: the next diagnosis has nothing.
    assert f.repeats() is None


def test_new_text_is_logged_at_once(game):
    f = _faults(game)
    f.fold("m:boxd", "error in boxd", "a")
    f.fold("m:boxd", "error in boxd", "a")
    f.fold("m:boxd", "error in boxd", "b")
    f.fold("props", "props error", "a")
    assert _log(game) == ["error in boxd: a", "error in boxd: b", "props error: a"]
    assert f.repeats() == "error in boxd x1"


def test_same_text_logged_again_after_the_window(game):
    f = _faults(game)
    f.fold("power", "power error", "x")
    game.clock += 4.9
    f.fold("power", "power error", "x")
    game.clock += 0.2
    f.fold("power", "power error", "x")
    assert _log(game) == ["power error: x", "power error: x"]


def test_module_parked_after_failing_in_a_row(game):
    f = _faults(game)
    for i in range(f.PARK_AFTER - 1):
        assert f.fail("npc", "npc error", "boom") is False
        game.clock += 0.2
    assert not f.parked("npc")
    assert f.fail("npc", "npc error", "boom") is True
    assert f.parked("npc")
    parked = [l for l in _log(game) if "parked" in l]
    assert len(parked) == 1 and parked[0].startswith("module npc parked after") and "boom" in parked[0]
    # Said once only.
    assert f.fail("npc", "npc error", "boom") is False
    assert len([l for l in _log(game) if "parked" in l]) == 1
    assert f.describeParked().startswith("npc (") and "boom" in f.describeParked()
    # The next world runs it again.
    f.reset()
    assert not f.parked("npc")
    assert "run again" in _log(game)[-1]
    assert f.describeParked() == "none"


def test_success_breaks_the_streak(game):
    f = _faults(game)
    for i in range(f.PARK_AFTER * 2):
        f.fail("build", "build error", "x")
        if i % 100 == 50:
            f.ok("build")
        game.clock += 0.2
    assert not f.parked("build")


def test_fast_failures_wait_for_the_time_too(game):
    # 200 failures in a few seconds (a world still loading) do not park.
    f = _faults(game)
    for _ in range(f.PARK_AFTER + 10):
        f.fail("inv", "inventory error", "x")
        game.clock += 0.02
    assert not f.parked("inv")


def test_fold_does_not_count_toward_parking(game):
    # Message handlers only fold: a key folded a thousand times over 100 s
    # is no nearer to being parked when a run of the module then fails once.
    f = _faults(game)
    for _ in range(1000):
        f.fold("power", "power error", "x")
        game.clock += 0.1
    assert f.fail("power", "power error", "x") is False
    assert not f.parked("power") and f.due("power")


def _park(game, f, key="boxes", err="boom"):
    for _ in range(f.PARK_AFTER):
        f.fail(key, "crate error", err)
        game.clock += 0.2
    assert f.parked(key)


def _rotation(game, f, key, fn, seconds, step=0.05):
    """The world rotation's step in main.lua (faults.due, then faults.result),
    run every step s for seconds: how often fn ran."""
    ran = 0
    t_end = game.clock + seconds
    while game.clock < t_end:
        if f.due(key):
            ran += 1
            ok, err = fn()
            f.result(key, "crate error", ok, err)
        game.clock += step
    return ran


def test_parked_module_gets_a_test_run_every_probe(game):
    f = _faults(game)
    _park(game, f)
    n = len(_log(game))
    ran = _rotation(game, f, "boxes", lambda: (False, "boom"), f.PROBE_SECONDS * 3 + 1)
    # Once per PROBE_SECONDS, not every tick.
    assert ran == 3
    assert f.parked("boxes")
    # The failed test runs with the same error log nothing more.
    assert len(_log(game)) == n
    assert f.repeats() is not None


def test_a_test_run_that_goes_through_unparks(game):
    f = _faults(game)
    _park(game, f)
    ran = _rotation(game, f, "boxes", lambda: (True, None), f.PROBE_SECONDS + 1)
    assert not f.parked("boxes")
    assert "module boxes runs again" in _log(game)[-1]
    # Back in the rotation: every tick from then on.
    assert ran > 1
    assert f.describeParked() == "none"
    # And a later run of failures starts its count from zero.
    assert f.fail("boxes", "crate error", "boom") is False


def test_new_error_on_a_test_run_is_logged(game):
    f = _faults(game)
    _park(game, f)
    _rotation(game, f, "boxes", lambda: (False, "another"), f.PROBE_SECONDS + 1)
    assert _log(game)[-1] == "crate error: another"
    assert f.parked("boxes")


def test_parked_module_is_skipped_until_its_probe(game):
    f = _faults(game)
    _park(game, f)
    assert not f.due("boxes")
    game.clock += f.PROBE_SECONDS - 1
    assert not f.due("boxes")
    game.clock += 1.5
    assert f.due("boxes")
    # Once: the next probe is PROBE_SECONDS later.
    assert not f.due("boxes")


def _main():
    import pathlib
    root = pathlib.Path(__file__).resolve().parent.parent
    return (root / "mod" / "CoopSync" / "Scripts" / "main.lua").read_text(encoding="utf-8")


def test_main_rotation_uses_due_and_result():
    main = _main()
    loop = main[main.index("local n = #worldModules"):]
    loop = loop[:loop.index("worldTurn = worldNext")]
    assert "faults.due(name)" in loop and "faults.result(name, m[3], ok, err)" in loop
    assert loop.index("faults.due(name)") < loop.index("timed(name") < loop.index("faults.result(")
    # Nothing there logs the error itself any more (faults folds it).
    assert "log(" not in loop


def test_main_resets_and_reports():
    main = _main()
    # World left (the world-left reset block) and the session over.
    left = main[main.index("if leftWorld then"):]
    left = left[:left.index("\n        end")]
    assert "faults.reset()" in left
    on_leave = [l for l in main.splitlines() if l.startswith("lobby.onLeave = function()")]
    assert len(on_leave) == 1 and "faults.reset()" in on_leave[0]
    # The 5 s diagnosis carries the folded repeats.
    d = main[main.index('log.debug("diagnostics: mod tick'):]
    d = d[:d.index("lane.runs > 0")]
    assert "faults.repeats()" in d and "repeated errors" in d
    assert "faults.init(log)" in main


def test_report_lists_errors_by_count(game):
    f = _faults(game)
    assert f.describeErrors() == "none"
    for _ in range(3):
        f.fold("power", "power error", "p\nsecond line")
    f.fold("m:boxd", "error in boxd", "b")
    d = f.describeErrors()
    assert d.startswith("power error x3 (last ") and "p second line" in d
    assert d.index("power error") < d.index("error in boxd x1")
