"""thrown.lua: a grenade another player throws (report 20261221-231817: a big
petrol grenade beside the host, who saw and heard nothing of it).

The thrower's game tells the throw (the grenade's OnSpawn) and the explosion
(its OnPlayEffectSystem), both heard through the DLL. Every other game makes
the same actor with the same speed, with bIsExploded set so that its own
Explode does nothing, and at the thrower's word runs what Explode runs without
the attack: a copy deals no damage."""
from conftest import table

BASE = "/Game/Blueprints/Weapon/Projectiles/BP_Grenade_Projectile_Base.BP_Grenade_Projectile_Base_C"
PETROL = "/Game/Blueprints/Weapon/Projectiles/BP_GrenadePetrolBig_Projectile.BP_GrenadePetrolBig_Projectile_C"
SWARM = "/Game/Blueprints/Weapon/Projectiles/BP_Grenade_Swarm.BP_Grenade_Swarm_C"

SETUP = r'''
logs, sent, hooks, quiet, spawned = {}, {}, {}, {}, {}
DLL, PEERS, T, LOADED, FAILED, SPAWN_WHY = true, 2, 100, {}, {}, nil
LOG = require("log")
LOG.debugOn = true
LOG.sink = function(_, fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end
function Rot(p, y, r) return { Pitch = p, Yaw = y, Roll = r } end
function RotP(r) return r.Pitch end
function FName(s) return s end
function said(text) for _, l in ipairs(logs) do if l:find(text, 1, true) then return true end end return false end

BASE, PETROL, SWARM = "''' + BASE + '''", "''' + PETROL + '''", "''' + SWARM + r'''"
local addrs = 1000
local function obj(t)
    addrs = addrs + 8
    local addr = addrs
    t.valid = true
    function t:IsValid() return self.valid end
    function t:GetAddress() return addr end
    return t
end
CLASSES = { [BASE] = obj({ path = BASE }), [PETROL] = obj({ path = PETROL, base = true }), [SWARM] = obj({ path = SWARM, base = true, swarm = true }),
    ["/Game/Other.Other_C"] = obj({ path = "/Game/Other.Other_C" }) }
FNS = { [BASE .. ":OnSpawn"] = obj({}), [BASE .. ":OnPlayEffectSystem"] = obj({}) }
StaticFindObject = function(path) return FNS[path] or CLASSES[path] end

-- A grenade actor: what the mod reads of it and calls on it.
function grenade(cls, x, y, z, vx, vy, vz)
    local a = obj({ cls = cls, loc = { X = x, Y = y, Z = z }, vel = { X = vx or 0, Y = vy or 0, Z = vz or 0 }, calls = {}, ToSpawn = 3 })
    a.DetonationAbility = obj({ Data = { ProjectileMaxLifetime = 4, tag = "data of " .. cls.path } })
    a.RootComponent, a.PointLight = obj({}), obj({})
    function a.PointLight:SetVisibility(on) a.calls[#a.calls + 1] = "light " .. tostring(on) end
    function a.RootComponent:SetSimulatePhysics(on) a.calls[#a.calls + 1] = "physics " .. tostring(on) end
    function a.RootComponent:SetPhysicsLinearVelocity(v, add, bone)
        a.calls[#a.calls + 1] = string.format("speed %.0f %.0f %.0f %s %s", v.X, v.Y, v.Z, tostring(add), bone)
    end
    function a:GetClass()
        return { GetFullName = function() return "BlueprintGeneratedClass " .. cls.path end,
            GetFName = function() return { ToString = function() return cls.path:match("([^.]+)$") end } end }
    end
    function a:IsA(c) return c == cls or (c == CLASSES[BASE] and cls.base == true) end
    function a:K2_GetActorLocation() return self.loc end
    function a:K2_GetActorRotation() return { Pitch = 10, Yaw = 20, Roll = 30 } end
    function a:GetVelocity() return self.vel end
    function a:K2_SetActorLocation(l, sweep, hit, teleport)
        self.loc = l
        self.calls[#self.calls + 1] = string.format("moved %.0f %.0f %.0f %s %s", l.X, l.Y, l.Z, tostring(sweep), tostring(teleport))
    end
    function a:SetLifeSpan(s) self.calls[#self.calls + 1] = "life " .. s end
    function a:OnPlaySFX(d) if BREAK then error("no sound") end self.calls[#self.calls + 1] = "sfx " .. d.tag end
    function a:OnPlayEffectSystem(d) self.calls[#self.calls + 1] = "effect " .. d.tag end
    function a:SetupIfDurationAttack() self.calls[#self.calls + 1] = "burns" end
    function a:K2_DestroyActor() self.valid = false self.calls[#self.calls + 1] = "destroyed" end
    -- Never on a copy: the attack and the game's own explosion.
    function a:OnRegisterAttack() self.calls[#self.calls + 1] = "ATTACK" end
    function a:Explode() self.calls[#self.calls + 1] = "EXPLODE" end
    return a
end

package.loaded.native = {
    spawnOn = true,
    hooks = function() return DLL end,
    onCall = function(path, fn) hooks[#hooks + 1] = { path, fn, "call" } return true end,
    onCallSelf = function(path, fn) hooks[#hooks + 1] = { path, fn, "self" } return true end,
    spawn = function(context, cls, loc, rot, settings)
        if SPAWN_WHY == "no" then return nil, "refused" end
        local a = grenade(cls, loc.X, loc.Y, loc.Z)
        a.settings, a.rot, a.context = settings, rot, context
        a.bIsExploded = false
        spawned[#spawned + 1] = a
        return a, SPAWN_WHY
    end,
}
package.loaded.assets = {
    want = function(path) if LOADED[path] then return CLASSES[path] end return nil end,
    failed = function(path) return FAILED[path] == true end,
}
package.loaded.faults = { fold = function(key, text, err) logs[#logs + 1] = "FAULT " .. key .. " " .. text .. " " .. tostring(err) end }
PAWN = obj({})
leave = {}
TH = require("thrown")
TH.init({ sendSure = function(...) local t = table.pack(...) for i = 1, t.n do t[i] = tostring(t[i]) end sent[#sent + 1] = table.concat(t, "|") end },
    function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end,
    function() return { Pawn = PAWN } end, function() return T end,
    { count = function() return PEERS end, onLeave = function(fn) leave[#leave + 1] = fn end },
    { endIsQuiet = function(a) quiet[#quiet + 1] = a end })
function tick(dt) T = T + (dt or 0.05) TH.tick(T) end
function hook(kind) for _, h in ipairs(hooks) do if h[3] == kind then return h[2] end end end
-- Another player's lines.
function thrown(from, n, cls, x, y, z, vx, vy, vz)
    return TH.handle({ "thrown", "1", tostring(n), cls, tostring(x), tostring(y), tostring(z), "1.0", "2.0", "3.0",
        tostring(vx or 100), tostring(vy or 200), tostring(vz or 300), from = from })
end
function boom(from, n, flag, x, y, z)
    return TH.handle({ "boom", "1", tostring(n), flag, tostring(x), tostring(y), tostring(z), from = from })
end
LOADED[PETROL], LOADED[SWARM], LOADED["/Game/Other.Other_C"] = true, true, true
'''


