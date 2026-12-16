"""build.lua, who asks for a blueprint's materials (M.mayAsk): only a player
at the blueprint (ASK_RANGE) with no other player nearer. The host asked for
blueprints from the save while only a guest stood there, and that guest's
materials ended up in the host's backpack (user 2026-12-13)."""
import pytest

SETUP = '''
package.preload.UEHelpers = function() return {} end
function LoopInGameThreadWithDelay() end
net = { HOST = 1 }
build = require("build")
'''


@pytest.fixture
def b(game):
    game.run(SETUP)
    return game


@pytest.mark.parametrize("mine, theirs, ok", [
    (200, [], True),
    (200, [800], True),
    (200, [150], False),       # the other one is nearer: that one builds
    (1200, [300], False),      # the host far away, the guest at the blueprint
    (600, [], False),          # beyond ASK_RANGE
    (300, [300], True),        # as near: asks (the giver rule picks one)
])
def test_may_ask(b, mine, theirs, ok):
    lst = "{" + ",".join(str(d) for d in theirs) + "}"
    assert b.eval(f"build.mayAsk({mine}, {lst})") is ok


def test_no_position(b):
    assert b.eval("build.mayAsk(nil, {})") is False
