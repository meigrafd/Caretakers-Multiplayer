"""zap.lua: the sounds of a held tool go to the other players (user
2026-12-16: the Rhino dismantle tool was not heard). The tool plays its
grinding on audio components it makes on itself. The DLL tells of each new
sound component (native.follow); the tool's own are kept, and which of their
sounds start and stop is sent (wsnd). The other game plays them at the puppet's
hand."""
from test_zap_fx_handles import SETUP

TOOL = SETUP.replace("zap = require(\"zap\")", '''
reads = 0
audio = {}
kind = "/Script/Voyage.VoyageWeaponResource"
local function isA(self, cls) return cls.path == kind or cls.path == "/Script/Voyage.VoyageEquipmentActor" end
tool = { IsValid = function() return true end, GetAddress = function() return 5 end, IsA = isA }
weapon.IsA = isA
stranger = { IsA = function() return false end, IsValid = function() return true end, GetAddress = function() return 6 end,
    GetClass = function() return { GetFName = function() return { ToString = function() return "Other" end } end } end }
-- The DLL's list of new objects: made[i] is event i.
made, asked = {}, 0
EFindName = { FNAME_Find = 0 }
local fname0 = FName
FName = function(s, find) if find then return { GetComparisonIndex = function() return 77 end } end return s end
CoopNativeTrack = function() return 0, #made end
CoopNativeEvents = function(_, mark)
    asked = asked + 1
    if mark >= #made then return mark, false end
    return mark + 1, false, 1, made[mark + 1]
end
function sound(addr, path, owner)
    local c = { addr = addr, owner = owner or tool, playing = true, Sound = { IsValid = function() return true end,
        GetFullName = function() return "SoundWave " .. path end } }
    c.VolumeMultiplier, c.PitchMultiplier, c.DefaultParameters, c.InstanceParameters = 1, 1, {}, {}
    function c:IsA(cls) return cls.path == "/Script/Engine.AudioComponent" end
    function c:IsValid() return true end
    function c:IsPlaying() return self.playing end
    function c:GetAddress() return self.addr end
    function c:GetOwner() return self.owner end
    byAddr[addr] = c
    made[#made + 1] = c
    if c.owner == tool then audio[#audio + 1] = c end
    return c
end
local comps0 = weapon.K2_GetComponentsByClass
function weapon:K2_GetComponentsByClass(cls)
    if cls and cls.path == "/Script/Engine.AudioComponent" then reads = reads + 1 return audio end
    return comps0(self, cls)
end
function param(name, t, v)
    return { ParamName = { ToString = function() return name end }, ParamType = t, BoolParam = v, IntParam = v, FloatParam = v }
end
-- The game's triggers as the DLL hands them over.
named, hookedName = {}, nil
CoopNativeHooks = function() return true end
CoopNativeTrace = function() end
CoopNativeHookName = function(addr, id) hookedName = id return true end
CoopNativeNameEvents = function()
    local e = table.remove(named, 1)
    if not e then return 0 end
    return 0, hookedName, e[1], e[2]
end
function trigger(c, name) named[#named + 1] = { c, name } end
-- Loaded assets as the game has them: an address the DLL can hold.
assetAt = 9000
package.loaded.assets = { failed = function() return false end, pending = function() return false end,
    want = function(p)
        assetAt = assetAt + 1
        local o = { IsValid = function() return true end, path = p, at = assetAt }
        function o:GetAddress() return self.at end
        byAddr[assetAt] = o
        return o
    end }
spawned = {}
local find0 = StaticFindObject
StaticFindObject = function(path)
    if path == "/Script/Engine.Default__GameplayStatics" then
        return { IsValid = function() return true end, GetAddress = function() return 6000 end, SpawnSoundAttached = function(_, s, mesh, socket, _, _, _, _, _, _, _, att, _, auto)
            local c = { s = s.path, socket = socket, playing = true, stopped = false, att = att and att.path, auto = auto, calls = {} }
            for _, f in ipairs({ "SetFloatParameter", "SetBoolParameter", "SetIntParameter", "SetTriggerParameter", "SetVolumeMultiplier", "SetPitchMultiplier" }) do
                c[f] = function(self, n, v) self.calls[#self.calls + 1] = f:match("Set(%a+)") .. " " .. tostring(n) .. (v ~= nil and " " .. tostring(v) or "") end
            end
            function c:GetOwner() return puppet end
            function c:K2_DestroyComponent() self.destroyed = true end
            function c:IsValid() return not self.stopped end
            function c:IsPlaying() return self.playing end
            function c:Play() self.playing = true self.replays = (self.replays or 0) + 1 end
            function c:Stop() self.stopped = true end
            function c:GetAddress() return 7000 + #spawned end
            function c:GetFullName() return "AudioComponent /W.W:Snd" .. #spawned end
            spawned[#spawned + 1] = c
            byAddr[c:GetAddress()] = c
            return c
        end }
    end
    return find0(path)
end
zap = require("zap")''') + '''
puppet = { IsValid = function() return true end, Mesh = "mesh", SkeletalMeshComponent = "mesh" }
zap.peers = { puppet = function(id) return id == 2 and puppet or nil end, onLeave = function() end, onPuppet = function() end }
function wsnd(...) local m = { "wsnd", "1", ... } m.from = 2 zap.handle(m) end
function count(k) local n = 0 for _, l in ipairs(sent) do if l:sub(1, #k + 1) == k .. "|" then n = n + 1 end end return n end
'''


