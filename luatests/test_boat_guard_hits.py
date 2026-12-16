"""boat.lua, the moored boat's damage guard: knocks (no cause, the quay, a
boat) are kept off, hits with another cause (a sea mine) are let through
(user 2026-12-13: a mine blew up at the moored boat and did no damage).

Only the pure parts are run: M.isKnock and M.guardStep. The hook itself needs
the game."""
import pytest

SETUP = '''
package.preload.UEHelpers = function() return {} end
function LoopInGameThreadWithDelay() end
net = { HOST = 1 }
boat = require("boat")
'''


@pytest.fixture
def b(game):
    game.run(SETUP)
    return game


@pytest.mark.parametrize("cls", [None, "", "BP_StaticWorldActor_C", "Landscape", "FastGeoSurrogateActor",
                                 "StaticMeshActor", "BP_Boat_Barge_C", "InstancedFoliageActor"])
def test_knocks(b, cls):
    arg = "nil" if cls is None else f'"{cls}"'
    assert b.eval(f"boat.isKnock({arg})") is True


@pytest.mark.parametrize("cls", ["BP_SeaMine_C", "BP_Shark_C", "BP_Projectile_Rocket_C"])
def test_real_hits(b, cls):
    assert b.eval(f'boat.isKnock("{cls}")') is False


def _step(b, keep, h, p):
    arg = "nil" if p is None else str(p)
    return tuple(b.eval(f"{{ boat.guardStep({keep}, {h}, {arg}) }}").values())


def test_knock_kept_off(b):
    assert _step(b, 10000, 9900, None)[0] == 10000


def test_mine_let_through(b):
    keep, left = _step(b, 10000, 8000, 2000)
    assert keep == 8000 and left == 0


def test_knock_on_top_of_a_mine_kept_off(b):
    keep, left = _step(b, 10000, 7900, 2000)
    assert keep == 8000 and left == 0


def test_rest_of_pass_kept(b):
    keep, left = _step(b, 10000, 9500, 2000)
    assert keep == 9500 and left == 1500


def test_repair_raises_keep(b):
    assert _step(b, 9000, 9500, None)[0] == 9500
