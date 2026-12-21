"""still.lua: a piece with joints (a dead robot) another player carries is
placed with physics off, and its body has to come along.

2026-12-21, report 20261221-233927: a guest set a robot down on the deck. The
host saw it there and could not take it apart: the game lets no body of such a
piece follow its picture (KinematicBonesUpdateType, SkipAllBones), and the
body lay 59 m away, where the guest had picked it up."""
import re
from pathlib import Path

import pytest

from conftest import table
from test_props_multi import _setup

SCRIPTS = Path(__file__).resolve().parents[1] / "mod" / "CoopSync" / "Scripts"

# The engine's rule for a skeletal mesh: a move takes the bodies along only
# with physics off and an update type other than SkipAllBones (1).
ROBOT = '''
function jointed(id, kind)
    local a, pc, root = crate(id)
    root.KinematicBonesUpdateType = kind
    root.phys, root.loc, root.body = true, { X = 0, Y = 0, Z = 0 }, { X = 0, Y = 0, Z = 0 }
    function root:SetSimulatePhysics(on) self.phys = on end
    function root:IsSimulatingPhysics() return self.phys end
    function root:K2_GetComponentLocation() return self.loc end
    function root:GetCenterOfMass() return self.body end
    function root:move(l)
        self.loc = { X = l.X, Y = l.Y, Z = l.Z }
        if self.phys or self.KinematicBonesUpdateType == 1 then return end
        self.body = { X = l.X, Y = l.Y, Z = l.Z }
    end
    function root:K2_SetWorldLocationAndRotation(l) self:move(l) end
    function root:K2_SetWorldLocation(l) self:move(l) end
    return a, pc, root
end
package.loaded.boat.moveActor = function(a, loc) a.RootComponent:move(loc) end
'''


def _robot(game, id_, kind=1):
    _setup(game, me=1, host=True, others=(2, 3))
    game.run(ROBOT)
    game.run("A, PC, ROOT = jointed(%d, %s) A.RootComponent = ROOT" % (id_, kind))


def _body(game):
    return tuple(game.eval("ROOT.body." + c) for c in "XYZ")


def test_the_body_comes_along_while_carried(game):
    _robot(game, -800)
    game.run("pose(-800, 2, true)")
    assert _body(game) == (10, 20, 30)


def test_the_body_lies_where_the_robot_is_seen_after_the_rest(game):
    _robot(game, -801)
    game.run('pose(-801, 2, true) word("rest", -801, 2)')
    assert game.eval("ROOT.phys") is True
    assert tuple(game.eval("ROOT.loc." + c) for c in "XYZ") == (10, 20, 30)
    assert _body(game) == (10, 20, 30)


def test_a_body_left_behind_before_is_fetched_with_the_next_carry(game):
    _robot(game, -802)
    game.run("ROOT.loc = { X = 500, Y = 0, Z = 0 } pose(-802, 2, true)")
    assert _body(game) == (10, 20, 30)


def test_the_rest_line_says_how_far_the_body_is(game):
    _robot(game, -803)
    game.run('''local LOG = require("log") seen = {} LOG.debugOn = true
        LOG.sink = function(_, fmt, ...) seen[#seen + 1] = string.format(fmt, ...) end
        pose(-803, 2, true) word("rest", -803, 2)''')
    lines = [l for l in table(game.eval("seen")) if "rests with the owner" in l]
    assert len(lines) == 1 and lines[0].endswith("its body 0 cm from it")


# The module alone ---------------------------------------------------------

@pytest.mark.parametrize("before, after", [("1", 0), ("0", 0), ("2", 2)])
def test_only_skip_all_bones_is_changed(game, before, after):
    game.run('''r = { KinematicBonesUpdateType = %s, phys = true }
        function r:SetSimulatePhysics(on) self.phys, self.kindThen = on, self.KinematicBonesUpdateType end
        require("still").off(r)''' % before)
    assert game.eval("r.KinematicBonesUpdateType") == after
    assert game.eval("r.phys") is False
    assert game.eval("r.kindThen") == after         # set before physics goes off


def test_a_plain_mesh_gets_nothing_written(game):
    # UE4SS answers a property a component does not have with an object.
    game.run('''wrote = 0
        r = setmetatable({ SetSimulatePhysics = function(self, on) off = on == false end },
            { __index = function() return {} end, __newindex = function() wrote = wrote + 1 end })
        require("still").off(r) far = require("still").apart(r)''')
    assert game.eval("off") is True and game.eval("wrote") == 0
    assert game.eval("far") is None


@pytest.mark.parametrize("name", ["props.lua", "drops.lua"])
def test_loose_pieces_lose_their_physics_through_still_only(name):
    """Every place that turns the physics of a loose piece off; the one left is
    the boat's own hull (props.weldInto)."""
    raw = re.findall(r"(\w+(?:\.\w+)*):SetSimulatePhysics\(false\)", (SCRIPTS / name).read_text(encoding="utf-8"))
    assert raw == (["parent"] if name == "props.lua" else [])
