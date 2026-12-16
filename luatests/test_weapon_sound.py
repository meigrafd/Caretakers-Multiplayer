"""shots.lua with the ballistic weapons' MetaSound (user 2026-12-14: the bolt
gun was silent, "sounds false" cached for good). The shot sound is searched in
the ability instances' runtime weapon data, the front override ability, the
abilities' data assets and the ammunition, AbilityActivationSound before
AbilityMetaSound; a MetaSound goes out with its trigger ("m") and is played
as one voice per shooter, triggered per shot and stopped when idle; nothing
found is searched again with other ammunition or another weapon."""
from test_shots import SETUP

META = "/Game/Audio/Bolt_Gun_Meta.Bolt_Gun_Meta"

COMMON = '''
FName = function(s) return s end
function klass(name, super)
    return { IsValid = function() return true end, GetSuperStruct = function() return super end,
        GetFName = function() return { ToString = function() return name end } end }
end
local base = klass("WeaponAbilityComponent", nil)
COMMON_CLS = klass("BP_WeaponAbility_Bolt_C", klass("BP_WeaponAbility_Common_C", base))
-- The bolt gun's ability: no one-shot sound in its data asset, the MetaSound
-- in the instance's runtime weapon data, with its trigger.
bolt = { IsValid = function() return true end, GetAddress = function() return 40 end }
function bolt:GetClass() return COMMON_CLS end
bolt.AbilityData = { IsValid = function() return true end, Data = { SfxData = {} } }
bolt.WeaponData = { SfxData = { AbilityMetaSound = sound("%META%", "MetaSoundSource") } }
bolt.MetaTrigger_AbilityActivated = { ToString = function() return "Shoot" end }
WEAPON.K2_GetComponentsByClass = function() return { bolt } end

-- The voice the receiver spawns, recorded.
spawned, triggers, bools, stops = 0, {}, {}, 0
function voice()
    local c = { playing = true }
    function c:IsValid() return not self.gone end
    function c:GetFullName() return "AudioComponent /Game/L.L:PersistentLevel.Puppet.Voice" end
    function c:IsPlaying() return self.playing end
    function c:Play() self.playing = true end
    function c:Stop() stops = stops + 1 self.playing = false end
    function c:SetTriggerParameter(n) triggers[#triggers + 1] = n end
    function c:SetBoolParameter(n, v) bools[#bools + 1] = n end
    return c
end
OBJECTS["/Script/Engine.Default__GameplayStatics"].SpawnSoundAttached = function(_, s, comp, socket)
    spawned = spawned + 1
    VOICE = voice()
    VOICE.socket = socket
    OBJECTS["/Game/L.L:PersistentLevel.Puppet.Voice"] = VOICE
    return VOICE
end
PUPPETS[2] = { IsValid = function() return true end, RootComponent = {},
    K2_GetActorLocation = function() return { X = 0, Y = 0, Z = 0 } end }
OBJECTS["%META%"] = sound("%META%", "MetaSoundSource")
'''


def _setup(game):
    game.run(SETUP)
    game.run(COMMON.replace('%META%', META))


def _shots(game, n=1, dt=0.1):
    for _ in range(n):
        game.clock += dt
        game.run('shots.tick()')


def test_a_meta_sound_goes_out_with_its_trigger(game):
    _setup(game)
    game.run('shots.tick() WEAPON.CurrentAmmoCount = 29 shots.tick()')
    assert game.eval('SENT[1]') == f'shot|{META}|1|m|Shoot'


def test_the_one_shot_sound_comes_before_the_meta_sound(game):
    _setup(game)
    game.run('bolt.AbilityData.Data.SfxData.AbilityActivationSound = sound(SHOT_SOUND, "SoundCue")')
    game.run('shots.tick() WEAPON.CurrentAmmoCount = 29 shots.tick()')
    assert game.eval('SENT[1]') == 'shot|/Game/Audio/Rifle_Shot.Rifle_Shot|1'


