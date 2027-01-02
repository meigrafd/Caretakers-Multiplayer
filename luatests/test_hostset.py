"""hostset.lua: the host's settings page, sent to the guests (hset), and the kick
(needle idea 8) as lobby.lua and the pause menu use it."""
from conftest import SCRIPTS, table
from test_lobby import _lobby, _sent

KEYS = ("host_settings", "hs_debug", "hs_hints", "hs_ping", "hs_silence", "hs_max", "hs_on", "hs_off", "hs_ms_for",
        "hs_seconds", "hs_parked", "hs_none", "hs_retry", "hs_drift", "hs_drift_host", "hs_drift_wait",
        "hs_drift_none", "hs_readonly", "kick_hint", "kick_confirm", "kicked")


def _hostset(game, slot, players=(1, 2, 3)):
    """hostset with the real net.lua, latency, drift and faults, and a stub lobby."""
    net = game.require("net")
    net.init("main")
    game.write_in("steam|0|slot|%d|8\n" % slot)
    net.receive()
    game.require("latency")
    game.require("hostset")
    game.run('''
        FAKE_LOBBY = { players = {}, ROLE = %s, playerLimit = 8, resent = 0 }
        function FAKE_LOBBY.role() return FAKE_LOBBY.ROLE end
        function FAKE_LOBBY.resendHost() FAKE_LOBBY.resent = FAKE_LOBBY.resent + 1 end
        function FAKE_LOBBY.nameOf(s) return ({ "Vard", "Anna", "Bo" })[s] end
        for _, s in ipairs({ %s }) do FAKE_LOBBY.players[s] = { name = "p" .. s } end
        package.loaded.latency.init(package.loaded.net, function() end)
        -- As main.lua does: the log module itself, so the debuglog setting
        -- toggles its debugOn (a plain function would only be wrapped).
        package.loaded.hostset.init(package.loaded.net, require("log"), FAKE_LOBBY, "main")
    ''' % ('"host"' if slot == 1 else '"guest"', ", ".join(str(p) for p in players)))
    return net, game.require("hostset")


def _hset_lines(game):
    return [l for l in game.out_lines() if l.split("|")[0 if not l.startswith("@") else 1] == "hset"]


def test_defaults_keep_todays_behaviour(game):
    _, hs = _hostset(game, 1)
    assert hs.get("debuglog") is False and hs.get("hints") is True
    assert hs.get("ping") == 0 and hs.get("silence") == 0 and hs.get("max") == 8
    assert hs.get("skills") is True                          # shared, as before the setting
    assert hs.get("autosave") == 10                          # every 10 min, as before the setting
    assert game.eval("package.loaded.log.debugOn") is False and game.eval("package.loaded.drift.hints") is True
    assert game.eval("FAKE_LOBBY.playerLimit") == 8
    # No file is written until something is changed.
    assert "hostSettings" not in game.state()


def test_host_cycles_saves_and_sends(game):
    net, hs = _hostset(game, 1)
    assert hs.cycle("hints") and hs.get("hints") is False
    assert game.eval("package.loaded.drift.hints") is False
    assert hs.cycle("ping") and hs.get("ping") == 500
    hs.cycle("ping")
    hs.cycle("ping")
    assert hs.get("ping") == 2000
    hs.cycle("ping")
    assert hs.get("ping") == 0                               # back to off
    assert hs.cycle("max") and hs.get("max") == 2            # 8 wraps to 2
    assert game.eval("FAKE_LOBBY.playerLimit") == 2 and net.max == 2
    assert game.eval("FAKE_LOBBY.resent") == 1               # coopnet hears the new limit
    hs.cycle("debuglog")
    assert game.eval("package.loaded.log.debugOn") is True
    lines = _hset_lines(game)
    assert lines[-1].split("|")[2:] == ["1", "0", "0", "0", "2", "1", "10", "1", "300", "5", "300", "1", "1", "1", "1"]
    assert not hs.cycle("nonsense")
    saved = game.state()["hostSettings"]
    assert saved["driftHints"] is False and saved["maxPlayers"] == 2 and saved["debugOutput"] is True
    assert sorted(saved) == sorted(hs.FILE_KEYS.values())       # the English names only
    # A new start reads them back.
    hs.init(net, None, game.eval("FAKE_LOBBY"), "main", None)
    assert hs.get("hints") is False and hs.get("max") == 2


