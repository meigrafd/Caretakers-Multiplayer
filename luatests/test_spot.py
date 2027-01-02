"""spot.lua: a guest starts where it last stood (user 2026-12-08). Until then it
always started where the host stood when the save was sent."""

import pytest

SETUP = r'''
logs = {}
CHARACTER = { name = "Character" }
SURV = {}
StaticFindObject = function(p)
    if p == "/Script/Engine.Character" then return CHARACTER end
    if p == "/Script/Voyage.VoyageSurvivalComponent" then return SURV end
    if p == "/Script/Engine.Default__KismetMathLibrary" then return KML end
    if p == "/Script/Engine.Default__KismetSystemLibrary" then return KSL end
end
-- A boat's transform is a plain offset and a yaw that turns nothing here.
KML = {}
function KML:InverseTransformLocation(t, l) return { X = l.X - t.X, Y = l.Y - t.Y, Z = l.Z - t.Z } end
function KML:TransformLocation(t, l) return { X = l.X + t.X, Y = l.Y + t.Y, Z = l.Z + t.Z } end
KSL = {}
function KSL:LineTraceSingle(_, from, to, _, _, _, _, out) if not GROUND then return false end out.OutHit = { Location = { X = from.X, Y = from.Y, Z = DECK_Z } } return true end
DECK_Z = 400
function makeBoat(x, y, z, yaw)
    local b = { X = x, Y = y, Z = z, yaw = yaw }
    function b:GetTransform() return { X = self.X, Y = self.Y, Z = self.Z } end
    function b:K2_GetActorRotation() return { Pitch = 0, Yaw = self.yaw, Roll = 0 } end
    function b:GetActorBounds(_, o, e) o.X, o.Y, o.Z = self.X, self.Y, self.Z e.X, e.Y, e.Z = 1000, 300, 500 end
    return b
end
BOATS = {}
package.loaded.boat = { list = function() return BOATS end, find = function(k) return BOATS[k] end,
    rescan = function() end, keyOf = function(b) for k, v in pairs(BOATS) do if v == b then return k end end end }
Rot = function(p, y, r) return { Pitch = p, Yaw = y, Roll = r } end
DEAD = false
AT = { X = 0, Y = 0, Z = 100 }
YAW = 90
teleports = {}
PAWN = { CharacterMovement = { MovementMode = 1 } }
function PAWN:IsValid() return true end
function PAWN:IsA(c) return c == CHARACTER end
function PAWN:K2_GetActorLocation() return { X = AT.X, Y = AT.Y, Z = AT.Z } end
function PAWN:K2_GetActorRotation() return { Pitch = 0, Yaw = YAW, Roll = 0 } end
function PAWN:GetComponentByClass() return { IsDead = function() return DEAD end } end
function PAWN:K2_TeleportTo(l, r)
    teleports[#teleports + 1] = l
    AT = { X = l.X, Y = l.Y, Z = l.Z }
end
PC = { Pawn = PAWN }
-- The world's save: where it has a boat that is not loaded.
SAVED = {}
native = require("native")
native.first = function(c) return c == "VoyagePersistentSubsystem" and {} or nil end
native.savePlace = function(_, id) return SAVED[id] end
GROUND = true
ROLE, KEY, NAMEKEY = "guest", "k1", "n1"
lobby = { role = function() return ROLE end, guestKey = function() return KEY end,
    guestNameKey = function() return NAMEKEY end }
BOAT = false
props = { onBoat = function() return BOAT ~= false end, boatAt = function() return BOAT or nil end }
spot = require("spot")
spot.init(function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end, function() return PC end, lobby, "main", props)
DIR = "ue4ss/Mods/CoopSync/io/main/"
function readf(name)
    local f = io.open(DIR .. name, "r")
    if not f then return nil end
    local s = f:read("a")
    f:close()
    return s
end
-- A plats_<key>.txt is the old file (until 0.3.27): the next read moves it
-- into state.json.
function writef(name, s)
    local f = io.open(DIR .. name, "w")
    f:write(s)
    f:close()
end
-- The kept place of a host world key (state.json, "guestPositions") written
-- as the old file's line, nil when none.
function place(k)
    local e = require("store").getIn("guestPositions", k)
    if not e then return nil end
    if e.boat == true then return "boat\n" end
    local function n(v) return string.format("%.0f", v) end
    local s = n(e.x) .. " " .. n(e.y) .. " " .. n(e.z) .. " " .. n(e.yaw)
    if type(e.boat) == "string" then
        s = "boat " .. e.boat .. " " .. s
        if e.world then s = s .. " " .. n(e.world.x) .. " " .. n(e.world.y) .. " " .. n(e.world.z) end
    end
    return s .. "\n"
end
T = 100
function tick(dt) T = T + (dt or 1) spot.tick(T) end
'''


