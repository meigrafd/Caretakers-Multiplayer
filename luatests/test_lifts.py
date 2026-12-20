"""doors.lua, elevators (audit #56): every game runs the ride itself (the
buttons are synced switches), and a stop pressed a little apart leaves them
at different heights. Only the host sent where an elevator stopped, and only
for elevators it had loaded; a liftpos for one not loaded here was dropped.
Now every game sends its own stops; within a stop the lowest slot that sent
one counts everywhere; a game that has the elevator not loaded keeps the
height and puts it there once it loads (the host too: its save).

Elevators are tables with PlatformDistance and an UpdatePlatformLocation
recorder; time is game.clock (os.clock)."""
import pytest

from conftest import table

SETUP = '''
SENT, LIFTS, LOADED = {}, {}, {}
function addLift(name, d)
    local path = "/Game/Map.Map:PersistentLevel." .. name
    local l = { PlatformDistance = d or 0, path = path, updates = 0 }
    function l:IsValid() return true end
    function l:GetAddress() return path end
    function l:GetFullName() return "MovingPlatform_C " .. path end
    function l:GetFName() return { ToString = function() return name end } end
    l.MovingPlatformComponent = { UpdatePlatformLocation = function() l.updates = l.updates + 1 end }
    LIFTS[name] = l
    return l
end
function load(name) LOADED[name] = true end
function unload(name) LOADED[name] = nil end
FindAllOf = function(cls)
    local out = {}
    if cls == "MovingPlatform_C" then for name in pairs(LOADED) do out[#out + 1] = LIFTS[name] end end
    return out
end
StaticFindObject = function(path)
    for name, l in pairs(LIFTS) do if l.path == path and LOADED[name] then return l end end
    return nil
end
NET = { HOST = 1, me = 1 }
function NET.isHost() return NET.me == NET.HOST end
function NET.send(...) SENT[#SENT + 1] = table.concat({ ... }, "|") end
doors = require("doors")
doors.init(NET, function() end)
P = "/Game/Map.Map:PersistentLevel."
function liftpos(name, d, from) doors.handle({ "liftpos", "1", P .. name, string.format("%.1f", d), from = from }) end
function sentLifts()
    local out = {}
    for _, s in ipairs(SENT) do if s:sub(1, 7) == "liftpos" then out[#out + 1] = s end end
    SENT = {}
    return out
end
'''


def _setup(game, me=1):
    game.run(SETUP)
    game.run(f"NET.me = {me}")


def _run(game, s, step=0.05):
    t = game.clock + s
    while game.clock < t:
        game.clock += step
        game.run('doors.flush()')


def _ride(game, name, to, s=2.0):
    """The elevator here moves to `to` over s seconds, then stands."""
    start = game.eval(f'LIFTS["{name}"].PlatformDistance')
    steps = int(s / 0.05)
    for i in range(1, steps + 1):
        game.run(f'LIFTS["{name}"].PlatformDistance = {start + (to - start) * i / steps}')
        game.clock += 0.05
        game.run('doors.flush()')


def _d(game, name="Lift"):
    return game.eval(f'LIFTS["{name}"].PlatformDistance')


def _start(game, me):
    _setup(game, me)
    game.run('addLift("Lift", 0) load("Lift")')
    _run(game, 0.5)


def test_a_guest_sends_its_own_stop(game):
    _start(game, 3)
    _ride(game, "Lift", 500)
    _run(game, 0.6)
    assert table(game.eval('sentLifts()')) == [f"liftpos|/Game/Map.Map:PersistentLevel.Lift|500.0"]


def test_the_lowest_slot_that_sent_a_stop_counts_everywhere(game):
    _start(game, 3)
    _ride(game, "Lift", 500)
    _run(game, 0.6)
    game.run('sentLifts()')
    game.run('liftpos("Lift", 480, 2)')
    assert _d(game) == 480
    game.run('liftpos("Lift", 520, 4)')               # higher slot within the stop: ignored
    _run(game, 0.6)
    assert _d(game) == 480
    # Putting it there is no stop of this game's own: nothing sent.
    assert table(game.eval('sentLifts()')) == []


