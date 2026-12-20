"""hostupdate.lua: a guest of another build is offered the host's copy of
CoopSync with the refusal. Runs lobby.lua as test_lobby.py does, with
hostupdate wired as main.lua wires it.

The lines between the two games are checked word for word: they are two
different builds, so their form may never change."""
from conftest import table
from test_lobby import _host_in_world, _lobby, _sent

INFO = "selfupd|0|can|1\nselfupd|0|info|0.3.36|hostbuild01|25165824\n"
HOST = "76561190000000001"
REFUSED = "1>refused|1|wire|0.5.9-mp8|0000000000000000|1|0.3.36|hostbuild01|25165824\n"


def _wire(game):
    game.run('''
        hostupdate = require("hostupdate")
        local lobby, net = require("lobby"), require("net")
        hostupdate.init(net, lobby, testlog)
        ASKED, RESTARTS = 0, 0
        hostupdate.onAsk = function() ASKED = ASKED + 1 end
        hostupdate.onRestart = function() RESTARTS = RESTARTS + 1 end
        lobby.onLeave = function() hostupdate.forget() end
        function pump()
            for _, m in ipairs(net.receive()) do
                if m.from and hostupdate.active() then hostupdate.handle(m)
                elseif not hostupdate.handle(m) then lobby.handle(m) end
            end
            hostupdate.tick()
            lobby.tick()
            lobby.afterNet(DRAINED ~= false)
        end
    ''')
    return game.require("hostupdate")


def _host(game, info=INFO):
    lobby, net = _host_in_world(game)
    upd = _wire(game)
    game.run("later(3) pump()")
    can, _, rest = info.partition("\n")
    game.write_in(can + "\n")
    game.run("pump() later(3) pump()")      # asks what it has to offer
    game.write_in(rest)
    game.run("pump() later(3) pump()")
    return lobby, upd


def _guest(game, can="1", refused=REFUSED):
    lobby, net = _lobby(game)
    upd = _wire(game)
    game.run("later(3) pump()")
    game.write_in("selfupd|0|can|%s\n" % can)
    game.run("pump() later(0)")
    lobby.join(HOST)
    game.write_in("steam|0|slot|2|8\n" + refused)
    game.run("pump()")
    return lobby, upd


def _fields(line):
    return line.split("|")[3:]


def test_the_refusal_carries_the_offer(game):
    lobby, upd = _host(game)
    assert _fields(_sent(game, "selfupd")[-1]) == [lobby.BUILD] and "|info|" in _sent(game, "selfupd")[-1]
    game.write_in("steam|0|peer|2|udp:1\n2>hello|1|%s||Anna|0000000000000000\n"
                  "steam|0|peer|3|udp:2\n3>hello|1|%s||Bo|%s|0123456789ab\n" % (lobby.VERSION, lobby.VERSION, lobby.WIRE_SIG))
    game.run("pump()")
    wire, build = _sent(game, "refused")
    offer = ["1", "0.3.36", "hostbuild01", "25165824"]
    assert wire.startswith("@2|refused|") and _fields(wire) == ["wire", lobby.VERSION, lobby.WIRE_SIG] + offer
    assert build.startswith("@3|refused|") and _fields(build)[0] == "build" and _fields(build)[3:] == offer
    assert lobby.nameOf(2) is None and _sent(game, "welcome") == []


def test_only_a_refused_guest_gets_the_copy(game):
    lobby, upd = _host(game)
    game.write_in("steam|0|peer|2|udp:1\n2>hello|1|%s||Anna|0000000000000000\n2>cupd|2|get|1\n4>cupd|2|get|1\n2>cupd|3|get|2\n" % lobby.VERSION)
    game.run("pump()")
    sends = [l for l in _sent(game, "selfupd") if "|send" in l]
    assert len(sends) == 1 and sends[0].startswith("@2|selfupd|") and sends[0].endswith("|send")
    game.write_in("selfupd|0|senderror|2|disk full\n")
    game.run("pump()")
    no = _sent(game, "cupd")
    assert len(no) == 1 and no[0].startswith("@2|cupd|") and no[0].split("|")[3:] == ["no", "disk full"]