def _setup(game):
    (game.root / "ue4ss/Mods/CoopSync/io/main").mkdir(parents=True, exist_ok=True)
    game.run(SETUP)


def test_the_place_is_kept_while_walking_and_the_guest_is_put_back_there(game):
    _setup(game)
    game.run('tick() AT = { X = 5000, Y = -2000, Z = 300 } YAW = 45 tick(5)')
    assert game.eval('place("k1")') == "5000 -2000 300 45\n"
    assert game.eval('place("n1")') == "5000 -2000 300 45\n"
    # Back the next time: the save puts the guest at the host.
    game.run('spot.reset() AT = { X = 0, Y = 0, Z = 100 } teleports = {} tick()')
    assert game.eval('#teleports') == 1
    assert game.eval('AT.X') == 5000 and game.eval('AT.Y') == -2000 and game.eval('AT.Z') == 350


def test_nothing_kept_or_standing_on_the_place_means_no_move(game):
    _setup(game)
    game.run('tick()')
    assert game.eval('#teleports') == 0
    game.run('spot.reset() writef("plats_k1.txt", "30 0 100 0\\n") tick()')
    assert game.eval('#teleports') == 0


def test_a_place_a_few_steps_from_the_hosts_is_gone_back_to(game):
    # Report 20261219-215742: on a battery 3.6 m from where the save puts the
    # guest and 1.9 m above it; left "staying" beside the host (within 10 m).
    _setup(game)
    game.run('AT = { X = 696824, Y = -16403, Z = 2590 }')
    game.run('writef("plats_k1.txt", "696918 -16697 2784 0\\n") tick()')
    assert game.eval('#teleports') == 1
    assert game.eval('AT.X') == 696918 and game.eval('AT.Y') == -16697 and game.eval('AT.Z') == 2834


def test_on_a_boat_the_guest_is_put_back_on_that_boat_wherever_it_lies(game):
    # User 2026-12-08: started beside the host, the guest's boat lay far away.
    _setup(game)
    game.run('BOATS.id7 = makeBoat(9000, 0, 0, 30) BOAT = BOATS.id7')
    game.run('tick() AT = { X = 9200, Y = 50, Z = 300 } YAW = 40 tick(5)')
    assert game.eval('place("k1")') == "boat id7 200 50 300 10 9200 50 300\n"
    # The boat has sailed on since.
    game.run('BOATS.id7.X = 50000 BOATS.id7.yaw = 90 BOAT = false')
    game.run('spot.reset() AT = { X = 0, Y = 0, Z = 100 } teleports = {} tick()')
    assert game.eval('#teleports') == 1
    assert (game.eval('AT.X'), game.eval('AT.Y'), game.eval('AT.Z')) == (50200, 50, 350)


def test_a_boat_not_there_yet_is_waited_for_then_the_host(game):
    _setup(game)
    game.run('writef("plats_k1.txt", "boat id9 0 0 300 0\\n") tick()')
    assert game.eval('#teleports') == 0
    game.run('BOATS.id9 = makeBoat(7000, 0, 0, 0) tick(3)')
    assert game.eval('AT.X') == 7000
    # Never there: beside the host after the wait.
    game.run('spot.reset() BOATS = {} teleports = {} tick() tick(5) tick(6)')
    assert game.eval('#teleports') == 0
    assert any("is not here" in l for l in game.eval('logs').values())


def test_a_boat_not_loaded_where_the_guest_starts_is_gone_to_and_boarded(game):
    # The boat lay 2 km from the host and was loaded in no game (2026-12-08).
    _setup(game)
    game.run('writef("plats_k1.txt", "boat id5 100 0 300 0 334700 67100 490\\n") tick() tick(5) tick(6)')
    assert (game.eval('AT.X'), game.eval('AT.Y')) == (334700, 67100)
    assert game.eval('place("k1")') == "boat id5 100 0 300 0 334700 67100 490\n"   # not overwritten meanwhile
    assert game.eval('spot.ready()') is False           # the loading view stays
    game.run('BOATS.id5 = makeBoat(334600, 67100, 100, 0) tick()')
    assert (game.eval('AT.X'), game.eval('AT.Y'), game.eval('AT.Z')) == (334700, 67100, 450)


