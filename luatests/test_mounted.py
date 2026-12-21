"""mounted.lua: a mounted cable with both ends on a boat hangs on the boat, and
its direction is the same in every game. The game's objects are faked with the
values read in the running game (2026-12-22); the shared store is net.lua's
own rules in small."""
import pytest

SETUP = '''
local addr = 0
function obj(t)
    addr = addr + 1
    t.addr, t.valid, t.name = addr, true, t.name or ("O" .. addr)
    function t:IsValid() return self.valid end
    function t:GetAddress() return self.addr end
    function t:GetFName() return { ToString = function() return t.name end } end
    return t
end
PAWN, CHARACTER = obj({}), obj({})
-- A quarter turn at most is enough to see that a place is relative: yaw in
-- quarter turns stands for the rotation.
local function turn(yaw, v)
    for _ = 1, yaw % 4 do v = { X = -v.Y, Y = v.X, Z = v.Z } end
    return { X = v.X, Y = v.Y, Z = v.Z }
end
KML = obj({})
function KML:Quat_RotateVector(q, v) return turn(q.Z, v) end
function KML:InverseTransformLocation(tf, l)
    local o = tf.Translation
    return turn(-tf.Rotation.Z % 4, { X = l.X - o.X, Y = l.Y - o.Y, Z = l.Z - o.Z })
end
function StaticFindObject(p)
    if p == "/Script/Engine.Pawn" then return PAWN end
    if p == "/Script/Engine.Character" then return CHARACTER end
    return KML
end
function FName(s) return s end

-- A component: on another one at a relative place, or in the world.
CALLS = {}
function comp(owner, name, on, x, y, z, yaw)
    local c = obj({ name = name, on = on, rel = { X = x or 0, Y = y or 0, Z = z or 0 }, yaw = yaw or 0 })
    function c:GetOwner() return owner end
    function c:GetAttachParent() return self.on end
    function c:yawNow() return (self.yaw + (self.on and self.on:yawNow() or 0)) % 4 end
    function c:K2_GetComponentLocation()
        if not self.on then return { X = self.rel.X, Y = self.rel.Y, Z = self.rel.Z } end
        local o, v = self.on:K2_GetComponentLocation(), turn(self.on:yawNow(), self.rel)
        return { X = o.X + v.X, Y = o.Y + v.Y, Z = o.Z + v.Z }
    end
    function c:K2_GetComponentToWorld()
        return { Translation = self:K2_GetComponentLocation(), Rotation = { X = 0, Y = 0, Z = self:yawNow(), W = 1 } }
    end
    function c:K2_SetRelativeLocationAndRotation(l) CALLS[#CALLS + 1] = "place" self.rel, self.yaw = { X = l.X, Y = l.Y, Z = l.Z }, 0 end
    return c
end
function actor(name, on, x, y, z, yaw, kinds)
    local a = obj({ name = name })
    a.RootComponent = comp(a, name .. "Root", on, x, y, z, yaw)
    function a:IsA(k) for _, p in ipairs(kinds or {}) do if p == k then return true end end return false end
    function a:K2_GetActorLocation() return self.RootComponent:K2_GetComponentLocation() end
    return a
end
SOCKETS, CABLES, MADE = {}, {}, {}
CHANGED = 0
-- A module with one socket on something (its component) or in the world.
function socket(on, x, y, z, kind)
    local m = actor("Module" .. #SOCKETS, on, x, y, z)
    local s = comp(m, "View", m.RootComponent, 0, 0, 5)
    s.SocketId, s.Port, s.dir = 77, { Type = kind or 0 }, 0
    s.MountedCable = { Get = function() return s.cable end }
    function s:GetConnectedSocket() return self.to end
    -- As read in the program: nothing for a fixed type or a loose socket, the
    -- other end gets the opposite, the module is told.
    function s:SetSocketDirectionType(d)
        if self.Port.Type ~= 0 or not self.to or self.to.Port.Type ~= 0 then return end
        self.dir, self.to.dir = d, ({ [0] = 0, 2, 1 })[d]
        CHANGED = CHANGED + 1
        mounted.soon()
    end
    SOCKETS[#SOCKETS + 1] = s
    return s
end
function join(a, b) a.to, b.to = b, a mounted.soon() end
-- A cable laid from a to b while the boat stood as it does now: its origin at
-- a, turned like the boat, its end relative to that. on: what the game
-- fastened it to (nil: it refused).
IDS = 100
function cable(a, b, on, yaw, id)
    IDS = IDS + 1
    local l, e = a:K2_GetComponentLocation(), b:K2_GetComponentLocation()
    local c = actor("BP_MountedCable_Fuel_Thick_C_" .. IDS, nil, l.X, l.Y, l.Z, yaw)
    local rel = turn(-yaw % 4, { X = e.X - l.X, Y = e.Y - l.Y, Z = e.Z - l.Z })
    c.SocketTransformB = { Translation = rel }
    c.PersistentActorComponent = obj({ PersistentUniqueId = id or IDS })
    if on then
        c.RootComponent.rel = KML:InverseTransformLocation(on:K2_GetComponentToWorld(), l)
        c.RootComponent.on, c.RootComponent.yaw = on, 0
    end
    function c:K2_AttachToComponent(p) CALLS[#CALLS + 1] = "attach" if not REFUSE then self.RootComponent.on = p end end
    a.cable, b.cable = c, c
    CABLES[#CABLES + 1], MADE[#MADE + 1] = c, c
    return c
end
LOOKS, PEEK = 0, true
package.loaded.native = { liveOn = true, LIVE_BANNED = 0x30,
    follow = function(cls) MADE = {} return { cls } end,
    made = function() local m = MADE MADE = {} return m end,
    all = function(cls)
        if cls == "VoyageMountedCable" then return CABLES end
        LOOKS = LOOKS + 1
        return SOCKETS
    end,
    hold = function(o) return { o = o } end,
    held = function(k) return k.o and k.o.valid and k.o or nil end,
    unhold = function(k) k.o = nil end,
    fieldByte = function(o, field, size, at)
        assert(field == "Port" and size == 0x70 and at == 0x68)
        return PEEK and o.dir or nil
    end }
OWN, COPY, NEW = {}, {}, {}
package.loaded.props = { isOwnNew = function(id) return OWN[id] == true end, isCopy = function(id) return COPY[id] == true end }
package.loaded.placed = { fromSave = function(c) return not NEW[tostring(c.PersistentActorComponent.PersistentUniqueId)] end }
package.loaded.power = { keyOf = function(c) return "i" .. c.PersistentActorComponent.PersistentUniqueId end }
sent, WORDS, FOLD, LOGGED = {}, {}, 0, {}
function word(key, v) WORDS[key] = tostring(v) FOLD = FOLD + 1 end
mounted = require("mounted")
mounted.init({
    send = function(kind, key, v) sent[#sent + 1] = kind .. ">" .. key .. ">" .. v word(key, v) end,
    stateValue = function(kind, key) return WORDS[key] end,
    stateDigest = function() return 0, FOLD end,
}, function(f, ...) LOGGED[#LOGGED + 1] = string.format(f, ...) end)

BOAT = actor("BP_Boat_Barge_C14", nil, 1000, 2000, 100, 1, { PAWN })
MESH = BOAT.RootComponent
MESH.name = "VehicleMesh"
-- Behind the stern: a platform on the boat, two tanks' sockets on it.
PLATFORM = actor("BP_BoatExtension_HeliPad_C", MESH, -2300, 0, 0)
function sail(x, y, yaw) MESH.rel, MESH.yaw = { X = x, Y = y, Z = 130 }, yaw end
function at(c) local l = c:K2_GetActorLocation() return string.format("%.0f %.0f %.0f %d", l.X, l.Y, l.Z, c.RootComponent:yawNow()) end
'''