def test_no_sound_is_searched_again_with_other_ammunition(game):
    _setup(game)
    game.run('bolt.WeaponData.SfxData = {} WEAPON.CurrentAmmo = { IsValid = function() return true end, '
             'GetAddress = function() return 1 end, WeaponData = { SfxData = {} } }')
    game.run('shots.tick() WEAPON.CurrentAmmoCount = 29 shots.tick()')
    assert game.eval('#SENT') == 0
    # Other ammunition, which brings the sound in its own data.
    game.run(f'WEAPON.CurrentAmmo = {{ IsValid = function() return true end, GetAddress = function() return 2 end, '
             f'WeaponData = {{ SfxData = {{ AbilityMetaSound = sound("{META}", "MetaSoundSource") }} }} }}')
    game.run('WEAPON.CurrentAmmoCount = 28 shots.tick()')
    assert game.eval('SENT[1]') == f'shot|{META}|1|m|Shoot'


def test_one_voice_per_shooter_triggered_per_shot_and_stopped_when_idle(game):
    _setup(game)
    assert game.eval(f'shots.handle({{ "shot", "1", "{META}", "2", "m", "Shoot", from = 2 }})') is True
    _shots(game, 3)
    assert game.eval('spawned') == 1
    assert game.eval('#triggers') == 2 and game.eval('triggers[1]') == 'Shoot'
    assert game.eval('VOICE.socket') == 'hand_r'
    game.run(f'shots.handle({{ "shot", "1", "{META}", "1", "m", "Shoot", from = 2 }})')
    _shots(game, 1)
    assert game.eval('spawned') == 1 and game.eval('#triggers') == 3
    _shots(game, 1, dt=3.5)
    assert game.eval('stops') == 1
    # The next shot starts a voice again.
    game.run(f'shots.handle({{ "shot", "1", "{META}", "1", "m", "Shoot", from = 2 }})')
    _shots(game, 1)
    assert game.eval('spawned') == 2


def test_a_component_without_the_interface_call_gets_a_bool(game):
    _setup(game)
    game.run('local mk = voice voice = function() local c = mk() c.SetTriggerParameter = nil return c end')
    game.run(f'shots.handle({{ "shot", "1", "{META}", "2", "m", "Shoot", from = 2 }})')
    _shots(game, 3)
    assert game.eval('#triggers') == 0 and game.eval('#bools') == 2


def test_a_shooter_who_leaves_takes_its_voice(game):
    _setup(game)
    game.run(f'shots.handle({{ "shot", "1", "{META}", "1", "m", "Shoot", from = 2 }})')
    _shots(game, 1)
    game.run('shots.peerLeft(2)')
    assert game.eval('stops') == 1


def test_the_weapons_own_audio_component_is_the_last_place(game):
    # The bolt gun in play (2026-12-14): "no shot sound in 3 places"; it plays
    # its shots on a MetaSound of its own audio component.
    _setup(game)
    game.run('bolt.WeaponData.SfxData = {}')
    game.run(f'audio = {{ IsValid = function() return true end, GetAddress = function() return 41 end, '
             f'Sound = sound("{META}", "MetaSoundSource"), IsPlaying = function() return false end }}')
    game.run('WEAPON.K2_GetComponentsByClass = function() return { bolt, audio } end')
    game.run('shots.tick() WEAPON.CurrentAmmoCount = 29 shots.tick()')
    assert game.eval('SENT[1]') == f'shot|{META}|1|m|Shoot'


def test_a_plain_sound_of_the_weapon_counts_only_while_it_plays(game):
    _setup(game)
    game.run('bolt.WeaponData.SfxData = {}')
    game.run('audio = { IsValid = function() return true end, GetAddress = function() return 41 end, '
             'Sound = sound(SHOT_SOUND, "SoundCue"), IsPlaying = function() return false end }')
    game.run('WEAPON.K2_GetComponentsByClass = function() return { bolt, audio } end')
    game.run('shots.tick() WEAPON.CurrentAmmoCount = 29 shots.tick()')
    assert game.eval('#SENT') == 0