def test_a_boat_sailed_off_since_is_gone_to_where_the_save_has_it(game):
    # User 2027-01-02: the host sailed away and went ashore far from the boat; the guest was
    # put where the boat had lain, fell into the sea three times and came back at the host's.
    _setup(game)
    line = "boat id9223372035538369076 100 0 300 0 334700 67100 490\\n"
    game.run(f'writef("plats_k1.txt", "{line}") SAVED[9223372035538369076] = {{ X = 900000, Y = -50000, Z = 100 }} tick()')
    assert (game.eval('AT.X'), game.eval('AT.Y'), game.eval('AT.Z')) == (900000, -50000, 550)
    for _ in range(6):                                  # nothing under it yet: held, not sent home
        game.run('PAWN.CharacterMovement.MovementMode = 3 AT.Z = -700 tick(1)')
        assert game.eval('AT.Z') == 550 and game.eval('spot.ready()') is False
    game.run('BOATS.id9223372035538369076 = makeBoat(900010, -50000, 100, 0) tick()')
    assert (game.eval('AT.X'), game.eval('AT.Z'), game.eval('spot.ready()')) == (900110, 450, True)


def test_a_boat_that_does_not_come_leaves_the_guest_at_the_host_not_in_the_sea(game):
    _setup(game)
    game.run('AT = { X = 70, Y = 80, Z = 100 } SAVED[5] = { X = 900000, Y = 0, Z = 0 }')
    game.run('writef("plats_k1.txt", "boat id5 0 0 300 0 1 1 1\\n") tick() tick(31)')
    assert (game.eval('AT.X'), game.eval('AT.Y'), game.eval('spot.ready()')) == (70, 80, True)


def test_a_place_on_land_is_gone_back_to_wherever_the_host_and_the_boat_are(game):
    # User 2027-01-02: logged out at one complex, the host sailed on to another.
    _setup(game)
    game.run('BOATS.id7 = makeBoat(9000, 0, 0, 0) tick() AT = { X = -4000000, Y = 2000, Z = 300 } tick(5)')
    game.run('spot.reset() BOATS.id7.X = 800000 AT = { X = 800000, Y = 0, Z = 100 } tick()')
    assert (game.eval('AT.X'), game.eval('AT.Y')) == (-4000000, 2000)


def test_where_it_swims_is_kept_and_the_sea_is_no_missing_ground(game):
    # Report 20261218-045556: left 120 m under water, started on the boat 3.3 km away.
    _setup(game)
    game.run('tick() PAWN.CharacterMovement.MovementMode = 4 AT = { X = 7000, Y = 0, Z = -11900 } tick(5)')
    assert game.state()["guestPositions"]["k1"] == {"x": 7000, "y": 0, "z": -11900, "yaw": 90, "swim": True}
    game.run('spot.reset() AT = { X = 0, Y = 0, Z = 100 } tick() teleports = {} tick() AT.Z = -13000 tick()')
    assert game.eval('#teleports') == 0                 # dives on, by itself


def test_a_seated_player_is_kept_where_it_sits(game):
    # Walked up to the runner and drove it off: started again where it had got in.
    _setup(game)
    game.run('tick() AT = { X = 7000, Y = 0, Z = 100 } tick(5) SEAT = { IsValid = function() return true end, IsA = function() return false end }')
    game.run('PC.Pawn = SEAT BOATS.id4 = makeBoat(50000, 0, 0, 0) BOAT = BOATS.id4 AT = { X = 50100, Y = 0, Z = 300 } tick(5)')
    assert game.eval('place("k1")') == "boat id4 100 0 300 90 50100 0 300\n"
    # A gyro: on the ground, then in the air, where the last place stays.
    game.run('BOAT = false AT = { X = 60000, Y = 0, Z = 300 } tick(5)')
    assert game.eval('place("k1")') == "60000 0 300 90\n"
    game.run('GROUND = false AT = { X = 70000, Y = 0, Z = 30000 } tick(5)')
    assert game.eval('place("k1")') == "60000 0 300 90\n"


