"""power.lua: a switch press of our own inside the 1.5 s after another
player's change (audit #62). Every change in that window was taken for the
echo of the received one and dropped, and the 3 s check only healed "on
though off was wished": a light turned off here stayed off while it was on
everywhere else. Now a change in the window is looked at again when the
window is over, against the state wished, and a press of our own is what is
wished from then on, with mock game objects."""
from test_power_wish import SETUP

SWITCH = '''
SWITCH_FN = "/Game/Blueprints/Modules/Utility/Switches/BP_Module_Generic_Switch.BP_Module_Generic_Switch_C:StateUpdated"
obj(SWITCH_FN)
hook = nil
RegisterHook = function(fname, fn) if fname == SWITCH_FN then hook = fn end end
delayed = {}
ExecuteInGameThreadWithDelay = function(ms, f) delayed[#delayed + 1] = { at = clock + ms / 1000, f = f } end
function later()
    local d = delayed
    delayed = {}
    for _, e in ipairs(d) do if e.at <= clock then e.f() else delayed[#delayed + 1] = e end end
end
-- The game fires StateUpdated for every change, the player's or ours.
function fire(sw) hook({ get = function() return sw end }) end
function lever(n, id, on)
    local sw = addSwitch(n, id, on)
    sw.RootComponent = { GetAttachParent = function() return nil end }
    function sw:ToggleSwitch() self.on = not self.on toggles[#toggles + 1] = self.path fire(self) end
    function sw:TurnON() self.on = true fire(self) end
    function sw:TurnOFF() self.on = false fire(self) end
    load(sw)
    return sw
end
-- The player's own hand on the switch.
function press(sw) sw.on = not sw.on fire(sw) end
function tick(dt) clock = clock + (dt or 0.1) power.tick() later() end
function switchLines()
    local t = {}
    for _, s in ipairs(sent) do if s[2]:sub(1, 7) == "switch|" then t[#t + 1] = s[2] end end
    return t
end
'''

# An engine: a module with two buttons SwitchEngine and SwitchEngine1, child
# actors keyed c<module key>/<component> (ci40/SwitchEngine).
ENGINE = '''
CHILD_CLS = obj("/Script/Engine.ChildActorComponent")
engine = addActor("Engine_40", 40)
load(engine)
engine.children = {}
function engine:K2_GetComponentsByClass(c) if c == CHILD_CLS then return self.children end return {} end
function button(cname, n)
    local sw = lever("Button_" .. n, 400 + n, false)
    local comp = obj(engine.path .. "." .. cname)
    function comp:GetFName() return name(cname) end
    function comp:GetOwner() return engine end
    function comp:IsA(c) return c == CHILD_CLS end
    comp.ChildActor = sw
    sw.ParentComponent = { Get = function() return comp end }
    engine.children[#engine.children + 1] = comp
    return sw
end
b1, b2 = button("SwitchEngine", 1), button("SwitchEngine1", 2)
-- Both buttons show the engine: one press or toggle moves both, and the game
-- fires StateUpdated for each.
local function both() b1.on = not b1.on b2.on = b1.on fire(b1) fire(b2) end
function b1:ToggleSwitch() toggles[#toggles + 1] = self.path both() end
function b2:ToggleSwitch() toggles[#toggles + 1] = self.path both() end
function pressEngine() both() end
'''


def _setup(game, engine=False):
    game.run(SETUP)
    game.run(SWITCH)
    if engine:
        game.run(ENGINE)
    game.run('tick()')                     # hooks the switch
    return game.lua.globals()


def _lines(game):
    return list(game.eval('switchLines()').values())


def test_the_echo_of_a_received_change_is_not_sent(game):
    g = _setup(game)
    game.run('sw = lever("Lamp_7", 7, false)')
    game.run('msg("switch", "2", "i7", "1") tick()')
    assert g.sw.on is True
    for _ in range(40):
        game.run('tick()')
    assert _lines(game) == []
    assert g.sw.on is True


def test_a_press_inside_the_window_is_sent_once_when_it_is_over(game):
    g = _setup(game)
    game.run('sw = lever("Lamp_7", 7, false)')
    game.run('msg("switch", "2", "i7", "1") tick()')
    game.run('tick(0.4) press(sw) tick()')         # off again here at 0.5 s
    assert _lines(game) == []
    for _ in range(40):
        game.run('tick()')
    assert _lines(game) == ["switch|i7|0"]
    assert g.sw.on is False                        # the 3 s check keeps it


def test_a_press_the_other_way_inside_the_window_is_not_turned_back(game):
    g = _setup(game)
    game.run('sw = lever("Lamp_7", 7, true)')
    game.run('msg("switch", "2", "i7", "0") tick()')
    assert g.sw.on is False
    game.run('tick(0.4) press(sw) tick()')         # on again here
    for _ in range(40):
        game.run('tick()')
    assert _lines(game) == ["switch|i7|1"]
    assert g.sw.on is True


def test_a_press_after_the_window_is_not_turned_back_by_the_check(game):
    g = _setup(game)
    game.run('sw = lever("Lamp_7", 7, true)')
    game.run('msg("switch", "2", "i7", "0") tick()')
    game.run('tick(1.6) press(sw) tick()')         # on, between window and check
    assert _lines(game) == ["switch|i7|1"]
    for _ in range(40):
        game.run('tick()')
    assert g.sw.on is True
    assert _lines(game) == ["switch|i7|1"]


def test_engine_pair_press_inside_the_window_goes_out_once(game):
    g = _setup(game, engine=True)
    # Only the first button's line came: the engine is on here.
    game.run('msg("switch", "2", "ci40/SwitchEngine", "1") tick()')
    assert g.b1.on is True
    assert g.b2.on is True and _lines(game) == []
    # The player turns it off at once: the received button is still in its
    # window, the other is not. The press goes out once, not again when the
    # window is over (it is what is wished for both buttons now).
    game.run('tick(0.3) pressEngine() tick()')
    for _ in range(40):
        game.run('tick()')
    lines = _lines(game)
    assert len(lines) == 1 and lines[0].endswith("|0")
    assert g.b1.on is False and g.b2.on is False


def test_throttle_and_wheel_are_no_switches(game):
    """boat.lua sends them as levers. The Surface Runner's wheel, a class of its own, went out as a switch too
    and was turned over in the driver's hands by the other game's answer."""
    _setup(game)
    for cls in ("BP_Throttle_C", "BP_Steering_C", "BP_SteeringTruck_C"):
        game.run(f'''sw = lever("{cls}_0BP_Module_Generic_Switch_CSwitch", 7, false)
            sw.GetFName = function() return {{ ToString = function() return "{cls}_0BP_Module_Generic_Switch_CSwitch" end }} end
            press(sw) for _ = 1, 40 do tick() end''')
        assert _lines(game) == [], cls
        game.run('toggles = {} msg("switch", "2", "i7", "0") tick()')
        assert game.eval('#toggles') == 0, cls
