"""World streaming around other players: a puppet is spawned as the game's
player character, which carries a WorldPartitionStreamingSourceComponent.
Every game takes it off. On the host a helper actor with a streaming source
of its own is kept at the puppet of a guest that leads a zone of its own far
from the host, so the host's game loads the world there too (upstream 0.2.51:
with the puppet's own component switched on, a save put the host at the
guest's place when the world was loaded again)."""
from conftest import SCRIPTS
from test_peers_frame import SETUP

STREAM = "/Script/Engine.WorldPartitionStreamingSourceComponent"

# A puppet for player 2 whose world records the helper actors made in it, a
# zone module whose leader of player 2 is LEADER, and a boat module that says
# whether player 2 is at a boat it took (AT_BOAT).
WORLD = """require('net').me = 1
    calls = {}
    local function helper(at)
        local h = { at = at, gone = false }
        function h:IsValid() return not self.gone end
        function h:AddComponentByClass(cls)
            calls[#calls + 1] = "component " .. tostring(cls)
            return { EnableStreamingSource = function() calls[#calls + 1] = "on" end }
        end
        function h:K2_SetActorLocation(l) self.at = l calls[#calls + 1] = "move " .. l.X end
        function h:K2_DestroyActor() self.gone = true calls[#calls + 1] = "destroy" end
        return h
    end
    StaticFindObject = function(path) return path end
    PLACE = { X = 100, Y = 0, Z = 0 }
    local p = { id = 2 } peers.list[2] = p
    peers.ids = function() return { 2 } end
    p.puppet = { IsValid = function() return true end,
        K2_GetActorLocation = function() return PLACE end,
        GetWorld = function() return { SpawnActor = function(_, cls, at)
            calls[#calls + 1] = "spawn " .. tostring(cls) .. " " .. at.X
            if FAIL then error("no actor") end
            return helper(at)
        end } end }
    LEADER = 1
    package.loaded.zone = { leaderOf = function(id) return id == 2 and LEADER or 1 end }
    -- Player 2 is at a boat it took unless AT_BOAT is false; RADII records the
    -- radius asked for.
    AT_BOAT, RADII = true, {}
    package.loaded.boat = { takenNear = function(slot, at, r)
        RADII[#RADII + 1] = r
        return slot == 2 and AT_BOAT
    end }"""


def _calls(game):
    return list(game.eval("calls").values())


def test_every_game_takes_the_puppets_own_streaming_source_off(game):
    game.run(SETUP)
    assert game.eval("peers.stripList") is None
    assert game.eval("peers.keepSource") is None
    src = (SCRIPTS / "peers.lua").read_text(encoding="utf-8")
    strip = src[src.index("strip = {"):src.index("}", src.index("strip = {"))]
    assert STREAM in strip
    assert "/Script/Voyage.VoyagePersistentActorComponent" in strip


def test_the_host_loads_the_world_around_a_guest_leading_its_own_zone(game):
    # User 2026-12-08: a boat a guest sailed off with stayed in the host's
    # world where it went out of the host's reach, and was saved there.
    game.run(SETUP)
    game.run(WORLD)
    game.run("peers.streamTick(100)")
    assert _calls(game) == []
    game.run("LEADER = 2 peers.streamTick(101)")
    assert _calls(game) == ["spawn /Script/Engine.TargetPoint 100", f"component {STREAM}", "on"]
    # Checked once a second, and the helper follows the puppet.
    game.run("PLACE = { X = 500, Y = 0, Z = 0 } peers.streamTick(101.5)")
    assert len(_calls(game)) == 3
    game.run("peers.streamTick(102)")
    assert _calls(game)[3:] == ["move 500"]
    game.run("LEADER = 1 peers.streamTick(103)")
    assert _calls(game)[4:] == ["destroy"]
    assert game.eval("peers.list[2].helper") is None
    game.run("peers.streamTick(104)")
    assert len(_calls(game)) == 5
    game.run("package.loaded.zone = nil")


def test_a_guest_makes_no_helper(game):
    game.run(SETUP)
    game.run(WORLD)
    game.run("require('net').me = 2 LEADER = 2 peers.streamTick(100)")
    assert _calls(game) == []
    game.run("package.loaded.zone = nil")


def test_a_helper_that_cannot_be_made_is_tried_again_later(game):
    game.run(SETUP)
    game.run(WORLD)
    game.run("LEADER = 2 FAIL = true peers.streamTick(100)")
    assert len(_calls(game)) == 1
    assert any("streaming source" in line for line in game.eval("logs").values())
    game.run("FAIL = nil peers.streamTick(110)")
    assert len(_calls(game)) == 1
    game.run("peers.streamTick(131)")
    assert _calls(game)[1:] == ["spawn /Script/Engine.TargetPoint 100", f"component {STREAM}", "on"]
    game.run("package.loaded.zone = nil")


def test_the_helper_goes_with_its_player(game):
    game.run(SETUP)
    game.run(WORLD)
    game.run("LEADER = 2 peers.streamTick(100)")
    game.run("h = peers.list[2].helper peers.remove(2)")
    assert game.eval("h.gone") is True
    game.run("package.loaded.zone = nil")


def test_without_zones_no_world_is_loaded_for_anyone(game):
    game.run(SETUP)
    game.run("require('net').me = 1 package.loaded.zone = { leaderOf = function() return 1 end }")
    assert game.eval("peers.streamWanted(2)") is False
    game.run("package.loaded.zone = nil")


def test_a_far_guest_away_from_any_boat_it_took_loads_nothing(game):
    # Only while the guest is at a boat it took (user 2026-12-12): loading the
    # place around a far guest made every game stutter when a third player
    # joined far away.
    game.run(SETUP)
    game.run(WORLD)
    game.run("LEADER = 2 AT_BOAT = false peers.streamTick(100)")
    assert not any(c.startswith("spawn") for c in _calls(game))
    game.run("package.loaded.zone = nil")


def test_the_loading_stops_when_the_guest_leaves_its_boat(game):
    game.run(SETUP)
    game.run(WORLD)
    game.run("LEADER = 2 peers.streamTick(100)")
    assert any(c.startswith("spawn") for c in _calls(game))
    game.run("AT_BOAT = false peers.streamTick(101)")
    assert _calls(game)[-1] == "destroy"
    assert game.eval("peers.list[2].helper") is None
    game.run("package.loaded.zone = nil")


def test_the_radius_is_larger_once_the_loading_is_on(game):
    game.run(SETUP)
    game.run(WORLD)
    game.run("LEADER = 2 peers.streamTick(100)")
    game.run("peers.streamTick(101)")
    assert game.eval("RADII[1]") == 6000
    assert game.eval("RADII[#RADII]") == 9000
    game.run("package.loaded.zone = nil")
