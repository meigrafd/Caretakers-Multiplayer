"""latency.lua: round trip per player, measured by the host and sent to everyone (needle idea 3)."""
import pathlib

from conftest import SCRIPTS


def _latency(game, slot):
    net = game.require("net")
    net.init("main")
    game.write_in("steam|0|slot|%d|8\n" % slot)
    net.receive()
    lat = game.require("latency")
    game.run("LAT_LOG = {}")
    game.run('package.loaded.latency.init(package.loaded.net, '
             'function(fmt, ...) LAT_LOG[#LAT_LOG + 1] = string.format(fmt, ...) end)')
    # The per-slot "echo" line is a measurement every 10 s: debug output
    # (log.lua), collected here with debug on.
    game.run('local dbg = require("log") dbg.debugOn = true '
             'dbg.sink = function(_, fmt, ...) LAT_LOG[#LAT_LOG + 1] = string.format(fmt, ...) end')
    return net, lat


def _log(game):
    return list(game.eval("LAT_LOG").values())


def _pings(game):
    return [l for l in game.out_lines() if l.startswith("pings|")]


def test_host_keeps_a_smoothed_value_per_guest(game):
    _, lat = _latency(game, 1)
    lat.pong(2, 40.0)
    lat.pong(3, 200.0)
    assert lat.of(2) == 40 and lat.of(3) == 200
    lat.pong(2, 140.0)
    # 40 + 0.3 * (140 - 40)
    assert lat.of(2) == 70
    assert lat.of(3) == 200
    assert lat.line() == "2=70,3=200"
    # The host has no value of its own; unknown slots have none.
    assert lat.of(1) is None and lat.of(4) is None


def test_outliers_and_bad_senders_are_dropped(game):
    _, lat = _latency(game, 1)
    lat.pong(2, 50.0)
    lat.pong(2, 7000.0)     # a stall or a stamp of the world before
    lat.pong(2, -3.0)       # realTime started over with a new world
    assert lat.of(2) == 50
    lat.pong(1, 10.0)       # the host's own slot
    lat.pong(9, 10.0)
    lat.pong(None, 10.0)
    assert lat.line() == "2=50"


def test_host_sends_table_every_two_seconds_and_logs_per_slot(game):
    _, lat = _latency(game, 1)
    lat.hostTick()
    assert _pings(game) == ["pings|1|-|-|-|0"]
    lat.pong(2, 30.0)
    lat.pong(5, 300.0)
    game.clock += 1
    lat.hostTick()
    assert len(_pings(game)) == 1
    game.clock += 1
    lat.hostTick()
    assert _pings(game)[-1].split("|")[2] == "2=30,5=300"
    assert _log(game) == []
    game.clock += 8
    lat.hostTick()
    log = _log(game)
    assert len(log) == 1
    assert log[0].startswith("echo: ") and "2: 30 ms (max 30, 1 replies)" in log[0] and "5: 300 ms" in log[0]
    # Nothing new answered: no line next time.
    game.clock += 10
    lat.hostTick()
    assert len(_log(game)) == 1


def test_stale_value_is_not_shown(game):
    _, lat = _latency(game, 1)
    lat.pong(2, 30.0)
    game.clock += lat.STALE + 1
    assert lat.of(2) is None
    assert lat.line() == "-"
    assert lat.describe() is None


def test_guest_takes_the_hosts_table_whole(game):
    net, lat = _latency(game, 3)
    game.write_in("1>pings|7|2=45,3=120,4=300\n")
    for m in net.receive().values():
        lat.apply(m)
    assert lat.of(2) == 45 and lat.of(3) == 120 and lat.of(4) == 300
    assert lat.describe() == "2:45,3:120,4:300ms"
    # The next table replaces it: slot 4 left.
    game.write_in("1>pings|8|2=50,3=110\n")
    for m in net.receive().values():
        lat.apply(m)
    assert lat.of(4) is None and lat.of(2) == 50
    # Only the host's table counts.
    game.write_in("2>pings|9|2=1,3=1\n")
    for m in net.receive().values():
        lat.apply(m)
    assert lat.of(2) == 50
    # The host stopped sending (left the world): gone after STALE.
    game.clock += lat.STALE + 1
    assert lat.of(2) is None


