"""The puppet's body frame (audit #30): the chest socket (peerpower.lua), the
head lamp (lamp.lua) and the backpack box (peerinv.lua) go by the body mesh
(anim.mesh), not by the puppet actor. With player-character puppets the actor
stands at the capsule centre (102 cm up) facing +X, and the mesh is its child
at the feet, turned -90 so that the character faces the mesh's right vector,
as the old mesh puppet's actor did.
"""
import math

from conftest import SCRIPTS
from test_peerinv import P

GEOM = r'''
clock = 100
logs = {}
FName = function(s) return s end
Rot = function(p, y, r) return { Pitch = p, Yaw = y, Roll = r } end
LoadAsset = function() end
FindObjects = function() return {} end
function V(x, y, z) return { X = x, Y = y, Z = z } end
local function cls() return { IsValid = function() return true end } end
local function frame(o, loc, f, r, u)
    o.loc, o.F, o.R, o.U = loc, f, r, u
    function o:K2_GetComponentLocation() return self.loc end
    function o:GetForwardVector() return self.F end
    function o:GetRightVector() return self.R end
    function o:GetUpVector() return self.U end
    return o
end

-- The puppet: pawnMode, the actor at the capsule centre facing +X and the
-- mesh at the feet turned -90; else the old mesh puppet, the actor at the
-- feet with the mesh as its root (facing the actor's right vector, +X).
function makePuppet(pawnMode)
    local p = { addr = 900 }
    function p:IsValid() return true end
    function p:GetAddress() return self.addr end
    function p:GetWorld() return {} end
    local mesh = {}
    function mesh:IsValid() return true end
    function mesh:GetOwner() return p end
    function mesh:GetSocketLocation(name)
        -- PowerSocket: 104 cm up from the feet, 1.6 cm in front of the body.
        local l, f, u = self.loc, self.R, self.U
        return V(l.X + f.X * 1.6 + u.X * 104, l.Y + f.Y * 1.6 + u.Y * 104, l.Z + f.Z * 1.6 + u.Z * 104)
    end
    frame(mesh, V(0, 0, 0), V(0, -1, 0), V(1, 0, 0), V(0, 0, 1))
    if pawnMode then
        p.loc, p.F, p.R, p.U = V(0, 0, 102), V(1, 0, 0), V(0, 1, 0), V(0, 0, 1)
        p.Mesh = mesh
        p.RootComponent = { IsValid = function() return true end, GetOwner = function() return p end }
    else
        p.loc, p.F, p.R, p.U = mesh.loc, mesh.F, mesh.R, mesh.U
        p.SkeletalMeshComponent = mesh
        p.RootComponent = mesh
    end
    function p:K2_GetActorLocation() return self.loc end
    function p:GetActorForwardVector() return self.F end
    function p:GetActorRightVector() return self.R end
    function p:GetActorUpVector() return self.U end
    p.mesh = mesh
    return p
end

MESHCLS = cls()
local BAT_CLASS = "/Game/Blueprints/Modules/Storage/BP_Module_BatterySmall.BP_Module_BatterySmall_C"
objects = {
    [BAT_CLASS] = cls(),
    ["/Script/Engine.StaticMeshComponent"] = MESHCLS,
    ["/Script/Engine.PrimitiveComponent"] = cls(),
    ["/Script/Engine.ActorComponent"] = cls(),
    ["/Script/Engine.Default__KismetMathLibrary"] = {
        MakeRotationFromAxes = function(_, f, r, u) return { F = f, R = r, U = u } end },
}
-- The hidden battery; its socket's mesh sits at the battery's origin with
-- the battery's axes.
local function makeBattery(loc)
    local b = { addr = 700 }
    frame(b, loc, V(1, 0, 0), V(0, 1, 0), V(0, 0, 1))
    function b:IsValid() return true end
    function b:GetAddress() return self.addr end
    function b:GetFullName() return "BP_Module_BatterySmall_C /Game/L.L:PersistentLevel.Bat_1" end
    function b:K2_GetActorLocation() return self.loc end
    function b:K2_SetActorLocation(at) self.loc = V(at.X, at.Y, at.Z) end
    function b:GetActorForwardVector() return self.F end
    function b:GetActorRightVector() return self.R end
    function b:GetActorUpVector() return self.U end
    function b:K2_SetActorRotation(rot) self.F, self.R, self.U = rot.F, rot.R, rot.U end
    function b:K2_AttachToComponent(c, name) self.parent, self.bone = c, name end
    function b:K2_DetachFromActor() self.parent = nil end
    function b:GetAttachParentActor() return self.parent and self.parent:GetOwner() end
    b.RootComponent = { SetSimulatePhysics = function() end, SetMobility = function() end }
    local s = {}
    function s:IsValid() return true end
    function s:GetOwner() return b end
    function s:GetFName() return { ToString = function() return "StaticMeshComponent0" end } end
    function s:IsA(c) return c == MESHCLS end
    s.StaticMesh = { GetFName = function() return { ToString = function() return "SM_Socket_Electrical_Output" end } end }
    function s:K2_GetComponentLocation() return b.loc end
    function s:GetForwardVector() return b.F end
    function s:GetRightVector() return b.R end
    function s:GetUpVector() return b.U end
    function s:SetCollisionEnabled() end
    function s:SetCollisionResponseToChannel() end
    function s:SetVisibility() end
    function b:K2_GetComponentsByClass() return { s } end
    objects[b:GetFullName():match("%S+%s+(%S+)")] = b
    BAT = b
    return b
end
objects["/Script/Voyage.Default__VoyageMiscBlueprintFunctionLibrary"] = {
    SpawnRuntimeActorFromClass = function(_, world, c, xf) return makeBattery(xf.Translation) end }
StaticFindObject = function(path) return objects[path] end

local dbg = require("dbg")
dbg.on = true
dbg.sink = function(_, fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end
anim = require("anim")
anim.pawnMode = PAWN_MODE
puppet = makePuppet(PAWN_MODE)
pp = require("peerpower")
pp.peers = {
    each = function(fn) fn(2, puppet) end,
    count = function() return 1 end,
    onLeave = function() end,
    onPuppet = function() end,
    puppet = function() return puppet end,
}
pp.init({ send = function() end, sendTo = function() end }, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end,
    function() return { Pawn = {} } end, function() return clock end, nil, nil, nil, nil)
'''