def test_a_bad_file_line_keeps_the_default(game):
    (game.io / "vardinstallningar.txt").write_text("ping=777\nsilence=60\nmax=12\nhints=x\n", encoding="utf-8")
    _, hs = _hostset(game, 1)
    assert hs.get("ping") == 0 and hs.get("silence") == 60 and hs.get("max") == 8 and hs.get("hints") is True


def test_guest_cannot_change_and_applies_the_hosts_values_for_the_session(game):
    net, hs = _hostset(game, 3)
    assert not hs.cycle("hints") and hs.get("hints") is True
    game.write_in("2>hset|5|0|0|0|0|4\n")                     # not from the host
    for m in net.receive().values():
        hs.apply(m)
    assert hs.get("hints") is True and not hs.fromHost()
    game.write_in("1>hset|5|1|0|1000|60|4\n")
    for m in net.receive().values():
        hs.apply(m)
    assert hs.fromHost() and hs.get("hints") is False and hs.get("ping") == 1000 and hs.get("max") == 4
    assert game.eval("package.loaded.log.debugOn") is True and game.eval("package.loaded.drift.hints") is False
    assert net.max == 4
    assert "(from the host)" in hs.describe()
    # A value this game cannot take: the whole line is ignored.
    game.write_in("1>hset|6|1|1|999|0|4\n")
    for m in net.receive().values():
        hs.apply(m)
    assert hs.get("hints") is False
    # The session ends: its own values are back.
    hs.reset()
    assert hs.get("hints") is True and game.eval("package.loaded.log.debugOn") is False and not hs.fromHost()


def test_skills_setting_cycles_and_an_older_host_means_shared(game):
    net, hs = _hostset(game, 1)
    assert hs.cycle("skills") and hs.get("skills") is False
    assert _hset_lines(game)[-1].split("|")[-10] == "0"
    assert game.state()["hostSettings"]["sharedSkills"] is False
    net2, guest = _hostset(game, 3)
    game.write_in("1>hset|5|0|1|0|0|8|0\n")
    for m in net2.receive().values():
        guest.apply(m)
    assert guest.get("skills") is False and "skills own" in guest.describe()
    # A 0.3.0 host sends five fields: shared, as that host does it.
    game.write_in("1>hset|6|0|1|0|0|8\n")
    for m in net2.receive().values():
        guest.apply(m)
    assert guest.get("skills") is True and guest.get("max") == 8


def test_hello_gets_the_values(game):
    _, hs = _hostset(game, 1)
    hs.hello(3)
    assert _hset_lines(game) == ["@3|hset|1|0|1|0|0|8|1|10|1|300|5|300|1|1|1|1"]
    hs.hello(1)
    hs.hello(9)
    assert len(_hset_lines(game)) == 1


def _kicks(game):
    return [l for l in game.out_lines() if l.startswith("steam|") and l.split("|")[2] == "kick"]


def test_silence_kicks_only_a_guest_that_answered_in_this_world(game):
    _, hs = _hostset(game, 1)
    lat = game.require("latency")
    hs.cycle("silence")                                       # 30 s
    for _ in range(80):                                       # 40 s: nobody has answered yet
        hs.hostTick()
        game.clock += 0.5
    assert _kicks(game) == []
    lat.pong(2, 40.0)                                         # slot 2 answers once, then goes quiet
    for _ in range(50):
        lat.pong(3, 40.0)                                     # slot 3 goes on answering
        hs.hostTick()
        game.clock += 0.5
    assert _kicks(game) == []
    for _ in range(20):
        lat.pong(3, 40.0)
        hs.hostTick()
        game.clock += 0.5
    assert [k.split("|")[3] for k in _kicks(game)] == ["2"]
    for _ in range(80):
        hs.hostTick()
        game.clock += 0.5
    assert len([k for k in _kicks(game) if k.split("|")[3] == "2"]) == 1     # once


