"""Small things about a boat under way, one test each: see the rules they name."""
import pathlib

from test_drops_bind import SETUP as DROPS
from test_props_moved_module import SETUP as MOVED

SCRIPTS = pathlib.Path(__file__).parent.parent / "mod/CoopSync/Scripts"


def _steady(game, walk, mode, on="id1"):
    """What the outlet of the backpack is given (drops.lua, TOSS.steady)."""
    game.run(DROPS + """
        package.loaded.boat = { deckKey = function() return "%s" end }
        function props.boatAt() return {}, "id1" end
        function props.hullSpeedAt() return { X = 1400, Y = 0, Z = 5 } end
        function pawn:GetAddress() return 9 end
        pawn.CharacterMovement = { IsValid = function() return true end, MovementMode = %d, Velocity = { X = %d, Y = %d, Z = 0 } }
        OUT = { GetOwner = function() return pawn end, K2_GetComponentLocation = function() return { X = 0, Y = 0, Z = 0 } end,
            SpawnSettings = { LinearVelocity = { X = 4740, Y = 0, Z = 0 } } }
        DID = drops.TOSS.steady(OUT)""" % (on, mode, *walk))
    return game.eval("DID"), game.eval("OUT.SpawnSettings.LinearVelocity.X"), game.eval("OUT.SpawnSettings.LinearVelocity.Y")


def test_what_comes_out_of_the_backpack_on_a_boat_has_its_speed_and_the_walk(game):
    """After a standstill the game gave it 4740 cm/s on a boat at 1400: 12 m towards the bow."""
    assert _steady(game, (0, -300), 1) == (True, 1400, -300)


def test_a_walls_speed_in_a_jump_is_nobodys_walk(game):
    assert _steady(game, (1353, 0), 3) == (True, 1400, 0)


def test_who_stands_on_a_pier_throws_as_the_game_has_it(game):
    assert _steady(game, (0, 0), 1, "none") == (False, 4740, 0)


def test_a_piece_knocked_off_the_own_boat_is_watched_to_its_rest(game):
    """It lay on the deck here and stood in its old place in the others' games."""
    game.run(MOVED + """
        FName = function(n) return n end
        P = chip(7) P.builtIn = false
        local get = P.GetComponentByClass
        function P:GetComponentByClass(c) if c.path:find("ModuleComponent", 1, true) then return nil end return get(self, c) end
        function P:ActorHasTag(t) return false end
        P.RootComponent.sim, P.RootComponent.col = true, 3
        function P.RootComponent:IsSimulatingPhysics() return self.sim end
        function P.RootComponent:GetCollisionEnabled() return self.col end
        watched = {} props.watch = function(id) watched[#watched + 1] = id end
        function off(hand) detach(nil, { get = function() return P end }, { get = function() return hull end }) clock = clock + 0.1 props.followedTick(hand) end
        off(P.RootComponent)""")
    assert list(game.eval("watched").values()) == []                 # lifted
    game.run("off(nil)")
    assert len(list(game.eval("watched").values())) == 1


def test_a_boat_without_its_save_id_is_told_to_nobody():
    """One line of such a name had both guests beside it fetch the whole world again."""
    src = (SCRIPTS / "boat.lua").read_text(encoding="utf-8")
    send = src[src.index("local function sendState("):]
    assert send.index('if key:sub(1, 2) ~= "id" then') < send.index("lastSent[key]")


def test_a_figure_keeps_its_buoyancy_part_on_a_boat_that_loads():
    """The game takes it off whatever hangs on the boat, and crashes a moment later; this mark spares it."""
    src = (SCRIPTS / "peers.lua").read_text(encoding="utf-8")
    assert 'tags[#tags + 1] = FName("VehicleBuoyancy")' in src