def _world(game, pawn_mode):
    game.lua.globals().PAWN_MODE = pawn_mode
    game.run(GEOM)
    game.run('pp.tick()')
    return game


def _vec(game, expr):
    v = game.eval(expr)
    return (round(v.X, 3), round(v.Y, 3), round(v.Z, 3))


def _logs(game):
    return list(game.eval('logs').values())


def test_chest_socket_sits_in_front_of_the_chest_of_a_character_puppet(game):
    _world(game, True)
    # The feet are at Z = 0: 14 cm in front of the chest, 104 + 12 cm up.
    assert _vec(game, 'BAT.loc') == (14.0, 0.0, 116.0)
    c, sn = math.cos(math.radians(15)), math.sin(math.radians(15))
    # The socket's face (+Y) points out of the chest (+X), tilted down.
    assert _vec(game, 'BAT.R') == (round(c, 3), 0.0, round(-sn, 3))
    assert game.eval('BAT.parent == puppet.mesh') and game.eval('BAT.bone') == "PowerSocket"


def test_the_old_mesh_puppet_gets_what_the_actor_frame_gave(game):
    _world(game, False)
    # The actor is the mesh there: feet at the actor, facing its right vector.
    l, f, u = (0, 0, 0), (1, 0, 0), (0, 0, 1)
    want = tuple(round(l[i] + f[i] * 14 + u[i] * 116, 3) for i in range(3))
    assert _vec(game, 'BAT.loc') == want
    assert game.eval('BAT.parent == puppet.SkeletalMeshComponent')


