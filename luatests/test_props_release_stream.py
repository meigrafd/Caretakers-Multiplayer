"""props.lua's tick: while the own player's release is judged (RELEASE_WAIT,
0.25 s) the hand's part leaves early. It was one function with the streams
this game sends for the others, so every piece watched to its rest stood still
for that long each time this player let go of anything, and the pieces
awaiting the game's weld and the streams that ran out waited too."""
from test_props_recycled import SETUP


def _poses(game, pid):
    return [l for l in game.eval("sent").values() if l.startswith("prop|%s|" % pid)]


def test_a_watched_piece_is_streamed_while_a_release_waits(game):
    game.run(SETUP)
    # Another piece this game streams to its rest (a drop on its own boat).
    game.run('props.watch("d1", comp, true)')
    game.run("holding = true pcall(props.tick) clock = clock + 0.05 pcall(props.tick)")
    # Let go: the release is judged RELEASE_WAIT later, five ticks on.
    game.run("holding = false sent = {}")
    for _ in range(4):
        game.run("clock = clock + 0.05 pcall(props.tick)")
    assert game.eval('props.watching("d1")')
    assert len(_poses(game, "d1")) == 4


def test_a_stream_that_ran_out_is_taken_over_while_a_release_waits(game):
    game.run(SETUP)
    game.run('''
        Rot = function(p, y, r) return { Pitch = p, Yaw = y, Roll = r } end
        package.loaded.boat.moveActor = function() end
        local ppc = { PersistentUniqueId = -77 }
        function ppc:IsValid() return true end
        function ppc:GetAddress() return 77 end
        function ppc:GetOwner() return owner end
        FindObjects = function(_, cls)
            if cls == "VoyagePersistentActorComponent" then return { ppc } end
            return {}
        end
        clock = clock + 0.05 props.indexStep()
        props.handle({ "prop", "1", "-77", "5", "0", "0", "0", "0", "0", "", "1.0", "1", from = 2 })
    ''')
    assert game.eval('props.remoteOf("-77")')
    # The own player lets go of something in the tick the stream runs out
    # (REMOTE_TIMEOUT 1.5 s).
    game.run("holding = true pcall(props.tick) clock = clock + 1.6 holding = false pcall(props.tick)")
    assert not game.eval('props.remoteOf("-77")')


def test_an_error_in_the_hands_part_is_passed_on_after_the_streams(game):
    game.run(SETUP)
    game.run('props.watch("d1", comp, true) sent = {}')
    game.run('''
        local real = StaticFindObject
        boom = true
        StaticFindObject = function(path)
            if boom and path == "/Script/Voyage.PhysicsGrabComponent" then error("grab class") end
            return real(path)
        end
        ok, err = pcall(props.tick)
    ''')
    assert game.eval("ok") is False and "grab class" in game.eval("err")
    assert len(_poses(game, "d1")) == 1