@pytest.fixture
def g(game):
    game.run(SETUP)

    def step(s=0.1):
        game.clock += s
        game.run("mounted.tick()")
    game.step = step
    return game


STERN = '''
A = socket(PLATFORM.RootComponent, -300, 440, 20)
B = socket(PLATFORM.RootComponent, -720, 420, 60)
'''


def _sent(g):
    return list(g.eval("sent").values())


# Fastened to the boat ---------------------------------------------------------

def test_a_cable_the_game_left_in_the_world_is_fastened_to_the_boat(g):
    g.run(STERN)
    g.step()
    g.run("c = cable(A, B, nil, 1)")
    g.step()
    assert g.eval("c.RootComponent.on.addr == MESH.addr")
    g.run("sail(9000, -500, 2)")
    assert g.eval("at(c)") == g.eval('string.format("%.0f %.0f %.0f 2", A:K2_GetComponentLocation().X, A:K2_GetComponentLocation().Y, A:K2_GetComponentLocation().Z)')


def test_one_the_boat_has_left_behind_is_put_back_between_its_sockets(g):
    """As in the world the user has saved: 92 m behind the boat."""
    g.run(STERN + "c = cable(A, B, nil, 1) join(A, B) sail(9000, -500, 3) MADE = {}")
    g.step()
    g.run("""
        local l, e = c:K2_GetActorLocation(), c.SocketTransformB.Translation
        local v = KML:Quat_RotateVector({ Z = c.RootComponent:yawNow() }, e)
        local a, b = A:K2_GetComponentLocation(), B:K2_GetComponentLocation()
        OFF_A = math.abs(l.X - a.X) + math.abs(l.Y - a.Y) + math.abs(l.Z - a.Z)
        OFF_B = math.abs(l.X + v.X - b.X) + math.abs(l.Y + v.Y - b.Y) + math.abs(l.Z + v.Z - b.Z)
    """)
    assert g.eval("OFF_A") < 0.01 and g.eval("OFF_B") < 0.01


