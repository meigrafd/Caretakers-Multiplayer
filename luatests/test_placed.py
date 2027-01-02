"""placed.lua: things no other module knows, sent as the game's save record
and made again the way tested live in the game (2026-12-17): spawned of their
class at their place relative to the parent, the record's saved properties
given, fastened, then the game's restore. The DLL's calls and the game's
objects are faked here; the DLL itself is tested in native/test, persist.lua."""
import pathlib

import pytest

# The saved ends of a real mounted cable (the record of BP_MountedCable_-
# Electric_C-584481319 in the user's game, 2026-12-17, bytes 2245..3320): two
# VoyageSocketRef in the game's tagged property stream.
REAL_ENDS = (pathlib.Path(__file__).parent / "placed_ends.hex").read_text(encoding="ascii").strip()

SETUP = '''
local addr = 0
CLASSES = {}
function class(path, super)
    local c = { path = path, super = super, valid = true }
    function c:IsValid() return self.valid end
    CLASSES[path] = c
    return c
end
class("/Script/Engine.Pawn")
class("/Script/Voyage.ModulesConnectCable")
class("/Script/Voyage.VoyageDynamicMeshActor")
class("/Script/Voyage.VoyageEquipmentActor")
class("/Script/Voyage.VoyageModuleComponent")
class("/Script/Voyage.PhysicsGrabComponent")
class("/Script/Voyage.VoyageBaseInventoryComponent")
class("/Script/Voyage.VoyageWeatherVolume")
class("/Script/Voyage.ModuleSocketComponent")
class("/Script/Engine.SceneComponent")
local persistC = class("/Script/Voyage.VoyagePersistentActorComponent")
CABLE_PATH = "/Game/Cable/BP_MountedCable_Electric.BP_MountedCable_Electric_C"
class(CABLE_PATH)
function StaticFindObject(path) return CLASSES[path] end
function FName(s) return s end

-- Transforms as translations only: enough to see what is relative to what.
local function tf(l) return { Translation = { X = l.X, Y = l.Y, Z = l.Z }, Rotation = { X = 0, Y = 0, Z = 0, W = 1 } } end
local kml = { valid = true }
function kml:IsValid() return true end
function kml:MakeRelativeTransform(a, b)
    return tf({ X = a.Translation.X - b.Translation.X, Y = a.Translation.Y - b.Translation.Y, Z = a.Translation.Z - b.Translation.Z })
end
function kml:Quat_Rotator() return { Pitch = 0, Yaw = 0, Roll = 0 } end
function kml:MakeTransform(l) return tf(l) end
function kml:ComposeTransforms(a, b)
    return tf({ X = a.Translation.X + b.Translation.X, Y = a.Translation.Y + b.Translation.Y, Z = a.Translation.Z + b.Translation.Z })
end
CLASSES["/Script/Engine.Default__KismetMathLibrary"] = kml

function obj(t)
    addr = addr + 1
    t.addr, t.valid = addr, true
    function t:IsValid() return self.valid end
    function t:GetAddress() return self.addr end
    return t
end
-- A component of an actor: its class path, name and place.
function comp(owner, cls, name, loc)
    local c = obj({ cls = cls, name = name, loc = loc or { X = 0, Y = 0, Z = 0 } })
    function c:GetOwner() return owner end
    function c:GetFName() return { ToString = function() return name end } end
    function c:K2_GetComponentToWorld() return tf(self.loc) end
    function c:K2_GetComponentLocation() return self.loc end
    owner.parts[#owner.parts + 1] = c
    return c
end
CALLS = {}
-- An actor of a class name with the given base classes and components.
function actor(name, x, isa, comps)
    local a = obj({ isa = isa or {}, comps = comps or {}, loc = { X = x or 0, Y = 0, Z = 0 }, parts = {} })
    local root = obj({ IsSimulatingPhysics = function() return a.loose == true end })
    a.RootComponent = root
    function root:GetAttachParent() return a.parent end
    function root:K2_GetComponentToWorld() return tf(a.loc) end
    function root:K2_SetRelativeLocationAndRotation(l) CALLS[#CALLS + 1] = "rel" a.rel = l end
    function a:GetClass()
        return { GetFName = function() return { ToString = function() return name end } end,
            GetFullName = function() return "BlueprintGeneratedClass " .. CABLE_PATH end }
    end
    function a:GetFullName() return name .. " /Game/Maps/World.World:PersistentLevel." .. a.fname end
    function a:IsA(c) for _, p in ipairs(self.isa) do if p == c.path then return true end end return false end
    function a:GetComponentByClass(c)
        if c.path == persistC.path then return self.pc end
        if c.path == "/Script/Voyage.VoyageModuleComponent" and self.module then return self.module end
        for _, p in ipairs(self.comps) do if p == c.path then return obj({}) end end
        return nil
    end
    function a:K2_GetComponentsByClass(c)
        local out = {}
        for _, p in ipairs(self.parts) do
            if c.path == "/Script/Engine.SceneComponent" or p.cls == c.path then out[#out + 1] = p end
        end
        return out
    end
    function a:K2_GetActorLocation() return self.loc end
    function a:GetAttachParentActor() return nil end
    function a:GetTransform() return tf(self.loc) end
    function a:K2_AttachToComponent(p) CALLS[#CALLS + 1] = "attach" a.parent = p end
    a.fname = name .. "_2147480000"
    function a:GetFName() return { ToString = function() return a.fname end } end
    a.pc = obj({ PersistentUniqueId = 0, PersistentUniqueIdRuntime = 0 })
    function a.pc:GetOwner() return a end
    return a
end

PAWN = obj({})
function PAWN:K2_GetActorLocation() return { X = 0, Y = 0, Z = 0 } end
PC = { Pawn = PAWN }

WORLD = obj({})
SUB = obj({ SavedLargestRuntimeId = -9223372028849323696 })
function SUB:GetOuter() return WORLD end
SPAWNED = {}
NEXT_ACTOR = nil
function SUB:SpawnRuntimeActorFromClass(w, cls, tmpl, t, flags, owner, cb)
    CALLS[#CALLS + 1] = "spawn"
    SPAWNED[#SPAWNED + 1] = { world = w.addr, cls = cls.path, at = t.Translation }
    local a = NEXT_ACTOR
    NEXT_ACTOR = nil
    return a
end

-- The DLL: handles, the follower, ends, sockets and the save record calls.
MADE, HANDLES, ENDS, SOCKETS = {}, {}, {}, {}
SPAWNERS = {}
local nextH = 0
PROPS, RESTORED = {}, {}
PROPS_OK, RESTORE_OK = true, true
package.loaded.native = {
    first = function() return SUB end,
    follow = function() return { } end,
    made = function() local t = MADE MADE = {} return t end,
    keep = function(o) nextH = nextH + 1 HANDLES[nextH] = o return nextH end,
    get = function(h) local o = HANDLES[h] return o and o.valid and o or nil end,
    release = function(h) HANDLES[h] = nil end,
    watchEnd = function(a, fn) ENDS[a.addr] = fn return a.addr end,
    unwatchEnd = function() end,
    all = function(c) if c == "VoyagePersistentRuntimeActorComponent" then return SPAWNERS end return SOCKETS end,
    persistOn = true,
    saveBytes = function(s, c) local b = RECORD[c.addr] if b then return b end return nil, "no record" end,
    applyProps = function(s, a, b)
        CALLS[#CALLS + 1] = "props"
        PROPS[#PROPS + 1] = { actor = a.addr, bytes = b }
        if PROPS_OK then return true end
        return nil, "refused"
    end,
    restore = function(s, a, id)
        CALLS[#CALLS + 1] = "restore"
        RESTORED[#RESTORED + 1] = { actor = a.addr, id = id }
        return RESTORE_OK
    end,
}
RECORD = {}         -- component address -> bytes the game would save

-- props.lua's id names, as far as used here.
ALIAS, JOIN, OWN, MUTED = {}, {}, {}, {}
BYID = {}
package.loaded.props = {
    wire = function(id) if OWN[id] then return "g" .. id end return id end,
    stableId = function(pc) if pc.PersistentUniqueId == 0 then return nil end return tostring(pc.PersistentUniqueId) end,
    registerOwn = function(id) OWN[id] = true end,
    isOwnNew = function(id) return OWN[id] == true end,
    isCopy = function(id) for _, l in pairs(ALIAS) do if l == id then return true end end return false end,
    findByIdNow = function(id) return BYID[id] end,
    findById = function(id) return BYID[id] end,
    alias = function(w, l) ALIAS[w] = l end,
    suppressGone = function(l) MUTED[#MUTED + 1] = l end,
    nameForJoiners = function(l, w) JOIN[l] = w end,
}
DESTROYED, KEPT_OUT = {}, {}
package.loaded.persist = {
    destroy = function(a) DESTROYED[#DESTROYED + 1] = a.addr a.valid = false return "persistent" end,
    tell = function(a) CALLS[#CALLS + 1] = "tell" return true end,
    keepOut = function(a) KEPT_OUT[#KEPT_OUT + 1] = a.addr return true end,
}
-- assets.lua: a class not here yet loads beside the game.
LOADING, BROKEN = {}, {}
package.loaded.assets = {
    want = function(path) LOADING[path] = true return nil end,
    failed = function(path) return BROKEN[path] == true end,
}
-- power.lua's keys for things and sockets.
KEYS, SOCKKEYS = {}, {}
package.loaded.power = {
    keyOf = function(a) return a.key end,
    resolveKey = function(k) return KEYS[k] end,
    findSocket = function(k) return SOCKKEYS[k] end,
    socketKeyOf = function(s) return s:GetOwner().key .. "#" .. s.name end,
}
HOST = false
sent = {}
LOGGED = {}
placed = require("placed")
placed.CFG.ENABLED = true
placed.init({ send = function(...) sent[#sent + 1] = table.concat({ ... }, ">") end, isHost = function() return HOST end },
    function(f, ...) LOGGED[#LOGGED + 1] = string.format(f, ...) end, function() return PC end)
NEW_ID = -9223372028849323000
OLD_ID = -9223372031058050083

-- The boat: a thing with a save id and its VehicleMesh at x = 1000.
BOAT = actor("BP_Boat_Barge_C", 1000)
BOAT.pc.PersistentUniqueId = 555
BOAT.key = "i555"
VEHICLE = comp(BOAT, "/Script/Engine.SceneComponent", "VehicleMesh", { X = 1000, Y = 0, Z = 0 })

-- A thing made now in this game, its save id given and its record set.
-- rt: its runtime id, by default one above the save's largest (new).
function place(name, id, bytes, x, isa, comps, rt)
    local a = actor(name, x, isa, comps)
    a.pc.PersistentUniqueIdRuntime = rt or SUB.SavedLargestRuntimeId + 1
    a.pc.PersistentUniqueId = id
    RECORD[a.pc.addr] = bytes
    MADE[#MADE + 1] = a.pc
    return a
end

-- A saved end as the game's tagged property stream writes it (as in the
-- real record: name, type, header, size, flag byte, value).
local function key(s) return string.pack("<i4", #s + 1) .. s .. "\\0" end
local function field(name, typ, size, flag, value)
    return key(name) .. key(typ) .. string.pack("<i4", 0) .. string.pack("<i4", size) .. flag .. value
end
function savedEnd(anchor, module, socket, x, y, z)
    return key("SavedEnds") .. key("StructProperty") .. string.pack("<i4", 1) .. key("VoyageSocketRef") .. "\\0"
        .. field("AnchorId", "UInt64Property", 8, "\\0", string.pack("<i8", anchor))
        .. field("ModuleId", "UInt64Property", 8, "\\0", string.pack("<i8", module))
        .. field("SocketId", "UInt32Property", 4, "\\0", string.pack("<I4", socket))
        .. field("WorldLocation", "StructProperty", 24, "\\8", string.pack("<ddd", x, y, z))
        .. field("Direction", "EnumProperty", 1, "\\0", "\\1")
        .. key("None")
end
-- A module with a socket of that id, its runtime id and its address; here
-- (found by its keys) unless away.
function module(name, saveId, rt, address, socketId, loc, away)
    local m = actor(name, loc and loc.X or 0)
    m.pc.PersistentUniqueId, m.pc.PersistentUniqueIdRuntime = saveId, rt
    m.key = "i" .. saveId
    m.module = obj({ ModuleAddressCached = address })
    local s = comp(m, "/Script/Voyage.ModuleSocketComponent", "Socket", loc)
    s.SocketId = socketId
    s.ModuleOwner = { Get = function() return m.module end }
    if not away then KEYS[m.key], SOCKKEYS[m.key .. "#Socket"] = m, s end
    return m, s
end
'''