def test_the_place_by_the_hosts_name_wins_over_an_older_one_by_another_way_in(game):
    game.write_state({"guestPositions": {"k1": {"x": 1000, "y": 0, "z": 100, "yaw": 0}, "n1": {"x": 9000, "y": 0, "z": 100, "yaw": 0}}})
    _setup(game)
    game.run('tick()')
    assert game.eval('AT.X') == 9000


def test_an_older_boat_line_goes_on_the_deck_of_the_only_boat(game):
    _setup(game)
    game.run('BOATS.id3 = makeBoat(30000, 500, 0, 0) writef("plats_k1.txt", "boat\\n") tick()')
    assert (game.eval('AT.X'), game.eval('AT.Y'), game.eval('AT.Z')) == (30000, 500, 550)
    # Two boats: which one is not known, beside the host.
    game.run('spot.reset() BOATS.id4 = makeBoat(0, 9000, 0, 0) AT = { X = 0, Y = 0, Z = 100 } teleports = {} tick()')
    assert game.eval('#teleports') == 0


def test_not_kept_while_falling_dead_or_without_a_body(game):
    _setup(game)
    game.run('writef("plats_k1.txt", "100 0 100 0\\n") tick()')
    for change in ('PAWN.CharacterMovement.MovementMode = 3', 'DEAD = true', 'PC.Pawn = { IsValid = function() return false end }'):
        game.run(change + ' AT = { X = 7000, Y = 0, Z = 100 } tick(5)')
        assert game.eval('place("k1")') == "100 0 100 0\n", change


def test_falling_through_the_ground_is_put_back_a_few_times(game):
    _setup(game)
    game.run('writef("plats_k1.txt", "8000 0 1000 0\\n") tick()')
    assert game.eval('#teleports') == 1
    for n in range(2, 5):
        game.run('AT.Z = 200 tick()')
        assert game.eval('#teleports') == n
    # TRIES = 3: no ground there (open sea where a boat lay when the host's game
    # crashed, user 2026-12-10): back beside the host, and that place is kept.
    game.run('AT.Z = 200 tick()')
    assert game.eval('#teleports') == 5
    assert game.eval('teleports[5].X') == 0 and game.eval('teleports[5].Z') == 150
    assert any("back beside the host" in l for l in game.lua.globals().logs.values())
    assert game.eval('place("k1")') == "0 0 100 90\n"


def test_the_host_and_a_world_without_a_key_keep_nothing(game):
    _setup(game)
    game.run('ROLE = "host" AT = { X = 7000, Y = 0, Z = 100 } tick() tick(5)')
    assert game.eval('place("k1")') is None
    game.run('ROLE = "guest" KEY = nil tick(5)')
    assert game.eval('place("k1")') is None


def test_flush_writes_at_once_after_the_restore(game):
    _setup(game)
    assert game.eval('spot.flush("x")') is False        # not restored yet
    game.run('tick() AT = { X = 6000, Y = 0, Z = 100 }')
    assert game.eval('spot.flush("pausemenu")') is True
    assert game.eval('place("k1")') == "6000 0 100 90\n"


def test_not_ready_until_put_back(game):
    # main.lua sends the guest's place and lifts the loading view only then:
    # the others saw the guest beside the host and then jump away.
    _setup(game)
    game.run('writef("plats_k1.txt", "boat id9 0 0 300 0\\n")')
    assert game.eval('spot.ready()') is False
    game.run('tick()')
    assert game.eval('spot.ready()') is False          # still waiting for the boat
    game.run('BOATS.id9 = makeBoat(7000, 0, 0, 0) tick()')
    assert game.eval('spot.ready()') is True
    game.run('ROLE = "host"')
    assert game.eval('spot.ready()') is True


def test_a_jump_down_after_standing_at_the_place_is_the_players_own(game):
    # User 2026-12-08: the guest jumped down soon after being put back and was
    # put back again twice.
    _setup(game)
    game.run('writef("plats_k1.txt", "8000 0 1000 0\\n") tick()')
    assert game.eval('#teleports') == 1
    game.run('tick()')                                # stands at the place
    game.run('PAWN.CharacterMovement.MovementMode = 3 AT.Z = 200 tick()')
    assert game.eval('#teleports') == 1