def _calls(game, expr):
    return table(game.eval(expr + '.calls'))


def test_both_calls_are_hooked_once_and_again_for_a_function_loaded_anew(game):
    game.run(SETUP)
    game.run('tick() tick(20) TH.reset() tick(20)')
    assert table(game.eval('(function() local t = {} for _, h in ipairs(hooks) do t[#t + 1] = h[1] .. " " .. h[3] end return t end)()')) == [
        BASE + ":OnSpawn call", BASE + ":OnPlayEffectSystem self"]
    game.run('FNS[BASE .. ":OnSpawn"] = { IsValid = function() return true end, GetAddress = function() return 77 end } TH.reset() tick(20)')
    assert game.eval('#hooks') == 3


def test_a_blueprint_not_in_the_game_yet_is_asked_for_again(game):
    game.run(SETUP)
    game.run('saved = FNS FNS = {} tick() tick(20)')
    assert game.eval('#hooks') == 0
    game.run('FNS = saved tick(20)')
    assert game.eval('#hooks') == 2


def test_nothing_is_hooked_without_the_dll(game):
    game.run(SETUP)
    game.run('DLL = false tick() tick(20) tick(20)')
    assert game.eval('#hooks') == 0


def test_an_own_throw_is_told_with_class_place_turn_and_speed(game):
    game.run(SETUP)
    game.run('tick() g = grenade(CLASSES[PETROL], 100, 200, 300, 500, 0, 250) hook("call")(g)')
    assert table(game.eval('sent')) == ["thrown|1|" + PETROL + "|100.0|200.0|300.0|10.0|20.0|30.0|500.0|0.0|250.0"]
    assert game.eval('quiet[1] == g') is True          # its end is not told as a thing gone


def test_alone_nothing_is_told(game):
    game.run(SETUP)
    game.run('PEERS = 0 tick() g = grenade(CLASSES[PETROL], 1, 2, 3) hook("call")(g) tick()')
    assert table(game.eval('sent')) == []


def test_an_explosion_that_leaves_the_grenade_is_told_with_its_place_now(game):
    game.run(SETUP)
    game.run('tick() g = grenade(CLASSES[PETROL], 100, 200, 300) hook("call")(g) sent = {}')
    game.run('g.loc = { X = 900, Y = 800, Z = 10 } hook("self")(g:GetAddress())')
    assert table(game.eval('sent')) == ["boom|1|1|900.0|800.0|10.0"]
    game.run('sent = {} hook("self")(g:GetAddress()) tick() tick()')    # told once
    assert table(game.eval('sent')) == []


