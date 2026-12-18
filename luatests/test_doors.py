"""doors.lua: upstream 0.2.32's polled doors with the rules for several players.

Doors are tables with the fields doors.lua reads (DoorStateDesired,
DoorPosition) and records of what it set; net is a stub that keeps what
was sent. Time is game.clock (os.clock).
"""

SETUP = '''
SENT = {}
DOORS = {}
local function door(path)
    local d = { DoorStateDesired = 0, DoorPosition = 0, path = path, states = {} }
    function d:IsValid() return true end
    function d:GetAddress() return path end
    function d:GetFullName() return "BP_DoorBase_C " .. path end
    function d:GetFName() return { ToString = function() return path end } end
    function d:SetDoorPosition(p) self.DoorPosition = p end
    function d:SetDoorState(s) self.states[#self.states + 1] = s self.DoorStateDesired = s end
    d.ModuleComponent = { IsValid = function() return true end, HasPower = function() return true end }
    return d
end
function addDoor(path) DOORS[path] = door(path) return DOORS[path] end
FindAllOf = function(cls)
    local out = {}
    if cls == "BP_DoorBase_C" then for _, d in pairs(DOORS) do out[#out + 1] = d end end
    return out
end
StaticFindObject = function(path)
    if path:find("BP_DoorBase", 1, true) then return { IsValid = function() return true end } end
    return DOORS[path]
end
NET = { HOST = 1, me = 1 }
function NET.isHost() return NET.me == NET.HOST end
function NET.send(...) SENT[#SENT + 1] = table.concat({ ... }, "|") end
doors = require("doors")
doors.init(NET, function() end)
function sent(prefix)
    local n = 0
    for _, s in ipairs(SENT) do if s:sub(1, #prefix) == prefix then n = n + 1 end end
    return n
end
'''


def _setup(game, me=1):
    game.run(SETUP)
    game.run(f"NET.me = {me}")


def test_a_door_opened_here_is_sent_once_as_open(game):
    _setup(game)
    game.run('d = addDoor("/Game/A.Door1") doors.flush()')
    game.clock += 1
    game.run('d.DoorStateDesired = 1 doors.flush() doors.flush()')
    assert game.eval('sent("doorstate|/Game/A.Door1|2")') == 1


def test_a_received_state_is_not_sent_back(game):
    _setup(game, me=2)
    game.run('d = addDoor("/Game/A.Door1") doors.flush()')
    game.clock += 1
    game.run('doors.handle({ "doorstate", 0, "/Game/A.Door1", "2", from = 1 }) doors.flush()')
    assert game.eval('d.states[1]') == 2
    assert game.eval('sent("doorstate")') == 0


def test_a_received_position_glides_instead_of_jumping(game):
    _setup(game, me=2)
    game.run('d = addDoor("/Game/A.Door1") doors.flush()')
    game.clock += 1
    game.run('doors.handle({ "doorpos", 0, "/Game/A.Door1", "1.0", from = 1 }) doors.flush()')
    first = game.eval('d.DoorPosition')
    assert 0 < first < 1
    game.run('for i = 1, 30 do doors.flush() end')
    assert game.eval('d.DoorPosition') == 1
    assert game.eval('sent("doorpos")') == 0


def test_two_players_dragging_one_door_everyone_follows_the_lower_slot(game):
    _setup(game, me=4)
    game.run('d = addDoor("/Game/A.Door1") doors.flush()')
    game.clock += 1
    game.run('doors.handle({ "doorpos", 0, "/Game/A.Door1", "0.2", from = 2 })')
    game.run('doors.handle({ "doorpos", 0, "/Game/A.Door1", "0.9", from = 3 })')   # ignored
    game.run('for i = 1, 30 do doors.flush() end')
    assert abs(game.eval('d.DoorPosition') - 0.2) < 0.01


def test_a_state_for_a_door_not_loaded_yet_is_set_once_it_comes(game):
    _setup(game, me=2)
    game.run('doors.handle({ "doorstate", 0, "/Game/A.Door7", "2", from = 1 })')
    game.run('d = addDoor("/Game/A.Door7")')
    game.clock += 6                                    # the next list of doors has it
    game.run('doors.flush()')
    assert game.eval('d.states[1]') == 2