def test_a_higher_slots_stop_gives_way_to_this_games_lower_one(game):
    _start(game, 4)
    game.run('liftpos("Lift", 470, 6)')               # came before this game's own stop
    _ride(game, "Lift", 500)
    _run(game, 0.6)
    assert _d(game) == 500
    assert table(game.eval('sentLifts()')) == [f"liftpos|/Game/Map.Map:PersistentLevel.Lift|500.0"]


def test_a_lower_slots_stop_that_came_during_the_ride_is_taken_without_a_send(game):
    _start(game, 4)
    game.run('LIFTS.Lift.PlatformDistance = 100')
    _run(game, 0.3)                                   # moving now
    game.run('liftpos("Lift", 480, 2)')
    _ride(game, "Lift", 500)
    _run(game, 0.6)
    assert _d(game) == 480
    assert table(game.eval('sentLifts()')) == []


def test_after_the_window_a_new_stop_of_a_higher_slot_counts(game):
    _start(game, 3)
    game.run('liftpos("Lift", 480, 2)')
    assert _d(game) == 480
    _run(game, 10)
    game.run('liftpos("Lift", 200, 5)')
    assert _d(game) == 200


def test_a_new_ride_here_starts_a_new_stop(game):
    _start(game, 3)
    game.run('liftpos("Lift", 480, 2)')
    _run(game, 0.5)
    _ride(game, "Lift", 100)
    _run(game, 0.6)
    assert _d(game) == 100
    assert table(game.eval('sentLifts()')) == [f"liftpos|/Game/Map.Map:PersistentLevel.Lift|100.0"]


@pytest.mark.parametrize("me", [1, 3])
def test_an_elevator_not_loaded_here_is_put_where_it_stopped_once_it_loads(game, me):
    # The host keeps it too: its save is what later guests load.
    _setup(game, me)
    game.run('addLift("Far", 0)')
    _run(game, 0.5)
    game.run('liftpos("Far", 750, 2)')
    assert _d(game, "Far") == 0
    game.run('load("Far")')
    _run(game, 6)                                     # the next scan finds it
    assert _d(game, "Far") == 750
    assert game.eval('LIFTS.Far.updates') == 1
    assert table(game.eval('sentLifts()')) == []


def test_an_elevator_made_anew_gets_the_height_it_missed(game):
    _start(game, 3)
    game.run('unload("Lift")')
    _run(game, 6)
    game.run('liftpos("Lift", 640, 1)')
    game.run('LIFTS.Lift = nil addLift("Lift", 0) load("Lift")')
    _run(game, 6)
    assert _d(game) == 640


def test_two_players_the_guest_follows_the_hosts_stop(game):
    _start(game, 2)
    _ride(game, "Lift", 505)
    _run(game, 0.6)
    game.run('sentLifts() liftpos("Lift", 500, 1)')
    assert _d(game) == 500


def test_two_players_the_host_follows_a_guest_ride_it_did_not_see(game):
    # The host did not ride (not loaded at the press): the guest's stop counts.
    _setup(game, 1)
    game.run('addLift("Lift", 0)')
    _run(game, 0.5)
    game.run('liftpos("Lift", 900, 2)')
    game.run('load("Lift")')
    _run(game, 6)
    assert _d(game) == 900


LIFT_AT = 'LIFTS["Lift"].K2_GetActorLocation = function() return { X = 0, Y = 0, Z = 0 } end'


def test_a_moving_elevator_near_is_busy(game):
    # doors.liftBusyNear: the ride left movedAt a moment ago, the elevator
    # stands across from loc (height left out: a shaft is tall).
    _start(game, 1)
    game.run(LIFT_AT)
    _ride(game, "Lift", 500)
    assert game.eval('doors.liftBusyNear({ X = 100, Y = 0, Z = 9999 }, 1500, 2)') == "Lift"


def test_it_is_free_again_after_the_settle_time(game):
    _start(game, 1)
    game.run(LIFT_AT)
    _ride(game, "Lift", 500)
    _run(game, 3)                                        # past settle = 2
    assert game.eval('doors.liftBusyNear({ X = 100, Y = 0, Z = 9999 }, 1500, 2)') is None


def test_an_elevator_far_across_is_not_busy(game):
    _start(game, 1)
    game.run(LIFT_AT)
    _ride(game, "Lift", 500)
    assert game.eval('doors.liftBusyNear({ X = 5000, Y = 0, Z = 0 }, 1500, 2)') is None