@pytest.fixture
def g(game):
    game.run(SETUP)

    def step(s=0.5):
        game.clock += s
        game.run("placed.tick()")
    game.step = step
    return game


def _sent(g):
    return list(g.eval("sent").values())


def _fields(line):
    return line.split(">")


def _settle(g):
    """Seen, read once, then unchanged for STABLE s: sent."""
    g.step()
    g.step(1.2)
    g.step(1.2)


def test_a_new_thing_on_the_boat_goes_out_with_its_place_relative_to_the_boat(g):
    g.run('c = place("BP_MountedCable_Electric_C", NEW_ID, "\\1\\2ab", 1200) c.parent = VEHICLE')
    _settle(g)
    s = _sent(g)
    assert len(s) == 1
    f = _fields(s[0])
    assert f[:4] == ["plc", "g-9223372028849323000", "/Game/Cable/BP_MountedCable_Electric.BP_MountedCable_Electric_C", "i555"]
    assert f[4] == "VehicleMesh"
    assert f[5:11] == ["200.000", "0.000", "0.000", "0.000", "0.000", "0.000"]
    assert f[11:] == ["-", "01026162", "-9223372028849323000"]


def test_a_thing_in_the_world_goes_out_with_its_world_place(g):
    g.run('place("BP_MountedCable_Electric_C", NEW_ID, "\\1", 700)')
    _settle(g)
    f = _fields(_sent(g)[0])
    assert f[3:6] == ["-", "-", "700.000"]


def test_one_being_built_goes_out_only_when_its_record_stays_the_same(g):
    # A long cable is built section by section after it is laid (user
    # 2026-12-17, "Wird gebaut 6/8"): its record changes until it is done.
    g.run('c = place("BP_MountedCable_Electric_C", NEW_ID, "\\1")')
    g.step()
    for b in ("\\2", "\\3", "\\4"):
        g.run('RECORD[c.pc.addr] = "%s"' % b)
        g.step(0.6)
    assert _sent(g) == []
    g.step(0.6)
    g.step(0.6)
    assert len(_sent(g)) == 1 and _fields(_sent(g)[0])[12] == "04"


@pytest.mark.parametrize("looks", [0, 1, 2])
def test_what_the_build_module_named_meanwhile_is_not_sent_as_well(g, looks):
    """Build test over all items, 2026-12-19: a mounted cable made from a
    blueprint went out as built and as placed; every guest had two of it."""
    g.run('place("BP_MountedCable_Electric_C", NEW_ID, "\\1", 700)')
    for _ in range(looks):
        g.step(0.4)
    g.run('OWN[tostring(NEW_ID)] = true')      # build.lua: "built" went out
    _settle(g)
    _settle(g)
    assert _sent(g) == []