def test_a_boat_door_is_the_same_door_whatever_the_level_instance_number(game):
    # The boat's level instance number grows with every world loaded in one
    # game run: with it in the path the door was another door in each game,
    # its state never came and was looked up again every 3 s (reports 20261214).
    _setup(game, me=2)
    game.run('d = addDoor("/Game/Maps/Boats/TestBoat_LevelInstance_3.TestBoat:PersistentLevel.Door_1") doors.flush()')
    game.run('doors.handle({ "doorstate", 0, "/Game/Maps/Boats/TestBoat_LevelInstance_#.TestBoat:PersistentLevel.Door_1", "2", from = 1 })')
    assert game.eval('d.states[1]') == 2
    game.clock += 1
    game.run('SENT = {} d.DoorStateDesired = 0 doors.flush()')
    assert game.eval('SENT[1]') == "doorstate|/Game/Maps/Boats/TestBoat_LevelInstance_#.TestBoat:PersistentLevel.Door_1|0"


def test_a_door_that_is_not_here_is_never_looked_up_by_path(game):
    _setup(game, me=2)
    game.run('LOOKED = 0 local f = StaticFindObject StaticFindObject = function(p) if not p:find("BP_DoorBase", 1, true) then LOOKED = LOOKED + 1 end return f(p) end')
    game.run('doors.handle({ "doorstate", 0, "/Game/A.Gone", "2", from = 1 })')
    for _ in range(10):
        game.clock += 6
        game.run('doors.flush()')
    assert game.eval('LOOKED') == 0


def test_the_ledger_holds_what_was_sent_and_received(game):
    _setup(game, me=2)
    game.run('a = addDoor("/Game/A.Door1") b = addDoor("/Game/A.Door2") doors.flush()')
    game.clock += 1
    game.run('a.DoorStateDesired = 2 doors.flush()')
    game.run('doors.handle({ "doorstate", 0, "/Game/A.Door2", "1", from = 1 })')
    game.run('L = doors.ledger()')
    assert game.eval('L["/Game/A.Door1"]') == "2"
    assert game.eval('L["/Game/A.Door2"]') == "2"      # an old game's raw 1 means open


def test_a_door_its_motor_moves_sends_its_state_but_no_positions(game):
    """The harbour gate a guest opened sounded switched on and off at the host
    (user 2026-12-17): its motor's positions went out and were set over the
    other game's own motor."""
    _setup(game)
    game.run('d = addDoor("/Game/A.Gate") d.DoorState = 0 doors.flush()')
    game.clock += 1
    game.run('d.DoorStateDesired = 2 d.DoorState = 1 doors.flush()')
    for p in (0.1, 0.3, 0.6, 1.0):
        game.clock += 0.1
        game.run(f'd.DoorPosition = {p} doors.flush()')
    game.run('d.DoorState = 2 doors.flush()')
    assert game.eval('sent("doorstate|/Game/A.Gate|2")') == 1
    assert game.eval('sent("doorpos")') == 0


def test_a_door_moved_by_hand_sends_its_positions(game):
    _setup(game)
    game.run('d = addDoor("/Game/A.Door1") d.DoorState = 4 doors.flush()')
    game.clock += 1
    game.run('d.Grabbing = true d.DoorPosition = 0.3 doors.flush()')
    assert game.eval('sent("doorpos|/Game/A.Door1|0.3")') == 1
    game.clock += 0.1
    game.run('d.Grabbing = false d.DoorPosition = 0.5 doors.flush()')  # let go, swinging on: Paused
    assert game.eval('sent("doorpos|/Game/A.Door1|0.5")') == 1


MAP = '''
function consumption(n)
    return { ForEach = function(self, fn) for i = 1, n do fn(i - 1, 1) end end }
end
'''


def test_a_motor_gate_without_power_gets_the_state_but_stays_where_it_is(game):
    # User 2026-12-17: the host's gate wanted open without power and stood shut;
    # the guests had it put wide open.
    _setup(game, me=2)
    game.run(MAP)
    game.run('g = addDoor("/Game/A.Gate") g.ElectricityConsumption = consumption(5)'
             ' g.ModuleComponent.HasPower = function() return false end doors.flush()')
    game.run('doors.handle({ "doorstate", "1", "/Game/A.Gate", "2" })')
    assert game.eval('g.states[1]') == 2
    assert game.eval('g.DoorPosition') == 0


def test_a_door_without_a_motor_is_put_at_its_end(game):
    _setup(game, me=2)
    game.run(MAP)
    game.run('h = addDoor("/Game/A.Hand") h.ModuleComponent = nil doors.flush()')
    game.run('doors.handle({ "doorstate", "1", "/Game/A.Hand", "2" })')
    assert game.eval('h.DoorPosition') == 1
