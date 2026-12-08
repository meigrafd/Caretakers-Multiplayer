"""World streaming around other players (io/streaming.txt, a test switch):
a puppet is spawned as the game's player character, which carries a
WorldPartitionStreamingSourceComponent. peers.lua takes it off, so a puppet
does not load the world around itself. With io/streaming.txt in the mod
folder the host keeps it on the guests' puppets: the host's game then loads
the world around every guest too. A guest always takes it off."""
from test_peers_frame import SETUP

STREAM = "/Script/Engine.WorldPartitionStreamingSourceComponent"


def _strips(game, host):
    game.run(f"require('net').me = {1 if host else 2}")
    return list(game.eval("peers.stripList()").values())


def test_without_the_switch_every_puppet_loses_its_streaming_source(game):
    game.run(SETUP)
    assert STREAM in _strips(game, host=True)
    assert STREAM in _strips(game, host=False)


def test_with_the_switch_the_host_keeps_it_and_a_guest_does_not(game):
    (game.io.parent / "streaming.txt").write_text("")
    game.run(SETUP)
    host = _strips(game, host=True)
    assert STREAM not in host
    # Still taken off: it must not be saved, seen by the AI or lay its post
    # process over the view.
    assert "/Script/Voyage.VoyagePersistentActorComponent" in host
    assert STREAM in _strips(game, host=False)