def _wait_named(g):
    g.step()
    for _ in range(25):
        g.step(1)
    return [l for l in g.eval("LOGGED").values() if "sent by no module" in l]


ITEM = "/Script/Voyage.VoyageDynamicMeshActor"


def test_a_kind_no_module_sent_is_said_once(g):
    g.run('for i = 0, 1 do place("BP_New_C", NEW_ID + i, "\\1", 700, { "%s" }) end' % ITEM)
    said = _wait_named(g)
    assert len(said) == 1 and "BP_New_C" in said[0]
    assert _sent(g) == []


@pytest.mark.parametrize("named", ["OWN[tostring(NEW_ID)] = true", 'ALIAS["g2x1_-5"] = tostring(NEW_ID)'])
def test_a_kind_another_module_named_is_not_said(g, named):
    g.run('place("BP_New_C", NEW_ID, "\\1", 700, { "%s" })' % ITEM)
    g.step()
    g.step(1.1)                 # looked at, left to the other module
    g.run(named)                # which names it some seconds later
    assert _wait_named(g) == []


def test_weather_goes_by_its_own_names_and_is_not_said(g):
    g.run('place("WeatherVolumeActor_C", NEW_ID, "\\1", 700, nil, { "/Script/Voyage.VoyageWeatherVolume" })')
    assert _wait_named(g) == []


def test_what_the_world_streams_in_from_the_save_is_not_sent(g):
    g.run('place("BP_MountedCable_Electric_C", NEW_ID, "x", 0, nil, nil, SUB.SavedLargestRuntimeId - 31478)')
    _settle(g)
    assert _sent(g) == []


@pytest.mark.parametrize("isa,comps,loose", [
    ('{ "/Script/Engine.Pawn" }', '{}', False),
    ('{ "/Script/Voyage.ModulesConnectCable" }', '{}', False),
    ('{ "/Script/Voyage.VoyageDynamicMeshActor" }', '{}', False),
    ('{}', '{ "/Script/Voyage.VoyageModuleComponent" }', False),
    ('{}', '{ "/Script/Voyage.PhysicsGrabComponent" }', False),
    ('{}', '{ "/Script/Voyage.VoyageBaseInventoryComponent" }', False),
    ('{}', '{ "/Script/Voyage.VoyageWeatherVolume" }', False),
    ('{}', '{}', True),
])
def test_what_other_modules_send_is_left_to_them(g, isa, comps, loose):
    g.run('a = place("BP_Something_C", NEW_ID, "x", 0, %s, %s) a.loose = %s' % (isa, comps, "true" if loose else "false"))
    _settle(g)
    assert _sent(g) == []


def test_a_blueprint_and_a_far_thing_are_not_sent(g):
    g.run('place("BP_Location_Fabricator_C", NEW_ID, "x")')
    g.run('place("BP_MountedCable_Electric_C", NEW_ID + 1, "x", 5000)')
    _settle(g)
    assert _sent(g) == []


def test_a_thing_waits_for_its_runtime_id(g):
    g.run('a = place("BP_MountedCable_Electric_C", NEW_ID, "\\1") a.pc.PersistentUniqueIdRuntime = 0')
    _settle(g)
    assert _sent(g) == []
    g.run("a.pc.PersistentUniqueIdRuntime = SUB.SavedLargestRuntimeId + 3")
    _settle(g)
    assert len(_sent(g)) == 1


def test_a_thing_waits_for_its_save_id(g):
    g.run('a = place("BP_MountedCable_Electric_C", 0, "\\1")')
    _settle(g)
    assert _sent(g) == []
    g.run("a.pc.PersistentUniqueId = NEW_ID")
    _settle(g)
    assert _fields(_sent(g)[0])[1] == "g-9223372028849323000"


def test_a_new_thing_with_a_small_save_id_is_still_sent(g):
    # User 2026-12-17: the mounted cable's save id was smaller than the save's
    # largest runtime id; new is told by its runtime id, which is counted up.
    g.run('place("BP_MountedCable_Electric_C", OLD_ID, "\\1")')
    _settle(g)
    assert _fields(_sent(g)[0])[1] == "g-9223372031058050083"


def test_a_newer_state_goes_out_once_and_an_unchanged_one_not(g):
    g.run('a = place("BP_MountedCable_Electric_C", NEW_ID, "\\1")')
    _settle(g)
    g.step(1.2)
    assert len(_sent(g)) == 1
    g.run('RECORD[a.pc.addr] = "\\1\\2"')
    g.step(1.2)
    g.step(1.2)
    assert len(_sent(g)) == 2 and _fields(_sent(g)[1])[12] == "0102"


def test_taken_away_here_goes_out_and_streamed_out_does_not(g):
    g.run('a = place("BP_MountedCable_Electric_C", NEW_ID, "\\1") b = place("BP_MountedCable_Gas_C", NEW_ID + 1, "\\2")')
    _settle(g)
    g.run("ENDS[a.addr](0) ENDS[b.addr](2)")
    assert _sent(g)[2:] == ["plcx>g-9223372028849323000"]


def test_taken_away_goes_out_under_the_name_it_was_sent_by(g):
    """props.lua hears the end first and gives the name back: asked then, it is
    the bare save id, another thing's in the other games (2026-12-19)."""
    g.run('a = place("BP_MountedCable_Electric_C", NEW_ID, "\\1")')
    _settle(g)
    assert _fields(_sent(g)[0])[1] == "g-9223372028849323000"
    g.run("for id in pairs(OWN) do OWN[id] = nil end ENDS[a.addr](0)")
    assert _sent(g)[1:] == ["plcx>g-9223372028849323000"]


def test_without_the_dll_calls_nothing_is_sent(g):
    g.run("package.loaded.native.persistOn = false")
    g.run('place("BP_MountedCable_Electric_C", NEW_ID, "x")')
    _settle(g)
    assert _sent(g) == []


def test_off_sends_nothing_and_takes_nothing(g):
    g.run('placed.CFG.ENABLED = false')
    g.run('place("BP_MountedCable_Electric_C-1", NEW_ID, "\\1\\2", 100)')
    for _ in range(6):
        g.step()
    assert _sent(g) == []
    assert g.eval('placed.handle({"plc", "g1", "BP_X_C", from = 2})') is True
    assert g.eval('placed.handle({"plcx", "g1", from = 2})') is True


# The saved ends.

def test_the_saved_ends_of_a_real_cable_are_read(g):
    g.run('REAL = placed.unhex("%s") E = placed.ends(REAL)' % REAL_ENDS)
    assert g.eval("#E") == 2
    assert g.eval("E[1].anchor") == -9223372028849323349      # 0x80000001dd2982ab, the module's runtime id
    assert g.eval("E[1].module") == -9223372026125137347      # 0x800000027f894a3d, its ModuleAddressCached
    assert g.eval("E[1].socket") == 3819437599
    assert g.eval("E[2].anchor") == -9223372028849374125
    assert g.eval("E[2].module") == -9223372026750322004
    assert g.eval("E[2].socket") == 2153453197
    assert g.eval('(string.unpack("<d", REAL, E[1].worldAt))') == pytest.approx(897691.3846901403)
    assert g.eval('(string.unpack("<d", REAL, E[2].worldAt + 16))') == pytest.approx(444.78761818263706)


def test_a_record_without_ends_or_with_odd_sizes_has_none(g):
    assert g.eval('#placed.ends("abc")') == 0
    # The size before the anchor says 4, not 8: not taken.
    g.run('local r = savedEnd(1, 2, 3, 0, 0, 0) local k = string.pack("<i4", 8) '
          'local at = r:find(k, 1, true) BAD = r:sub(1, at - 1) .. string.pack("<i4", 4) .. r:sub(at + 4)')
    assert g.eval("#placed.ends(BAD)") == 0


