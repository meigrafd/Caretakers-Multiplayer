"""overview.lua: the pause menu's player overview (slot, name, round trip, link state, time in session)."""
from conftest import SCRIPTS


def _overview(game, slot, silence=0):
    net = game.require("net")
    net.init("main")
    game.write_in("steam|0|slot|%d|8\n" % slot)
    net.receive()
    game.require("latency")
    game.run('package.loaded.latency.init(package.loaded.net, function() end)')
    game.run('''
        SILENCE = %d
        FAKE_LOBBY = {
            players = {},
            nameOf = function(slot) local p = FAKE_LOBBY.players[slot] return p and p.name end,
        }
        OV = require("overview")
        OV.init(package.loaded.net, FAKE_LOBBY, function() return SILENCE end)
        package.loaded.latency.extra = OV.wire
    ''' % silence)
    return net, game.require("overview"), game.require("latency")


def _join(game, slot, name, epoch):
    # As lobby does: the record, then onPlayer (main.lua calls overview.saw).
    game.run('FAKE_LOBBY.players[%d] = { name = "%s", epoch = %d } OV.saw(%d, %d)' % (slot, name, epoch, slot, epoch))


def _receive(game, net, ov, lat, text):
    game.write_in(text)
    for m in net.receive().values():
        lat.apply(m)
        ov.apply(m)


def test_host_rows_show_slot_ping_state_and_time(game):
    _, ov, lat = _overview(game, 1)
    _join(game, 1, "Hanna", 0)
    _join(game, 2, "Anna", 1)
    assert ov.row(1) == "#1  Hanna (you)  ok  0 min"
    lat.pong(2, 45.0)
    game.clock += 61 * 60
    lat.pong(2, 45.0)
    assert ov.row(2) == "#2  Anna  45 ms  ok  1 h 01 min"
    # A player that came later starts at zero.
    _join(game, 3, "Bo", 2)
    game.clock += 1
    assert ov.row(3).endswith("ok  0 min")


def test_rows_are_rebuilt_at_most_once_a_second(game):
    _, ov, _ = _overview(game, 1)
    _join(game, 1, "Hanna", 0)
    _join(game, 2, "Anna", 1)
    first = ov.row(2)
    game.run('FAKE_LOBBY.players[2].name = "Annika"')
    game.clock += 0.5
    assert ov.row(2) == first
    game.clock += 0.6
    assert "Annika" in ov.row(2)


def test_host_marks_backed_up_and_lost_links_until_they_recover(game):
    _, ov, lat = _overview(game, 1)
    _join(game, 1, "Hanna", 0)
    _join(game, 2, "Anna", 1)
    _join(game, 3, "Bo", 2)
    lat.pong(2, 40.0)
    ov.linkLost("2", "congested")
    ov.linkLost(3, "session")
    assert ov.state(2) == "slow" and ov.state(3) == "lost" and ov.state(1) == "ok"
    game.clock += 1.1
    assert "backed up" in ov.row(2) and "link lost" in ov.row(3)
    # A round trip answered after the mark: the backlog drained.
    game.clock += 1
    lat.pong(2, 40.0)
    assert ov.state(2) == "ok"
    # No event says a link is well again: the mark runs out.
    game.clock += ov.MARK_SECONDS + 1
    assert ov.state(3) == "ok"
    # Nonsense from coopnet is ignored.
    ov.linkLost(None, "session")
    ov.linkLost(12, "session")


def test_host_keeps_backed_up_through_late_answers(game):
    _, ov, lat = _overview(game, 1)
    _join(game, 1, "Hanna", 0)
    _join(game, 2, "Anna", 1)
    lat.pong(2, 40.0)
    ov.linkLost(2, "congested")
    # A ping that waited in the backlog comes back late: not drained.
    game.clock += 1.5
    lat.pong(2, 4000.0)
    assert ov.state(2) == "slow"
    game.clock += 1
    lat.pong(2, 3000.0)
    assert ov.state(2) == "slow"
    # coopnet tells once per episode and drops at 30 s: the mark outlasts the
    # 25 s a backed-up link can stand after the report.
    game.clock += 22
    assert ov.state(2) == "slow"
    # A quick answer: the queue drained.
    lat.pong(2, 60.0)
    assert ov.state(2) == "ok"


def test_guest_own_row_follows_the_host_after_a_broken_session(game):
    _, ov, _ = _overview(game, 3)
    _join(game, 1, "Hanna", 0)
    _join(game, 3, "Bo", 2)
    # lobby counts it as silence (hostlost.linkLost) ...
    game.run("SILENCE = 10")
    ov.linkLost(1, "session")
    assert ov.state(3) == "lost" and ov.state(1) == "lost"
    # ... and the host's next line undoes that: both rows read ok again.
    game.clock += 1
    game.run("SILENCE = 0")
    assert ov.state(3) == "ok" and ov.state(1) == "ok"


