"""layview.lua: the route a player lays a mounted cable along, read from the
game's preview mesh by the DLL and drawn by the DLL in the other games. The
DLL and the game's objects are faked here; the DLL itself is tested in
native/test (tube_test.cpp, tube.lua)."""
import pytest

SETUP = '''
local addr = 0
CLASSES = {}
function StaticFindObject(path) return CLASSES[path] end
function FName(s) return s end
function obj(t)
    addr = addr + 1
    t.addr, t.valid = addr, true
    function t:IsValid() return self.valid end
    function t:GetAddress() return self.addr end
    return t
end
local function tf(x, y, z)
    return { Translation = { X = x, Y = y, Z = z }, Rotation = { X = 0, Y = 0, Z = 0, W = 1 }, Scale3D = { X = 1, Y = 1, Z = 1 } }
end
CLASSES["/Script/ProceduralMeshComponent.ProceduralMeshComponent"] = obj({ path = "mesh class" })
MATERIAL = obj({ path = "material" })
CLASSES["/Game/Materials/Crafting/FX_DissolveWireframe_Mat.FX_DissolveWireframe_Mat"] = MATERIAL

CALLS = {}
local function call(s) CALLS[#CALLS + 1] = s end

-- The own character and its preview mesh, at MESH_AT in the world.
PAWN = obj({})
PC = obj({ Pawn = PAWN })
COLOR = { R = 0.02, G = 1, B = 0 }
OWN = obj({ at = { 100, 0, 0 } })
function OWN:GetOwner() return PAWN end
function OWN:K2_GetComponentToWorld() return tf(self.at[1], self.at[2], self.at[3]) end
MAT = obj({ K2_GetVectorParameterValue = function() return COLOR end })
function OWN:GetMaterial() call("material") return MAT end
PAWN_MESHES = { OWN }
function PAWN:K2_GetComponentsByClass() call("components") return PAWN_MESHES end

-- The DLL.
ROUTE = false       -- what tubeRead answers: false, or { sides, radius, points } (component frame)
READ_WHY = nil
MADE = {}
DRAWN, DRAW_OK = {}, true
package.loaded.native = {
    tubeOn = true,
    follow = function() return FOLLOW end,
    made = function() local t = MADE MADE = {} return t end,
    tubeRead = function(m)
        call("read")
        if READ_WHY then return nil, READ_WHY end
        if not ROUTE then return false end
        local b = {}
        for i, p in ipairs(ROUTE[3]) do b[i] = string.pack("<fff", p[1], p[2], p[3]) end
        return ROUTE[1], ROUTE[2], table.concat(b)
    end,
    tubeDraw = function(m, sides, radius, line)
        DRAWN[#DRAWN + 1] = { mesh = m.addr, sides = sides, radius = radius, line = line }
        if DRAW_OK then return true end
        return nil, "no tube along these points"
    end,
}
FOLLOW = { }

-- The boat at x = 1000 (power.lua's key i555) and what props.boatAt finds.
BOAT = obj({ key = "i555" })
BOAT.RootComponent = obj({ name = "boat root" })
function BOAT:GetTransform() return tf(1000, 0, 0) end
ON_BOAT = true
package.loaded.props = { boatAt = function(l) if ON_BOAT then return BOAT end return nil end }
KEYS = { i555 = BOAT }
package.loaded.power = { keyOf = function(a) return a.key end, resolveKey = function(k) return KEYS[k] end }

-- Other players' puppets.
PUPPETS = {}
package.loaded.peers = { puppet = function(id) return PUPPETS[id] end }
function puppet(id)
    local p = obj({ meshes = {} })
    function p:AddComponentByClass(cls, manual, t, deferred)
        call("add")
        local m = obj({ manual = manual })
        function m:SetCollisionEnabled(v) self.collision = v end
        function m:SetCastShadow(v) self.shadow = v end
        function m:CreateDynamicMaterialInstance(i, mat, name)
            call("mid")
            local mid = obj({ parent = mat })
            function mid:SetVectorParameterValue(n, c) call("color") self.color = c self.param = n end
            self.mid = mid
            return mid
        end
        function m:K2_AttachToComponent(parent, socket, a, b, c, weld) call("attach") self.parent = parent self.rules = { a, b, c } end
        function m:K2_DetachFromComponent() call("detach") self.parent = nil end
        function m:K2_SetWorldLocationAndRotation(l) call("world") self.world = l end
        function m:ClearAllMeshSections() call("clear") self.cleared = true end
        p.meshes[#p.meshes + 1] = m
        return m
    end
    PUPPETS[id] = p
    return p
end

sent = {}
LOGGED = {}
local L = require("log")
L.debugOn = true
L.sink = function(level, fmt, ...) LOGGED[#LOGGED + 1] = string.format(fmt, ...) end
layview = require("layview")
layview.init({ me = 1, send = function(...) sent[#sent + 1] = table.concat({ ... }, ">") end,
    sendSure = function(...) sent[#sent + 1] = "sure:" .. table.concat({ ... }, ">") end },
    function(s) LOGGED[#LOGGED + 1] = s end, function() return PC end)
'''


