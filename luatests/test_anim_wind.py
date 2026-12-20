"""anim.quietWind: the wind of another player's fall is not heard (user
2026-12-19: one jumps off a height, all the others hear the wind). Every
character has the loop on a component of its own; a puppet's is silenced."""

SETUP = """
anim = require("anim")
local function obj(name)
    return { IsValid = function() return true end, GetFName = function() return { ToString = function() return name end } end }
end
StaticFindObject = function(path) return obj(path) end
function sound(name)
    local c = obj("Comp")
    c.Sound, c.VolumeMultiplier = obj(name), 0.8
    function c:SetVolumeMultiplier(v) self.VolumeMultiplier = v end
    return c
end
steps, wind = sound("MTS_Pla_Fol_Slide"), sound("MTS_Pla_Fol_Falling_WindLoop")
looks, comps = 0, { steps, wind }
puppet = { K2_GetComponentsByClass = function() looks = looks + 1 return comps end }
st = {}
function at(t) anim.quietWind(st, puppet, t) end
"""


def test_the_wind_is_silent_on_foot_and_nothing_else(game):
    game.run(SETUP + "for i = 0, 600 do at(i) end")
    assert game.eval("wind.VolumeMultiplier") == 0 and game.eval("steps.VolumeMultiplier") == 0.8
    assert game.eval("looks") == 1                  # found once, no work in the frames after


def test_a_sound_made_later_is_found_and_looked_for_ever_less(game):
    game.run(SETUP + "comps = { steps } for i = 0, 1000 do at(i / 10) end")
    assert 3 <= game.eval("looks") <= 7 and not game.eval("st.wind.quiet")
    game.run("comps = { steps, wind } for i = 100, 300 do at(i) end")
    assert game.eval("wind.VolumeMultiplier") == 0


def test_a_new_puppet_is_silenced_again(game):
    game.run(SETUP + "at(0) wind = sound('MTS_Pla_Fol_Falling_WindLoop') comps = { wind } anim.resetPawn(st) at(0.1)")
    assert game.eval("wind.VolumeMultiplier") == 0