def test_host_sends_its_view_with_the_round_trip_table(game):
    _, ov, lat = _overview(game, 1)
    _join(game, 1, "Hanna", 0)
    _join(game, 2, "Anna", 1)
    game.clock += 100
    _join(game, 3, "Bo", 2)
    ov.linkLost(3, "congested")
    game.clock += 20
    lat.pong(2, 30.0)
    lat.hostTick()
    line = [l for l in game.out_lines() if l.startswith("pings|")][-1]
    assert line.split("|")[2:5] == ["2=30", "3=s", "1=120,2=120,3=20"]


def test_guest_shows_the_hosts_view_and_its_own_link(game):
    net, ov, lat = _overview(game, 3)
    for slot, name, epoch in ((1, "Hanna", 0), (2, "Anna", 1), (3, "Bo", 2), (4, "Cid", 3)):
        _join(game, slot, name, epoch)
    _receive(game, net, ov, lat, "1>pings|7|2=45,3=120,4=300|4=l,2=s|1=3600,2=1800,3=60,4=5\n")
    game.clock += 5
    assert ov.state(4) == "lost" and ov.state(2) == "slow" and ov.state(3) == "ok"
    assert ov.row(1) == "#1  Hanna (host)  ok  1 h 00 min"
    assert ov.row(3) == "#3  Bo (you)  120 ms  ok  1 min"
    assert ov.row(4) == "#4  Cid  300 ms (laggy)  link lost  0 min"
    # Only the host's table counts.
    _receive(game, net, ov, lat, "2>pings|9|2=1|3=l|3=99999\n")
    assert ov.state(3) == "ok"
    # Its own link backed up (coopnet names the host's slot on a guest).
    ov.linkLost(1, "congested")
    assert ov.state(3) == "slow" and ov.state(1) == "ok"
    # The host silent: the link to it is lost, for the host's row and its own.
    game.run("SILENCE = 6")
    assert ov.state(1) == "lost" and ov.state(3) == "lost" and ov.state(2) == "slow"
    # The host's view goes stale: only what is known here stays.
    game.run("SILENCE = 0")
    game.clock += lat.STALE + 1
    assert ov.state(2) == "ok" and ov.state(4) == "ok"


def test_an_empty_view_clears_and_an_old_coopnet_line_is_read(game):
    net, ov, lat = _overview(game, 2)
    _join(game, 1, "Hanna", 0)
    _join(game, 2, "Anna", 1)
    _receive(game, net, ov, lat, "1>pings|7|2=45|2=s|1=600,2=300\n")
    assert ov.state(2) == "slow"
    _receive(game, net, ov, lat, "1>pings|8|2=45|-|-\n")
    assert ov.state(2) == "ok"
    # A table without the two fields (0.8 host) leaves the view empty.
    _receive(game, net, ov, lat, "1>pings|9|2=45\n")
    assert ov.state(2) == "ok" and ov.age(2) is not None


def test_a_new_player_in_a_slot_and_forget_and_reset(game):
    _, ov, _ = _overview(game, 1)
    _join(game, 1, "Hanna", 0)
    _join(game, 2, "Anna", 1)
    ov.saw(2, 1)
    game.clock += 600
    assert int(ov.age(2)) == 600
    ov.saw(2, 1)
    assert int(ov.age(2)) == 600
    ov.saw(2, 5)
    assert int(ov.age(2)) == 0
    ov.linkLost(2, "session")
    ov.forget(2)
    game.run("FAKE_LOBBY.players[2] = nil")
    assert ov.state(2) == "ok" and ov.age(2) is None
    ov.linkLost(3, "session")
    assert int(ov.age(1)) == 600
    ov.reset()
    # A new session: whoever is in the roster then starts at zero.
    assert ov.state(3) == "ok" and int(ov.age(1)) == 0


def test_every_language_has_the_overview_texts():
    src = (SCRIPTS / "text.lua").read_text(encoding="utf-8")
    langs = src.count("player_n = ")
    assert langs >= 13
    for key in ("player_slot", "link_ok", "link_slow", "link_lost", "in_session_m", "in_session_h"):
        assert src.count(key + " = ") == langs, key


def test_the_overview_is_wired():
    main = (SCRIPTS / "main.lua").read_text(encoding="utf-8")
    for s in ("overview.saw(id, epoch)", "overview.forget(id)", "overview.reset()", "overview.linkLost(slot, why)",
              "latency.extra = overview.wire", "overview.apply(msg)"):
        assert s in main, s
    lobby = (SCRIPTS / "lobby.lua").read_text(encoding="utf-8")
    assert "pcall(M.onLinkEvent, msg[4], msg[5])" in lobby
    win = (SCRIPTS / "mpwindow.lua").read_text(encoding="utf-8")
    assert "overview.state(slot)" in win and "overview.age(slot)" in win