def test_a_height_put_here_counts_as_moving(game):
    # A liftpos for a stopped elevator puts it there: movedAt counts, though
    # this game never rode.
    _start(game, 3)
    game.run(LIFT_AT)
    _run(game, 1)
    game.run('liftpos("Lift", 800, 2)')
    assert game.eval('doors.liftBusyNear({ X = 0, Y = 0, Z = 0 }, 1500, 2)') == "Lift"


# An elevator as something a player rides (report 20261218-220107): main.lua
# asks for the key of what the player stands on, peers.lua for the actor and
# its moving floor behind a key.
RIDE = '''
function floorOf(l, ok)
    l.Platform = { IsValid = function() return ok ~= false end, name = "Platform" }
    return l.Platform
end
other = { GetAddress = function() return "/Game/Map.Map:PersistentLevel.Crate" end }
'''


def test_an_elevator_gives_its_key_and_its_moving_floor(game):
    _start(game, 2)
    game.run(RIDE)
    game.run('floor = floorOf(LIFTS.Lift)')
    key = game.eval('doors.liftKey(LIFTS.Lift)')
    assert key == "lift:/Game/Map.Map:PersistentLevel.Lift"
    assert game.eval('doors.liftKey(other)') is None            # not an elevator
    assert game.eval('doors.isLift("lift:/x")') and not game.eval('doors.isLift("id123")')
    assert not game.eval('doors.isLift(nil)')
    assert game.eval(f'select(1, doors.liftOf("{key}")) == LIFTS.Lift')
    assert game.eval(f'select(2, doors.liftOf("{key}")) == floor')
    assert game.eval('doors.liftOf("id123")') is None and game.eval('doors.liftOf("lift:/nowhere")') is None
    assert game.eval('doors.liftRaw("id123")') is None


def test_an_elevator_streamed_out_is_no_longer_ridden(game):
    _start(game, 2)
    game.run(RIDE)
    game.run('floorOf(LIFTS.Lift)')
    key = game.eval('doors.liftKey(LIFTS.Lift)')
    game.run(f'raw = doors.liftRaw("{key}")')
    assert game.eval('raw ~= nil')
    # Freed by the game: at once, before the next scan has dropped it.
    game.run('function LIFTS.Lift:IsValid() return false end unload("Lift")')
    assert game.eval(f'doors.liftRaw("{key}")') is None and game.eval(f'doors.liftOf("{key}")') is None
    _run(game, 6)                                               # the scan
    assert game.eval('doors.liftKey(LIFTS.Lift)') is None
    # Loaded again as a new actor: a new table, so a puppet attaches anew.
    game.run('old = LIFTS.Lift addLift("Lift", 0) floorOf(LIFTS.Lift) load("Lift")')
    _run(game, 6)
    assert game.eval(f'doors.liftRaw("{key}") ~= nil and doors.liftRaw("{key}") ~= raw')
    assert game.eval('doors.liftKey(LIFTS.Lift)') == key


def test_an_elevator_without_a_floor_and_a_new_world(game):
    _start(game, 2)
    game.run(RIDE)
    key = game.eval('doors.liftKey(LIFTS.Lift)')
    assert game.eval(f'doors.liftOf("{key}")') is None          # no Platform read
    game.run('floorOf(LIFTS.Lift, false)')
    assert game.eval(f'doors.liftOf("{key}")') is None          # its floor is gone
    game.run('floorOf(LIFTS.Lift)')
    assert game.eval(f'doors.liftOf("{key}") ~= nil')
    game.run('doors.reset()')
    assert game.eval('doors.liftKey(LIFTS.Lift)') is None and game.eval(f'doors.liftRaw("{key}")') is None


def test_an_elevator_first_known_from_a_stop_sent_here_can_be_ridden_at_once(game):
    _setup(game, 2)
    game.run(RIDE)
    game.run('addLift("Lift", 0) floorOf(LIFTS.Lift) load("Lift")')
    game.run('liftpos("Lift", 480, 1)')                         # before any scan
    assert game.eval('doors.liftKey(LIFTS.Lift)') == "lift:/Game/Map.Map:PersistentLevel.Lift"
