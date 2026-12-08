"""A player leaving the session (audit #31): peers.remove runs every leave
listener, and the real props.lua, vehicles.lua and boat.lua clean up what the
player in that slot held. A crate on its back is shown again (and given
physics by the host), the vehicle it drove is nobody's (the host takes it
over), its boat goes to the host, and a new player in the same slot inherits
nothing. A static check of main.lua makes sure every module that listens is
given .peers before its init."""
import pathlib
import re

import pytest

SCRIPTS = pathlib.Path(__file__).resolve().parent.parent / "mod" / "CoopSync" / "Scripts"

SETUP = '''
clock = 100
logs = {}
sent = {}
objects = {}
FName = function(s) return s end
RotP = function(r) return r.Pitch or r.pitch end
Rot = function(p, y, r) return { Pitch = p, pitch = p, Yaw = y, Roll = r } end
function RotInto(t, p, y, r) t.pitch, t.Pitch, t.Yaw, t.Roll = p, p, y, r return t end
StaticFindObject = function(path) return objects[path] end
LoadAsset = StaticFindObject
FindObjects = function(_, cls) if cls == "VoyageVehiclePawn" then return { gyro } end return {} end
LoopInGameThreadWithDelay = function() end
ExecuteInGameThreadWithDelay = function() end
RegisterHook = function() end
package.preload.UEHelpers = function() return {} end

local function cls(path)
    local c = { path = path }
    function c:IsValid() return true end
    objects[path] = c
    return c
end
vehicleCls = cls("/Script/Voyage.VoyageVehiclePawn")
cls("/Script/Voyage.VoyagePersistentActorComponent")

-- A vehicle in the level, found by vehicles.lua's scan.
gyroRoot = { sim = false, simCalls = 0 }
function gyroRoot:IsValid() return true end
function gyroRoot:IsSimulatingPhysics() return self.sim end
function gyroRoot:SetSimulatePhysics(on) self.sim = on self.simCalls = self.simCalls + 1 end
function gyroRoot:WakeAllRigidBodies() end
gyro = { RootComponent = gyroRoot, IsPossessed = false, InteractiveObject = { SetInteractiveState = function(_, on) gyroInteract = on end } }
function gyro:IsValid() return true end
function gyro:IsA(c) return c == vehicleCls end
function gyro:GetFullName() return "Gyro /Game/L.L:PersistentLevel.Gyro_1" end
function gyro:GetAddress() return 4096 end
function gyro:GetComponentByClass() return { IsValid = function() return true end, PersistentUniqueId = 9 } end
function gyro:GetClass() return { GetFName = function() return { ToString = function() return "BP_Gyro_C" end } end } end
function gyro:K2_GetActorLocation() return { X = 0, Y = 0, Z = 0 } end
function gyro:K2_GetActorRotation() return { Pitch = 0, Yaw = 0, Roll = 0 } end
objects["/Game/L.L:PersistentLevel.Gyro_1"] = gyro

-- A crate whose copy hangs on a player's back.
crate = { hidden = false, collision = true, Tags = {} }
function crate.Tags:ForEach() end
function crate.Tags:Empty() end
crateRoot = { sim = true }
function crateRoot:IsValid() return true end
function crateRoot:IsBeingDestroyed() return false end
function crateRoot:GetOwner() return crate end
function crateRoot:GetAddress() return 7000 end
function crateRoot:K2_GetComponentLocation() return { X = 0, Y = 0, Z = 0 } end
function crateRoot:SetSimulatePhysics(on) self.sim = on end
function crateRoot:WakeAllRigidBodies() end
function crateRoot:SetCollisionEnabled() end
-- Found by its path while it exists (props.lua's takeOver looks first).
function crateRoot:GetFullName() return "StaticMeshComponent /Game/L.L:BP_Crate_C_1.Mesh" end
objects["/Game/L.L:BP_Crate_C_1.Mesh"] = crateRoot
crate.RootComponent = crateRoot
function crate:IsValid() return true end
function crate:SetActorHiddenInGame(h) self.hidden = h end
function crate:SetActorEnableCollision(on) self.collision = on end
function crate:K2_SetActorLocationAndRotation() end
function crate:K2_GetActorLocation() return { X = 0, Y = 0, Z = 0 } end
function crate:GetFullName() return "BP_Crate_C /Game/L.L:BP_Crate_C_1" end
cratePc = { PersistentUniqueId = -5 }
function cratePc:IsValid() return true end
function cratePc:GetOwner() return crate end
function cratePc:GetAddress() return 7001 end

function mklog(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end
function logged(pat)
    for _, l in ipairs(logs) do if l:find(pat, 1, true) then return true end end
    return false
end

-- An upvalue of a module function by name (the module's per-slot tables).
function upval(fn, name)
    local i = 1
    while true do
        local n, v = debug.getupvalue(fn, i)
        if not n then return nil end
        if n == name then return v end
        i = i + 1
    end
end
'''

