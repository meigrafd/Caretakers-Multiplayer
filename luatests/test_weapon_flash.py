"""zap.lua's muzzle flash for ballistic guns (user 2026-12-14). The shot is the
ammunition going down (the bolt gun adds no sound component per shot, so no
flash went out), the fx line carries the flash's place relative to the bone
the weapon hangs on, and the other game fastens the flash to the shooter's
puppet there instead of the world place the shooter had when it fired."""
from test_zap_flash_search import _setup

BALLISTIC = '''
weapon.CurrentAmmoCount = 30
function weapon:IsA(c) return c.path == "/Script/Voyage.VoyageWeaponBallistic" end
local body = { IsValid = function() return true end }
function body:GetSocketTransform() return {} end
weapon.RootComponent.GetAttachParent = function() return body end
zap.reset() audioReads = 0 zap.frame()
function fire(n)
    clock = clock + 0.5
    weapon.CurrentAmmoCount = weapon.CurrentAmmoCount - (n or 1)
    zap.frame()
end
'''

RECEIVE = '''
attached, loose = {}, {}
PUPPET = { IsValid = function() return true end, SkeletalMeshComponent = { name = "puppet mesh" } }
zap.peers = { puppet = function(id) if id == 2 then return PUPPET end end }
local lib = {}
function lib:SpawnSystemAttached(sys, comp, socket, loc, rot, kind, autoDestroy)
    attached[#attached + 1] = { comp = comp, socket = socket, loc = loc, rot = rot, kind = kind, autoDestroy = autoDestroy }
    return { IsValid = function() return true end, GetFullName = function() return "NiagaraComponent /P.P:Flash" end }
end
function lib:SpawnSystemAtLocation(ctx, sys, loc) loose[#loose + 1] = loc end
local sfo = StaticFindObject
StaticFindObject = function(path)
    if path == "/Script/Niagara.Default__NiagaraFunctionLibrary" then return lib end
    return sfo(path)
end
'''


def _fx_lines(g):
    return [str(x) for x in g.sent.values() if str(x).startswith("fx|")]


def test_a_ballistic_shot_is_the_ammunition_going_down(game):
    g = _setup(game)
    game.run(BALLISTIC)
    game.run('fire()')
    assert len(_fx_lines(g)) == 1
    game.run('clock = clock + 1 weapon.CurrentAmmoCount = 30 zap.frame()')   # a reload
    assert len(_fx_lines(g)) == 1
    game.run('fire()')
    assert len(_fx_lines(g)) == 2
    assert g.audioReads == 0                    # its sound components are never listed


def test_the_fx_line_carries_the_place_at_the_weapons_bone(game):
    g = _setup(game)
    game.run(BALLISTIC)
    game.run('fire()')
    fields = _fx_lines(g)[0].split("|")
    assert fields[1].endswith("NS_Weapon_MuzzleFlash_X")
    assert fields[2] == "10,0,0"                # world place, for an older game
    assert fields[4] == "hand_r" and fields[5] == "10,0,0"


def test_the_flash_is_fastened_to_the_shooters_puppet(game):
    _setup(game)
    game.run(RECEIVE)
    game.run('zap.handle({ "fx", "1", "/FX/NS_Flash.NS_Flash", "500,0,0", "0,90,0", "hand_r", "12,1,2", "0,0,5", from = 2 })')
    assert game.eval('#attached') == 1 and game.eval('#loose') == 0
    assert game.eval('attached[1].comp.name') == "puppet mesh"
    assert game.eval('attached[1].socket') == "hand_r"
    assert game.eval('attached[1].loc.X') == 12 and game.eval('attached[1].rot.Roll') == 5
    assert game.eval('attached[1].autoDestroy') is True


def test_an_older_line_or_no_puppet_flashes_in_the_world(game):
    _setup(game)
    game.run(RECEIVE)
    game.run('zap.handle({ "fx", "1", "/FX/NS_Flash.NS_Flash", "500,0,0", "0,90,0", from = 2 })')
    game.run('zap.handle({ "fx", "1", "/FX/NS_Flash.NS_Flash", "500,0,0", "0,90,0", "hand_r", "12,1,2", "0,0,5", from = 5 })')
    assert game.eval('#attached') == 0 and game.eval('#loose') == 2
