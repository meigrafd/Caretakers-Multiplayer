"""bugreport.lua: coopnet's report|0|disabled and report|0|enabled switch the send button."""


def _br(game):
    game.require("net").init("main")
    game.run('''
        package.loaded.lobby = { role = function() return "guest" end, guestCount = function() return 0 end,
                                 players = {}, playerName = "x", VERSION = "0" }
        package.loaded.hostlost = { since = function() return 0 end }
    ''')
    return game.require("bugreport")


def test_enabled_after_disabled_turns_the_button_on(game):
    br = _br(game)
    assert br.canSend() and not br.disabled()
    assert br.handle(game.eval("{'report', 0, 'disabled'}"))
    assert br.disabled()
    # A guest that joined a host keeping reports (2026-12-17: it stayed off).
    assert br.handle(game.eval("{'report', 0, 'enabled'}"))
    assert not br.disabled()
    assert br.canSend()


def test_another_players_enabled_line_changes_nothing(game):
    br = _br(game)
    br.handle(game.eval("{'report', 0, 'disabled'}"))
    msg = game.eval("{'report', 0, 'enabled', from = 2}")
    assert br.handle(msg)
    assert br.disabled()