def test_a_host_stall_is_not_the_guests_silence(game):
    _, hs = _hostset(game, 1, players=(1, 2))
    lat = game.require("latency")
    hs.cycle("silence")
    lat.pong(2, 40.0)
    hs.hostTick()
    game.clock += 25                                          # the host's game froze
    lat.pong(2, 40.0)
    hs.hostTick()
    assert _kicks(game) == []


def test_ping_over_the_limit_for_lag_seconds_kicks(game):
    _, hs = _hostset(game, 1, players=(1, 2))
    lat = game.require("latency")
    hs.cycle("ping")                                          # 500 ms
    steps = int(hs.LAG_SECONDS / 0.5)
    for _ in range(steps - 4):
        lat.pong(2, 900.0)
        hs.hostTick()
        game.clock += 0.5
    lat.pong(2, 10.0)                                         # smoothed, still over
    for _ in range(3):
        lat.pong(2, 10.0)
        hs.hostTick()
        game.clock += 0.5
    assert _kicks(game) == []                                 # a dip under the limit starts over
    for _ in range(steps + 4):
        lat.pong(2, 900.0)
        hs.hostTick()
        game.clock += 0.5
    assert [k.split("|")[3] for k in _kicks(game)] == ["2"]


def test_off_limits_never_kick(game):
    _, hs = _hostset(game, 1, players=(1, 2))
    lat = game.require("latency")
    lat.pong(2, 4000.0)
    for _ in range(400):
        hs.hostTick()
        game.clock += 0.5
    assert _kicks(game) == []


def test_kick_from_the_window_kicks_a_guest_once(game):
    _, hs = _hostset(game, 1)
    assert hs.kickNow(2)
    assert [k.split("|")[3] for k in _kicks(game)] == ["2"]
    assert not hs.kickNow(2)                                  # once
    assert not hs.kickNow(1)                                  # never the host
    assert not hs.kickNow(5)                                  # nobody there
    assert len(_kicks(game)) == 1


def test_guest_never_kicks(game):
    _, hs = _hostset(game, 3)
    assert not hs.kickNow(2)
    assert _kicks(game) == []


def test_labels(game):
    _, hs = _hostset(game, 1)
    game.run('package.preload.UEHelpers = function() return {} end')
    assert hs.label("ping") == "Kick at ping over: off"
    hs.cycle("ping")
    assert hs.label("ping") == "Kick at ping over: 500 ms for %d s" % hs.LAG_SECONDS
    assert hs.label("hints") == "Desync hints: on"
    assert hs.label("parked") == "Modules paused after errors: none"


def test_retry_unparks(game):
    f = game.require("faults")
    f.init(lambda *a: None)
    f.PARK_AFTER, f.PARK_SECONDS = 2, 0
    f.fail("npc", "npc-fel", "x")
    f.fail("npc", "npc-fel", "x")
    assert list(f.parkedNames().values()) == ["npc"]
    assert f.retry() and not f.parked("npc")
    assert not f.retry()


# --- lobby: a kicked guest ---------------------------------------------------

def test_kicked_while_joining_ends_the_join_without_a_rejoin(game):
    lobby, net = _lobby(game)
    game.run("later(0)")
    lobby.join("76561190000000001")
    game.run("pump()")
    game.write_in("steam|0|kicked\n")
    game.run("pump()")
    assert not lobby.isJoining() and lobby.role() is None and lobby.kicked
    assert lobby.statusText() == game.eval('require("text")("kicked")')
    hellos = len(_sent(game, "hello"))
    game.run("later(30) pump() later(30) pump()")
    assert len(_sent(game, "hello")) == hellos
    # A join the player starts later is a fresh one.
    lobby.join("76561190000000001")
    assert not lobby.kicked