def test_the_sender_names_the_sockets_its_ends_are_plugged_into(g):
    # The socket with the end's id where the record has the end: the same id
    # is on every module of a kind, and the boat's own sockets have no
    # runtime id (AnchorId 0, read live 2026-12-17).
    g.run('ma, sa = module("BP_Extender_C", 901, 11, 1111, 7, { X = 1100, Y = 0, Z = 0 })')
    g.run('mb, sb = module("BP_Lamp_C", 902, 12, 2222, 9, { X = 1300, Y = 0, Z = 0 })')
    g.run('mo, so = module("BP_Other_C", 903, 99, 3333, 9, { X = 1500, Y = 0, Z = 0 })')
    g.run('SOCKETS = { sa, so, sb }')
    g.run('c = place("BP_MountedCable_Electric_C", NEW_ID, "x" .. savedEnd(0, 1111, 7, 1108, 0, 0) .. savedEnd(12, 2222, 9, 1300, 0, 8) .. "y", 1200)')
    _settle(g)
    assert _fields(_sent(g)[0])[11] == "i901#Socket;i902#Socket"


def test_an_end_not_found_is_sent_as_unknown(g):
    # No socket of that id, or none near where the record has the end.
    g.run('ma, sa = module("BP_Extender_C", 901, 11, 1111, 7, { X = 500, Y = 0, Z = 0 }) SOCKETS = { sa }')
    g.run('c = place("BP_MountedCable_Electric_C", NEW_ID, savedEnd(11, 1111, 7, 1, 2, 3), 100)')
    _settle(g)
    assert _fields(_sent(g)[0])[11] == "-"


UNDER_WAY = """
ma, sa = module("BP_Port_C", 901, 11, 1111, 7, { X = 1100, Y = 0, Z = 0 })
mb, sb = module("BP_Port_C", 902, 12, 2222, 7, { X = 1300, Y = 0, Z = 0 })
SOCKETS = { sa, sb }
local kml = StaticFindObject("/Script/Engine.Default__KismetMathLibrary")
function kml:TransformLocation(t, l) return { X = t.Translation.X + l.X, Y = t.Translation.Y + l.Y, Z = t.Translation.Z + l.Z } end
-- Laid 50 m back; the boat has sailed on since, the cable with it.
bytes = savedEnd(11, 1111, 7, -3900, 0, 0) .. savedEnd(12, 2222, 7, -3700, 0, 0)
c = place("BP_MountedCable_Data_C", NEW_ID, bytes, 1100)
c.SocketTransformB = { Translation = { X = 200, Y = 0, Z = 0 } }
"""


def test_the_ends_of_a_cable_laid_under_way_are_found_where_it_is_now(g):
    # User 2027-01-02: looked for where the boat was as the cable was saved.
    g.run(UNDER_WAY)
    _settle(g)
    assert _fields(_sent(g)[0])[11] == "i901#Socket;i902#Socket"


def test_an_end_not_found_now_keeps_the_socket_it_was_found_in(g):
    g.run(UNDER_WAY)
    _settle(g)
    g.run('SOCKETS = { sa } RECORD[c.pc.addr] = bytes .. "x"')
    g.step(1.2)
    assert _fields(_sent(g)[1])[11] == "i901#Socket;i902#Socket"


# The receiver.

def _plc(wire="h-5", parent="i555", part="VehicleMesh", rel=("200", "0", "0"), ends="-", record="0102ff", raw="-5", frm=1):
    fields = ["plc", "1", wire, "/Game/Cable/BP_MountedCable_Electric.BP_MountedCable_Electric_C", parent, part,
              rel[0], rel[1], rel[2], "0", "0", "0", ends, record, raw]
    return "{ %s, from = %d }" % (", ".join('"%s"' % f for f in fields), frm)


def test_one_that_came_is_made_the_tested_way_at_its_place_on_the_boat(g):
    g.run('KEYS["i555"] = BOAT')
    g.run('NEXT_ACTOR = actor("BP_MountedCable_Electric_C") NEXT_ACTOR.pc.PersistentUniqueId = 77 c = NEXT_ACTOR')
    assert g.eval('placed.handle(%s)' % _plc())
    # Spawned of its class where the boat is here now plus the relative place,
    # then the properties, fastened at the same relative place, then restored.
    assert list(g.eval("CALLS").values()) == ["spawn", "props", "attach", "rel", "tell", "restore"]
    assert g.eval("SPAWNED[1].cls") == "/Game/Cable/BP_MountedCable_Electric.BP_MountedCable_Electric_C"
    assert g.eval("SPAWNED[1].at.X") == 1200 and g.eval("SPAWNED[1].world") == g.eval("WORLD.addr")
    assert g.eval("c.parent == VEHICLE") and g.eval("c.rel.X") == 200
    assert g.eval('PROPS[1].bytes == "\\1\\2\\255"') and g.eval('PROPS[1].bytes == "\\1\\2\\255"')
    assert g.eval("RESTORED[1].id") == 77
    assert g.eval('ALIAS["h-5"]') == "77"
    assert g.eval("#KEPT_OUT") == 1 and g.eval("next(JOIN)") is None


def test_at_the_host_a_copy_is_real_and_named_for_joiners(g):
    g.run('HOST = true KEYS["i555"] = BOAT')
    g.run('NEXT_ACTOR = actor("BP_MountedCable_Electric_C") NEXT_ACTOR.pc.PersistentUniqueId = 77')
    g.run('placed.handle(%s)' % _plc(wire="g-5", frm=2))
    assert g.eval("#KEPT_OUT") == 0 and g.eval('JOIN["77"]') == "g-5"


def test_one_in_the_world_is_made_at_its_world_place(g):
    g.run('NEXT_ACTOR = actor("BP_MountedCable_Electric_C") NEXT_ACTOR.pc.PersistentUniqueId = 77 c = NEXT_ACTOR')
    g.run('placed.handle(%s)' % _plc(parent="-", part="-", rel=("700", "1", "2")))
    assert list(g.eval("CALLS").values()) == ["spawn", "props", "restore"]
    assert g.eval("SPAWNED[1].at.X") == 700 and g.eval("c.parent") is None


def test_an_end_whose_socket_has_another_number_here_gets_this_games(g):
    """User 2026-12-20: a number display fed through a cable extender a guest
    had built showed nothing at the host. Both logs: "socket ...#VoyageModuleSocketView3
    here has id 1477380955, the record 1024537791: end left as it came", the
    cable stayed unplugged there. A socket of what a player built has another
    number in each game; the game looks an end's socket up by it."""
    g.run('KEYS["i555"] = BOAT ma = module("BP_Extender_C", 901, 31, 3111, 1477380955, { X = 1100, Y = 5, Z = 6 })')
    g.run('REC = "x" .. savedEnd(11, 1111, 1024537791, 1, 2, 3) .. "y"')
    g.run('NEXT_ACTOR = actor("BP_MountedCable_Electric_C") NEXT_ACTOR.pc.PersistentUniqueId = 77')
    g.run('placed.handle(%s)' % _plc(ends="i901#Socket", record=g.eval("placed.hex(REC)")))
    g.run("E = placed.ends(PROPS[1].bytes)")
    # The whole end is this game's: the socket's number, its thing, its module, its place.
    assert [g.eval("E[1].socket"), g.eval("E[1].anchor"), g.eval("E[1].module")] == [1477380955, 31, 3111]
    assert g.eval('(string.unpack("<ddd", PROPS[1].bytes, E[1].worldAt))') == 1100
    assert g.eval("#PROPS[1].bytes") == g.eval("#REC")
    assert g.eval("PROPS[1].bytes:sub(1, 1) .. PROPS[1].bytes:sub(-1)") == "xy"


