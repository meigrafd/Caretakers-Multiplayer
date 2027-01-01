"""liftload.lua: loose things on an elevator ride fixed to its floor (four human pods
hopped and fell over for a guest, user 2027-01-01)."""
import pytest

SETUP = '''
FName = function(s) return s end
BUSY = {}
package.loaded.props = { boxBusy = function(c) return BUSY[c] == true end }
package.loaded.still = { off = function(c) c.sim = false end }
STACK = require("stack")
STACK.touching = function(c) return c.under end
native = require("native")
ALL = {}
native.all = function() return ALL end
N = 0
function comp(owner, x, z)
    N = N + 1
    local addr = N
    local c = { sim = true, RelativeLocation = { X = x, Y = 0, Z = z } }
    function c:IsValid() return true end
    function c:GetAddress() return addr end
    function c:GetOwner() return owner end
    function c:GetAttachParent() return self.parent end
    function c:IsSimulatingPhysics() return self.sim end
    function c:SetSimulatePhysics(v) self.sim = v end
    function c:K2_AttachToComponent(p) self.parent = p end
    function c:K2_DetachFromComponent() self.parent = nil end
    function c:K2_GetComponentLocation() return self.RelativeLocation end
    return c
end
function actor(x, z)
    N = N + 1
    local addr = N
    local a = {}
    function a:IsValid() return true end
    function a:GetAddress() return addr end
    function a:GetFName() return { ToString = function() return "A" .. addr end } end
    a.RootComponent = comp(a, x, z)
    return a
end
function piece(x, z, on)
    local a = actor(x, z)
    a.RootComponent.under = on and on.RootComponent
    ALL[#ALL + 1] = comp(a, 0, 0)
    return a.RootComponent
end
LIFT = actor(0, 0)
FLOOR = LIFT.RootComponent
load = require("liftload")
'''


@pytest.fixture
def g(game):
    game.run(SETUP)
    return game


def test_what_stands_on_it_rides_and_is_loose_again_after(g):
    g.run('''upper = piece(100, 200) lower = piece(100, 100, LIFT) upper.under = lower
        load.start("L", LIFT, FLOOR)''')
    for c in ("lower", "upper"):
        assert g.eval(f"{c}.parent == FLOOR and not {c}.sim and load.rides({c})") is True
    g.run('load.stop("L")')
    for c in ("lower", "upper"):
        assert g.eval(f"{c}.parent == nil and {c}.sim and not load.rides({c})") is True


@pytest.mark.parametrize("spoil", ["p.under = nil", "p.RelativeLocation.X = 3000", "p.parent = comp(LIFT, 0, 0)",
                                   "p.sim = false", "BUSY[p] = true"])
def test_others_are_left_alone(g, spoil):
    g.run(f'p = piece(100, 100, LIFT) {spoil} was = p.parent load.start("L", LIFT, FLOOR)')
    assert g.eval("p.parent == was and not load.rides(p)") is True


def test_one_taken_on_the_way_stays_the_takers(g):
    g.run('''p = piece(1, 1, LIFT) q = piece(1, 1, LIFT) load.start("L", LIFT, FLOOR)
        BOAT = comp(actor(0, 0), 0, 0) p.parent = BOAT q.parent = nil BUSY[q] = true load.stop("L")''')
    assert g.eval("p.parent == BOAT and not p.sim and not q.sim") is True


def test_an_elevator_unloaded_on_the_way_leaves_nothing_hanging(g):
    g.run('p = piece(1, 1, LIFT) load.start("L", LIFT, FLOOR) p.parent = nil load.stop("L")')
    assert g.eval("p.sim") is True


def test_the_ride_calls_it(game):
    import test_lifts
    test_lifts._setup(game)
    game.run('''CALLS = {} local c = require("liftload")
        c.start = function(path, a, floor) CALLS[#CALLS + 1] = "start " .. floor end
        c.stop = function() CALLS[#CALLS + 1] = "stop" end
        addLift("A", 0).Platform = "floor" load("A")''')
    test_lifts._run(game, 0.5)
    test_lifts._ride(game, "A", 400)
    test_lifts._run(game, 1)
    assert list(game.eval("CALLS").values()) == ["start floor", "stop"]
