"""cdoors.lua: the swinging doors of the large containers."""
import pytest

SETUP = '''
ids = 100
FName = function(s) return s end
local function obj(full, name)
    ids = ids + 1
    local o = { id = ids, full = full, name = name, valid = true }
    function o:IsValid() return self.valid end
    function o:GetAddress() return self.id end
    function o:GetFullName() return self.full end
    function o:GetFName() return { ToString = function() return self.name end } end
    return o
end
local function comp(name, x, y, z, yaw, owner)
    local c = obj("StaticMeshComponent " .. owner.path .. "." .. name, name)
    c.l, c.r = { X = x, Y = y, Z = z }, { Pitch = 0, Yaw = yaw, Roll = 0 }
    function c:K2_GetComponentLocation() return { X = self.l.X, Y = self.l.Y, Z = self.l.Z } end
    function c:K2_GetComponentRotation() READS = READS + 1 return { Pitch = self.r.Pitch, Yaw = self.r.Yaw, Roll = self.r.Roll } end
    function c:K2_SetWorldLocationAndRotation(l, r) self.l, self.r, self.sets = l, r, (self.sets or 0) + 1 end
    function c:SetPhysicsLinearVelocity() end
    function c:SetPhysicsAngularVelocityInDegrees() end
    function c:IsSimulatingPhysics() return self.sim == true end
    function c:GetOwner() return owner end
    return c
end
HINGES, VER, READS = {}, 1, 0
-- A container at x with two leaves (numbers as given: they differ per game).
function container(name, x, n1, n2, yaw, cls)
    local b = obj(nil, name)
    yaw = yaw or 0
    b.path = "/Game/M.M:PersistentLevel." .. name
    b.full = (cls or "BP_Inventory_Container_Large_C") .. " " .. b.path
    b.x = x
    function b:K2_GetActorLocation() return { X = self.x, Y = 0, Z = 0 } end
    local c, s = math.cos(math.rad(yaw)), math.sin(math.rad(yaw))
    local function at(lx, ly) return x + lx * c - ly * s, lx * s + ly * c end
    local x1, y1 = at(117, 295)
    local x2, y2 = at(-117, 295)
    b.RootComponent = comp("Body", x, 0, 0, yaw, b)
    b.h1, b.h2 = comp("Hinge", x1, y1, 150, yaw, b), comp("Hinge1", x2, y2, 150, yaw, b)
    b.l1, b.l2 = comp("StaticMeshComponent_" .. n1, x1, y1, 150, yaw, b), comp("StaticMeshComponent_" .. n2, x2, y2, 150, yaw, b)
    b.l1.sim, b.l2.sim = true, true
    b.comps = { b.l2, b.RootComponent, b.h1, b.l1, b.h2 }
    function b:K2_GetComponentsByClass() return self.comps end
    HINGES[#HINGES + 1] = b.h1 HINGES[#HINGES + 1] = b.h2 VER = VER + 1
    return b
end
function StaticFindObject() return {} end
package.loaded.native = { liveOn = true, LIVE_BANNED = 0x30, known = function() return true end,
    set = function() return false end,
    all = function() local t = {} for i, h in ipairs(HINGES) do t[i] = h end return t, VER end }
ME = { X = 0, Y = 400, Z = 0 }
PAWN = { IsValid = function() return true end, K2_GetActorLocation = function() return ME end }
PC = { IsValid = function() return true end, Pawn = PAWN }
sent = {}
NET = { me = 1, send = function(...) sent[#sent + 1] = table.concat({ ... }, ">") end }
cd = require("cdoors")
cd.init(NET, function() end, function() return PC end)
function msg(key, v, from) return cd.handle({ "cdoor", "1", key, v, from = from or 2 }) end
P = "/Game/M.M:PersistentLevel."
'''


@pytest.fixture
def g(game):
    game.run(SETUP)

    def run(s=1.0):
        for _ in range(int(round(s / 0.05))):
            game.clock += 0.05
            game.run("cd.tick()")
    game.ticks = run
    return game


def _sent(g):
    return list(g.eval("sent").values())


def test_nothing_is_said_about_closed_doors(g):
    g.run('b = container("C1", 0, 7, 8)')
    g.ticks(3)
    assert _sent(g) == []


def test_a_door_opened_here_is_sent_under_its_hinge(g):
    g.run('b = container("C1", 0, 7, 8)')
    g.ticks(1)
    for yaw in range(5, 91, 5):
        g.run(f"b.l1.r.Yaw = {yaw}")
        g.ticks(0.1)
    g.ticks(1)
    got = _sent(g)
    assert got[-1] == "cdoor>/Game/M.M:PersistentLevel.C1#Hinge>0.0,0.0,0.0,0.0,90.0,0.0"
    assert 3 < len(got) <= 18 and all("#Hinge>" in l for l in got)
    n = len(got)
    g.ticks(3)
    assert len(_sent(g)) == n