def test_still_falling_at_the_place_keeps_the_watch(game):
    _setup(game)
    game.run('writef("plats_k1.txt", "8000 0 1000 0\\n") tick()')
    game.run('PAWN.CharacterMovement.MovementMode = 3 tick()')   # in the air, ground not there yet
    game.run('AT.Z = 200 tick()')
    assert game.eval('#teleports') == 2


def test_the_place_is_kept_in_state_json_with_english_names(game):
    _setup(game)
    game.run('tick() AT = { X = 5000, Y = -2000, Z = 300 } YAW = 45 tick(5)')
    assert game.state()["guestPositions"]["k1"] == {"x": 5000, "y": -2000, "z": 300, "yaw": 45}
    game.run('KEY, NAMEKEY = "k2", "n2" writef("plats_k2.txt", "boat id7 200 50 300 10 9200 50 300\\n") spot.reset() tick()')
    assert not (game.root / "ue4ss/Mods/CoopSync/io/main/plats_k2.txt").exists()
    assert game.state()["guestPositions"]["k2"] == {"boat": "id7", "x": 200, "y": 50, "z": 300, "yaw": 10,
                                                    "world": {"x": 9200, "y": 50, "z": 300}}


def test_a_place_kept_under_the_old_name_key_moves_to_the_new_one(game):
    # Until 0.3.30 the key by the host's player name began with namn_.
    game.write_state({"guestPositions": {"namn_Al_W": {"x": 5000, "y": -2000, "z": 300, "yaw": 45}}})
    _setup(game)
    game.run('KEY, NAMEKEY = "k9", "name_Al_W" tick()')
    assert game.state()["guestPositions"] == {"name_Al_W": {"x": 5000, "y": -2000, "z": 300, "yaw": 45}}


def test_the_new_name_key_wins_over_the_old_one(game):
    game.write_state({"guestPositions": {"namn_Al_W": {"x": 1, "y": 1, "z": 1, "yaw": 0},
                                         "name_Al_W": {"x": 5000, "y": -2000, "z": 300, "yaw": 45}}})
    _setup(game)
    game.run('KEY, NAMEKEY = "k9", "name_Al_W" tick()')
    assert game.state()["guestPositions"] == {"name_Al_W": {"x": 5000, "y": -2000, "z": 300, "yaw": 45}}


def test_an_old_place_file_under_the_old_name_key_is_read(game):
    _setup(game)
    game.run('KEY, NAMEKEY = "k9", "name_Al_W"')
    game.run('writef("plats_namn_Al_W.txt", "300 0 100 0\\n") spot.reset() tick()')
    assert not (game.root / "ue4ss/Mods/CoopSync/io/main/plats_namn_Al_W.txt").exists()
    assert game.state()["guestPositions"]["name_Al_W"] == {"x": 300, "y": 0, "z": 100, "yaw": 0}


def test_a_guest_put_on_a_sailing_boat_is_carried_along_until_it_stands(game):
    # Report 20261218-212916: the game held the guest in the air for 6 s while
    # the boat sailed on; let go, it fell into the sea behind the boat.
    _setup(game)
    game.run('BOATS.id7 = makeBoat(9000, 0, 0, 0) BOAT = BOATS.id7')
    game.run('tick() AT = { X = 9200, Y = 50, Z = 300 } YAW = 0 tick(5)')
    game.run('BOAT = false spot.reset() AT = { X = 0, Y = 0, Z = 100 } teleports = {} tick()')
    assert (game.eval('AT.X'), game.eval('AT.Z')) == (9200, 350)
    game.run('PAWN.CharacterMovement.MovementMode = 3')              # held in the air by the game
    game.run('BOATS.id7.X = 9030 tick(0.1)')                         # 30 cm: left alone
    assert game.eval('#teleports') == 1
    game.run('BOATS.id7.X = 9400 tick(0.1)')                         # the boat is 4 m on
    assert (game.eval('AT.X'), game.eval('AT.Y'), game.eval('AT.Z')) == (9600, 50, 350)
    game.run('AT.Z = 320 BOATS.id7.X = 9800 BOATS.id7.Y = 100 tick(0.1)')   # coming down: its height is kept
    assert (game.eval('AT.X'), game.eval('AT.Y'), game.eval('AT.Z')) == (10000, 150, 320)
    game.run('AT.Z = 280 BOATS.id7.X = 10200 tick(0.1)')             # never under the deck
    assert game.eval('AT.Z') == 300
    game.run('n = #teleports PAWN.CharacterMovement.MovementMode = 1 BOATS.id7.X = 12000 tick(0.1) tick(0.1)')
    assert game.eval('#teleports - n') == 0                          # standing: the game carries it now
    assert any("carried along with the boat 3 times" in l for l in game.eval('logs').values())