def test_a_copy_that_cannot_be_offered_refuses_as_before(game):
    lobby, upd = _host(game, "selfupd|0|can|1\nselfupd|0|none|Scripts/main.lua was changed after the build\n")
    game.write_in("steam|0|peer|2|udp:1\n2>hello|1|%s||Anna|0000000000000000\n" % lobby.VERSION)
    game.run("pump()")
    assert _fields(_sent(game, "refused")[0]) == ["wire", lobby.VERSION, lobby.WIRE_SIG]


def test_the_guest_is_asked_and_the_session_stays(game):
    lobby, upd = _guest(game)
    assert upd.state() == "asking" and game.eval("ASKED") == 1
    assert lobby.role() == "guest" and lobby.isConnecting() and lobby.canCancel()
    lines = table(upd.lines())
    assert "0.3.36" in lines[0] and "24 MB" in lines[1]
    # Nothing is asked of the host, or of coopnet, before the yes.
    assert _sent(game, "cupd") == [] and not [l for l in _sent(game, "selfupd") if "want" in l]
    # It says no more hellos: each would be another refusal.
    n = len(_sent(game, "hello"))
    game.run("later(60) pump()")
    assert len(_sent(game, "hello")) == n and upd.state() == "asking"


def test_two_builds_of_one_release_are_told_apart(game):
    """"The host has 0.3.35, you have 0.3.35" (live test 2026-12-19)."""
    release = _lobby(game)[0].release()
    lobby, upd = _guest(game, refused=REFUSED.replace("0.3.36", release))
    first = table(upd.lines())[0]
    assert "%s (hostbu)" % release in first and "%s (%s)" % (release, lobby.BUILD[:6]) in first


def test_the_whole_way_at_the_guest(game):
    lobby, upd = _guest(game)
    assert upd.accept() is True
    assert _sent(game, "selfupd")[-1].split("|")[2:] == ["want", "hostbuild01"]
    assert _sent(game, "cupd") == []                       # coopnet first, or it drops the chunks
    game.write_in("selfupd|0|wanted\n")
    game.run("pump()")
    assert _sent(game, "cupd")[0].startswith("@1|cupd|") and _sent(game, "cupd")[0].split("|")[3:] == ["get", "1"]
    game.write_in("selfupd|0|progress|50|200\n")
    game.run("pump()")
    assert "25 %" in upd.summary()
    # What a host of another build says besides is not read.
    game.write_in("1>hostmove|9\n1>welcome|9|x||Vard|2|8|%s|%s\n" % (lobby.WIRE_SIG, lobby.BUILD))
    game.run("pump()")
    assert upd.state() == "loading"
    game.write_in("selfupd|0|received\nselfupd|0|ready|0.3.36\n")
    game.run("pump()")
    assert _sent(game, "selfupd")[-1].split("|")[2:] == ["install", HOST] and game.eval("RESTARTS") == 0
    game.write_in("selfupd|0|armed\n")
    game.run("pump()")
    assert game.eval("RESTARTS") == 1 and upd.state() == "restart"
    # Quitting leaves the session; the package is kept for the exchange.
    lobby.cancelJoin()
    assert not [l for l in _sent(game, "selfupd") if "cancel" in l]
    assert upd.state() == "restart"


def test_no_and_errors_end_the_join_with_a_reason(game):
    lobby, upd = _guest(game)
    upd.decline()
    assert lobby.role() is None and upd.state() == "idle" and "0.5.9-mp8" in lobby.status
    lobby.join(HOST)
    game.write_in("steam|0|slot|2|8\n" + REFUSED)
    game.run("pump()")
    upd.accept()
    game.write_in("selfupd|0|error|it needs another UE4SS, please use the installer\n")
    game.run("pump()")
    assert lobby.role() is None and upd.state() == "idle" and "please use the installer" in lobby.status


def test_a_yes_taken_back_asks_the_host_for_nothing(game):
    lobby, upd = _guest(game)
    upd.accept()
    assert lobby.canCancel()
    lobby.cancelJoin()                              # the menu's Cancel while it loads
    assert upd.state() == "idle" and lobby.role() is None
    game.write_in("selfupd|0|wanted\n")             # coopnet's answer was on its way
    game.run("pump()")
    assert not [l for l in _sent(game, "cupd") if "|get|" in l]


def test_a_coopnet_that_never_answers_is_asked_less_and_less(game):
    _lobby(game)
    _wire(game)
    for _ in range(300):
        game.clock += 1
        game.run("pump()")
    n = len([l for l in _sent(game, "selfupd") if l.endswith("|can")])
    assert 4 <= n <= 10


