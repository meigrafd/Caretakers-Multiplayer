"""props.lua: a station's single-use batteries load with a save id of their own
in every game. A guest picked one up and set it down: it was "missing here" for
the others, the cable plugged into it never came across, and the guest stood on
a battery nobody else saw (user 2026-12-10). The grab sends class and place
("same"), and a game that does not know the id links its own piece there."""
from test_props_gone_race import SETUP

BATT = '''
BATT = {}
FindAllOf = function(cls)
    if cls ~= "BP_SUModule_Battery_C" then return {} end
    return BATT
end
function battery(id, x)
    local a, pc = piece(id, 1)
    function a:GetClass() return { GetFName = function() return { ToString = function() return "BP_SUModule_Battery_C" end } end } end
    function a:K2_GetActorLocation() return { X = x, Y = 0, Z = 0 } end
    BATT[#BATT + 1] = a
    return a, pc
end
function sameAt(id, x)
    props.handle({ "same", "1", tostring(id), "BP_SUModule_Battery_C", tostring(x), "0", "0", from = 3 })
end
'''


def test_own_battery_at_the_place_answers_for_the_peer_id(game):
    game.run(SETUP + BATT)
    game.run("_, mine = battery(-900, 1000) battery(-901, 1600)")
    game.run("sameAt(-555, 1040)")
    assert game.eval("props.findById('-555') == mine") is True
    assert any("is the same" in l for l in game.eval("logs").values())


def test_nothing_is_linked_too_far_away_or_twice(game):
    game.run(SETUP + BATT)
    game.run("battery(-910, 0)")
    game.run("sameAt(-556, 400)")
    assert game.eval("props.findById('-556')") is None
    # A piece already linked to one peer id stays with it.
    game.run("sameAt(-557, 10) sameAt(-558, 20)")
    assert game.eval("props.findById('-557') ~= nil") is True
    assert game.eval("props.findById('-558')") is None
