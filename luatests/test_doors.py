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


def test_the_host_settles_two_states_that_crossed(game):
    _setup(game, me=1)
    game.run('d = addDoor("/Game/A.Door1") doors.flush()')
    game.clock += 1
    game.run('doors.handle({ "doorstate", 0, "/Game/A.Door1", "2", from = 2 })')
    game.clock += 0.2
    game.run('doors.handle({ "doorstate", 0, "/Game/A.Door1", "0", from = 3 })')
    assert game.eval('sent("doorstate|/Game/A.Door1|0|c")') == 1


def test_a_state_for_a_door_not_loaded_yet_is_set_once_it_comes(game):
    _setup(game, me=2)
    game.run('doors.handle({ "doorstate", 0, "/Game/A.Door7", "2", from = 1 })')
    game.run('d = addDoor("/Game/A.Door7")')
    game.clock += 4
    game.run('doors.flush()')
    assert game.eval('d.states[1]') == 2


def test_the_ledger_holds_what_was_sent_and_received(game):
    _setup(game, me=2)
    game.run('a = addDoor("/Game/A.Door1") b = addDoor("/Game/A.Door2") doors.flush()')
    game.clock += 1
    game.run('a.DoorStateDesired = 2 doors.flush()')
    game.run('doors.handle({ "doorstate", 0, "/Game/A.Door2", "1", from = 1 })')
    game.run('L = doors.ledger()')
    assert game.eval('L["/Game/A.Door1"]') == "2"
    assert game.eval('L["/Game/A.Door2"]') == "2"      # an old game's raw 1 means open
