"""friends.lua: "Refresh" on the Friends page asks everyone again at once (user 2026-12-11)."""
from test_invite import _setup
from test_lobby import _sent

A = "76561190000000001"
B = "76561190000000002"


def _ready(game):
    _setup(game)
    game.run('''
        FRIENDS.entries["%s"] = { id = "%s", name = "Anna", state = "ok" }
        FRIENDS.setActive(true)
        FRIENDS.probeSteam()
        pump()
    ''' % (A, A))


def test_refresh_asks_at_once_and_only_once_while_waiting(game):
    _ready(game)
    before = len(_sent(game, "steam"))
    game.run("later(1) pump()")
    assert not any("modfriends" in l or "|ask|" in l for l in _sent(game, "steam")[before:])
    assert game.eval("FRIENDS.refresh()") is True
    game.run("pump()")
    out = _sent(game, "steam")[before:]
    assert any("modfriends" in l for l in out), out
    assert any("|ask|" + A in l for l in out), out
    assert any("|approved|" + A in l for l in out), out
    assert game.eval("FRIENDS.refresh()") is False
    game.run("later(5)")
    assert game.eval("FRIENDS.refresh()") is True


def test_steam_friends_who_do_not_answer_go_after_the_refresh(game):
    _ready(game)
    for fid in (A + "9", B):
        game.write_in("steam|0|sfriend|%s|N%s\nsteam|0|modfriend|%s|v\n" % (fid, fid[-1], fid))
    game.run("pump()")
    assert game.eval("#FRIENDS.steamWithMod()") == 2
    game.run("later(2) FRIENDS.refresh()")
    game.write_in("steam|0|modfriend|%s|v\n" % B)
    game.run("pump()")
    assert game.eval("#FRIENDS.steamWithMod()") == 2     # answers still coming
    game.run("later(5)")
    assert game.eval("#FRIENDS.steamWithMod()") == 1
    assert game.eval("FRIENDS.steamWithMod()[1].id") == B


def test_online_count(game):
    _ready(game)
    assert game.eval("FRIENDS.onlineCount()") == 0
    game.write_in("steam|0|friendstate|%s|menu||v\n" % A)
    game.run("pump()")
    assert game.eval("FRIENDS.onlineCount()") == 1