def test_a_copy_at_a_socket_with_another_number_waits_while_that_socket_holds_something_else(g):
    # It is plugged in here now, so the socket must be free as for any other copy.
    g.run('KEYS["i555"] = BOAT')
    g.run('ma, sa = module("BP_Extender_C", 901, 31, 3111, 8)')
    g.run('mb, sb = module("BP_Pump_C", 902, 32, 3222, 9)')
    g.run('mx, sx = module("BP_Tank_C", 903, 33, 3333, 5)')
    g.run('JOINED = { [sa] = sx } for _, s in ipairs({ sa, sb, sx }) do function s:GetConnectedSocket() return JOINED[self] end end')
    g.run('REC = savedEnd(11, 1111, 7, 1, 2, 3) .. savedEnd(12, 2222, 9, 4, 5, 6)')
    g.run('NEXT_ACTOR = actor("BP_MountedCable_Electric_C") NEXT_ACTOR.pc.PersistentUniqueId = 77')
    g.run('placed.handle(%s)' % _plc(wire="g3-5", ends="i901#Socket;i902#Socket", record=g.eval("placed.hex(REC)"), frm=3))
    assert g.eval("#SPAWNED") == 0
    g.run("JOINED[sa] = nil")
    g.step(1.2)
    assert g.eval("#SPAWNED") == 1


def test_an_end_whose_sockets_number_cannot_be_read_is_left_as_it_came(g):
    g.run('KEYS["i555"] = BOAT ma, sa = module("BP_Extender_C", 901, 31, 3111, 8) sa.SocketId = nil')
    g.run('REC = savedEnd(11, 1111, 7, 1, 2, 3)')
    g.run('NEXT_ACTOR = actor("BP_MountedCable_Electric_C") NEXT_ACTOR.pc.PersistentUniqueId = 77')
    g.run('placed.handle(%s)' % _plc(ends="i901#Socket", record=g.eval("placed.hex(REC)")))
    assert g.eval("PROPS[1].bytes == REC")


def test_its_ends_get_this_games_numbers(g):
    # Here the two modules have other runtime ids and addresses than in the
    # placer's game, and their sockets are where they are here.
    g.run('KEYS["i555"] = BOAT')
    g.run('ma = module("BP_Extender_C", 901, 31, 3111, 7, { X = 1100, Y = 5, Z = 6 })')
    g.run('mb = module("BP_Lamp_C", 902, 32, 3222, 9, { X = 1300, Y = 7, Z = 8 })')
    # The first end on one of the boat's own sockets: no runtime id, and none here.
    g.run('REC = "x" .. savedEnd(0, 1111, 7, 1, 2, 3) .. savedEnd(12, 2222, 9, 4, 5, 6) .. "y"')
    g.run('NEXT_ACTOR = actor("BP_MountedCable_Electric_C") NEXT_ACTOR.pc.PersistentUniqueId = 77')
    g.run('placed.handle(%s)' % _plc(ends="i901#Socket;i902#Socket", record=g.eval("placed.hex(REC)")))
    g.run("E = placed.ends(PROPS[1].bytes)")
    assert g.eval("#E") == 2
    assert [g.eval("E[1].anchor"), g.eval("E[1].module"), g.eval("E[1].socket")] == [0, 3111, 7]
    assert [g.eval("E[2].anchor"), g.eval("E[2].module"), g.eval("E[2].socket")] == [32, 3222, 9]
    assert g.eval('(select(2, string.unpack("<ddd", PROPS[1].bytes, E[2].worldAt)))') == 7
    assert g.eval("#PROPS[1].bytes") == g.eval("#REC")


def test_it_waits_for_its_boat_and_is_made_once_the_boat_is_here(g):
    g.run('NEXT_ACTOR = actor("BP_MountedCable_Electric_C") NEXT_ACTOR.pc.PersistentUniqueId = 77')
    g.run('placed.handle(%s)' % _plc())
    assert g.eval("#SPAWNED") == 0
    g.step(1.2)
    assert g.eval("#SPAWNED") == 0
    g.run('KEYS["i555"] = BOAT')
    g.step(1.2)
    assert g.eval("#SPAWNED") == 1 and g.eval('ALIAS["h-5"]') == "77"


def test_it_waits_for_a_module_its_end_is_plugged_into(g):
    g.run('KEYS["i555"] = BOAT')
    g.run('REC = savedEnd(11, 1111, 7, 1, 2, 3)')
    g.run('NEXT_ACTOR = actor("BP_MountedCable_Electric_C") NEXT_ACTOR.pc.PersistentUniqueId = 77')
    g.run('placed.handle(%s)' % _plc(ends="i901#Socket", record=g.eval("placed.hex(REC)")))
    assert g.eval("#SPAWNED") == 0
    g.run('ma = module("BP_Extender_C", 901, 31, 3111, 7)')
    g.step(1.2)
    assert g.eval("#SPAWNED") == 1


def test_taken_away_while_waiting_is_never_made(g):
    g.run('NEXT_ACTOR = actor("BP_MountedCable_Electric_C") NEXT_ACTOR.pc.PersistentUniqueId = 77')
    g.run('placed.handle(%s)' % _plc())
    g.run('placed.handle({ "plcx", "1", "h-5", from = 1 })')
    g.run('KEYS["i555"] = BOAT')
    g.step(1.2)
    assert g.eval("#SPAWNED") == 0


def test_a_newer_state_makes_the_copy_anew_without_a_word_back(g):
    g.run('KEYS["i555"] = BOAT')
    g.run('NEXT_ACTOR = actor("BP_MountedCable_Electric_C") NEXT_ACTOR.pc.PersistentUniqueId = 77 c1 = NEXT_ACTOR')
    g.run('placed.handle(%s)' % _plc())
    g.run('NEXT_ACTOR = actor("BP_MountedCable_Electric_C") NEXT_ACTOR.pc.PersistentUniqueId = 78 c2 = NEXT_ACTOR')
    g.run('placed.handle(%s)' % _plc(record="0a0b"))
    assert g.eval("DESTROYED[1]") == g.eval("c1.addr")
    # Nor as the placer's thing gone (props): the host lost four cables so
    # when its save sent them anew (user 2026-12-18).
    assert list(g.eval("MUTED").values()) == ["77"]
    g.run("ENDS[c1.addr](0)")
    assert _sent(g) == []
    assert g.eval('PROPS[2].bytes == "\\10\\11"') and g.eval('ALIAS["h-5"]') == "78"


def test_a_copy_the_game_refuses_is_taken_away_again(g):
    g.run('KEYS["i555"] = BOAT RESTORE_OK = false')
    g.run('NEXT_ACTOR = actor("BP_MountedCable_Electric_C") NEXT_ACTOR.pc.PersistentUniqueId = 77 c = NEXT_ACTOR')
    g.run('placed.handle(%s)' % _plc())
    assert g.eval("DESTROYED[1]") == g.eval("c.addr") and g.eval('ALIAS["h-5"]') is None
    g.run('RESTORE_OK, PROPS_OK = true, false')
    g.run('NEXT_ACTOR = actor("BP_MountedCable_Electric_C") NEXT_ACTOR.pc.PersistentUniqueId = 78 d = NEXT_ACTOR')
    g.run('placed.handle(%s)' % _plc())
    assert g.eval("DESTROYED[2]") == g.eval("d.addr") and g.eval("#RESTORED") == 1