INIT = '''
IS_HOST = {host}
fakeNet = {{ HOST = 1, me = IS_HOST and 1 or 2 }}
function fakeNet.isHost() return IS_HOST end
function fakeNet.send(kind, ...) sent[#sent + 1] = table.concat({{ kind, ... }}, "|") end
fakeNet.sendSure = fakeNet.send
fakeNet.sendTo = function(to, kind, ...) sent[#sent + 1] = to .. ">" .. table.concat({{ kind, ... }}, "|") end
package.loaded.maxplayers = {slots}
peers = require("peers")
props = require("props")
vehicles = require("vehicles")
boat = require("boat")
props.peers, vehicles.peers, boat.peers = peers, peers, peers
peers.init(mklog, function() return {{ Pawn = nil }} end, function() return clock end, function() end, "main")
props.init(fakeNet, mklog, function() return {{ Pawn = nil }} end, function() return clock end)
props.isHost = IS_HOST
boat.init(fakeNet, mklog, function() return {{ Pawn = nil }} end, function() return clock end, IS_HOST)
vehicles.init(fakeNet, mklog, function() return {{ Pawn = nil }} end, function() return clock end, boat)
'''

def _start(game, host=True, slots=8):
    game.run(SETUP)
    game.run(INIT.format(host="true" if host else "false", slots=slots))
    # Everyone of the session; the host is 1, the guest running this game 2.
    top = min(slots, 3)
    for i in range(1, top + 1):
        game.run(f'peers.ensure({i})')
    game.run('vehicles.tick()')     # the scan finds the gyro
    # The leaver (slot 3, or 2 with two players) holds a crate on its back,
    # drives the gyro and moves the boat.
    leaver = top
    game.run('''
        props.alias("-5", "-5", cratePc)
        props.handle({{ "onback", "1", "-5", from = {leaver} }})
        props.noteSave({leaver})
        props.handle({{ "prop", "2", "-5", "0", "0", "0", "0", "0", "0", "", "{clock_stamp}", "1", from = {leaver} }})
        props.handle({{ "onback", "3", "-5", from = {leaver} }})
        vehicles.handle({{ "veh", "4", "v9", "10.0", "0.0", "0.0", "0.0", "0.0", "0.0", "1", "99.000", from = {leaver} }})
        boat.handle({{ "bclaim", "5", "id1", "1", from = {leaver} }})
    '''.format(leaver=leaver, clock_stamp="99.5"))
    return leaver


