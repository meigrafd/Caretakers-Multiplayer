"""npcfx.lua: a creature's attack effects, seen in every game (user
2026-12-14: the laser shark shot at a guest, only the host saw the beam; "for
all enemies, data driven").

The leader sends the switching of a creature's own effect components ("c")
and the effects spawned on it while it attacks ("s", ended with "x"); a copy
does the same on its own copy. Only creatures with a target are looked at.
"""

SETUP = '''
SENT = {}
clock = 0
NIAGARA = { IsValid = function() return true end, GetAddress = function() return 1 end }
SCENE = { IsValid = function() return true end }
StaticFindObject = function(p)
    if p:find("NiagaraComponent", 1, true) then return NIAGARA end
    if p:find("SceneComponent", 1, true) then return SCENE end
    if p:find("NiagaraFunctionLibrary", 1, true) then return LIB end
end
FName = function(s) return s end
NEW = {}
package.loaded.native = {
    on = false,
    keep = function() return nil end, get = function() return nil end, release = function() end,
    watchNew = function() return 1 end,
    newSince = function(m) local l = NEW NEW = {} return m + 1, l end,
}
function named(n) return { ToString = function() return n end } end
function comp(name, owner, asset)
    local c = { name = name, active = false, owner = owner, asset = asset or "NS_Beam",
        RelativeLocation = { X = 1, Y = 2, Z = 3 }, RelativeRotation = { Pitch = 0, Yaw = 90, Roll = 0 } }
    function c:IsValid() return not self.gone end
    function c:IsActive() return self.active end
    function c:GetFName() return named(self.name) end
    function c:GetOwner() return self.owner end
    function c:GetAsset()
        local a = self.asset
        return { IsValid = function() return true end, GetFName = function() return named(a) end,
            GetFullName = function() return "NiagaraSystem /Game/FX/" .. a .. "." .. a end }
    end
    function c:GetAttachParent() return self.owner.Mesh end
    function c:GetAttachSocketName() return named("Mouth") end
    function c:Activate() self.active = true end
    function c:Deactivate() self.active = false end
    function c:K2_DestroyComponent() self.gone = true end
    return c
end
function creature(addr)
    local a = { comps = {}, Controller = { IsValid = function() return true end } }
    function a:IsValid() return true end
    function a:GetAddress() return addr end
    a.Mesh = { IsValid = function() return true end, GetFName = function() return named("Mesh") end,
        GetOwner = function() return a end }
    function a:K2_GetComponentsByClass(cls)
        if cls == SCENE then return { self.Mesh } end
        return self.comps
    end
    return a
end
TARGET = { IsValid = function() return true end }
NPCS = {}
COPY = nil
package.loaded.npc = { actors = function() return NPCS end, copyFor = function() return COPY end }
package.loaded.assets = { want = function(p) return { IsValid = function() return true end, path = p } end }
SPAWNED = {}
LIB = {}
function LIB:SpawnSystemAttached(sys, parent, socket, l, r)
    local c = comp("spawned", nil, sys.path)
    c.active = true
    SPAWNED[#SPAWNED + 1] = { sys = sys.path, parent = parent, socket = socket, l = l, r = r, c = c }
    return c
end
NET = { send = function(...) SENT[#SENT + 1] = table.concat({ ... }, "|") end }
LEADER = true
npcfx = require("npcfx")
npcfx.init(NET, function() return clock end, function() return LEADER end)
function step(dt) clock = clock + (dt or 0.6) npcfx.tick() end
'''


def _leader(game):
    game.run(SETUP)
    game.run('''
        shark = creature(77)
        beam = comp("LaserBeam", shark)
        shark.comps = { beam }
        NPCS.id7 = shark
    ''')


def test_a_creature_without_a_target_is_not_looked_at(game):
    _leader(game)
    game.run('beam.active = true step()')
    assert game.eval('#SENT') == 0


def test_its_own_effect_switching_is_sent(game):
    _leader(game)
    game.run('shark.Controller.CurrentTarget = TARGET step()')
    game.run('beam.active = true step()')
    assert list(game.eval('SENT').values()) == ["npcfx|id7|c|LaserBeam|1"]
    game.run('beam.active = false step()')
    assert game.eval('SENT[2]') == "npcfx|id7|c|LaserBeam|0"


def test_any_attack_flag_counts_and_spawned_effects_are_sent_and_ended(game):
    _leader(game)
    game.run('shark.Controller.CurrentTarget = TARGET shark.AttackingMelee = true step()')
    game.run('fx = comp("NiagaraComponent_3", shark, "NS_Shot") fx.active = true NEW = { fx } step()')
    s = game.eval('SENT[1]')
    assert s == "npcfx|id7|s|1|/Game/FX/NS_Shot.NS_Shot|Mesh|Mouth|1.0,2.0,3.0|0.0,90.0,0.0", s
    # Not the creature's: not sent.
    game.run('other = comp("x", creature(5)) other.active = true NEW = { other } step()')
    assert game.eval('#SENT') == 1
    game.run('fx.active = false step()')
    assert game.eval('SENT[2]') == "npcfx|id7|x|1"


def test_a_copy_switches_and_spawns_the_same(game):
    game.run(SETUP)
    game.run('LEADER = false COPY = creature(9) cbeam = comp("LaserBeam", COPY) COPY.comps = { cbeam }')
    game.run('npcfx.handle({ "npcfx", "1", "id7", "c", "LaserBeam", "1" })')
    assert game.eval('cbeam.active') is True
    game.run('npcfx.handle({ "npcfx", "1", "id7", "s", "1", "/Game/FX/NS_Shot.NS_Shot", "Mesh", "Mouth",'
             ' "1.0,2.0,3.0", "0.0,90.0,0.0" })')
    assert game.eval('#SPAWNED') == 1
    assert game.eval('SPAWNED[1].parent == COPY.Mesh') is True
    assert game.eval('SPAWNED[1].socket') == "Mouth"
    assert game.eval('SPAWNED[1].r.Yaw') == 90
    game.run('npcfx.handle({ "npcfx", "1", "id7", "x", "1" })')
    assert game.eval('SPAWNED[1].c.gone') is True