def test_kicked_in_the_world_goes_to_the_title_and_leaves(game):
    lobby, net = _lobby(game)
    game.run('later(0) GOTO = 0 package.loaded.UEHelpers.GetGameInstance().GotoInitialState = function() GOTO = GOTO + 1 end')
    lobby.join("76561190000000001")
    game.write_in("steam|0|slot|2|8\n1>welcome|1|%s||Vard|2|8|@WIRE@\n" % lobby.VERSION)
    game.run("pump()")
    game.run('LEVEL = "VoyageWorld2"')
    game.run("pump() later(30) pump()")
    game.write_in("steam|0|kicked\n")
    game.run("pump()")
    assert game.eval("GOTO") == 1 and lobby.kicked and lobby.role() == "guest"
    # coopnet's dropped (the host forgot us) is no lost host now.
    game.write_in("steam|0|dropped\n")
    game.run("pump()")
    assert "dropped" not in table(game.eval("EVENTS"))
    game.run('LEVEL = "Empty"')
    game.run("pump() later(6) pump()")
    assert lobby.role() is None and not lobby.isJoining()
    assert lobby.statusText() == game.eval('require("text")("kicked")')


def test_kicked_while_the_first_world_loads_never_reloads_and_leaves(game):
    lobby, net = _lobby(game)
    game.run('later(0) TRAVELS = 0 package.loaded.UEHelpers.GetGameInstance().TravelToWorldWithSaveGame = '
             'function() TRAVELS = TRAVELS + 1 return true end')
    lobby.join("76561190000000001")
    game.write_in("steam|0|slot|2|8\n1>welcome|1|%s||Vard|2|8|@WIRE@\n" % lobby.VERSION)
    game.run("pump()")
    game.write_in("savefile|0|C:/x/_client.sav\n")
    game.run("pump() later(31) pump()")                       # the guard never answers: loads anyway
    assert game.eval("TRAVELS") == 1
    game.write_in("steam|0|kicked\n")
    game.run("pump()")
    assert lobby.kicked and lobby.role() == "guest"          # the load is still running
    # The load never leaves the title: no retry of the host's world, and the
    # session ends although this guest never reached a world.
    for _ in range(12):
        game.run("later(10) pump()")
    assert game.eval("TRAVELS") == 1
    assert lobby.role() is None and not lobby.isJoining()
    assert lobby.statusText() == game.eval('require("text")("kicked")')
    assert any(l.split("|")[0] == "steam" and "leave" in l for l in game.out_lines())


def test_hostlost_shows_no_dialog_for_a_kicked_guest(game):
    game.run('''
        SHOWN = 0
        package.preload.UEHelpers = function()
            return { GetGameInstance = function() SHOWN = SHOWN + 1 error("no game here") end }
        end
        function RegisterHook() end
        function StaticFindObject() return nil end
        function LoadAsset() return nil end
        KL = { kicked = true, role = function() return "guest" end, hostName = function() return "Vard" end }
        local h = require("hostlost")
        h.init(function() end, function() end, KL)
        h.hostBye()
        h.tick(true)
    ''')
    assert game.eval("SHOWN") == 0
    # The same silence without the kick does try to show the dialog.
    game.run("KL.kicked = false package.loaded.hostlost.tick(true)")
    assert game.eval("SHOWN") == 1


def test_host_limit_goes_to_coopnet(game):
    lobby, net = _lobby(game)
    lobby.playerLimit = 4
    lobby.host("Huset", "online")
    game.run("pump()")
    assert any(l.split("|")[2:] == ["host", "4", lobby.VERSION] for l in _sent(game, "steam"))


def test_every_language_has_the_host_setting_texts():
    src = (SCRIPTS / "text.lua").read_text(encoding="utf-8")
    langs = src.count("player_n = ")
    assert langs >= 13
    for k in KEYS:
        assert src.count(" %s = " % k) == langs, k