def test_an_explosion_that_ends_the_grenade_is_told_with_the_place_read_last(game):
    game.run(SETUP)
    game.run('tick() g = grenade(CLASSES[PETROL], 100, 200, 300) hook("call")(g) sent = {}')
    game.run('g.loc = { X = 500, Y = 600, Z = 70 } tick() g.valid = false hook("self")(g:GetAddress())')
    assert table(game.eval('sent')) == ["boom|1|2|500.0|600.0|70.0"]


def test_a_grenade_gone_is_given_a_tick_for_its_explosion_to_be_heard(game):
    """The tick may see the actor gone before the DLL's call of that frame is
    in: told as "ended without exploding" only when none came by the next."""
    game.run(SETUP)
    game.run('tick() g = grenade(CLASSES[PETROL], 1, 2, 3) hook("call")(g) sent = {} g.valid = false tick()')
    assert table(game.eval('sent')) == []
    game.run('hook("self")(g:GetAddress()) tick() tick()')
    assert table(game.eval('sent')) == ["boom|1|2|1.0|2.0|3.0"]


def test_a_grenade_that_ends_without_exploding_is_told_as_gone(game):
    game.run(SETUP)
    game.run('tick() g = grenade(CLASSES[SWARM], 1, 2, 3) hook("call")(g) sent = {} g.valid = false tick() tick() tick()')
    assert table(game.eval('sent')) == ["boom|1|0|1.0|2.0|3.0"]


def test_another_players_throw_makes_a_copy_that_does_not_explode_by_itself(game):
    game.run(SETUP)
    game.run('thrown(2, 7, PETROL, 100, 200, 300, 500, 0, 250) tick()')
    assert game.eval('#spawned') == 1
    assert game.eval('spawned[1].settings') == ""      # the DLL's settings take no bool (spawn.hpp)
    assert game.eval('spawned[1].bIsExploded') is True
    assert game.eval('spawned[1].context == PAWN') is True
    assert game.eval('spawned[1].loc.X') == 100 and game.eval('spawned[1].rot.Yaw') == 2
    assert _calls(game, 'spawned[1]') == ["life 24", "physics true", "speed 500 0 250 false None"]
    assert game.eval('quiet[1] == spawned[1]') is True
    assert table(game.eval('sent')) == []              # a copy is told to nobody
    game.run('tick() tick()')
    assert game.eval('#spawned') == 1


def test_the_throwers_explosion_runs_the_effects_at_its_place_and_no_attack(game):
    game.run(SETUP)
    game.run('thrown(2, 7, PETROL, 100, 200, 300) tick() spawned[1].calls = {} boom(2, 7, "1", 900, 800, 10)')
    data = "data of " + PETROL
    assert _calls(game, 'spawned[1]') == ["moved 900 800 10 false true", "sfx " + data, "effect " + data, "burns", "light false"]
    game.run('boom(2, 7, "1", 1, 1, 1)')               # told twice: nothing more
    assert len(_calls(game, 'spawned[1]')) == 5


def test_a_grenade_that_went_with_its_explosion_takes_the_copy_along(game):
    game.run(SETUP)
    game.run('thrown(2, 7, PETROL, 100, 200, 300) tick() spawned[1].calls = {} boom(2, 7, "2", 900, 800, 10)')
    data = "data of " + PETROL
    assert _calls(game, 'spawned[1]') == ["moved 900 800 10 false true", "sfx " + data, "effect " + data, "destroyed"]


def test_a_grenade_that_ended_without_exploding_takes_the_copy_without_effects(game):
    game.run(SETUP)
    game.run('thrown(2, 7, SWARM, 100, 200, 300) tick() spawned[1].calls = {} boom(2, 7, "0", 900, 800, 10)')
    assert _calls(game, 'spawned[1]') == ["destroyed"]


def test_each_players_grenades_are_told_apart(game):
    game.run(SETUP)
    game.run('thrown(2, 1, PETROL, 1, 0, 0) thrown(3, 1, PETROL, 2, 0, 0) tick() boom(3, 1, "2", 5, 5, 5)')
    assert game.eval('spawned[1].valid') is True and game.eval('spawned[2].valid') is False


def test_a_swarm_grenades_copy_lets_out_no_swarm(game):
    game.run(SETUP)
    game.run('thrown(2, 1, SWARM, 1, 0, 0) thrown(2, 2, PETROL, 1, 0, 0) tick()')
    by_class = {game.eval('spawned[%d].cls.path' % i): game.eval('spawned[%d].ToSpawn' % i) for i in (1, 2)}
    assert by_class == {SWARM: 0, PETROL: 3}


