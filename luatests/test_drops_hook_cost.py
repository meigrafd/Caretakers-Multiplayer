"""drops.lua's BeginPlay hook and its waiting copies.

The hook runs for every loose piece that begins play (thousands as a world
loads around a far player). It asked the machines about each one before it
knew whether the piece was near the player or on a boat at all, and built the
piece's path though only the copy of another player's drop needs it.

A copy waiting for its owner's rest was looked up by path at the end of the
wait; most are gone by then, and a path that is gone is the slow lookup (154
of them in one session, 14-19 ms each)."""
from conftest import table
from test_drops_bind import SETUP

MACHINES = SETUP + '''
asked, names = 0, 0
drops.machines = { nearMachine = function() asked = asked + 1 return nil end, runsJob = function() return false end,
    positions = function() return {} end }
function far(name)
    local a = looseItem(name, IRON, 90000)
    local full = a.GetFullName
    function a:GetFullName() names = names + 1 return full(self) end
    return a
end
'''


def test_a_piece_off_every_boat_asks_no_machine_and_no_path(game):
    game.run(MACHINES)
    game.run('for i = 1, 50 do begin(far("Loot" .. i)) end')
    assert game.eval('asked') == 0
    assert game.eval('names') == 0


def test_a_piece_on_a_boat_far_from_the_player_asks_the_machines_once(game):
    game.run(MACHINES)
    game.run('function props.onBoat() return true end begin(far("Loot"))')
    assert game.eval('asked') == 1


def test_output_at_a_machine_on_a_followed_boat_is_still_frozen(game):
    game.run(MACHINES)
    game.run('''
        function props.onBoat() return true end
        function props.deckBoat() return {} end
        function props.hideOutput() hidden = true end
        drops.machines.nearMachine = function() asked = asked + 1 return { actor = "M" } end
        drops.machines.runsJob = function() return true end
        a = far("Out") a.physics = true
        function a:GetActorBounds() end
        begin(a)
    ''')
    assert game.eval('a.physics') is False
    assert game.eval('hidden') is True
    assert game.eval('asked') == 1


def test_a_drop_next_to_the_player_on_a_followed_boat_is_still_frozen(game):
    game.run(MACHINES)
    game.run('''
        function props.onBoat() return true end
        function props.deckBoat() return {} end
        a = looseItem("Mine", IRON, 100)
        begin(a)
    ''')
    assert game.eval('a.physics') is False


WAITING = SETUP + '''
finds = {}
local real = StaticFindObject
StaticFindObject = function(path) finds[path] = (finds[path] or 0) + 1 return real(path) end
COPY = "/Game/L.L:PersistentLevel.Copy1"
-- Another player's drop on land: its copy waits here for the owner's rest.
drop("77", 100) tick() tick()
local root = copies[1].RootComponent
function root:IsSimulatingPhysics() return copies[1].physics end
function root:GetAttachParent() return nil end
'''


def test_a_waiting_copy_still_here_is_put_down_as_before(game):
    game.run(WAITING)
    assert game.eval('copies[1].physics') is False
    game.run('finds = {} clock = clock + 26 tick()')
    assert game.eval('finds[COPY]') == 1
    assert game.eval('copies[1].physics') is True
    assert not [l for l in table(game.eval('logs')) if "error" in l]


def test_a_waiting_copy_a_gone_came_for_is_not_looked_up(game):
    game.run(WAITING)
    # Picked up over there: the gone removed the copy here.
    game.run('objects[COPY] = nil function props.goneSince() return clock end')
    game.run('finds = {} clock = clock + 26 tick()')
    assert game.eval('finds[COPY]') is None
    assert not [l for l in table(game.eval('logs')) if "error" in l]


def test_with_the_dll_a_gone_copy_answers_from_its_handle(game):
    game.run(SETUP)
    game.run('''
        native = require("native")
        native.on = true
        kept, released = {}, 0
        function native.keep(o) kept[#kept + 1] = o return #kept end
        function native.get(h) return nil end           -- gone
        function native.release(h) if h then released = released + 1 end end
    ''')
    game.run(WAITING.replace(SETUP, ""))
    assert game.eval('#kept') == 1
    game.run('finds = {} clock = clock + 26 tick()')
    assert game.eval('finds[COPY]') is None
    assert game.eval('released') == 1


def test_a_null_root_on_a_waiting_copy_is_no_error(game):
    game.run(WAITING)
    game.run('''
        copies[1].RootComponent = { IsValid = function() error("UObject instance is nullptr") end }
        ok, err = pcall(function() clock = clock + 26 tick() end)
    ''')
    assert game.eval('ok') is True
    assert not [l for l in table(game.eval('logs')) if "error" in l]