def test_main_and_pausemenu_wire_the_settings():
    main = (SCRIPTS / "main.lua").read_text(encoding="utf-8")
    assert 'if msg[1] == "hset" then hostset.apply(msg) return end' in main
    assert main.index('msg[1] == "hset"') < main.index("if not role then return end")
    for call in ("hostset.hostTick", "hostset.worldLeft()", "hostset.reset()", "hostset.forget(id)", "hostset.init("):
        assert call in main, call
    assert "log.sink = function(level, fmt, ...)" in main and "log.debugOn = cur.debuglog" in (SCRIPTS / "hostset.lua").read_text(encoding="utf-8")
    assert "DEBUG_LINES" not in main and "isDebugLine" not in main      # no prefix guessing any more
    pm = (SCRIPTS / "pausemenu.lua").read_text(encoding="utf-8")
    assert '"mp"' in pm and "mpwindow.open(menu" in pm
    win = (SCRIPTS / "mpwindow.lua").read_text(encoding="utf-8")
    assert "faults.retry()" in win and "hostset.setMany" in win and "hostset.setOwnMany" in win and "hostset.kickNow(slot)" in win
    lobby = (SCRIPTS / "lobby.lua").read_text(encoding="utf-8")
    assert 'require("hostset").hello(from)' in lobby and 'what == "kicked"' in lobby


def test_an_old_files_debug_line_does_not_turn_debug_output_on(game):
    # Until 0.3.0 the file said debug=1 (the echo, on by default); debuglog is
    # its own key, off by default (user 2026-12-03).
    (game.io / "vardinstallningar.txt").write_text("debug=1\nhints=1\nmax=6\n", encoding="utf-8")
    _, hs = _hostset(game, 1)
    assert hs.get("debuglog") is False and game.eval("package.loaded.log.debugOn") is False and hs.get("max") == 6
    assert game.eval('table.concat(require("hostset").KEYS, ",", 1, 2)') == "debuglog,hints"


def test_debug_logger_writes_only_when_on_and_marks_its_lines(game):
    # log.lua (user 2026-12-03): log(...) always, log.debug(...) only with debug
    # output on, marked [debug]; nothing is even formatted while it is off.
    game.run("""
        SUNK = {}
        local dbg = require("log")
        dbg.sink = function(level, fmt, ...) SUNK[#SUNK + 1] = (level == "debug" and "D " or "I ") .. string.format(fmt, ...) end
        dbg.debugOn = false
        dbg.debug("x %d", 1)
        dbg.debug("%d", {})            -- would raise if it were formatted
        dbg.debugOn = true
        dbg.debug("y %s", "z")
    """)
    assert game.eval("#SUNK") == 1 and game.eval("SUNK[1]") == "D y z"


def test_console_text_is_ascii_and_the_file_keeps_utf8(game):
    dbg = game.require("log")
    assert dbg.ascii("värdinställning å ö ÅÄÖ ok") == "vardinstallning a o AAO ok"
    assert dbg.ascii("Grüße … Ж") == "Grusse ... ?"
    assert dbg.ascii("plain") == "plain"
    main = (SCRIPTS / "main.lua").read_text(encoding="utf-8")
    assert 'print("[CoopSync] " .. log.ascii(line)' in main
    assert game.eval('require("log").line("debug", "x %d", 1)') == "[DEBUG] x 1"


def test_own_debug_switch_outside_a_session_only(game):
    # The Multiplayer menu's row: this game's own value, saved; not in a session.
    _, hs = _hostset(game, 1)
    game.run("FAKE_LOBBY.ROLE = nil")
    assert hs.cycleOwn("debuglog") and hs.get("debuglog") is True and game.eval("package.loaded.log.debugOn") is True
    assert game.state()["hostSettings"]["debugOutput"] is True
    assert not hs.cycleOwn("hints")
    game.run('FAKE_LOBBY.ROLE = "host"')
    assert not hs.cycleOwn("debuglog") and hs.get("debuglog") is True


