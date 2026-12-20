"""props.lua: junk taken apart with the dismantle tool (upstream 0.2.47). It
has a save id of its own in each game, so its gone line carries its class and
place, and every other player takes the piece of that class nearest to that
place (within IX.PLACE_RADIUS). With several players the line comes from any
of them, and a second line for the same piece finds nothing more to take."""
from test_props_gone_race import SETUP

JUNK = '''
JUNK = {}
FindAllOf = function(cls)
    if cls ~= "BP_Actor_Recycler_C" then return {} end
    local out = {}
    for _, a in ipairs(JUNK) do if not a.gone then out[#out + 1] = a end end
    return out
end
function junk(id, x)
    local a, pc = piece(id, 1)
    function a:GetClass() return { GetFName = function() return { ToString = function() return "BP_Actor_Recycler_C" end } end } end
    function a:K2_GetActorLocation() return { X = x, Y = 0, Z = 0 } end
    function a:K2_DestroyActor() self.gone = true destroyed[#destroyed + 1] = id end
    JUNK[#JUNK + 1] = a
    return a, pc
end
function goneAt(id, slot, x)
    props.handle({ "gone", "1", tostring(id), "BP_Actor_Recycler_C", tostring(x), "0", "0", from = slot })
end
'''


def _sent(game):
    return list(game.eval("sent").values())


def _destroyed(game):
    return [game.eval("destroyed[%d]" % i) for i in range(1, game.eval("#destroyed") + 1)]


def test_own_dismantled_junk_sends_its_class_and_place(game):
    game.run(SETUP + JUNK)
    game.run("a = junk(-700, 120) pickUp(a, 0) tick()")
    assert "gone|-700|BP_Actor_Recycler_C|120|0|0" in _sent(game)


def test_other_pieces_send_a_plain_gone(game):
    game.run(SETUP)
    game.run("a = piece(-701, 1) pickUp(a, 0) tick()")
    assert "gone|-701" in _sent(game)


def test_a_part_that_goes_with_its_thing_sends_nothing(game):
    """A lamp's button has a save id of its own, another one in every game:
    sent, the others took away whatever has that number there (2026-12-19)."""
    game.run(SETUP)
    game.run("""
        a = piece(-702, 1)
        a.ParentComponent = { Get = function() return { IsValid = function() return true end } end }
        pickUp(a, 0) tick()""")
    assert not any(s.startswith("gone|") for s in _sent(game))


def test_the_piece_at_the_place_goes_whoever_sent_it(game):
    game.run(SETUP + JUNK)
    # Here the pieces have other save ids than in the sender's game.
    game.run("junk(-800, 1000) junk(-801, 1210)")
    game.run("goneAt(-555, 3, 1005)")
    assert _destroyed(game) == [-800]
    # Its EndPlay here is no removal of ours: nothing goes back out.
    game.run("pickUp(JUNK[1], 0) tick()")
    assert not any(s.startswith("gone|") for s in _sent(game))
    # The same piece told again by another player (it took it apart too, or
    # passes the line on): nothing else within reach, the neighbour 2 m away stays.
    game.run("goneAt(-556, 4, 1005)")
    assert _destroyed(game) == [-800]
    game.run("goneAt(-557, 1, 1200)")
    assert _destroyed(game) == [-800, -801]


def test_a_place_too_far_away_takes_nothing(game):
    game.run(SETUP + JUNK)
    game.run("junk(-810, 0) goneAt(-558, 3, 80)")
    assert _destroyed(game) == []
    assert any("no BP_Actor_Recycler_C" in l for l in game.eval("logs").values())