@pytest.fixture
def g(game):
    game.run(SETUP)

    def step(s=0.25):
        game.clock += s
        game.run("layview.tick()")
    game.step = step
    return game


def _sent(g):
    return list(g.eval("sent").values())


def _calls(g):
    return list(g.eval("CALLS").values())


def _route(g, pts, sides=10, radius=6):
    g.run("ROUTE = { %d, %s, { %s } }" % (sides, radius, ", ".join("{ %s, %s, %s }" % p for p in pts)))


def _logged(g):
    return "\n".join(g.eval("LOGGED").values())


# Sender ------------------------------------------------------------------

def test_no_route_sends_nothing(g):
    g.step()
    g.step()
    assert _sent(g) == []


def test_route_on_the_boat_goes_in_the_boat_frame_as_steps(g):
    # The mesh at x = 100, the boat at x = 1000: world 110 is -890 on the boat.
    _route(g, [(10, 0, 0), (20, 5, 0), (20, 5, 10)])
    g.step()
    assert _sent(g) == ["cpv>i555>0.02,1.00,0.00>10>6.0>-890,0,0;10,5,0;0,0,10"]
    assert "own route sent (3 points, on i555)" in _logged(g)


def test_unchanged_route_is_not_sent_again(g):
    _route(g, [(10, 0, 0), (20, 5, 0)])
    g.step()
    g.step()
    # The player walks on: the mesh moves, its points stay where they were.
    g.run("OWN.at = { 150, 0, 0 }")
    _route(g, [(-40, 0, 0), (-30, 5, 0)])
    g.step()
    assert len(_sent(g)) == 1


def test_changed_route_and_colour_are_sent(g):
    _route(g, [(10, 0, 0), (20, 5, 0)])
    g.step()
    _route(g, [(10, 0, 0), (30, 5, 0)])
    g.step()
    g.run("COLOR = { R = 1, G = 0, B = 0.01 }")
    g.step()
    s = _sent(g)
    assert len(s) == 3
    assert s[1].endswith(">-890,0,0;20,5,0")
    assert s[2].split(">")[2] == "1.00,0.00,0.01"


def test_a_route_without_a_material_keeps_its_colour(g):
    # Host's log 2026-12-20, 00:13:16: the mesh's material slot was null one
    # look after the route was first sent. The null material was asked for its
    # colour (a pcall error line) and the route went out as green.
    g.run("COLOR = { R = 1, G = 0, B = 0.01 }")
    _route(g, [(10, 0, 0), (20, 5, 0)])
    g.step()
    g.run("""
    MAT.valid = false
    function MAT.K2_GetVectorParameterValue() error("Tried calling a member function but the UObject instance is nullptr") end
    failed = 0
    local raw = pcall
    pcall = function(f, ...)
        local r = table.pack(raw(f, ...))
        if not r[1] then failed = failed + 1 end
        return table.unpack(r, 1, r.n)
    end""")
    _route(g, [(10, 0, 0), (30, 5, 0)])
    g.step()
    s = _sent(g)
    assert len(s) == 2 and s[1].split(">")[2] == "1.00,0.00,0.01"
    assert g.eval("failed") == 0


def test_a_route_never_coloured_is_green(g):
    g.run("MAT.valid = false")
    _route(g, [(10, 0, 0), (20, 5, 0)])
    g.step()
    assert _sent(g)[0].split(">")[2] == "0.02,1.00,0.00"


def test_the_colour_is_read_once_a_look(g):
    _route(g, [(10, 0, 0), (20, 5, 0)])
    g.step()
    assert _calls(g).count("material") == 1


