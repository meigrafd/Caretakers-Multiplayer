"""spot.lua: a guest starts where it last stood (user 2026-12-08). Until then it
always started where the host stood when the save was sent."""

SETUP = r'''
logs = {}
CHARACTER = { name = "Character" }
SURV = {}
StaticFindObject = function(p)
    if p == "/Script/Engine.Character" then return CHARACTER end
    if p == "/Script/Voyage.VoyageSurvivalComponent" then return SURV end
end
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
ROLE, KEY, NAMEKEY = "guest", "k1", "n1"
lobby = { role = function() return ROLE end, guestKey = function() return KEY end,
    guestNameKey = function() return NAMEKEY end }
BOAT = false
props = { onBoat = function() return BOAT end }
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
function writef(name, s)
    local f = io.open(DIR .. name, "w")
    f:write(s)
    f:close()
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
    assert game.eval('readf("plats_k1.txt")') == "5000 -2000 300 45\n"
    assert game.eval('readf("plats_n1.txt")') == "5000 -2000 300 45\n"
    # Back the next time: the save puts the guest at the host.
    game.run('spot.reset() AT = { X = 0, Y = 0, Z = 100 } teleports = {} tick()')
    assert game.eval('#teleports') == 1
    assert game.eval('AT.X') == 5000 and game.eval('AT.Y') == -2000 and game.eval('AT.Z') == 350


def test_nothing_kept_or_close_by_means_no_move(game):
    _setup(game)
    game.run('tick()')
    assert game.eval('#teleports') == 0
    game.run('spot.reset() writef("plats_k1.txt", "300 0 100 0\\n") tick()')
    assert game.eval('#teleports') == 0


def test_on_a_boat_the_guest_starts_at_the_host(game):
    _setup(game)
    game.run('tick() BOAT = true AT = { X = 9000, Y = 0, Z = 100 } tick(5)')
    assert game.eval('readf("plats_k1.txt")') == "boat\n"
    game.run('spot.reset() AT = { X = 0, Y = 0, Z = 100 } tick()')
    assert game.eval('#teleports') == 0


def test_not_kept_while_falling_swimming_dead_or_in_a_vehicle(game):
    _setup(game)
    game.run('writef("plats_k1.txt", "100 0 100 0\\n") tick()')
    for change in ('PAWN.CharacterMovement.MovementMode = 3', 'PAWN.CharacterMovement.MovementMode = 4',
                   'DEAD = true', 'function PAWN:IsA() return false end'):
        game.run(change + ' AT = { X = 7000, Y = 0, Z = 100 } tick(5)')
        assert game.eval('readf("plats_k1.txt")') == "100 0 100 0\n", change


def test_falling_through_the_ground_is_put_back_a_few_times(game):
    _setup(game)
    game.run('writef("plats_k1.txt", "8000 0 1000 0\\n") tick()')
    assert game.eval('#teleports') == 1
    for n in range(2, 5):
        game.run('AT.Z = 200 tick()')
        assert game.eval('#teleports') == n
    game.run('AT.Z = 200 tick()')                      # TRIES = 3: given up
    assert game.eval('#teleports') == 4
    assert any("ger upp" in l for l in game.lua.globals().logs.values())


def test_the_host_and_a_world_without_a_key_keep_nothing(game):
    _setup(game)
    game.run('ROLE = "host" AT = { X = 7000, Y = 0, Z = 100 } tick() tick(5)')
    assert game.eval('readf("plats_k1.txt")') is None
    game.run('ROLE = "guest" KEY = nil tick(5)')
    assert game.eval('readf("plats_k1.txt")') is None


def test_flush_writes_at_once_after_the_restore(game):
    _setup(game)
    assert game.eval('spot.flush("x")') is False        # not restored yet
    game.run('tick() AT = { X = 6000, Y = 0, Z = 100 }')
    assert game.eval('spot.flush("pausemenu")') is True
    assert game.eval('readf("plats_k1.txt")') == "6000 0 100 90\n"