def test_anothers_door_opens_here_and_is_not_sent_back(g):
    # Other numbers, another place and turned: the same opening.
    g.run('b = container("C1", 500, 41, 40, 90)')
    g.ticks(1)
    g.run('msg(P .. "C1#Hinge1", "0.0,0.0,0.0,0.0,-89.8,0.0")')
    g.ticks(2)
    assert g.eval("b.l2.r.Yaw") == pytest.approx(0.2, abs=0.05)
    assert g.eval("b.l1.r.Yaw") == 90
    assert g.eval("b.l2.l.X") == pytest.approx(g.eval("b.h2.l.X"), abs=0.01)
    g.ticks(3)
    assert _sent(g) == []


def test_what_it_swings_after_a_received_pose_is_nobodys_word(g):
    g.run('b = container("C1", 0, 7, 8)')
    g.ticks(1)
    g.run('msg(P .. "C1#Hinge", "0,0,0,0,60,0")')
    g.ticks(0.9)
    g.run("b.l1.r.Yaw = 66")
    g.ticks(3)
    assert _sent(g) == []
    g.run("b.l1.r.Yaw = 20")                  # now a player here moves it
    g.ticks(1)
    assert _sent(g)[-1].endswith(",20.0,0.0")


def test_a_container_that_comes_later_gets_its_word(g):
    g.run('msg(P .. "C1#Hinge", "0,0,0,0,75,0")')
    g.ticks(0.5)
    g.run('b = container("C1", 90000, 7, 8)')  # far from this player
    g.ticks(1)
    assert g.eval("b.l1.r.Yaw") == pytest.approx(75) and g.eval("b.l2.r.Yaw") == 0
    # Streamed out and in again, closed: the same.
    g.run("b.valid, b.h1.valid, b.h2.valid = false, false, false HINGES = {} VER = VER + 1")
    g.ticks(0.5)
    g.run('b = container("C1", 90000, 17, 18)')
    g.ticks(1)
    assert g.eval("b.l1.r.Yaw") == pytest.approx(75) and _sent(g) == []


def test_a_far_container_costs_no_look(g):
    g.run('b = container("C1", 90000, 7, 8)')
    g.ticks(1)
    g.run("READS = 0")
    g.ticks(2)
    assert g.eval("READS") == 0


def test_the_lower_slot_wins_a_door_both_pull_at(g):
    g.run('b = container("C1", 0, 7, 8)')
    g.ticks(1)
    g.run("cd.hold(b.l1)")
    g.run("b.l1.r.Yaw = 30")
    g.ticks(0.3)
    assert len(_sent(g)) >= 1
    g.run('msg(P .. "C1#Hinge", "0,0,0,0,80,0", 2)')
    g.ticks(0.3)
    assert g.eval("b.l1.r.Yaw") == 30
    # A higher slot gives way, but not out of its hand.
    g.run("cd.hold(nil)")
    g.run('msg(P .. "C1#Hinge", "0,0,0,0,80,0", 2)')
    g.ticks(1)
    assert g.eval("b.l1.r.Yaw") == pytest.approx(80)


def test_a_leaf_in_the_hand_is_no_prop_and_the_container_itself_is(g):
    g.run('b = container("C1", 0, 7, 8)')
    g.ticks(0.2)
    assert g.eval("cd.isLeaf(b.l1)") is True
    assert g.eval("cd.isLeaf(b.RootComponent)") is False
    g.run('o = container("X", 0, 1, 2, 0, "BP_TemporaryPrimitiveActor_C")')
    g.ticks(0.2)
    assert g.eval("cd.isLeaf(o.l1)") is False


def test_leaves_that_cannot_be_told_apart_are_left_alone(g):
    g.run('b = container("C1", 0, 7, 8) b.l2.l = b.l1.l')
    g.ticks(3)
    g.run("b.l1.r.Yaw = 50")
    g.ticks(1)
    assert _sent(g) == []


def test_nonsense_changes_nothing(g):
    g.run('b = container("C1", 0, 7, 8)')
    g.ticks(1)
    g.run('msg(P .. "C1#Hinge", "1,2") msg(nil, "0,0,0,0,9,0") msg(P .. "C1#Hinge", "a,b,c,d,e,f") msg(P .. "C1", "0,0,0,0,9,0")')
    g.ticks(1)
    assert g.eval("b.l1.sets") is None


def test_the_pose_left_out_is_answered_even_by_a_hand_that_rests(g):
    g.run('b = container("C1", 0, 7, 8)')
    g.ticks(1)
    g.run("cd.hold(b.l1) b.l1.r.Yaw = 30")
    g.ticks(0.3)
    n = len(_sent(g))
    g.run('msg(P .. "C1#Hinge", "0,0,0,0,80,0", 2)')
    g.ticks(1)
    got = _sent(g)
    assert len(got) > n and ",30.0," in got[-1]