def test_a_class_not_loaded_here_is_loaded_beside_the_game_and_then_made(g):
    g.run('C = CLASSES[CABLE_PATH] CLASSES[CABLE_PATH] = nil KEYS["i555"] = BOAT')
    g.run('NEXT_ACTOR = actor("BP_MountedCable_Electric_C") NEXT_ACTOR.pc.PersistentUniqueId = 77')
    g.run('placed.handle(%s)' % _plc())
    assert g.eval("#SPAWNED") == 0 and g.eval("LOADING[CABLE_PATH]")
    g.run('CLASSES[CABLE_PATH] = C')
    g.step(1.2)
    assert g.eval("#SPAWNED") == 1


def test_a_class_that_will_not_load_makes_nothing(g):
    g.run('CLASSES[CABLE_PATH] = nil BROKEN[CABLE_PATH] = true KEYS["i555"] = BOAT')
    g.run('placed.handle(%s)' % _plc())
    g.step(1.2)
    assert g.eval("#SPAWNED") == 0


def test_broken_hex_makes_nothing(g):
    g.run('KEYS["i555"] = BOAT')
    g.run('placed.handle(%s)' % _plc(record="0g"))
    g.run('placed.handle(%s)' % _plc(record="012"))
    assert g.eval("#SPAWNED") == 0


def test_a_copy_made_here_is_not_sent_back(g):
    g.run('KEYS["i555"] = BOAT')
    g.run('NEXT_ACTOR = actor("BP_MountedCable_Electric_C") NEXT_ACTOR.pc.PersistentUniqueId = NEW_ID + 5')
    g.run('NEXT_ACTOR.pc.PersistentUniqueIdRuntime = SUB.SavedLargestRuntimeId + 9')
    g.run('RECORD[NEXT_ACTOR.pc.addr] = "z" MADE[1] = NEXT_ACTOR.pc')
    g.run('placed.handle(%s)' % _plc())
    _settle(g)
    assert _sent(g) == []


def test_taken_away_elsewhere_goes_here_and_is_not_echoed(g):
    g.run('KEYS["i555"] = BOAT')
    g.run('NEXT_ACTOR = actor("BP_MountedCable_Electric_C") NEXT_ACTOR.pc.PersistentUniqueId = 77 c = NEXT_ACTOR')
    g.run('placed.handle(%s)' % _plc())
    g.run('placed.handle({ "plcx", "1", "h-5", from = 1 })')
    assert g.eval("DESTROYED[1]") == g.eval("c.addr")
    g.run("ENDS[c.addr](0)")
    assert _sent(g) == []


def test_the_placers_own_thing_taken_elsewhere_goes_here_too(g):
    g.run('a = place("BP_MountedCable_Electric_C", NEW_ID, "\\1") BYID["g-9223372028849323000"] = a.pc')
    _settle(g)
    g.run('placed.handle({ "plcx", "2", "g-9223372028849323000", from = 2 })')
    assert g.eval("DESTROYED[1]") == g.eval("a.addr")
    g.run("ENDS[a.addr](0)")
    assert len(_sent(g)) == 1


def test_a_copy_taken_away_here_goes_everywhere(g):
    g.run('KEYS["i555"] = BOAT')
    g.run('NEXT_ACTOR = actor("BP_MountedCable_Electric_C") NEXT_ACTOR.pc.PersistentUniqueId = 77 c = NEXT_ACTOR')
    g.run('placed.handle(%s)' % _plc())
    g.run("ENDS[c.addr](0)")
    assert _sent(g) == ["plcx>h-5"]


# A copy the game itself throws out ---------------------------------------------

def _hose(g, joined=None):
    """A hose from player 3 between the sockets of two modules that are here,
    and a third socket; joined: the socket the first one holds already."""
    g.run('KEYS["i555"] = BOAT')
    g.run('ma, sa = module("BP_Extender_C", 901, 31, 3111, 7)')
    g.run('mb, sb = module("BP_Pump_C", 902, 32, 3222, 9)')
    g.run('mx, sx = module("BP_Tank_C", 903, 33, 3333, 5)')
    g.run('JOINED = {} for _, s in ipairs({ sa, sb, sx }) do function s:GetConnectedSocket() return JOINED[self] end end')
    if joined:
        g.run('JOINED[sa] = %s' % joined)
    g.run('REC = savedEnd(11, 1111, 7, 1, 2, 3) .. savedEnd(12, 2222, 9, 4, 5, 6)')
    g.run('NEXT_ACTOR = actor("BP_MountedCable_Electric_C") NEXT_ACTOR.pc.PersistentUniqueId = 77 c = NEXT_ACTOR')
    g.run('placed.handle(%s)' % _plc(wire="g3-5", ends="i901#Socket;i902#Socket", record=g.eval("placed.hex(REC)"), frm=3))


def _errors(g):
    return [l for l in g.eval("LOGGED").values() if "cannot be plugged in here" in l]


def test_a_copy_whose_socket_holds_something_else_here_waits_for_the_socket(g):
    # Made at once the game threw it out three ticks later (see thrownOut).
    _hose(g, joined="sx")
    assert g.eval("#SPAWNED") == 0
    g.step(1.2)
    assert g.eval("#SPAWNED") == 0
    g.run("JOINED[sa] = nil")
    g.step(1.2)
    assert g.eval("#SPAWNED") == 1 and g.eval('ALIAS["g3-5"]') == "77"


def test_what_it_waits_for_is_said_with_both_sockets(g):
    g.run("placed.CFG.SAY_WAIT = 0")
    _hose(g, joined="sx")
    g.step(1.2)
    said = [l for l in g.eval("LOGGED").values() if "still waits for" in l]
    assert len(said) == 1 and "its socket i901#Socket to be free (joined to i903#Socket here)" in said[0]


def test_a_copy_the_game_threw_out_is_not_told_as_taken_away(g):
    # Its socket came to hold something else here: the game removes the copy
    # itself. Told as taken away, the placer's hose was gone in every game
    # (reports 20261219-204010).
    _hose(g)
    assert g.eval("#SPAWNED") == 1
    g.run("JOINED[sa] = sx")
    assert g.eval('placed.thrownOut("77")') is True         # props.lua asks as it ends
    g.run("c.valid = false ENDS[c.addr](0)")
    assert _sent(g) == []
    assert len(_errors(g)) == 1 and "its socket i901#Socket is joined to i903#Socket" in _errors(g)[0]
    # Made again once the socket is free, not before.
    g.run('NEXT_ACTOR = actor("BP_MountedCable_Electric_C") NEXT_ACTOR.pc.PersistentUniqueId = 78')
    g.step(1.2)
    assert g.eval("#SPAWNED") == 1
    g.run("JOINED[sa] = nil")
    g.step(1.2)
    assert g.eval("#SPAWNED") == 2 and g.eval('ALIAS["g3-5"]') == "78"


def test_at_the_host_too_a_copy_the_game_threw_out_is_kept_and_made_again(g):
    g.run("HOST = true")
    _hose(g)
    g.run("JOINED[sb] = sx c.valid = false ENDS[c.addr](0)")
    assert _sent(g) == [] and len(_errors(g)) == 1
    g.run('JOINED[sb] = nil NEXT_ACTOR = actor("BP_MountedCable_Electric_C") NEXT_ACTOR.pc.PersistentUniqueId = 78')
    g.step(1.2)
    assert g.eval("#SPAWNED") == 2


@pytest.mark.parametrize("state", ["", "JOINED[sa] = sb JOINED[sb] = sa"])
def test_a_plugged_in_copy_a_player_takes_away_here_still_goes_everywhere(g, state):
    # As the game ends it its sockets are free or still joined to each other.
    _hose(g)
    g.run(state)
    assert g.eval('placed.thrownOut("77")') is False
    g.run("c.valid = false ENDS[c.addr](0)")
    assert _sent(g) == ["plcx>g3-5"] and _errors(g) == []


