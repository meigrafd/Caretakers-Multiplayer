"""power.lua: what a player wears or holds (a weapon, a tool, the head lamp,
a tank on the back) is an actor of the game's equipment class, there only in
its wearer's game and named after the wearer's character. Its mode and level
went out like those of a machine of the world: the other game warned "machine
... does not exist here" each time a grinder ran or a head lamp was switched,
kept the word as a wish for 20 minutes and looked for the weapons' levels a
thousand times an evening (reports 20261220). The register marks such a module
and nothing of it is sent, with mock game objects."""

from test_power_gate import SETUP as GATE, SNAP, _lines
from test_power_p17 import SETUP, _sent

GEAR = '''
GEAR_CLS = obj("/Script/Voyage.VoyageEquipmentActor")
-- A module on an equipment actor, as the game names one on the own character.
function addGear(name, x, level)
    local m, a = addModule(name, x, 0, level, { cls = "BP_Weapon_Petrol_Grinder_C" })
    function a:IsA(c) return c == GEAR_CLS end
    return m, a
end
'''


def test_worn_gear_is_marked_in_the_register(game):
    game.run(SETUP + GEAR)
    game.run('''
        addGear("Grinder", 100, 40)
        addModule("Pump", 200, 0, 50, { cls = "BP_Pump_C" })
        census()
    ''')
    assert game.eval('power.NP.REG.list[1].gear') is True
    assert game.eval('power.NP.REG.list[2].gear') is False


def test_the_mode_of_worn_gear_is_not_sent(game):
    game.run(SETUP + GEAR)
    g = game.lua.globals()
    game.run('''
        guests[2] = { X = 0, Y = 0 }
        grinder = addGear("Grinder", 100, 40)
        pump = addModule("Pump", 200, 0, 50, { cls = "BP_Pump_C" })
        census()
        for i = 1, 5 do power.NP.REG.lazyLeft = 20 power.listModuleStates() end
        for i = 1, 5 do power.pollModuleStates() end      -- baseline: off
        grinder.state, pump.state = 2, 2                  -- the grinder runs, the pump is switched on
        clock = clock + 1.1
        for i = 1, 5 do power.pollModuleStates() end
    ''')
    ms = [ln for _, ln in _sent(g, "mstate")]
    assert len(ms) == 1 and "Pump_UAID_Pump" in ms[0] and ms[0].endswith("|2")
    assert game.eval('#power.MS.list') == 1


def test_the_level_of_worn_gear_is_not_sent(game):
    game.run(SETUP + GEAR)
    g = game.lua.globals()
    game.run('''
        guests[2] = { X = 0, Y = 0 }
        addGear("Flamethrower", 100, 40)
        addModule("Tank", 200, 0, 50)
        census()
        chargeRound()
    ''')
    lines = " ".join(ln for _, ln in _sent(g, "charge"))
    assert "Tank_UAID_Tank=0:50.0" in lines
    assert "Flamethrower" not in lines


def test_the_join_snapshot_leaves_worn_gear_out(game):
    game.run(GATE)
    g = game.lua.globals()
    # Every actor of the game answers IsA; this world's did not need it so far.
    game.run('''
        local plain = addActor
        function addActor(...)
            local a = plain(...)
            function a:IsA() return false end
            return a
        end
    ''')
    game.run(SNAP)
    game.run('''
        GEAR_CLS = obj("/Script/Voyage.VoyageEquipmentActor")
        local a = addActor("/Game/L.L:PersistentLevel.BP_FirstPersonCharacter_New_C1-4-DA_Weapon_Petrol_Grinder-77", 977)
        function a:GetClass() return { GetFName = function() return name("BP_Weapon_Petrol_Grinder_C") end } end
        function a:IsA(c) return c == GEAR_CLS end
        local m = obj(a.path .. ".VoyageModule")
        m.owner = a
        function m:GetOwner() return self.owner end
        function m:GetDesiredModuleState() return 2 end
        modules[#modules + 1] = m
        ready(2)
    ''')
    for _ in range(80):
        game.run('tick()')
    states = ";".join(ln.split("|", 1)[1] for ln in _lines(g, "2") if ln.startswith("mstates|"))
    assert len(states.split(";")) == 30
    assert "Grinder" not in states and "977" not in states
