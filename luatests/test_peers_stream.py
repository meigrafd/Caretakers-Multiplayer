"""World streaming around other players: a puppet is spawned as the game's
player character, which carries a WorldPartitionStreamingSourceComponent. A
guest takes it off; the host keeps it switched off and on for a guest that
leads a zone of its own far from the host, so the host's game loads the world
there too. The old test switch io/streaming.txt is gone."""
from test_peers_frame import SETUP

STREAM = "/Script/Engine.WorldPartitionStreamingSourceComponent"


def _strips(game, host):
    game.run(f"require('net').me = {1 if host else 2}")
    return list(game.eval("peers.stripList()").values())


def test_the_host_keeps_the_streaming_source_and_a_guest_does_not(game):
    # Kept switched off on the host, on for a far zone (below).
    game.run(SETUP)
    assert STREAM not in _strips(game, host=True)
    assert STREAM in _strips(game, host=False)


def test_the_host_loads_the_world_around_a_guest_leading_its_own_zone(game):
    # User 2026-12-08: a boat a guest sailed off with stayed in the host's
    # world where it went out of the host's reach, and was saved there.
    game.run(SETUP)
    game.run("""require('net').me = 1
        calls = {}
        src = { IsValid = function() return true end,
            EnableStreamingSource = function() calls[#calls + 1] = "on" end,
            DisableStreamingSource = function() calls[#calls + 1] = "off" end }
        LEADER = 1
        package.loaded.zone = { leaderOf = function(id) return id == 2 and LEADER or 1 end }""")
    game.run("""local p = { id = 2 } peers.list[2] = p
        local ids = peers.ids
        peers.ids = function() return { 2 } end
        p.puppet = { IsValid = function() return true end }
        p.stream, p.streamOn = src, false
        peers.streamTick(100)""")
    assert list(game.eval("calls").values()) == []
    game.run("LEADER = 2 peers.streamTick(101)")
    assert list(game.eval("calls").values()) == ["on"]
    game.run("peers.streamTick(101.5) LEADER = 1 peers.streamTick(103)")
    assert list(game.eval("calls").values()) == ["on", "off"]
    game.run("package.loaded.zone = nil")


def test_the_old_switch_file_changes_nothing(game):
    (game.io.parent / "streaming.txt").write_text("")
    game.run(SETUP)
    host = _strips(game, host=True)
    assert STREAM not in host
    # Still taken off: it must not be saved, seen by the AI or lay its post
    # process over the view.
    assert "/Script/Voyage.VoyagePersistentActorComponent" in host
    assert STREAM in _strips(game, host=False)
    game.run("""calls = {}
        src = { IsValid = function() return true end,
            EnableStreamingSource = function() calls[#calls + 1] = "on" end,
            DisableStreamingSource = function() calls[#calls + 1] = "off" end }
        package.loaded.zone = { leaderOf = function() return 1 end }""")
    assert game.eval("peers.streamWanted(2)") is False
    game.run("package.loaded.zone = nil")