def test_title_window_sets_own_values_outside_a_session(game):
    # The title screen's Multiplayer window: this game's own values, saved and
    # used when it hosts next; refused in a session (the host's page decides).
    _, hs = _hostset(game, 1)
    game.run("FAKE_LOBBY.ROLE = nil")
    game.run("CH = package.loaded.hostset.setOwnMany({ max = 4, zone = 500, debuglog = true, ping = 7 })")
    assert int(game.eval("#CH")) == 3                       # ping 7 is no step
    assert hs.get("max") == 4 and hs.get("zone") == 500 and game.eval("package.loaded.log.debugOn") is True
    saved = game.state()["hostSettings"]
    assert saved["maxPlayers"] == 4 and saved["zoneRangeMeters"] == 500 and saved["debugOutput"] is True
    game.run('FAKE_LOBBY.ROLE = "host"')
    game.run("CH = package.loaded.hostset.setOwnMany({ max = 6 })")
    assert int(game.eval("#CH")) == 0 and hs.get("max") == 4
    win = (SCRIPTS / "mpwindow.lua").read_text(encoding="utf-8")
    assert "S.title and hostset.setOwnMany or hostset.setMany" in win


def test_every_log_call_is_classified_by_its_call_site():
    # No guessing from the text: every line says its level at the call
    # (log.error, log.warn, log.info / log, log.debug); main.lua has no
    # prefix list, and no module makes a log function of its own.
    import re
    users = [p.name for p in SCRIPTS.glob("*.lua")
             if 'local log = require("log")' in p.read_text(encoding="utf-8")]
    assert len(users) >= 50, users
    own = [p.name for p in SCRIPTS.glob("*.lua")
           if p.name != "log.lua" and re.search(r"local function d?log\(|local d?log = function", p.read_text(encoding="utf-8"))]
    assert own == []


def test_autosave_setting_cycles_through_its_steps_and_an_older_host_means_ten(game):
    net, hs = _hostset(game, 1)
    seen = []
    for _ in range(5):
        assert hs.cycle("autosave")
        seen.append(hs.get("autosave"))
    assert seen == [30, 0, 2, 5, 10]
    hs.cycle("autosave")
    assert _hset_lines(game)[-1].split("|")[-9] == "30"
    assert game.state()["hostSettings"]["autosaveMinutes"] == 30
    net2, guest = _hostset(game, 3)
    game.write_in("1>hset|5|0|1|0|0|8|1|0\n")
    for m in net2.receive().values():
        guest.apply(m)
    assert guest.get("autosave") == 0 and "autosave off" in guest.describe()
    # A host without the field (0.3.0, the first 0.3.1 builds): every 10 min.
    game.write_in("1>hset|6|0|1|0|0|8|1\n")
    for m in net2.receive().values():
        guest.apply(m)
    assert guest.get("autosave") == 10


def test_savenote_is_on_by_default_and_switches(game):
    _, hs = _hostset(game, 1)
    assert hs.get("savenote") is True
    assert hs.cycle("savenote") and hs.get("savenote") is False
    assert _hset_lines(game)[-1].split("|")[-8] == "0"
    assert game.state()["hostSettings"]["saveNotice"] is False


def test_set_many_saves_and_sends_once(game):
    net, hs = _hostset(game, 1)
    changed = hs.setMany(game.lua.table_from({"ping": 1000, "zone": 500, "hints": False, "max": 8}))
    assert table(changed) == ["hints", "ping", "zone"]               # KEYS order, max unchanged
    assert hs.get("ping") == 1000 and hs.get("zone") == 500 and hs.get("hints") is False
    assert len(_hset_lines(game)) == 1
    saved = game.state()["hostSettings"]
    assert saved["kickPingMs"] == 1000 and saved["zoneRangeMeters"] == 500 and saved["driftHints"] is False


