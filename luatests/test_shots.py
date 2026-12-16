"""shots.lua: the own game sees ammunition go down and sends the weapon's
shot sound; every other game plays it at the shooter's puppet, spaced apart.
A reload is no shot, and a sound not loaded here yet stays silent."""

SETUP = '''
SENT, PLAYED = {}, {}
PUPPETS = {}
OBJECTS = {
    ["/Script/Voyage.VoyageWeaponBallistic"] = { IsValid = function() return true end },
    ["/Script/Voyage.EquipmentAbilityComponent"] = { IsValid = function() return true end },
}
StaticFindObject = function(path) return OBJECTS[path] end

local addr = 0
function sound(path, name)
    local s = { path = path }
    function s:IsValid() return true end
    function s:GetFullName() return name .. " " .. self.path end
    return s
end
SHOT_SOUND = "/Game/Audio/Rifle_Shot.Rifle_Shot"

-- One ability component: valid, its own address, the shot sound in its data.
local ability = {}
function ability:IsValid() return true end
addr = addr + 1
function ability:GetAddress() return addr end
ability.AbilityData = { IsValid = function() return true end }
ability.AbilityData.Data = { SfxData = { AbilityActivationSound = sound(SHOT_SOUND, "SoundCue") } }

WEAPON = { CurrentAmmoCount = 30, MeleeAbilityComponent = nil }
function WEAPON:IsValid() return true end
function WEAPON:IsA(c) return c == OBJECTS["/Script/Voyage.VoyageWeaponBallistic"] end
function WEAPON:GetFullName() return "BP_Rifle_C /Game/L.L:PersistentLevel.Rifle" end
function WEAPON:K2_GetComponentsByClass() return { ability } end
OBJECTS["/Game/L.L:PersistentLevel.Rifle"] = WEAPON

GEAR = { handPath = "/Game/L.L:PersistentLevel.Rifle",
    weaponSocketPoint = function() return { X = 1, Y = 2, Z = 3 } end }
local net = { send = function(...) SENT[#SENT + 1] = table.concat({ ... }, "|") end }
package.loaded.assets = { want = function(p) return nil end }
OBJECTS["/Script/Engine.Default__GameplayStatics"] = {
    PlaySoundAtLocation = function(_, ctx, s, at)
        PLAYED[#PLAYED + 1] = { sound = s:GetFullName(), at = at }
    end,
}
shots = require("shots")
shots.peers = { puppet = function(id) return PUPPETS[id] end, onLeave = function() end }
shots.init(net, function() return {} end, os.clock, GEAR)
'''


def test_ammo_going_down_sends_a_shot_with_the_weapon_sound(game):
    game.run(SETUP)
    game.run('shots.tick()')                       # baseline: 30 rounds, no shot
    assert game.eval('#SENT') == 0
    game.run('WEAPON.CurrentAmmoCount = 28 shots.tick()')
    assert game.eval('#SENT') == 1
    assert game.eval('SENT[1]') == 'shot|/Game/Audio/Rifle_Shot.Rifle_Shot|2'


def test_a_reload_is_no_shot(game):
    game.run(SETUP)
    game.run('WEAPON.CurrentAmmoCount = 5 shots.tick() WEAPON.CurrentAmmoCount = 30 shots.tick()')
    assert game.eval('#SENT') == 0


def test_a_shot_line_plays_the_sound_at_the_shooters_puppet(game):
    game.run(SETUP)
    game.run('''
        PUPPETS[2] = { IsValid = function() return true end,
            K2_GetActorLocation = function() return { X = 0, Y = 0, Z = 0 } end }
        OBJECTS[SHOT_SOUND] = sound(SHOT_SOUND, "SoundCue")
    ''')
    assert game.eval("""shots.handle({ 'shot', '1', '/Game/Audio/Rifle_Shot.Rifle_Shot', '3', from = 2 })""") is True
    for _ in range(5):
        game.clock += 0.1
        game.run('shots.tick()')
    assert game.eval('#PLAYED') == 3
    for i in range(1, 4):
        assert game.eval(f'PLAYED[{i}].at.X') == 1


def test_a_sound_not_loaded_stays_silent(game):
    game.run(SETUP)
    # The sound path is in no OBJECTS and assets.want returns nil: the shots
    # until it is in stay silent, no error.
    game.run("""shots.handle({ 'shot', '1', '/Game/Audio/Missing.Missing', '2', from = 2 }) shots.tick()""")
    assert game.eval('#PLAYED') == 0


def test_other_kinds_are_not_taken(game):
    game.run(SETUP)
    assert game.eval("""shots.handle({ 'gear', '1', 'x', from = 2 })""") is False

def test_the_weapon_in_hand_comes_from_gear_without_a_lookup(game):
    game.run(SETUP)
    game.run('GEAR.handActor = WEAPON OBJECTS["/Game/L.L:PersistentLevel.Rifle"] = nil '
             'shots.tick() WEAPON.CurrentAmmoCount = 29 shots.tick()')
    assert game.eval('#SENT') == 1


def test_a_gone_weapon_from_gear_is_not_looked_up(game):
    game.run(SETUP)
    game.run('looked = 0 local sfo = StaticFindObject '
             'StaticFindObject = function(p) if p == GEAR.handPath then looked = looked + 1 end return sfo(p) end '
             'GEAR.handActor = { IsValid = function() return false end } '
             'for i = 1, 10 do shots.tick() end')
    assert game.eval('looked') == 0 and game.eval('#SENT') == 0
