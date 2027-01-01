"""zap.lua: another player's weapon effect (wfx: a flamethrower's flame) is
attached to that player's puppet. An effect not loaded in this game yet is
asked for in the background; it was then dropped, so the first flame of a
weapon not seen before in a session never showed (report 20261220-223921: a
guest's flame pistol at the host, NS_Fire_FlamePistol loaded 66 ms after the
flame's line came). It is shown when it is in."""
from test_zap_fx_handles import SETUP

SHOWN = SETUP.replace('zap = require("zap")', '''
loaded, pending, asked = {}, {}, {}
package.loaded.assets = {
    want = function(path)
        if loaded[path] then return loaded[path] end
        asked[#asked + 1] = path
        if not loaded[path] and pending[path] ~= false then pending[path] = true end
        return nil
    end,
    pending = function(path) return pending[path] == true end,
}
package.loaded.anim = { mesh = function(p) return p.Mesh end }
zap = require("zap")
''') + '''
puppet = { Mesh = { name = "mesh" }, GetAddress = function() return 70 end, IsValid = function() return true end }
zap.peers = { puppet = function(id) if id == 2 then return puppet end end }
spawned, destroyed, refuse = {}, 0, false
local lib = {}
function lib:SpawnSystemAttached(sys, mesh, socket, loc, rot)
    if refuse then return nil end
    local n = #spawned + 1
    local c = { IsValid = function() return true end, GetFullName = function() return "NiagaraComponent /P.P:Made" .. n end }
    function c:GetOwner() return puppet end
    function c:K2_DestroyComponent() destroyed = destroyed + 1 end
    spawned[n] = { sys = sys.path, mesh = mesh.name, socket = socket, x = loc.X, c = c }
    return c
end
local find0 = StaticFindObject
StaticFindObject = function(path)
    if path == "/Script/Niagara.Default__NiagaraFunctionLibrary" then return lib end
    local n = path:match("^/P%.P:Made(%d+)$")
    if n then return spawned[tonumber(n)].c end
    return find0(path)
end
FLAME = "/Game/VFX/NS_Fire.NS_Fire"
function arrive(path)
    pending[path] = nil
    loaded[path] = { IsValid = function() return true end, GetAddress = function() return 901 end, path = path }
    byAddr[901] = loaded[path]
end
function on(key) return zap.handle({ "wfx", "1", key or "jet", "1", FLAME, "hand_r", "10,0,0", "0.0,0.0,0.0", from = 2 }) end
function off(key) return zap.handle({ "wfx", "1", key or "jet", "0", from = 2 }) end
'''


def test_a_loaded_effect_is_attached_to_the_players_puppet(game):
    game.run(SHOWN + 'arrive(FLAME) on()')
    assert game.eval('#spawned') == 1
    assert game.eval('spawned[1].sys') == "/Game/VFX/NS_Fire.NS_Fire"
    assert game.eval('spawned[1].mesh') == "mesh" and game.eval('spawned[1].socket') == "hand_r"


def test_an_effect_still_loading_is_shown_when_it_is_in(game):
    """It never was: the flame that made the game load its effect stayed
    unseen however long it burned."""
    game.run(SHOWN + 'on() zap.tick() zap.tick()')
    assert game.eval('#spawned') == 0 and game.eval('#asked') == 1    # asked once, not every tick
    game.run('arrive(FLAME) zap.tick()')
    assert game.eval('#spawned') == 1
    game.run('zap.tick() zap.tick()')
    assert game.eval('#spawned') == 1                                 # once


def test_but_not_when_it_went_off_meanwhile(game):
    game.run(SHOWN + 'on() zap.tick() off() arrive(FLAME) zap.tick() zap.tick()')
    assert game.eval('#spawned') == 0


def test_each_waiting_effect_of_a_player_is_shown(game):
    game.run(SHOWN + 'on("jet") on("smoke") arrive(FLAME) zap.tick()')
    assert game.eval('#spawned') == 2


def test_an_effect_that_does_not_load_is_not_waited_for(game):
    game.run(SHOWN + 'pending[FLAME] = false on() zap.tick() zap.tick()')
    assert game.eval('#spawned') == 0
    # load() leaves a path that would not load alone for a while: not asked for every tick.
    assert game.eval('#asked') == 1


def test_without_a_puppet_it_waits_for_the_puppet_not_the_tick(game):
    game.run(SHOWN + 'local p = puppet puppet = nil zap.peers.puppet = function() return puppet end '
             'on() arrive(FLAME) zap.tick() zap.tick()')
    assert game.eval('#spawned') == 0


def test_the_effect_the_engine_refuses_is_not_kept(game):
    game.run(SHOWN + 'arrive(FLAME) refuse = true on() refuse = false zap.tick()')
    assert game.eval('#spawned') == 0
    game.run('off() on()')
    assert game.eval('#spawned') == 1 and game.eval('destroyed') == 0


def test_an_effect_going_off_ends_its_component(game):
    game.run(SHOWN + 'arrive(FLAME) on() off()')
    assert game.eval('#spawned') == 1 and game.eval('destroyed') == 1


def test_the_effects_values_go_onto_the_copy(game):
    """A flame pistol's fire has Multiplier 0 of itself: the copy ran unseen."""
    game.run(SHOWN + '''
        set = {}
        local spawn = lib.SpawnSystemAttached
        function lib:SpawnSystemAttached(...)
            local c = spawn(self, ...)
            function c:SetVariableFloat(name, v) set[#set + 1] = tostring(name) .. "=" .. v end
            return c
        end
        FName = function(n) return n end
        function value(v) return zap.handle({ "wfxv", "1", "jet", v, from = 2 }) end
        value("Multiplier:1.50") arrive(FLAME) on()         -- told before the effect was made
    ''')
    assert list(game.eval("set").values()) == ["Multiplier=1.5"]
    game.run('value("Multiplier:0.25,Charge:-1.00")')
    assert list(game.eval("set").values())[1:] == ["Multiplier=0.25", "Charge=-1.0"]
    game.run('off() on()')                                  # a new flame does not get the old one's
    assert game.eval("#set") == 3


def test_the_effects_values_are_read_from_its_own_store(game):
    game.run(SHOWN + '''
        local bytes = { string.pack("<ff", 7, 1.5):byte(1, -1) }
        local function off(n, o) return { Name = { ToString = function() return n end }, Offset = o } end
        read = zap.fxValues.read({ OverrideParameters = { ParameterData = bytes,
            SortedParameterOffsets = { off("User.Other", 0), off("User.Multiplier", 4) } } })
    ''')
    assert game.eval("read") == "Multiplier:1.50"
