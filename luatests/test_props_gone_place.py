"""props.lua: the game's helper of a dismantling (BP_Actor_Recycler_C) is told
to nobody. It stands at the piece for a moment, breaks it and ends itself, and
only the game that takes the piece apart has one. Its end went out with its
class and place (upstream 0.2.47, taken for the junk itself), and no other game
ever had one there: 882 misses and no hit in the reports of December 2026,
while the piece itself stayed for the others (report 20261221-225858). The
piece is told by item and place (test_loose_match.py, test_drops_scrap.py)."""
from test_props_gone_race import SETUP

HELPER = '''
function helper(id, x)
    local a, pc = piece(id, 1)
    function a:GetClass() return { GetFName = function() return { ToString = function() return "BP_Actor_Recycler_C" end } end } end
    function a:K2_GetActorLocation() return { X = x, Y = 0, Z = 0 } end
    return a, pc
end
'''


def _sent(game):
    return list(game.eval("sent").values())


def test_the_helper_of_a_dismantling_is_told_to_nobody(game):
    game.run(SETUP + HELPER)
    game.run("a = helper(-700, 120) pickUp(a, 0) tick()")
    assert not any(s.startswith("gone|") for s in _sent(game))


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


def test_a_gone_with_a_class_and_place_only_takes_nothing(game):
    """A place names a piece by its item; a class alone names none."""
    game.run(SETUP + HELPER)
    game.run("""
        destroyedHere = 0
        h = helper(-800, 1000)
        function h:K2_DestroyActor() destroyedHere = destroyedHere + 1 end
        props.handle({ "gone", "1", "-555", "BP_Actor_Recycler_C", "1000", "0", "0", from = 3 })""")
    assert game.eval("destroyedHere") == 0
    assert not any("error" in l for l in game.eval("logs").values())