def test_a_fall_below_a_sailing_boat_goes_back_to_where_the_boat_is_now(game):
    _setup(game)
    game.run('BOATS.id7 = makeBoat(9000, 0, 0, 0) BOAT = BOATS.id7')
    game.run('tick() AT = { X = 9200, Y = 50, Z = 1300 } YAW = 0 tick(5)')
    game.run('BOAT = false spot.reset() AT = { X = 0, Y = 0, Z = 100 } teleports = {} tick()')
    game.run('PAWN.CharacterMovement.MovementMode = 3 BOATS.id7.X = 20000 AT.Z = 100 tick(0.1)')
    assert (game.eval('AT.X'), game.eval('AT.Z')) == (20200, 1350)


def test_a_place_on_land_is_not_carried_anywhere(game):
    _setup(game)
    game.run('tick() AT = { X = 5000, Y = -2000, Z = 300 } tick(5)')
    game.run('spot.reset() AT = { X = 0, Y = 0, Z = 100 } teleports = {} tick()')
    game.run('PAWN.CharacterMovement.MovementMode = 3 AT.X = 5400 tick(0.1) tick(0.1)')
    assert game.eval('#teleports') == 1 and game.eval('AT.X') == 5400


def test_a_boat_boarded_after_it_loaded_carries_the_guest_too(game):
    _setup(game)
    game.run('writef("plats_k1.txt", "boat id5 100 0 300 0 334700 67100 490\\n") tick() tick(5) tick(6)')
    game.run('PAWN.CharacterMovement.MovementMode = 3 BOATS.id5 = makeBoat(334600, 67100, 100, 0) tick()')
    game.run('BOATS.id5.X = 335600 tick(0.1)')
    assert (game.eval('AT.X'), game.eval('AT.Z')) == (335700, 450)


def test_sent_to_a_boats_deck_by_resync_the_place_outlives_the_flush(game):
    _setup(game)
    game.run('tick() spot.startOn("id5", { X = 7000, Y = 90, Z = 20 })')
    assert game.eval('spot.flush("resync")') is False
    assert game.eval('place("k1")') == "boat id5 0 0 350 0 7000 90 370\n"
    # The world fetched, the boat in it.
    game.run('spot.reset() BOATS.id5 = makeBoat(7600, 50, 20, 0) tick()')
    assert (game.eval('AT.X'), game.eval('AT.Y'), game.eval('AT.Z')) == (7600, 50, 420)


@pytest.mark.parametrize("role", ["guest", "host"])
def test_sent_aboard_the_player_goes_onto_the_deck_once_the_boat_is_here(game, role):
    _setup(game)
    game.run(f'tick() ROLE = "{role}" spot.board("id5") PAWN.CharacterMovement.MovementMode = 3 tick() tick()')
    assert game.eval('#teleports') == 0
    game.run('BOATS.id5 = makeBoat(7600, 50, 20, 0) tick()')
    assert (game.eval('AT.X'), game.eval('AT.Y'), game.eval('AT.Z')) == (7600, 50, 420)
    game.run('BOATS.id5.X = 8600 tick()')               # it sails on, the player still in the air
    assert game.eval('AT.X') == 8600


def test_set_down_at_a_friend_on_a_boat_the_player_stays_on_that_place_of_it(game):
    _setup(game)
    game.run('tick() PAWN.CharacterMovement.MovementMode = 3 AT = { X = 7700, Y = 90, Z = 470 } spot.aboard(AT) tick()')
    assert game.eval('#teleports') == 0                 # not on a boat: nothing to do
    game.run('BOATS.id5 = makeBoat(7600, 50, 20, 0) BOAT = BOATS.id5 spot.aboard(AT) BOATS.id5.X = 8600 tick()')
    assert (game.eval('AT.X'), game.eval('AT.Y'), game.eval('AT.Z')) == (8700, 90, 470)
