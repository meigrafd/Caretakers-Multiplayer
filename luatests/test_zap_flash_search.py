"""zap.lua's muzzle flash search walks every Niagara component in the world
(60 to 110 ms in one frame, 2026-12-14). It runs only for guns, once per class
when found, and at most twice per class when nothing is found."""

SETUP = '''
clock = 10
sent, searches = {}, 0
package.preload.UEHelpers = function() return {
    GetKismetMathLibrary = function() return {
        InverseTransformLocation = function(_, _, l) return l end,
        InverseTransformRotation = function(_, _, r) return r end,
        TransformLocation = function(_, _, l) return l end,
        TransformRotation = function(_, _, r) return r end,
    } end } end
package.loaded.gear = { weaponPaths = { "/W.W" } }
local function v(x, y, z) return { X = x, Y = y, Z = z } end
className, sounds, flashThere = "BP_Weapon_Bolt_Gun_C", 0, true
weapon = { IsValid = function() return true end, GetAddress = function() return 5 end, CurrentAmmoCount = 1000 }
-- The game's own class says which weapon fires ammunition.
function weapon:IsA(cls) return cls.path == "/Script/Voyage.VoyageWeaponBallistic" and className:find("_Bolt_") ~= nil end
weapon.RootComponent = { GetAttachSocketName = function() return { ToString = function() return "hand_r" end } end }
function weapon:GetClass() return { IsValid = function() return true end, GetFName = function() return { ToString = function() return className end } end } end
function weapon:GetTransform() return {} end
function weapon:K2_GetActorLocation() return v(0, 0, 0) end
function weapon:K2_GetComponentsByClass(cls)
    if cls and cls.path == "/Script/Engine.AudioComponent" then
        audioReads = (audioReads or 0) + 1
        local t = {}
        for i = 1, sounds do t[i] = {} end
        return t
    end
    return {}
end
local flash = { IsValid = function() return true end }
function flash:GetAsset() return {
    IsValid = function() return true end,
    GetFName = function() return { ToString = function() return "NS_Weapon_MuzzleFlash_X" end } end,
    GetFullName = function() return "NiagaraSystem /FX/NS_Weapon_MuzzleFlash_X.NS_Weapon_MuzzleFlash_X" end,
} end
function flash:GetFullName() return "NiagaraComponent /World.W:Flash" end
function flash:K2_GetComponentLocation() return v(10, 0, 0) end
function flash:K2_GetComponentRotation() return { pitch = 0, Yaw = 0, Roll = 0 } end
theFlash = flash
FindObjects = function()
    searches = searches + 1
    return flashThere and { flash } or {}
end
StaticFindObject = function(path)
    if path == "/W.W" then return weapon end
    if path == "/Script/Niagara.NiagaraComponent" then return { IsValid = function() return true end, GetAddress = function() return 99 end } end
    return { IsValid = function() return true end, path = path }
end
FName = function(s) return s end
local fakeNet = {}
function fakeNet.send(kind, ...) sent[#sent + 1] = table.concat({ kind, ... }, "|") end
function fakeNet.sendSure(kind, ...) sent[#sent + 1] = "SURE " .. table.concat({ kind, ... }, "|") end
if withDll then
    watches, asks, newList = 0, 0, {}
    function CoopNativeWatchNew(addr) watches = watches + 1 return 7 end
    function CoopNativeNewSince(mark, max)
        asks = asks + 1
        return mark + #newList, table.unpack(newList)
    end
end
zap = require("zap")
zap.init(fakeNet, function() end, function() return {} end, function() return clock end)
-- A shot: one round less, a frame later.
function shoot(dt)
    clock = clock + (dt or 1)
    weapon.CurrentAmmoCount = weapon.CurrentAmmoCount - 1
    zap.frame()
end
zap.frame()     -- the weapon is noted with its ammunition
'''


def _setup(game, dll=False):
    game.run(f"withDll = {'true' if dll else 'false'}")
    game.run(SETUP)
    return game.lua.globals()


def test_a_found_flash_is_not_searched_again(game):
    g = _setup(game)
    for _ in range(5):
        game.run('shoot(30)')       # minutes of shooting
    assert g.searches == 1


def test_a_tool_is_never_searched(game):
    g = _setup(game)
    game.run('className = "BP_Equipment_DismantleTool_C" zap.reset() zap.frame()')
    for _ in range(10):
        game.run('shoot(30)')
    assert g.searches == 0


def test_a_weapon_without_ammunition_is_never_searched(game):
    # The Rhino dismantle tool is a weapon run on fuel, like the flamethrowers.
    g = _setup(game)
    game.run('className = "BP_Weapon_Petrol_Grinder_C" zap.reset() zap.frame()')
    for _ in range(10):
        game.run('shoot(30)')
    assert g.searches == 0


def test_a_gun_without_a_flash_is_searched_twice_at_most(game):
    g = _setup(game)
    game.run('className = "BP_Weapon_Bolt_Pistol_C" flashThere = false zap.reset() zap.frame()')
    game.run('shoot(1)')
    game.run('shoot(1)')            # within the wait: no search
    assert g.searches == 1
    for _ in range(10):
        game.run('shoot(30)')
    assert g.searches == 2


# With the C++ part: no walk over the world at all; the new effects the
# engine told of are looked at instead, at every shot until one is found.
def test_with_the_dll_the_new_effects_are_asked_not_the_world(game):
    g = _setup(game, dll=True)
    assert g.watches == 1                 # drawing the gun starts listening
    game.run('newList = {} shoot(1)')
    assert g.asks == 1 and g.searches == 0
    game.run('shoot(0.1)')                # no flash yet: asked again, it is cheap
    assert g.asks == 2
    game.run('newList = { theFlash } shoot(0.1)')
    assert g.asks == 3
    for _ in range(5):
        game.run('shoot(30)')
    assert g.asks == 3 and g.searches == 0
    assert any(str(x).startswith("fx|") for x in g.sent.values())


def test_with_the_dll_a_tool_starts_no_listening(game):
    g = _setup(game, dll=True)
    game.run('className = "BP_Equipment_DismantleTool_C" zap.reset() zap.frame()')
    game.run('zap.frame()')
    for _ in range(5):
        game.run('shoot(1)')
    assert g.asks == 0 and g.searches == 0


def test_a_tools_sounds_are_not_read_every_frame(game):
    # Once at most, when the tool is drawn (zap.lua pollToolSounds).
    g = _setup(game)
    game.run('className = "BP_Equipment_DismantleTool_C" zap.reset() audioReads = 0 zap.frame()')
    for _ in range(20):
        game.run('shoot(0.05)')
    assert g.audioReads <= 1


def test_the_weapon_actor_comes_from_gear_without_a_lookup(game):
    _setup(game)
    game.run('package.loaded.gear.weaponActors = { theWeapon or StaticFindObject("/W.W") } looked = 0 '
             'local sfo = StaticFindObject StaticFindObject = function(p, ...) if p == "/W.W" then looked = looked + 1 end return sfo(p, ...) end '
             'zap.reset() zap.frame() zap.frame()')
    assert game.eval('looked') == 0