def test_the_host_goes_before_all_is_here(game):
    lobby, upd = _guest(game)
    upd.accept()
    game.write_in("steam|0|dropped\n")
    game.run("pump()")
    assert upd.state() == "idle" and lobby.role() is None and "host is gone" in lobby.status


def test_the_host_goes_when_all_is_here(game):
    lobby, upd = _guest(game)
    upd.accept()
    game.write_in("selfupd|0|received\nsteam|0|dropped\n")
    game.run("pump()")
    assert upd.state() == "checking"
    game.write_in("selfupd|0|ready|0.3.36\nselfupd|0|armed\n")
    game.run("pump()")
    assert game.eval("RESTARTS") == 1


def test_offers_that_are_none(game):
    old = REFUSED.split("|1|0.3.36")[0] + "\n"             # a host from before this
    for can, refused in (("1", old), ("0", REFUSED), ("1", REFUSED.replace("|1|0.3.36", "|2|0.3.36"))):
        lobby, upd = _guest(game, can, refused)
        assert upd.state() == "idle" and lobby.role() is None and "0.5.9-mp8" in lobby.status


def _note(game, tmp_path, text):
    _lobby(game)
    upd = _wire(game)
    p = tmp_path / "after_update.txt"
    p.write_text(text, encoding="utf-8")
    peer = upd.afterStart(str(p))
    assert not p.exists()                                   # read once
    return upd, peer


def _coopnet_start(game, age):
    """The mod loads while io has a sign of life `age` s old."""
    exe = game.io.parent.parent / "coopnet" / "coopnet.exe"
    exe.parent.mkdir(parents=True, exist_ok=True)
    exe.write_bytes(b"x")
    lobby, net = _lobby(game)
    game.run("STARTED = 0 os.execute = function(cmd) if cmd:find('--watchgame', 1, true) then STARTED = STARTED + 1 end return true end")
    (game.io / "coopnet.alive").write_text(str(int(game.eval("os.time()")) - age))
    lobby.startCoopnet()
    return lobby


def test_the_last_sign_of_life_of_the_coopnet_before_is_seen_through(game):
    """The game was started again 4 s after it closed for the update, took the
    old coopnet for running and had none (live test 2026-12-19)."""
    lobby = _coopnet_start(game, 6)
    assert game.eval("STARTED") == 0
    (game.io / "coopnet.alive").write_text(str(int(game.eval("os.time()")) - 18))
    game.clock += 5
    lobby.tick()
    assert game.eval("STARTED") == 0
    game.clock += 8
    lobby.tick()
    assert game.eval("STARTED") == 1
    game.clock += 60
    lobby.tick()
    assert game.eval("STARTED") == 1


def test_a_coopnet_that_goes_on_is_left_alone(game):
    lobby = _coopnet_start(game, 2)
    game.clock += 13
    (game.io / "coopnet.alive").write_text(str(int(game.eval("os.time()"))))
    lobby.tick()
    game.clock += 60
    lobby.tick()
    assert game.eval("STARTED") == 0


def test_back_to_the_same_host_after_the_restart(game, tmp_path):
    now = int(game.eval("os.time()"))
    assert _note(game, tmp_path, "ok|%d|%s|0.3.36\n" % (now, HOST))[1] == HOST
    upd, peer = _note(game, tmp_path, "failed|%d|lan:1.2.3.4:47020|in use\n" % now)
    assert peer == "lan:1.2.3.4:47020"
    assert _note(game, tmp_path, "ok|%d|%s|0.3.36\n" % (now - upd.REJOIN_WITHIN - 5, HOST))[1] is None
    assert _note(game, tmp_path, "rubbish\n")[1] is None
    assert upd.afterStart(str(tmp_path / "none.txt")) is None


def test_the_page_says_why_the_last_try_failed(game, tmp_path):
    lobby, net = _lobby(game)
    upd = _wire(game)
    p = tmp_path / "after_update.txt"
    p.write_text("failed|%d|%s|in use\n" % (int(game.eval("os.time()")), HOST), encoding="utf-8")
    upd.afterStart(str(p))
    game.write_in("selfupd|0|can|1\n")
    game.run("pump() later(0)")
    lobby.join(HOST)
    game.write_in("steam|0|slot|2|8\n" + REFUSED)
    game.run("pump()")
    assert "in use" in table(upd.lines())[-1]