def test_it_is_found_whichever_socket_the_game_lists_first(g):
    g.run(STERN + "SOCKETS = { B, A } c = cable(A, B, nil, 1) sail(9000, -500, 3)")
    g.step()
    assert g.eval("at(c)") == g.eval('string.format("%.0f %.0f %.0f 3", A:K2_GetComponentLocation().X, A:K2_GetComponentLocation().Y, A:K2_GetComponentLocation().Z)')


def test_one_the_game_fastened_is_not_touched(g):
    g.run(STERN + "c = cable(A, B, MESH, 1) join(A, B)")
    g.step()
    g.step(1)
    assert g.eval("#CALLS") == 0


@pytest.mark.parametrize("other", ["socket(nil, 500, 500, 0)", "socket(actor('Gyro', nil, 0, 0, 0, 0, { PAWN }).RootComponent, 1, 1, 1)"])
def test_one_that_joins_the_boat_to_something_else_stays_in_the_world(g, other):
    g.run(STERN + f"Q = {other} c = cable(A, Q, nil, 1) join(A, Q)")
    g.step()
    g.step(1)
    assert g.eval("#CALLS") == 0


def test_a_player_is_nothing_to_hang_on(g):
    g.run("P = actor('Char', nil, 0, 0, 0, 0, { PAWN, CHARACTER }) c = cable(socket(P.RootComponent, 1, 1, 1), socket(P.RootComponent, 9, 9, 9), nil, 0)")
    g.step()
    assert g.eval("#CALLS") == 0


def test_one_whose_end_does_not_fit_is_left_and_said_once(g):
    g.run(STERN + "c = cable(A, B, nil, 1) c.SocketTransformB.Translation = { X = 900, Y = 0, Z = 0 }")
    g.step()
    g.step(1)
    assert g.eval("#CALLS") == 0
    assert len([line for line in g.eval("LOGGED").values() if "left as it is" in line]) == 1


def test_what_it_is_on_may_be_fastened_later_as_the_world_loads(g):
    g.run(STERN + "PLATFORM.RootComponent.on = nil PLATFORM.RootComponent.rel = { X = 1000, Y = -300, Z = 100 } PLATFORM.RootComponent.yaw = 1"
          " c = cable(A, B, nil, 1) join(A, B)")
    g.step()
    assert g.eval("#CALLS") == 0
    g.run("PLATFORM.RootComponent.on = MESH PLATFORM.RootComponent.rel = { X = -2300, Y = 0, Z = 0 } PLATFORM.RootComponent.yaw = 0")
    g.step(0.6)
    assert g.eval("c.RootComponent.on.addr == MESH.addr")


# Its direction ----------------------------------------------------------------

LAID = STERN + "c = cable(A, B, MESH, 1, 500) join(A, B)"


def test_turned_here_goes_out_once(g):
    g.run(LAID)
    g.step()
    assert _sent(g) == []
    g.run("A:SetSocketDirectionType(2)")
    g.step()
    g.step(1)
    assert _sent(g) == ["mdir>i500>2"]
    g.run("A:SetSocketDirectionType(0)")
    g.step()
    assert _sent(g)[1:] == ["mdir>i500>0"]


def test_turned_at_the_other_end_is_said_for_the_first_one(g):
    g.run(LAID)
    g.step()
    g.run("B:SetSocketDirectionType(2)")
    g.step()
    assert _sent(g) == ["mdir>i500>1"]