def test_a_copy_unloaded_while_its_socket_holds_something_else_is_not_thrown_out(g):
    _hose(g)
    g.run("JOINED[sa] = sx c.valid = false ENDS[c.addr](3)")
    assert _sent(g) == [] and _errors(g) == []


def test_a_newer_state_is_not_held_back_by_the_sockets_of_its_older_copy(g):
    # The far end moved: the first socket is joined to the old far socket,
    # held by the copy that goes as the new one is made.
    _hose(g)
    g.run("JOINED[sa] = sb JOINED[sb] = sa")
    g.run('REC2 = savedEnd(11, 1111, 7, 1, 2, 3) .. savedEnd(13, 3333, 5, 4, 5, 6)')
    g.run('NEXT_ACTOR = actor("BP_MountedCable_Electric_C") NEXT_ACTOR.pc.PersistentUniqueId = 78')
    g.run('placed.handle(%s)' % _plc(wire="g3-5", ends="i901#Socket;i903#Socket", record=g.eval("placed.hex(REC2)"), frm=3))
    assert g.eval("#SPAWNED") == 2 and g.eval('ALIAS["g3-5"]') == "78"


def test_a_copy_in_one_socket_only_is_never_counted_as_thrown_out(g):
    # The game joins nothing then, and removes nothing.
    g.run('KEYS["i555"] = BOAT ma, sa = module("BP_Extender_C", 901, 31, 3111, 7) mx, sx = module("BP_Tank_C", 903, 33, 3333, 5)')
    g.run('function sa:GetConnectedSocket() return sx end')
    g.run('REC = savedEnd(11, 1111, 7, 1, 2, 3)')
    g.run('NEXT_ACTOR = actor("BP_MountedCable_Electric_C") NEXT_ACTOR.pc.PersistentUniqueId = 77 c = NEXT_ACTOR')
    g.run('placed.handle(%s)' % _plc(wire="g3-5", ends="i901#Socket", record=g.eval("placed.hex(REC)"), frm=3))
    assert g.eval("#SPAWNED") == 1 and g.eval('placed.thrownOut("77")') is False
    g.run("c.valid = false ENDS[c.addr](0)")
    assert _sent(g) == ["plcx>g3-5"]


def test_one_the_receiver_has_from_the_save_is_named_not_made(g):
    g.run('c = actor("BP_MountedCable_Electric_C") c.pc.PersistentUniqueId = 77 BYID["77"] = c.pc KEYS["i555"] = BOAT')
    g.run('placed.handle(%s)' % _plc(wire="h77", raw="77"))
    assert g.eval("#SPAWNED") == 0 and g.eval('ALIAS["h77"]') == "77"


def test_a_new_thing_here_with_the_same_number_is_another_one(g):
    """Two games number new things alike: 22 of 320 dropped batteries were taken for
    one the receiver had just dropped and never made there (2027-01-01)."""
    g.run("placed.tick()")                                      # the save's largest number is known from here on
    g.run('c = actor("BP_Module_BatteryLarge_C") c.pc.PersistentUniqueId = 77 BYID["77"] = c.pc KEYS["i555"] = BOAT')
    g.run('c.pc.PersistentUniqueIdRuntime = SUB.SavedLargestRuntimeId + 5')
    g.run('NEXT_ACTOR = actor("BP_MountedCable_Electric_C") NEXT_ACTOR.pc.PersistentUniqueId = 78')
    g.run('placed.handle(%s)' % _plc(wire="h77", raw="77"))
    assert g.eval("#SPAWNED") == 1 and g.eval('ALIAS["h77"]') == "78"


def test_what_is_left_of_a_thing_that_is_gone_is_not_the_same_one(g):
    g.run('c = actor("BP_MountedCable_Electric_C") c.pc.PersistentUniqueId = 77 BYID["77"] = c.pc KEYS["i555"] = BOAT')
    g.run('function c.pc:GetOwner() return { IsValid = function() return false end } end')
    g.run('NEXT_ACTOR = actor("BP_MountedCable_Electric_C") NEXT_ACTOR.pc.PersistentUniqueId = 78')
    g.run('placed.handle(%s)' % _plc(wire="h77", raw="77"))
    assert g.eval("#SPAWNED") == 1 and g.eval('ALIAS["h77"]') == "78"


def test_one_known_here_by_its_name_is_replaced_not_doubled(g):
    g.run('old = actor("BP_MountedCable_Electric_C") old.pc.PersistentUniqueId = 66 BYID["h-5"] = old.pc KEYS["i555"] = BOAT')
    g.run('NEXT_ACTOR = actor("BP_MountedCable_Electric_C") NEXT_ACTOR.pc.PersistentUniqueId = 77')
    g.run('placed.handle(%s)' % _plc())
    assert g.eval("#SPAWNED") == 1 and g.eval("old.valid") is False
    assert g.eval('ALIAS["h-5"]') == "77"


def test_one_known_here_by_its_name_stays_until_the_new_one_can_be_made(g):
    g.run('old = actor("BP_MountedCable_Electric_C") old.pc.PersistentUniqueId = 66 BYID["h-5"] = old.pc')
    g.run('placed.handle(%s)' % _plc())        # its boat is not here yet
    assert g.eval("#SPAWNED") == 0 and g.eval("old.valid") is True


def test_hex_both_ways(g):
    g.run('s = "" for i = 0, 255 do s = s .. string.char(i) end')
    assert g.eval("placed.unhex(placed.hex(s)) == s")


def test_a_cable_just_built_waits_for_its_record(g):
    # User's game 2026-12-17: none 1 s after it was built, there later.
    g.run('a = place("BP_MountedCable_Electric_C", NEW_ID, nil)')
    _settle(g)
    assert _sent(g) == []
    g.run('RECORD[a.pc.addr] = "\\1"')
    _settle(g)
    assert len(_sent(g)) == 1


def test_one_that_never_gets_a_record_is_dropped(g):
    g.run('a = place("BP_MountedCable_Electric_C", NEW_ID, nil)')
    for _ in range(130):
        g.step(1.0)
    g.run('RECORD[a.pc.addr] = "\\1"')
    _settle(g)
    assert _sent(g) == []


def test_a_record_too_large_is_not_read_again_every_second(g):
    # A world loaded anew after a respawn (user 2026-12-18): a swarm handler's
    # 2 MB record was read every second, 15 ms each, and never sent.
    g.run('''
        reads = 0
        local nat = require("native")
        local sb = nat.saveBytes
        nat.saveBytes = function(...) reads = reads + 1 return sb(...) end
        placed.CFG.MAX_HEX = 4 a = place("BP_MountedCable_Electric_C", NEW_ID, "\\1\\2\\3")
    ''')
    _settle(g)
    assert _sent(g) == []
    g.run('readsBefore = reads')
    for _ in range(4):
        g.step(1.2)
    assert g.eval('readsBefore') > 0 and g.eval('reads') == g.eval('readsBefore')


def test_a_long_cable_whose_origin_is_far_but_whose_length_reaches_the_player_is_sent(g):
    # User 2026-12-18: a fuel hose laid 33 m up a wall had its origin (first end)
    # at the top, 34.7 m from the player at the bottom; it was never sent.
    g.run('''c = place("BP_MountedCable_Fuel_Thick_C", NEW_ID, "\\1", 3470)
        function c:GetActorBounds(only, o, e) o.X, o.Y, o.Z = 1820, 0, 0 e.X, e.Y, e.Z = 1650, 30, 30 end''')
    _settle(g)
    assert len(_sent(g)) == 1



