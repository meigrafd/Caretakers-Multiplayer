"""seeds.lua: a loose human seed that kept the capsule's NoGrab tag can be
picked up again (user 2026-12-16)."""
import pytest

from test_props_watch import SETUP
from test_stack import TAGS

SEEDS = SETUP + TAGS + '''
seeds, native = require("seeds"), require("native")
seeds.reset()
native.liveOn = true
list, walks = {}, 0
native.all = function(cls) if cls ~= "BP_Item_HumanSeed_C" then return {} end walks = walks + 1 return list end
pod = { IsValid = function() return true end }
function seed(name)
    local a, r = actorWith(false, "NoWeldChain", "NoGrab", "Restored")
    a.parent, r.coll, r.sim = nil, 3, true
    a.GetAttachParentActor = function(s) return s.parent end
    a.GetFullName = function() return "BP_Item_HumanSeed_C /Game/L.L:" .. name end
    a.GetFName = function() return { ToString = function() return name end } end
    r.GetCollisionEnabled = function(s) return s.coll end
    r.IsSimulatingPhysics = function(s) return s.sim end
    list[#list + 1] = a
    return a
end
function tags(a) return table.concat(a.Tags, ",") end
'''


def test_a_loose_seed_loses_the_tag_at_the_second_look(game):
    game.run(SEEDS + 's = seed("A") seeds.sweep(0) first = tags(s) seeds.sweep(4) early = tags(s) seeds.sweep(5)')
    assert game.eval('first') == game.eval('early') == "NoWeldChain,NoGrab,Restored"
    assert game.eval('tags(s)') == "NoWeldChain,Restored"
    assert game.eval('walks') == 2


@pytest.mark.parametrize("held", ["s.parent = pod", "s.RootComponent.coll = 0", "s.RootComponent.sim = false"])
def test_a_seed_in_a_capsule_keeps_it(game, held):
    game.run(SEEDS + f's = seed("A") {held} for t = 0, 60, 5 do seeds.sweep(t) end')
    assert game.eval('hasTag(s, "NoGrab")') is True


def test_one_taken_in_between_two_looks_starts_over(game):
    game.run(SEEDS + '''
        s = seed("A")
        seeds.sweep(0) s.parent = pod seeds.sweep(5) s.parent = nil seeds.sweep(10)
        back = hasTag(s, "NoGrab")
        seeds.sweep(15)
    ''')
    assert game.eval('back') is True and game.eval('hasTag(s, "NoGrab")') is False


def test_a_dead_seed_does_not_stop_the_others(game):
    game.run(SEEDS + '''
        dead = seed("D") dead.IsValid = function() return false end
        bad = seed("B") bad.GetAttachParentActor = function() error("gone") end
        s = seed("A")
        seeds.sweep(0) seeds.sweep(5)
    ''')
    assert game.eval('hasTag(s, "NoGrab")') is False and game.eval('hasTag(dead, "NoGrab")') is True


def test_without_the_dll_the_walk_is_rarer(game):
    game.run(SEEDS + 'native.liveOn = false s = seed("A") for t = 0, 29 do seeds.sweep(t) end n = walks seeds.sweep(30)')
    assert game.eval('n') == 1 and game.eval('walks') == 2
    assert game.eval('hasTag(s, "NoGrab")') is False


def test_the_props_tick_looks_at_the_seeds_and_a_new_world_starts_over(game):
    game.run(SEEDS + '''
        s = seed("A")
        pcall(props.tick) looked = walks
        pcall(props.reset)
        seeds.sweep(0) again = walks
    ''')
    assert game.eval('looked') == 1 and game.eval('again') == 2
    assert game.eval('hasTag(s, "NoGrab")') is True


@pytest.mark.parametrize("welded,z,back", [(False, -34850307.4, True), (False, 80, False), (True, 300, False)])
def test_a_seed_that_fell_out_of_its_pod_is_put_back(game, welded, z, back):
    """Two seeds 241 km under their pods (user 2027-01-01)."""
    game.run(SEEDS + f"""
        StaticFindObject = function() return {{ IsPrimitiveWelded = function() return {str(welded).lower()} end }} end
        pod.GetFName = function() return {{ ToString = function() return "Pod" end }} end
        pod.GetClass = function() return {{ GetFName = function() return {{ ToString = function() return "BP_Module_Human_Pod_C" end }} end }} end
        s = seed("A") s.parent = pod s.RootComponent.RelativeLocation = {{ X = 0, Y = 0, Z = {z} }}
        function s.RootComponent:SetSimulatePhysics(on) self.sim = on end
        function s.RootComponent:K2_SetRelativeLocationAndRotation(l, r) PUT = l.Z .. " " .. r.Yaw end
        seeds.sweep(0)
    """)
    assert game.eval("PUT") == ("80 90" if back else None)
    assert game.eval("s.RootComponent.sim") is (not back)
    assert game.eval('hasTag(s, "NoGrab")') is True
