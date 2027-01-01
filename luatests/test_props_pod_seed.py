"""A human pod with its seed, carried by another player and set down (user
2027-01-01): at the host two pods were empty, their seeds fell for themselves; on a
back the seed stood in the air; at the guest one pod had no collision left."""
import pytest

import test_props_moved_module as moved
from test_props_multi import _setup

# The engine's rules the pod met: a body is made anew when its collision goes on or off,
# or is set while the actor's is off. What was welded in is loose then, and falls if it
# has physics of its own.
POD = '''
function pod(id)
    local a, pc, root = crate(id)
    SEED = { Tags = {}, hidden = false }
    local s = { phys = true, welded = true }
    SEED.RootComponent = s
    function SEED:IsValid() return true end
    function SEED:ActorHasTag() return true end
    function SEED:SetActorHiddenInGame(h) self.hidden = h end
    function s:IsValid() return true end
    function s:SetSimulatePhysics(on) self.phys = on end
    a.on, root.coll = true, 3
    function a:GetAttachedActors(list) list[#list + 1] = SEED end
    function a:SetActorEnableCollision(on) self.on = on end
    function a:GetActorEnableCollision() return self.on end
    function root:SetCollisionEnabled(n)
        if (a.on and self.coll or 0) ~= n and (not a.on or (self.coll == 3) ~= (n == 3)) then s.welded = false end
        self.coll = n
    end
    return a, pc, root
end
function falls() return SEED.RootComponent.phys and not SEED.RootComponent.welded end
'''


def _pod(game, host):
    _setup(game, me=1 if host else 2, host=host, others=(2, 3) if host else (1, 3))
    game.run(POD + "A, PC, ROOT = pod(-700)")


@pytest.mark.parametrize("host", [True, False])
def test_the_seed_does_not_fall_when_the_carrier_lets_go(game, host):
    _pod(game, host)
    other = 2 if host else 1
    game.run(f'pose(-700, {other}, true) clock = clock + 0.05 props.takeOver("-700", {"true" if host else "false"})')
    assert game.eval("falls()") is False
    assert game.eval("SEED.RootComponent.welded") is True       # the body was not even made anew
    assert game.eval("A.on") is True


def test_query_only_loses_the_weld_and_the_seed_still_stays(game):
    _pod(game, False)
    game.run('pose(-700, 1, true) A.on = true ROOT:SetCollisionEnabled(1)')
    assert game.eval("SEED.RootComponent.welded") is False
    assert game.eval("falls()") is False


def test_on_a_back_the_seed_is_hidden_with_its_pod(game):
    _pod(game, False)
    game.run('word("onback", -700, 1)')
    assert game.eval("A.hidden") is True and game.eval("SEED.hidden") is True
    game.run('pose(-700, 1, true)')
    assert game.eval("A.hidden") is False and game.eval("SEED.hidden") is False


@pytest.mark.parametrize("frozen", [True, False])
def test_a_pod_let_go_on_the_boat_gets_its_collision_back(game, frozen):
    """Frozen here until the other game answers; the game here had fastened it already."""
    game.run(moved.SETUP + moved.LOST + moved.PARTS)
    game.run('''
        c = chip(8) c.builtIn, c.on = false, true
        function c:SetActorEnableCollision(on) self.on = on end
        function c:GetActorEnableCollision() return self.on end
        function c.RootComponent:K2_GetComponentLocation() return { X = 1001, Y = 1002, Z = 1003 } end
        FindObjects = function(_, cls) return cls == 'VoyagePersistentActorComponent' and { c.pc, boatActor:GetComponentByClass() } or {} end
        props.indexStep()''')
    if frozen:
        game.run('pcall(props.handle, { "prop", "1", "8", "10", "20", "30", "0", "0", "0", "", "", "1", from = 2 })')
    game.run('c.RootComponent.parent, c.on = hull, false')
    game.run('props.handle({ "weld", "1", "8", "900", "VehicleMesh", "1", "2", "3", "0", "0", "0", from = 2 })')
    # One nobody held here is not the mod's to change.
    assert game.eval("c.on") is frozen