def test_a_tool_sound_starting_and_stopping_is_sent(game):
    game.run(TOOL)
    game.run('zap.frame() s = sound(30, "/Game/Audio/Grind.Grind") clock = clock + 0.016 zap.frame()')
    # Told in the very next frame.
    assert [l for l in table_of(game, "sent") if l.startswith("wsnd|")] == ["wsnd|/Game/Audio/Grind.Grind|1|hand_r|v=1;p=1"]
    game.run('s.playing = false clock = clock + 0.11 zap.frame()')
    assert [l for l in table_of(game, "sent") if l.startswith("wsnd|")][-1] == "wsnd|/Game/Audio/Grind.Grind|0"


def test_a_sound_the_tool_was_made_with_is_known_from_the_start(game):
    game.run(TOOL)
    game.run('s = sound(30, "/Game/Audio/Motor.Motor") s.playing = false zap.frame()')
    assert game.eval('count("wsnd")') == 0
    game.run('s.playing = true clock = clock + 0.11 zap.frame()')
    assert game.eval('count("wsnd")') == 1


def test_the_tools_list_is_read_once_and_a_long_sound_is_said_again(game):
    game.run(TOOL)
    game.run('sound(30, "/Game/Audio/Grind.Grind") for i = 1, 60 do clock = 10 + i * 0.016 zap.frame() end')
    assert game.eval('reads') == 1
    assert game.eval('count("wsnd")') == 1
    game.run('for i = 1, 150 do clock = 11 + i * 0.016 zap.frame() end')
    assert game.eval('reads') == 1
    assert game.eval('count("wsnd")') == 2                    # said again after 2 s


def test_sounds_of_others_are_not_the_tools(game):
    game.run(TOOL)
    game.run('zap.frame() sound(31, "/Game/Audio/Step.Step", stranger) clock = clock + 0.2 zap.frame()')
    assert game.eval('count("wsnd")') == 0


def test_a_destroyed_component_ends_its_sound_and_its_handle(game):
    game.run(TOOL)
    game.run('zap.frame() sound(30, "/Game/Audio/Grind.Grind") clock = clock + 0.016 zap.frame()')
    game.run('byAddr[30] = nil clock = clock + 0.11 zap.frame()')
    assert table_of(game, "sent")[-1] == "wsnd|/Game/Audio/Grind.Grind|0"
    assert game.eval('zap.parts.toolSounds') == 0


def test_putting_the_tool_away_ends_its_sounds(game):
    game.run(TOOL)
    game.run('zap.frame() sound(30, "/Game/Audio/Grind.Grind") clock = clock + 0.016 zap.frame()')
    game.run('package.loaded.gear.weaponPaths = {} clock = clock + 1 zap.frame()')
    assert "wsnd|/Game/Audio/Grind.Grind|0" in table_of(game, "sent")


def test_a_weapon_with_ammunition_sends_no_tool_sounds(game):
    # Its shots go by shots.lua.
    game.run(TOOL)
    game.run('kind = "/Script/Voyage.VoyageWeaponBallistic" weapon.CurrentAmmoCount = 5')
    game.run('function weapon:GetClass() return { IsValid = function() return true end, GetFName = function() return { ToString = function() return "BP_Weapon_Pistol_C" end } end } end')
    game.run('sound(30, "/Game/Audio/Shot.Shot") zap.frame() clock = clock + 1 zap.frame()')
    assert game.eval('count("wsnd")') == 0


def test_the_other_game_plays_it_at_the_hand_and_again_when_it_ends(game):
    game.run(TOOL)
    game.run('wsnd("/Game/Audio/Grind.Grind", "1", "hand_r")')
    assert game.eval('#spawned') == 1 and game.eval('spawned[1].socket') == "hand_r"
    game.run('spawned[1].playing = false clock = clock + 0.11 zap.tick()')
    assert game.eval('spawned[1].replays') is None             # its "off" may be on the way
    game.run('clock = clock + 0.31 zap.tick()')
    assert game.eval('spawned[1].replays') == 1 and game.eval('#spawned') == 1
    game.run('zap.handle({ "wsnd", "1", "/Game/Audio/Grind.Grind", "0", from = 2 })')
    assert game.eval('spawned[1].stopped') is True