def test_a_class_that_is_no_grenade_is_not_kept(game):
    game.run(SETUP)
    game.run('thrown(2, 1, "/Game/Other.Other_C", 1, 0, 0) tick()')
    assert game.eval('spawned[1].valid') is False and game.eval('said("is no grenade")') is True
    assert "physics true" not in _calls(game, 'spawned[1]')


def test_the_copy_waits_for_its_class_and_is_given_up_when_that_does_not_load(game):
    game.run(SETUP)
    game.run('LOADED[PETROL] = nil thrown(2, 1, PETROL, 1, 0, 0) tick() tick()')
    assert game.eval('#spawned') == 0
    game.run('LOADED[PETROL] = true tick()')
    assert game.eval('#spawned') == 1
    game.run('LOADED[PETROL] = nil thrown(2, 2, PETROL, 1, 0, 0) tick(5) tick(6) LOADED[PETROL] = true tick()')
    assert game.eval('#spawned') == 1 and game.eval('said("does not load, no copy")') is True


def test_an_explosion_told_before_the_class_is_in_is_shown_at_its_place(game):
    game.run(SETUP)
    game.run('LOADED[PETROL] = nil thrown(2, 1, PETROL, 1, 0, 0) tick() boom(2, 1, "2", 900, 800, 10) LOADED[PETROL] = true tick()')
    assert game.eval('spawned[1].loc.X') == 900
    data = "data of " + PETROL
    assert _calls(game, 'spawned[1]')[1:] == ["moved 900 800 10 false true", "sfx " + data, "effect " + data, "destroyed"]
    game.run('LOADED[PETROL] = nil thrown(2, 2, PETROL, 1, 0, 0) tick() boom(2, 2, "0", 1, 1, 1) LOADED[PETROL] = true tick()')
    assert game.eval('#spawned') == 1                  # ended without exploding: no copy at all


def test_a_player_who_leaves_takes_its_grenades_along(game):
    game.run(SETUP)
    game.run('thrown(2, 1, PETROL, 1, 0, 0) thrown(3, 1, PETROL, 2, 0, 0) tick() LOADED[PETROL] = nil thrown(2, 2, PETROL, 1, 0, 0)')
    game.run('leave[1](2) LOADED[PETROL] = true tick()')
    assert game.eval('spawned[1].valid') is False and game.eval('spawned[2].valid') is True
    assert game.eval('#spawned') == 2


def test_an_error_in_the_games_effect_call_is_folded_and_the_copy_goes(game):
    game.run(SETUP)
    game.run('thrown(2, 1, PETROL, 1, 0, 0) tick() BREAK = true boom(2, 1, "1", 5, 5, 5)')
    assert game.eval('spawned[1].valid') is False
    assert any(l.startswith("FAULT thrown-blast") and "no sound" in l for l in table(game.eval('logs')))


def test_a_copy_the_game_does_not_make_is_said(game):
    game.run(SETUP)
    game.run('SPAWN_WHY = "no" thrown(2, 1, PETROL, 1, 0, 0) tick() tick()')
    assert game.eval('said("no copy of player 2\'s BP_GrenadePetrolBig_Projectile_C (refused)")') is True


def test_without_the_dlls_spawn_no_copy_is_waited_for(game):
    game.run(SETUP)
    game.run('package.loaded.native.spawnOn = false thrown(2, 1, PETROL, 1, 0, 0) thrown(2, 2, PETROL, 1, 0, 0) tick()')
    assert game.eval('#spawned') == 0
    assert sum("without the DLL" in l for l in table(game.eval('logs'))) == 1


def test_other_lines_are_not_taken_and_broken_ones_do_nothing(game):
    game.run(SETUP)
    assert game.eval('TH.handle({ "gone", "1", "5", from = 2 })') is False
    assert game.eval('TH.handle({ "thrown", "1", "x", PETROL, from = 2 })') is True
    assert game.eval('TH.handle({ "thrown", "1", "1", PETROL, "1", "2", from = 2 })') is True
    assert game.eval('TH.handle({ "boom", "1", "9", "1", "1", "2", "3", from = 2 })') is True
    game.run('tick()')
    assert game.eval('#spawned') == 0


def test_an_explosion_is_not_given_to_another_players_waiting_grenade(game):
    game.run(SETUP)
    game.run('LOADED[PETROL] = nil thrown(2, 1, PETROL, 1, 0, 0) thrown(3, 1, PETROL, 2, 0, 0) boom(2, 1, "2", 900, 800, 10)')
    game.run('LOADED[PETROL] = true tick()')
    assert game.eval('spawned[1].loc.X') == 900 and game.eval('spawned[1].valid') is False
    assert game.eval('spawned[2].loc.X') == 2 and game.eval('spawned[2].valid') is True