def test_set_many_drops_values_a_setting_cannot_take(game):
    _, hs = _hostset(game, 1)
    changed = hs.setMany(game.lua.table_from({"ping": 750, "max": 99, "zone": 300, "skills": "yes"}))
    assert table(changed) == []
    assert hs.get("ping") == 0 and hs.get("max") == 8
    assert _hset_lines(game) == []
    assert "hostSettings" not in game.state()


def test_set_many_on_a_guest_changes_nothing(game):
    _, hs = _hostset(game, 2)
    assert table(hs.setMany(game.lua.table_from({"ping": 500}))) == [] and hs.get("ping") == 0


def test_steps_are_the_pages_values(game):
    _, hs = _hostset(game, 1)
    assert table(hs.steps("max")) == [2, 3, 4, 5, 6, 7, 8]
    assert table(hs.steps("ping")) == [0, 500, 1000, 2000]
    assert table(hs.steps("savenote")) == [True, False]
    assert hs.steps("nonsense") is None


def test_respawn_range_is_its_own_setting(game):
    # Split off from the zone range (user 2026-12-09): the death screen's
    # station search has its own distance, last in the hset line.
    hs = game.require("hostset")
    assert hs.DEFAULTS["respawn"] == 300
    assert list(hs.KEYS.values())[-5] == "respawn"
    assert list(hs.steps("respawn").values()) == [150, 300, 500, 1000, 2000]
    death = (SCRIPTS / "death.lua").read_text(encoding="utf-8")
    assert 'get("respawn")' in death and 'get("zone")' not in death


def test_the_old_file_moves_into_state_json(game):
    (game.io / "vardinstallningar.txt").write_text("hints=0\nmax=6\nrespawn=1000\n", encoding="utf-8")
    _, hs = _hostset(game, 1)
    assert hs.get("hints") is False and hs.get("max") == 6 and hs.get("respawn") == 1000
    assert not (game.io / "vardinstallningar.txt").exists()
    assert game.state()["hostSettings"] == {"driftHints": False, "maxPlayers": 6, "respawnRangeMeters": 1000}


def test_bad_values_in_state_json_keep_the_default(game):
    game.write_state({"hostSettings": {"kickPingMs": 777, "kickSilenceSeconds": 60, "maxPlayers": 12,
                                       "driftHints": "x", "sharedSkills": False, "zoneRangeMeters": 500.5}})
    _, hs = _hostset(game, 1)
    assert hs.get("ping") == 0 and hs.get("silence") == 60 and hs.get("max") == 8
    assert hs.get("hints") is True and hs.get("skills") is False and hs.get("zone") == 300



def test_protect_boat_at_rest_is_a_host_setting_on_by_default(game):
    # User 2026-12-14: no knock damage and less rocking at anchor or moored,
    # on by default, last in the hset line, kept in state.json.
    net, hs = _hostset(game, 1)
    assert hs.DEFAULTS["boatsafe"] is True and hs.get("boatsafe") is True
    assert list(hs.KEYS.values())[-4] == "boatsafe"
    assert table(hs.steps("boatsafe")) == [True, False]
    assert table(game.eval('package.loaded.hostset.setMany({ boatsafe = false })')) == ["boatsafe"]
    assert hs.get("boatsafe") is False
    assert game.state()["hostSettings"]["protectBoatAtRest"] is False
    assert _hset_lines(game)[-1].split("|")[-4] == "0"


def test_the_first_test_builds_off_value_is_not_read(game):
    # That build saved "noBoatDamageAtRest": false for every host that changed
    # any setting; the user wants it on for them too.
    game.write_state({"hostSettings": {"noBoatDamageAtRest": False, "maxPlayers": 6}})
    _, hs = _hostset(game, 1)
    assert hs.get("boatsafe") is True and hs.get("max") == 6