# Eight slots as host and as guest (slot 3 leaves); two slots as host (the
# guest leaves). With two players a guest sees only the host go, which ends
# the session (lobby.lua), not a leave.
@pytest.mark.parametrize("slots,host", [(8, True), (8, False), (2, True)])
def test_leaving_cleans_up_crate_vehicle_and_boat(game, host, slots):
    leaver = _start(game, host, slots)
    g = game.lua.globals()
    # Set up as the leaver left it.
    assert g.crate.hidden is True and g.crate.collision is False
    assert game.eval('crateRoot.sim') is False
    assert game.eval('upval(vehicles.handle, "owner").v9') == leaver
    assert game.eval('gyro.IsPossessed') is True
    assert game.eval('boat.peerControls("id1")') is True
    assert game.eval(f'upval(props.handle, "stampOffset")[{leaver}]') is not None
    assert game.eval(f'upval(props.noteSave, "saveAt")[{leaver}]') is not None
    game.run('nsent = #sent')

    game.run(f'peers.remove({leaver})')

    assert not game.eval('logged("lämna-lyssnare")'), list(g.logs.values())
    assert not game.eval('logged("från ryggen")'), list(g.logs.values())
    assert not game.eval('logged("övertagandet")'), list(g.logs.values())
    # The crate is shown again; the host lets it fall (physics and collision).
    assert g.crate.hidden is False
    if host:
        assert game.eval('crateRoot.sim') is True and g.crate.collision is True
    # The gyro: free to enter, physics back; the host owns it now.
    assert game.eval('gyro.IsPossessed') is False and g.gyroInteract is True
    assert game.eval('gyroRoot.sim') is True
    own = game.eval('upval(vehicles.handle, "owner").v9')
    assert own == ("me" if host else None)
    # The boat: the host takes it and says so; a guest waits for that word.
    if host:
        assert game.eval('boat.peerControls("id1")') is False
        assert game.eval(f'(function() for i = nsent + 1, #sent do if sent[i]:find("bclaim|id1", 1, true) then return true end end return false end)()')
    else:
        assert game.eval('boat.peerControls("id1")') is True
    # Nothing per slot is left for the next player in it.
    assert game.eval(f'upval(props.handle, "stampOffset")[{leaver}]') is None
    assert game.eval(f'upval(props.noteSave, "saveAt")[{leaver}]') is None
    assert game.eval(f'peers.find({leaver})') is None


def test_a_new_player_in_the_freed_slot_starts_clean(game):
    _start(game, True, 8)
    game.run('peers.remove(3)')
    game.run('p3 = peers.ensure(3)')
    assert game.eval('p3.lastPosSeq') == 0 and game.eval('p3.puppet') is None
    # Its first line is taken as the new player's own, not the leaver's.
    game.run('vehicles.handle({ "veh", "6", "v9", "20.0", "0.0", "0.0", "0.0", "0.0", "0.0", "0", "1.000", from = 3 })')
    # The host owns the gyro now and keeps it against a line of a passenger.
    assert game.eval('upval(vehicles.handle, "owner").v9') == "me"
    game.run('props.handle({ "prop", "7", "-5", "0", "0", "0", "0", "0", "0", "", "99.0", "1", from = 3 })')
    # A fresh stamp offset (clock 100 minus stamp 99), not the leaver's 0.5.
    assert abs(game.eval('upval(props.handle, "stampOffset")[3]') - 1.0) < 1e-6


def test_every_listener_runs_even_when_one_fails(game):
    _start(game, True, 8)
    game.run('order = {} peers.onLeave(function() error("kaputt") end) peers.onLeave(function(id) order[#order + 1] = id end)')
    game.run('peers.remove(3)')
    assert game.eval('order[1]') == 3
    assert game.eval('logged("lämna-lyssnare")')


def _main_modules():
    main = (SCRIPTS / "main.lua").read_text(encoding="utf-8")
    loop = re.search(r"for _, m in ipairs\(\{(.*?)\}\) do\s*m\.peers = peers\s*end", main, re.S)
    assert loop, "main.lua: the loop that gives modules .peers"
    names = set(re.findall(r"[A-Za-z_]\w*", loop.group(1)))
    return main, loop, names


def test_main_gives_peers_to_every_listening_module_before_its_init():
    main, loop, names = _main_modules()
    vars_of = dict((mod, var) for var, mod in re.findall(r'local\s+(\w+)\s*=\s*require\("(\w+)"\)', main))
    listening = []
    for f in sorted(SCRIPTS.glob("*.lua")):
        if f.stem in ("peers", "main"):
            continue
        if re.search(r"M\.peers\.onLeave\(", f.read_text(encoding="utf-8")):
            listening.append(f.stem)
    assert len(listening) == 18, listening
    for mod in listening:
        var = vars_of.get(mod)
        assert var, f"{mod}: not required in main.lua"
        assert var in names, f"{mod}: not in main.lua's .peers loop"
        init = re.search(r"\b" + re.escape(var) + r"\.init\(", main)
        assert init, f"{mod}: no init in main.lua"
        assert init.start() > loop.end(), f"{mod}: initialised before it gets .peers"