def test_a_new_route_does_not_take_the_last_ones_colour(g):
    g.run("COLOR = { R = 1, G = 0, B = 0.01 }")
    _route(g, [(10, 0, 0), (20, 5, 0)])
    g.step()
    g.run("ROUTE = nil")
    g.step()
    g.run("MAT.valid = false")
    _route(g, [(10, 0, 0), (40, 5, 0)])
    g.step()
    assert _sent(g)[-1].split(">")[2] == "0.02,1.00,0.00"


def test_route_gone_ends_once_and_reliably(g):
    _route(g, [(10, 0, 0), (20, 5, 0)])
    g.step()
    g.run("ROUTE = false")
    g.step()
    g.step()
    assert _sent(g)[1:] == ["sure:cpvx"]


def test_looks_at_most_every_0_2_s(g):
    g.step(0.25)
    g.step(0.05)
    g.step(0.05)
    assert _calls(g).count("read") == 1


def test_off_the_boat_in_the_world(g):
    g.run("ON_BOAT = false")
    _route(g, [(10, 0, 0), (20, 0, 0)])
    g.step()
    assert _sent(g) == ["cpv>->0.02,1.00,0.00>10>6.0>110,0,0;10,0,0"]


def test_mesh_not_read_is_said_once(g):
    g.run('READ_WHY = "not a preview tube"')
    g.step()
    g.step()
    assert _sent(g) == []
    assert _logged(g).count("not a preview tube") == 1


def test_new_mesh_from_the_dll_news(g):
    # First the character's components once, then only the DLL's news.
    g.step()
    g.step()
    assert _calls(g).count("components") == 1
    g.run("""
        NEW = obj({ at = { 0, 0, 0 } })
        function NEW:GetOwner() return PAWN end
        NEW.K2_GetComponentToWorld = OWN.K2_GetComponentToWorld
        NEW.GetMaterial = OWN.GetMaterial
        OTHER = obj({})
        function OTHER:GetOwner() return obj({}) end
        MADE = { OTHER, NEW }
        READ = {}
        local r = package.loaded.native.tubeRead
        package.loaded.native.tubeRead = function(m) READ[#READ + 1] = m.addr return r(m) end
    """)
    g.step()
    assert g.eval("READ[1] == NEW.addr")


def test_without_the_dll_nothing(g):
    g.run("package.loaded.native.tubeOn = false")
    _route(g, [(10, 0, 0), (20, 0, 0)])
    g.step()
    assert _sent(g) == [] and "read" not in _calls(g)


# Receiver ----------------------------------------------------------------

def _msg(g, *fields, sender=2):
    t = ", ".join('"%s"' % f for f in fields)
    g.run('layview.handle({ %s, from = %d })' % (t, sender))


def test_route_drawn_on_the_puppet_fastened_to_the_boat(g):
    g.run("P = puppet(2)")
    _msg(g, "cpv", "2", "i555", "0.02,1.00,0.00", "10", "6.0", "-890,0,0;10,5,0")
    assert g.eval("#P.meshes") == 1
    m = "P.meshes[1]"
    assert g.eval(m + ".manual") is True
    assert g.eval(m + ".collision") == 0 and g.eval(m + ".shadow") is False
    assert g.eval(m + ".mid.parent == MATERIAL")
    assert g.eval(m + ".parent == BOAT.RootComponent")
    assert list(g.eval(m + ".rules").values()) == [2, 2, 2]
    assert g.eval(m + ".mid.param") == "Color" and g.eval(m + ".mid.color.R") == pytest.approx(0.02)
    d = g.eval("DRAWN[1]")
    assert d["mesh"] == g.eval(m + ".addr") and d["sides"] == 10 and d["radius"] == 6 and d["line"] == "-890,0,0;10,5,0"
    assert "player 2's route shown (on i555)" in _logged(g)


def test_next_route_reuses_mesh_frame_and_colour(g):
    g.run("P = puppet(2)")
    _msg(g, "cpv", "2", "i555", "0.02,1.00,0.00", "10", "6.0", "-890,0,0;10,5,0")
    _msg(g, "cpv", "2", "i555", "0.02,1.00,0.00", "10", "6.0", "-890,0,0;20,5,0")
    c = _calls(g)
    assert c.count("add") == 1 and c.count("attach") == 1 and c.count("color") == 1
    assert g.eval("#DRAWN") == 2
    _msg(g, "cpv", "2", "i555", "1.00,0.00,0.01", "10", "6.0", "-890,0,0;20,5,0")
    assert _calls(g).count("color") == 2 and g.eval("P.meshes[1].mid.color.R") == 1