def test_a_guest_takes_the_hosts_boat_setting_and_an_older_host_means_on(game):
    net, hs = _hostset(game, 2)
    fields = ["0", "1", "0", "0", "8", "1", "10", "1", "300", "5", "300"]
    game.write_in("1>hset|5|" + "|".join(fields + ["0"]) + "\n")
    for m in net.receive().values():
        hs.apply(m)
    assert hs.get("boatsafe") is False
    game.write_in("1>hset|6|" + "|".join(fields) + "\n")
    for m in net.receive().values():
        hs.apply(m)
    assert hs.get("boatsafe") is True


def test_respawn_at_players_is_a_host_setting_on_by_default(game):
    # User 2026-12-20: the host can turn the respawn at other players off, so
    # that only the boat and a backup station are left.
    net, hs = _hostset(game, 1)
    assert hs.DEFAULTS["friendspawn"] is True and hs.get("friendspawn") is True
    assert table(hs.steps("friendspawn")) == [True, False]
    assert table(game.eval('package.loaded.hostset.setMany({ friendspawn = false })')) == ["friendspawn"]
    assert hs.get("friendspawn") is False
    assert game.state()["hostSettings"]["respawnAtPlayers"] is False
    assert _hset_lines(game)[-1].split("|")[-3] == "0"
    assert "respawn at players off" in hs.describe()


def test_a_guest_takes_the_hosts_respawn_at_players_and_an_older_host_means_on(game):
    net, hs = _hostset(game, 2)
    fields = ["0", "1", "0", "0", "8", "1", "10", "1", "300", "5", "300", "1"]
    game.write_in("1>hset|5|" + "|".join(fields + ["0"]) + "\n")
    for m in net.receive().values():
        hs.apply(m)
    assert hs.get("friendspawn") is False
    game.write_in("1>hset|6|" + "|".join(fields) + "\n")
    for m in net.receive().values():
        hs.apply(m)
    assert hs.get("friendspawn") is True


def test_player_collision_is_a_host_setting_on_by_default(game):
    """User 2027-01-01: walking through each other only when the host wants it. Last in the hset line."""
    net, hs = _hostset(game, 1)
    assert hs.get("solid") is True and list(hs.KEYS.values())[-2] == "solid"
    assert table(game.eval('package.loaded.hostset.setMany({ solid = false })')) == ["solid"]
    assert game.state()["hostSettings"]["playersCollide"] is False
    assert _hset_lines(game)[-1].split("|")[-2] == "0"


def test_a_guest_takes_the_hosts_player_collision_and_an_older_host_means_on(game):
    net, hs = _hostset(game, 2)
    fields = ["0", "1", "0", "0", "8", "1", "10", "1", "300", "5", "300", "1", "1"]
    for n, more, want in ((5, ["0"], False), (6, [], True)):
        game.write_in("1>hset|%d|%s\n" % (n, "|".join(fields + more)))
        for m in net.receive().values():
            hs.apply(m)
        assert hs.get("solid") is want


def test_the_host_runs_the_boat_is_a_host_setting_on_by_default(game):
    """Off, the game of whoever steers runs the boat, as before. Last in the hset line."""
    net, hs = _hostset(game, 1)
    assert hs.get("hostboat") is True and list(hs.KEYS.values())[-1] == "hostboat"
    assert hs.cycle("hostboat") and hs.get("hostboat") is False
    assert game.state()["hostSettings"]["hostRunsBoat"] is False
    assert _hset_lines(game)[-1].split("|")[-1] == "0" and "runs the boat off" in hs.describe()


def test_a_guest_takes_who_runs_the_boat_and_an_older_host_means_the_default(game):
    net, hs = _hostset(game, 2)
    fields = ["0", "1", "0", "0", "8", "1", "10", "1", "300", "5", "300", "1", "1", "1"]
    for n, more, want in ((5, ["0"], False), (6, [], True)):
        game.write_in("1>hset|%d|%s\n" % (n, "|".join(fields + more)))
        for m in net.receive().values():
            hs.apply(m)
        assert hs.get("hostboat") is want