def test_a_record_rewritten_by_a_save_is_not_sent_again(g):
    # User 2026-12-18: each autosave sent every cable anew, one second after it.
    g.run('a = place("BP_MountedCable_Electric_C", NEW_ID, "\\1") SINCE = 999')
    g.run('function SUB:GetTimeSinceLastSave() return SINCE end')
    _settle(g)
    g.step(1.2)
    assert len(_sent(g)) == 1
    g.run('RECORD[a.pc.addr] = "\\1\\2" SINCE = 0.3')     # the game saved just now
    g.step(1.2)
    g.step(1.2)
    assert len(_sent(g)) == 1
    g.run('RECORD[a.pc.addr] = "\\1\\3" SINCE = 600 function SUB:HasPendingSaveGame() return WRITING end WRITING = true')
    g.step(1.2)                                         # still being written: 2 s at a guest (2027-01-02)
    assert len(_sent(g)) == 1
    g.run('RECORD[a.pc.addr] = "\\1\\4" WRITING = false')  # a real change later
    g.step(1.2)
    assert len(_sent(g)) == 2


PC_IN_WORLD = 'function PC:IsValid() return true end function PC:GetFullName() return "PC /Game/Maps/World.World:PersistentLevel.PC_1" end '


def test_a_thing_of_the_level_is_never_sent_however_near(g):
    # Reports 2026-12-18: lamps, containers, spawners and vault units of a
    # cell that streamed in were "new"; only the 30 m kept them from going out.
    g.run(PC_IN_WORLD + """
        a = place("BP_HumanSeedVaultUnit2_C", NEW_ID, "x")
        function a:GetFullName() return "BP_HumanSeedVaultUnit2_C /Game/Maps/World/_Generated_/CELL1.World:PersistentLevel.BP_HumanSeedVaultUnit2_C_UAID_1" end
        place("BP_MountedCable_Electric_C", NEW_ID + 1, "y")""")
    _settle(g)
    s = _sent(g)
    assert len(s) == 1 and _fields(s[0])[12] == "79"            # the cable of the world's own level still goes


def test_what_a_spawner_of_the_level_made_is_not_sent(g):
    # Reports 20261218-211521/-212916: four holo memories went to a guest.
    g.run(PC_IN_WORLD + """
        SPAWNERS = { obj({ SpawnedId = NEW_ID }), obj({ SpawnedId = 0 }) }
        place("HoloMemory_ID18_C", NEW_ID, "x")
        place("BP_MountedCable_Electric_C", NEW_ID + 1, "y")""")
    _settle(g)
    s = _sent(g)
    assert len(s) == 1 and _fields(s[0])[12] == "79"


def test_a_level_that_cannot_be_read_holds_nothing_back(g):
    g.run('function PC:IsValid() return true end function PC:GetFullName() return "PC odd" end place("BP_MountedCable_Electric_C", NEW_ID, "y")')
    _settle(g)
    assert len(_sent(g)) == 1


def test_a_module_put_down_goes_out_once_with_its_record(g):
    # drops.lua hands it over; a module is left to others otherwise.
    g.run('a = place("BP_Tank_C", NEW_ID, "\\1", 100, nil, { "/Script/Voyage.VoyageModuleComponent" })')
    _settle(g)
    assert _sent(g) == []
    assert g.eval("placed.take(a)") is True
    _settle(g)
    assert len(_sent(g)) == 1 and _sent(g)[0].startswith("plc>g-9223372028849323000>")
    # Its fuel changes: that is told by its own module, not by making it anew.
    g.run('RECORD[a.pc.addr] = "\\2"')
    _settle(g)
    assert len(_sent(g)) == 1


def test_the_state_of_a_loose_thing_goes_with_its_drop(g):
    g.run('a = place("BP_Seed_C", NEW_ID, "\\10\\11", 100)')
    assert g.eval("placed.recordOf(a)") == "0a0b"
    g.run('b = actor("BP_Seed_C")')
    assert g.eval("placed.recordOf(b)") == ""
    assert g.eval('placed.applyRecord(b, "0a0b")') is True
    assert g.eval('PROPS[1].actor == b.addr and PROPS[1].bytes == "\\10\\11"')
    assert g.eval('(placed.applyRecord(b, "0x"))') is False


def test_one_gone_on_another_players_word_is_not_told_back(g):
    # "gone" came through props.lua: each guest sent it back (2026-12-19).
    g.run('KEYS["i555"] = BOAT')
    g.run('NEXT_ACTOR = actor("BP_MountedCable_Electric_C") NEXT_ACTOR.pc.PersistentUniqueId = 77 c = NEXT_ACTOR')
    g.run('placed.handle(%s)' % _plc())
    g.run('package.loaded.props.goneSince = function(id) return id == "h-5" and 1 or nil end')
    g.run("ENDS[c.addr](0)")
    assert _sent(g) == []


def _laid(g):
    g.run('KEYS["i555"] = BOAT NEXT_ACTOR = actor("BP_MountedCable_Electric_C") NEXT_ACTOR.pc.PersistentUniqueId = 77 c = NEXT_ACTOR')
    g.run('placed.handle(%s)' % _plc())
    g.run('function again() NEXT_ACTOR = actor("BP_MountedCable_Electric_C") NEXT_ACTOR.pc.PersistentUniqueId = 78 end again()')


def test_a_copy_the_world_unloaded_is_made_again_when_the_player_is_back(g):
    # In a guest's game it is in no save: gone for good after a flight of 1.5 km.
    _laid(g)
    g.run('FARAWAY = 150000 function PAWN:K2_GetActorLocation() return { X = FARAWAY, Y = 0, Z = 0 } end ENDS[c.addr](3)')
    for _ in range(5):
        g.step(1.1)
    assert g.eval("#SPAWNED") == 1 and _sent(g) == []
    g.run("FARAWAY = 0")
    for _ in range(3):
        g.step(1.1)
    assert g.eval("#SPAWNED") == 2 and g.eval('ALIAS["h-5"]') == "78"


def test_a_copy_taken_away_while_unloaded_does_not_come_back(g):
    _laid(g)
    g.run('ENDS[c.addr](3) placed.handle({ "plcx", "1", "h-5", from = 1 })')
    for _ in range(3):
        g.step(1.1)
    assert g.eval("#SPAWNED") == 1


def test_at_the_host_the_save_brings_it_back_itself(g):
    g.run("HOST = true")
    _laid(g)
    g.run("ENDS[c.addr](3)")
    for _ in range(3):
        g.step(1.1)
    assert g.eval("#SPAWNED") == 1


def test_a_newer_state_waits_for_the_one_that_is_not_loaded(g):
    g.run('HOST = true KEYS["i555"] = BOAT SAVED = true package.loaded.props.savedHere = function() return SAVED end')
    g.run('NEXT_ACTOR = actor("BP_MountedCable_Electric_C") NEXT_ACTOR.pc.PersistentUniqueId = 78')
    g.run('placed.handle(%s)' % _plc())
    g.step(1.1)
    assert g.eval("#SPAWNED") == 0
    g.run('old = actor("BP_MountedCable_Electric_C") old.pc.PersistentUniqueId = 77 BYID["h-5"] = old.pc')
    g.step(1.1)
    assert g.eval("#SPAWNED") == 1 and g.eval("old.valid") is False


def test_taken_away_while_not_loaded_is_kept_for_when_it_is(g):
    g.run('kept = {} package.loaded.props.keepGone = function(w) kept[#kept + 1] = w return true end')
    g.run('placed.handle({ "plcx", "1", "h-5", from = 1 })')
    assert g.eval("kept[1]") == "h-5"