def test_empty_table_clears(game):
    net, lat = _latency(game, 2)
    game.write_in("1>pings|7|2=45\n1>pings|8|-\n")
    for m in net.receive().values():
        lat.apply(m)
    assert lat.of(2) is None and lat.describe() is None


def test_forget_and_reset(game):
    _, lat = _latency(game, 1)
    lat.pong(2, 30.0)
    lat.pong(3, 30.0)
    lat.forget(2)
    assert lat.of(2) is None and lat.of(3) == 30
    lat.reset()
    assert lat.of(3) is None


def test_label_marks_lagging_players(game):
    _, lat = _latency(game, 1)
    assert lat.label("Anna", 2) == "Anna"
    lat.pong(2, 45.0)
    lat.pong(3, lat.WARN_MS + 10.0)
    assert lat.label("Anna", 2) == "Anna  45 ms"
    assert lat.label("Bo", 3) == "Bo  %d ms (laggy)" % (lat.WARN_MS + 10)


def test_pings_pass_the_quiet_mode(game):
    net, lat = _latency(game, 1)
    net.quietUntil = game.clock + 100
    lat.hostTick()
    assert _pings(game) == ["pings|1|-|-|-|0"]


def test_every_language_has_the_ping_texts():
    src = (SCRIPTS / "text.lua").read_text(encoding="utf-8")
    langs = src.count("player_n = ")
    assert langs >= 13
    assert src.count("player_ping = ") == langs and src.count("player_lag = ") == langs


def test_main_wires_the_table():
    src = (SCRIPTS / "main.lua").read_text(encoding="utf-8")
    # Counted by the crash crumbs, handled before the role check, fed by pongs.
    inbox = (SCRIPTS / "inbox.lua").read_text(encoding="utf-8")
    counted = next(l for l in inbox.splitlines() if l.startswith("local COUNTED"))
    assert "pings = true" in counted
    assert 'if msg[1] == "pings" then latency.apply(msg) overview.apply(msg) return end' in src
    assert "latency.pong(msg.from" in src and "latency.forget(id)" in src and "latency.reset()" in src
    assert pathlib.Path(SCRIPTS / "latency.lua").exists()


def test_joining_list_signature_ignores_the_round_trip(game):
    # A guest joining from the title screen gets the host's table every 2 s
    # and the values move with nearly every one: the menu must not build all
    # its buttons again for that, only write the changed rows.
    _, lat = _latency(game, 2)
    game.run('package.preload.UEHelpers = function() return {} end')
    game.run('''
        FAKE_LOBBY = {
            MAX_PLAYERS = 8,
            players = { [1] = true, [2] = true, [3] = true },
            isConnecting = function() return true end,
            statusText = function() return "" end,
            canCancel = function() return true end,
            playerCount = function() return 3 end,
            nameOf = function(slot) return ({ "Host", "Anna", "Bo" })[slot] end,
        }
        package.loaded.menu = nil
        MENU = require("menu")
        MENU.init(FAKE_LOBBY, function() end, function() end, { setActive = function() end })
    ''')

    def page(table_line):
        game.run('package.loaded.latency.apply({ "pings", "1", "%s", from = 1 })' % table_line)
        game.run("LIST = MENU.entries()")
        texts = [game.eval("LIST[%d].text" % i) for i in range(1, int(game.eval("#LIST")) + 1)]
        return game.eval("MENU.signature(LIST)"), texts

    sig1, texts1 = page("2=45,3=120")
    sig2, texts2 = page("2=47,3=131")
    assert any("45 ms" in t for t in texts1) and any("131 ms" in t for t in texts2)
    assert texts1 != texts2
    assert sig1 == sig2
    # A change of the roster still redraws.
    game.run("FAKE_LOBBY.players[4] = true")
    sig3, _ = page("2=47,3=131")
    assert sig3 != sig2