def test_which_socket_is_listed_first_does_not_matter(g):
    """Not as it is first seen, nor when the list changes afterwards."""
    g.run(LAID + " SOCKETS = { B, A }")
    g.step()
    g.run("A:SetSocketDirectionType(2)")
    g.step()
    assert _sent(g) == ["mdir>i500>2"]
    g.run("SOCKETS = { A, B } mounted.soon()")
    g.step()
    g.run("SOCKETS = { B, A } mounted.soon()")
    g.step()
    assert len(_sent(g)) == 1
    g.run("A:SetSocketDirectionType(1)")
    g.step()
    assert _sent(g)[1:] == ["mdir>i500>1"]


def test_a_word_from_another_player_turns_it_here_and_is_not_sent_back(g):
    g.run(LAID)
    g.step()
    g.step(20)
    g.run('word("i500", 2)')
    g.step()
    assert (g.eval("A.dir"), g.eval("B.dir")) == (2, 1)
    g.step(1)
    assert _sent(g) == []


def test_a_word_for_a_cable_not_here_yet_is_taken_as_it_comes(g):
    g.step()
    g.run('word("i500", 1)')
    g.step()
    g.run(STERN + "c = cable(A, B, MESH, 1, 500)")
    g.step()
    assert g.eval("A.dir") == 0                 # still being built: not joined
    g.run("join(A, B)")
    g.step()
    assert (g.eval("A.dir"), g.eval("B.dir")) == (1, 2)
    assert _sent(g) == []


def test_what_the_world_loads_with_is_not_sent(g):
    g.run(LAID + " A.dir, B.dir = 1, 2")
    g.step()
    g.step(1)
    assert _sent(g) == []


def test_let_go_and_joined_again_is_no_turn_and_the_word_counts(g):
    g.run(LAID)
    g.step()
    g.run('A:SetSocketDirectionType(2)')
    g.step()
    g.run("A.to, B.to, A.dir, B.dir = nil, nil, 0, 0 mounted.soon()")
    g.step()
    g.run("join(A, B)")
    g.step()
    assert _sent(g) == ["mdir>i500>2"] and g.eval("A.dir") == 2


def test_one_just_laid_waits_for_its_name(g):
    """Turned before placed.lua had sent it: told once it has a name the others know."""
    g.run('NEW["500"] = true ' + LAID)
    g.step()
    g.run("A:SetSocketDirectionType(1)")
    g.step()
    assert _sent(g) == []
    g.run('OWN["500"] = true')
    g.step(0.6)
    assert _sent(g) == ["mdir>i500>1"]


def test_a_copy_of_another_players_cable_is_not_told_as_turned(g):
    g.run('NEW["500"], COPY["500"] = true, true ' + LAID + " A.dir, B.dir = 1, 2")
    g.step()
    assert _sent(g) == []


def test_one_whose_socket_only_gives_is_left_alone(g):
    g.run("A = socket(MESH, 0, 0, 0, 2) B = socket(MESH, 100, 0, 0) c = cable(A, B, MESH, 1, 500) join(A, B) A.dir = 2")
    g.step()
    g.run('word("i500", 1)')
    g.step()
    assert _sent(g) == [] and g.eval("CHANGED") == 0
    assert not [line for line in g.eval("LOGGED").values() if "should be turned" in line]


def test_without_the_dll_reading_it_nothing_is_sent_or_turned(g):
    g.run("PEEK = false " + LAID)
    g.step()
    g.run('A:SetSocketDirectionType(1) word("i500", 2)')
    g.step()
    assert _sent(g) == [] and g.eval("A.dir") == 1


# What it costs ----------------------------------------------------------------

def test_settled_cables_are_not_looked_at_until_the_game_says_so(g):
    g.run(LAID)
    for _ in range(25):
        g.step(0.5)
    n = g.eval("LOOKS")
    for _ in range(100):
        g.step(0.5)
    assert g.eval("LOOKS") == n
    g.run("mounted.soon()")
    g.step(0.05)
    assert g.eval("LOOKS") == n + 1


def test_one_not_finished_is_looked_at_seldom(g):
    g.run(STERN + "c = cable(A, B, MESH, 1)")
    for _ in range(25):
        g.step(0.5)
    n = g.eval("LOOKS")
    for _ in range(20):
        g.step(0.5)
    assert g.eval("LOOKS") - n == 2


def test_a_cable_gone_is_forgotten_and_a_new_world_starts_anew(g):
    g.run(LAID)
    g.step()
    g.run("c.valid = false A.cable, B.cable = nil, nil mounted.soon()")
    g.step()
    g.run("mounted.reset() CABLES, SOCKETS = {}, {} " + LAID)
    g.step()
    g.run("A:SetSocketDirectionType(2)")
    g.step()
    assert _sent(g) == ["mdir>i500>2"]
