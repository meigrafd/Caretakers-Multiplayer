"""A guest's fall onto a boat cost it nothing: the impact was set to zero there, for a
deck that bounced it to death in high waves (user 2027-01-02). Now it is no harder than
the height it fell, measured against the boat: a bounce is none, a jump from the mast is."""
import re
from pathlib import Path

from test_boat_camera_step import SETUP

MORE = SETUP + """
seaZ, z = 0, 200
boat.find = function() return B end
B.K2_GetActorLocation = function() return { X = 0, Y = 0, Z = seaZ } end
pawn.K2_GetActorLocation = function() return { X = 0, Y = 0, Z = z } end
function stand(mode, height, sea) MODE, z, seaZ = mode, height, sea or 0 frame(0) boat.watchJump(pawn) end
"""
MAIN = Path(__file__).parents[1] / "mod/CoopSync/Scripts/main.lua"


def test_a_jump_from_the_mast_is_its_height(game):
    game.run(MORE + "remote.id1 = {} stand(1, 1400) stand(3, 900) stand(3, 300)")
    assert game.eval("boat.fallHeight(200)") == 1200


def test_a_deck_that_throws_the_player_up_is_no_fall(game):
    game.run(MORE + "remote.id1 = {} stand(1, 200) stand(3, 2500) stand(3, 300)")
    assert game.eval("boat.fallHeight(200)") == 0


def test_a_boat_that_sinks_into_a_trough_is_no_fall(game):
    game.run(MORE + "remote.id1 = {} stand(1, 700, 500) stand(3, 400, 100)")
    assert game.eval("boat.fallHeight(300)") == 0


def test_from_land_onto_the_boat(game):
    game.run(MORE + "ON = false stand(1, 2200) stand(3, 1000)")
    assert game.eval("boat.fallHeight(200)") == 2000


def test_the_guard_keeps_the_real_speed_up_to_that_height(game):
    """main.lua cannot be loaded outside the game: its function is taken from the text."""
    src = MAIN.read_text(encoding="utf-8").replace("\r\n", "\n")
    guard = re.search(r"^local function armFallGuard\(\).*?^end$", src, re.S | re.M).group(0)
    game.run("""
        role, fallGuarded, FALL_HOOK, H, ON = "guest", false, "f", 0, true
        log = { debug = function(...) string.format(...) end, error = error }
        P = { IsValid = function() return true end, GetAddress = function() return 1 end,
            K2_GetActorLocation = function() return { X = 0, Y = 0, Z = 0 } end,
            CharacterMovement = { GetGravityZ = function() return -980 end } }
        localPC = function() return { Pawn = P } end
        props = { onBoat = function() return ON end }
        boat = { fallHeight = function() return H end }
        RegisterHook = function(_, fn) HOOK = fn end
    """ + guard + """
        armFallGuard()
        function land(vz, h, on)
            H, ON = h, on
            local v = { X = 5, Y = 6, Z = vz }
            HOOK(nil, { get = function() return P end }, { get = function() return v end, set = function(_, n) v = n end })
            return v.Z
        end
    """)
    assert game.eval("land(-2000, 2500, true)") == -2000            # as the game has it
    assert abs(game.eval("land(-2000, 500, true)") + 989.9) < 0.1   # no more than it fell
    assert game.eval("land(-2000, 0, true)") == 0                   # bounced
    assert game.eval("land(-2000, 0, false)") == -2000              # ashore: the game's own