def test_a_weapon_run_on_fuel_is_a_tool_and_its_triggers_go_over(game):
    # The Rhino (BP_Weapon_Petrol_Grinder): its engine plays from the moment it
    # is drawn and is silent until the game sends it "ToolStart".
    game.run(TOOL)
    game.run('function weapon:GetClass() return { IsValid = function() return true end, GetFName = function() return { ToString = function() return "BP_Weapon_Petrol_Grinder_C" end } end } end')
    game.run('e = sound(30, "/Game/Audio/Engine.Engine") trigger(e, "FuelYes") zap.frame()')
    last = lambda: [l for l in table_of(game, "sent") if l.startswith("wsnd|")][-1]
    assert last() == "wsnd|/Game/Audio/Engine.Engine|1|hand_r|v=1;p=1;t:FuelYes=1"
    game.run('trigger(e, "ToolStart") e.InstanceParameters = { param("SpinVelocity", 3, 0.51234), param("IsGrinding", 1, true), param("Gear", 2, 3), param("Word", 4, 1) }'
             ' clock = clock + 0.11 zap.frame()')
    assert last() == "wsnd|/Game/Audio/Engine.Engine|1|hand_r|v=1;p=1;f:SpinVelocity=0.512;b:IsGrinding=1;i:Gear=3;t:FuelYes=1;t:ToolStart=2"
    # Sent again: the number grows, and it moves to the end.
    game.run('trigger(e, "ToolStop") trigger(e, "ToolStart") e.InstanceParameters = {} clock = clock + 0.11 zap.frame()')
    assert last().endswith("v=1;p=1;t:FuelYes=1;t:ToolStop=3;t:ToolStart=4")
    n = game.eval('count("wsnd")')
    game.run('clock = clock + 0.11 zap.frame()')
    assert game.eval('count("wsnd")') == n                    # nothing changed: nothing sent


def test_triggers_of_other_sounds_are_left_alone(game):
    game.run(TOOL)
    game.run('s = sound(31, "/Game/Audio/Step.Step", stranger) t = sound(30, "/Game/Audio/Grind.Grind") trigger(s, "Step") zap.frame()')
    assert [l for l in table_of(game, "sent") if l.startswith("wsnd|")] == ["wsnd|/Game/Audio/Grind.Grind|1|hand_r|v=1;p=1"]


def test_the_other_game_sets_the_state_and_fires_each_trigger_once(game):
    game.run(TOOL)
    game.run('wsnd("/Game/Audio/Engine.Engine", "1", "hand_r", "v=0.5;p=1;a=/Game/Audio/Range.Range;f:SpinVelocity=0.5;b:IsGrinding=1;t:FuelYes=1;t:ToolStart=2")')
    calls = lambda: table_of(game, "spawned[1].calls")
    assert game.eval('spawned[1].att') == "/Game/Audio/Range.Range" and game.eval('spawned[1].auto') is False
    state = ["VolumeMultiplier 0.5", "FloatParameter SpinVelocity 0.5", "BoolParameter IsGrinding true"]
    assert calls() == state                                   # no trigger to a sound just made
    game.run('clock = clock + 0.11 zap.tick()')
    fired = ["TriggerParameter FuelYes", "TriggerParameter ToolStart"]
    assert calls() == state + state + fired
    game.run('clock = clock + 0.11 zap.tick() wsnd("/Game/Audio/Engine.Engine", "1", "hand_r", "v=0.5;p=1;f:SpinVelocity=0.5;b:IsGrinding=0;t:FuelYes=1;t:ToolStart=2;t:ToolStop=3")')
    assert calls()[len(state + state + fired):] == ["BoolParameter IsGrinding false", "TriggerParameter ToolStop"]


def test_a_sound_without_a_range_is_given_one(game):
    game.run(TOOL)
    game.run('wsnd("/Game/Audio/Grind.Grind", "1", "hand_r")')
    assert "SAT_Sys_Tools" in game.eval('spawned[1].att')


def test_a_sound_not_said_again_ends_by_itself(game):
    # A lost "off" or a sender that crashed: no grinding without end.
    game.run(TOOL)
    game.run('wsnd("/Game/Audio/Grind.Grind", "1", "hand_r") for i = 1, 20 do clock = clock + 0.4 zap.tick() end')
    assert game.eval('spawned[1].stopped') is True


def table_of(game, name):
    t = game.eval(name)
    return [t[i] for i in range(1, len(t) + 1)]