def test_reanchor_fastens_a_socket_off_its_place_again(game):
    _world(game, True)
    game.run('BAT.loc = V(BAT.loc.X + 20, BAT.loc.Y, BAT.loc.Z)')
    for t in (102.5, 105, 107.5):
        game.run('clock = %r pp.tick()' % t)
    assert any("fäst om" in s or "fäst om" in s for s in _logs(game)), _logs(game)
    assert _vec(game, 'BAT.loc') == (14.0, 0.0, 116.0)


def test_reanchor_leaves_a_socket_in_its_place_alone(game):
    _world(game, True)
    for t in (102.5, 105, 107.5):
        game.run('clock = %r pp.tick()' % t)
    assert not any("st om" in s for s in _logs(game)), _logs(game)


LAMP = r'''
SPOTS = {}
FindObjects = function(_, c) if c == "SpotLight" then return SPOTS end return {} end
console = function(cmd)
    if cmd ~= "summon SpotLight" then return end
    local a = { addr = 800 + #SPOTS }
    function a:IsValid() return true end
    function a:GetAddress() return self.addr end
    function a:GetFullName() return "SpotLight /Game/L.L:PersistentLevel.SpotLight_" .. self.addr end
    function a:GetAttachParentActor() return self.parent and self.parent:GetOwner() end
    function a:K2_AttachToComponent(c, name, ...) self.parent, self.socket = c, name end
    a.RootComponent = { SetMobility = function() end,
        K2_SetRelativeLocationAndRotation = function(_, l, r) a.rel, a.relRot = l, r end }
    a.LightComponent = { IsValid = function() return true end, SetMobility = function() end,
        SetVisibility = function() end, SetIntensity = function() end, SetOuterConeAngle = function() end,
        SetInnerConeAngle = function() end, SetAttenuationRadius = function() end, SetLightColor = function() end }
    SPOTS[#SPOTS + 1] = a
end
lamp = require("lamp")
lamp.peers = pp.peers
lamp.init({ send = function() end, sendTo = function() end }, function() end,
    function() return { Pawn = nil } end, function() return clock end, console, nil)
lamp.handle({ "lamp", "0", "1", "5000", "40", "20", "1000", "255", "255", "255", from = 2 })
lamp.tick()
'''


def test_the_lamp_hangs_on_the_body_mesh_with_its_offsets(game):
    _world(game, True)
    game.run(LAMP)
    assert game.eval('SPOTS[1].parent == puppet.mesh')
    assert _vec(game, 'SPOTS[1].rel') == (0.0, 20.0, 160.0)
    r = game.eval('SPOTS[1].relRot')
    assert (r.Pitch, r.Yaw, r.Roll) == (-10, 90, 0)


def test_the_backpack_box_hangs_on_the_body_mesh_with_its_offset():
    players = {s: P(s, {}, others=(1, 2)) for s in (1, 2)}
    for _ in range(3):
        for p in players.values():
            p.lua.execute('tick()')
    g = players[2]
    assert g.eval('boxOf(1) ~= nil')
    assert g.eval('boxOf(1):GetOwner().parent == PUPPETS[1].SkeletalMeshComponent')
    rel = g.eval('boxOf(1):GetOwner().rel')
    assert (rel.X, rel.Y, rel.Z) == (0, 0, 155)


def test_no_consumer_uses_the_puppet_actors_axes():
    for name in ("peerpower.lua", "lamp.lua", "peerinv.lua"):
        src = (SCRIPTS / name).read_text(encoding="utf-8")
        for bad in ("puppet:GetActorRightVector", "puppet:GetActorUpVector", "K2_AttachToActor(puppet"):
            assert bad not in src, (name, bad)
        assert 'require("anim")' in src, name
