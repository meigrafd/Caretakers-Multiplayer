"""peers.lua: the game's character has a second capsule with physics of its
own (CollisionCylinderPhysical). On a puppet, which the mod places, it stayed
behind and drifted: the host stood before something unseen with a pawn's
collision that offered a player's actions, metres from any player
(2026-12-19). A puppet's is stopped when the puppet is made."""
import re
from pathlib import Path

from test_peers_frame import _setup

SRC = (Path(__file__).resolve().parent.parent / "mod" / "CoopSync" / "Scripts" / "peers.lua").read_text(encoding="utf-8")


def test_the_second_capsule_loses_its_physics_and_its_collision(game):
    _setup(game)
    game.run('''did = {}
a = { CollisionCylinderPhysical = { SetSimulatePhysics = function(_, v) did[#did + 1] = "physics " .. tostring(v) end,
    SetCollisionEnabled = function(_, v) did[#did + 1] = "collision " .. tostring(v) end } }
ok = peers.quietCylinder(a)''')
    assert list(game.eval('did').values()) == ["physics false", "collision 0"]
    assert game.eval('ok') is True


def test_a_character_without_that_capsule_is_no_error(game):
    _setup(game)
    assert game.eval('(peers.quietCylinder({}))') is False


def test_every_puppet_made_goes_through_it():
    spawn = SRC[SRC.index("function PP.spawn(p)"):SRC.index("function PP.dropHelper(p)")]
    assert re.search(r"^\s*PP\.quietCylinder\(a\)\s*$", spawn, re.M)
