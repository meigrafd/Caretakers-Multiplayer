"""A Steam invite that arrives inside a world (needle idea 16).

lobby.join refuses a join from inside a world; friends.lua keeps the invite
for two minutes, the title screen offers "Join <name>" and the pause menu
shows a row for it. Nothing ever joins by itself.
"""
from conftest import SCRIPTS
from test_lobby import _lobby

HOST = "76561190000000007"


def _setup(game, level="VoyageWorld2"):
    lobby, net = _lobby(game)
    game.run('later(0)')
    game.run('LEVEL = "%s"' % level)
    game.run('''
        FRIENDS = require("friends")
        FRIENDS.init(require("net"), testlog, require("lobby"), "main")
        package.loaded.menu = nil
        MENU = require("menu")
        MENU.init(require("lobby"), testlog, function() end, FRIENDS)
        T = require("text")
        function pump()
            for _, m in ipairs(require("net").receive()) do
                if not FRIENDS.handle(m) then require("lobby").handle(m) end
            end
            require("lobby").tick()
            FRIENDS.tick()
        end
    ''')
    return lobby, net


def _texts(game):
    game.run("LIST = MENU.entries()")
    return [game.eval("LIST[%d].text" % i) for i in range(1, int(game.eval("#LIST")) + 1)]


def _click(game, text):
    texts = _texts(game)
    i = texts.index(text) + 1
    game.run("LIST[%d].fn()" % i)


def _invite(game, host=HOST):
    game.write_in("steam|0|joinrequest|%s\n" % host)
    game.run("pump()")


def test_invite_in_a_world_is_kept_not_joined(game):
    lobby, _ = _setup(game)
    _invite(game)
    assert not lobby.isJoining() and lobby.role() is None
    assert game.eval("FRIENDS.invite().id") == HOST
    assert game.eval("FRIENDS.inviteLeft()") == 120


def test_invite_on_the_title_joins_at_once_as_before(game):
    lobby, _ = _setup(game, "Empty")
    _invite(game)
    assert lobby.isJoining()
    assert game.eval("FRIENDS.invite()") is None


def test_title_offers_join_and_never_joins_by_itself(game):
    lobby, _ = _setup(game)
    game.run('FRIENDS.entries["%s"] = { id = "%s", name = "Anna", state = "ok" }' % (HOST, HOST))
    _invite(game)
    game.run('LEVEL = "Empty"')
    for _ in range(5):
        game.run("later(5) pump()")
    assert not lobby.isJoining()
    join = game.eval('T("join_name", "Anna")')
    assert join in _texts(game)                 # main page, under Multiplayer
    game.run('MENU.entries()[1].fn()')          # Multiplayer: the mp page has it too
    assert join in _texts(game)
    _click(game, join)
    assert lobby.isJoining()
    assert game.eval("FRIENDS.invite()") is None
    assert join not in _texts(game)


def test_invite_runs_out_after_two_minutes(game):
    lobby, _ = _setup(game)
    _invite(game)
    game.run('LEVEL = "Empty"')
    game.run("later(119) pump()")
    assert game.eval('T("join_invite")') in _texts(game)
    game.run("later(1) pump()")
    assert game.eval("FRIENDS.invite()") is None
    assert game.eval('T("join_invite")') not in _texts(game)
    assert not lobby.isJoining()


def test_unknown_host_is_named_by_steam(game):
    _setup(game)
    _invite(game)
    # steam|<seq>|name|<id>: Steam is asked for the name of a host not in the list.
    asks = [l.split("|") for l in game.out_lines() if l.startswith("steam|")]
    assert any(a[2:] == ["name", HOST] for a in asks)
    game.run('LEVEL = "Empty"')
    assert game.eval('T("join_invite")') in _texts(game)
    game.write_in("steam|0|name|%s|Bo\n" % HOST)
    game.run("pump()")
    assert game.eval('T("join_name", "Bo")') in _texts(game)


def test_a_newer_invite_replaces_the_older_one(game):
    _setup(game)
    _invite(game)
    game.run("later(100)")
    _invite(game, "76561190000000008")
    assert game.eval("FRIENDS.invite().id") == "76561190000000008"
    assert game.eval("FRIENDS.inviteLeft()") == 120


def test_joining_that_host_another_way_forgets_the_invite(game):
    lobby, _ = _setup(game)
    _invite(game)
    game.run('require("lobby").onJoinedHost("%s")' % HOST)
    assert game.eval("FRIENDS.invite()") is None


def test_pause_menu_row_counts_down_and_says_when_over(game):
    _setup(game)
    game.run('FRIENDS.entries["%s"] = { id = "%s", name = "Anna", state = "ok" }' % (HOST, HOST))
    _invite(game)
    game.run('package.loaded.pausemenu = nil PM = require("pausemenu")')
    game.run('PM.init(testlog, function() end, require("lobby"))')
    assert game.eval('PM.labelOf("invite")') == game.eval('T("invite_held", "Anna", 2, 0)')
    game.run("later(75)")
    assert game.eval('PM.labelOf("invite")') == game.eval('T("invite_held", "Anna", 0, 45)')
    game.run("later(45)")
    assert game.eval('PM.labelOf("invite")') == game.eval('T("invite_over")')


def test_every_language_has_the_invite_texts():
    src = (SCRIPTS / "text.lua").read_text(encoding="utf-8")
    langs = src.count("joining = ")
    assert langs >= 13
    for key in ("invite_held = ", "invite_someone = ", "invite_over = ", "join_name = ", "join_invite = "):
        assert src.count(key) == langs, key


def test_wiring():
    friends = (SCRIPTS / "friends.lua").read_text(encoding="utf-8")
    assert "lobby.onJoinRequest = function(host) M.joinRequest(host) end" in friends
    pause = (SCRIPTS / "pausemenu.lua").read_text(encoding="utf-8")
    assert 'table.insert(actions, 1, "invite")' in pause
    # The row is a notice only: tick has no action for it.
    assert 'act == "invite"' not in pause