def test_world_route(g):
    g.run("P = puppet(2)")
    _msg(g, "cpv", "2", "-", "0.02,1.00,0.00", "10", "6.0", "110,0,0;10,0,0")
    assert "detach" in _calls(g) and g.eval("P.meshes[1].world.X") == 0


def test_waits_for_the_puppet_and_the_boat(g):
    g.run("KEYS.i555 = nil")
    _msg(g, "cpv", "2", "i555", "0.02,1.00,0.00", "10", "6.0", "-890,0,0;10,5,0")
    g.step(1.1)
    assert g.eval("#DRAWN") == 0
    g.run("P = puppet(2)")
    g.step(1.1)
    assert g.eval("#DRAWN") == 0
    g.run("KEYS.i555 = BOAT")
    g.step(1.1)
    assert g.eval("#DRAWN") == 1
    g.step(1.1)
    assert g.eval("#DRAWN") == 1


def test_route_gone_clears(g):
    g.run("P = puppet(2)")
    _msg(g, "cpv", "2", "i555", "0.02,1.00,0.00", "10", "6.0", "-890,0,0;10,5,0")
    _msg(g, "cpvx", "2")
    assert g.eval("P.meshes[1].cleared") is True


def test_new_puppet_gets_a_new_mesh(g):
    g.run("P = puppet(2)")
    _msg(g, "cpv", "2", "i555", "0.02,1.00,0.00", "10", "6.0", "-890,0,0;10,5,0")
    g.run("P.valid = false P.meshes[1].valid = false Q = puppet(2)")
    _msg(g, "cpv", "2", "i555", "0.02,1.00,0.00", "10", "6.0", "-890,0,0;11,5,0")
    assert g.eval("#Q.meshes") == 1 and g.eval("Q.meshes[1].parent == BOAT.RootComponent")


@pytest.mark.parametrize("fields", [
    ("i555", "0.02,1.00,0.00", "2", "6.0", "0,0,0;1,0,0"),
    ("i555", "0.02,1.00,0.00", "10", "0", "0,0,0;1,0,0"),
    ("i555", "0.02,1.00,0.00", "10", "500", "0,0,0;1,0,0"),
    ("i555", "green", "10", "6.0", "0,0,0;1,0,0"),
    ("i555", "0.02,1.00,0.00", "10.5", "6.0", "0,0,0;1,0,0"),
])
def test_odd_routes_are_left(g, fields):
    g.run("P = puppet(2)")
    _msg(g, "cpv", "2", *fields)
    assert g.eval("#DRAWN") == 0 and "add" not in _calls(g)


def test_refused_draw_is_said_once_and_not_retried(g):
    g.run("P = puppet(2) DRAW_OK = false")
    _msg(g, "cpv", "2", "i555", "0.02,1.00,0.00", "10", "6.0", "-890,0,0;10,5,0")
    g.step(1.1)
    g.step(1.1)
    assert g.eval("#DRAWN") == 1
    assert _logged(g).count("no tube along these points") == 1


def test_off(g):
    g.run("layview.CFG.ENABLED = false P = puppet(2)")
    _msg(g, "cpv", "2", "i555", "0.02,1.00,0.00", "10", "6.0", "-890,0,0;10,5,0")
    _route(g, [(10, 0, 0), (20, 0, 0)])
    g.step()
    assert g.eval("#DRAWN") == 0 and _sent(g) == []


def test_other_kinds_are_not_taken(g):
    assert g.eval('layview.handle({ "plc", from = 2 })') is False


def test_a_route_that_draws_nothing_takes_the_one_before_away(g):
    # User 2026-12-18: the last route the host sent as a hose was built drew
    # nothing, and the route before stood green on the wall at the guest.
    g.run("P = puppet(2)")
    _msg(g, "cpv", "2", "i555", "0.02,1.00,0.00", "10", "6.0", "-890,0,0;10,5,0")
    assert not g.eval("P.meshes[1].cleared")
    g.run("DRAW_OK = false")
    _msg(g, "cpv", "2", "i555", "0.02,1.00,0.00", "10", "6.0", "-890,0,0")
    assert g.eval("P.meshes[1].cleared") is True
