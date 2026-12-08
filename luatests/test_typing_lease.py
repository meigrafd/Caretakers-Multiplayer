"""The report page's lease on coopnet's key reader (pausemenu.lua, audit #11).

coopnet reads keys only for 3 s after the last typing|1, so the mod renews it
every second while the report page is open and says typing|..|0 once when it
closes. The report page itself needs widgets the bench has no stubs for, so
the test drives setTyping through its test entry.
"""
from test_lobby import _lobby


def _typing_lines(game):
    # typing|<line number>|<on>: only the value counts.
    return [line.rsplit("|", 1)[1] for line in game.out_lines() if line.startswith("typing|")]


def test_typing_is_renewed_every_second_and_ended_once(game):
    _lobby(game)
    game.run('PM = require("pausemenu")')
    game.clock = 100.0
    game.run("PM.setTyping(true)")
    assert _typing_lines(game) == ["1"]
    for t in (100.2, 100.5, 100.9):
        game.clock = t
        game.run("PM.setTyping(true)")
    assert _typing_lines(game) == ["1"]       # not every tick
    game.clock = 101.0
    game.run("PM.setTyping(true)")
    assert _typing_lines(game) == ["1", "1"]   # renewed after 1 s
    game.clock = 102.5
    game.run("PM.setTyping(true)")
    assert len(_typing_lines(game)) == 3
    for t in (102.6, 103.0, 110.0):
        game.clock = t
        game.run("PM.setTyping(false)")
    assert _typing_lines(game)[3:] == ["0"]   # exactly one end
