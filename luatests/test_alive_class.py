"""alive.lua's class name, and what the player stands on (reportstate.lua): a
ground whose owner is gone crashed the game (report 20261215-215720). UE4SS
reads GetClass and GetFName of a null object without a check, so the fakes
here note such a call as the crash it would be."""
import re

import pytest

from conftest import SCRIPTS

FAKES = '''
crashed = nil
local function null(at) return { IsValid = function() return false end,
    GetClass = function() crashed = "0x10 " .. at error("crash") end,
    GetFName = function() crashed = "0x18 " .. at error("crash") end } end
NULL = null("object")
function thing(class, owner)
    local o = { IsValid = function() return true end }
    function o:GetClass()
        if not class then return null("class") end
        return { IsValid = function() return true end, GetFName = function() return { ToString = function() return class end } end }
    end
    function o:GetOwner() return owner end
    function o:GetComponentByClass() return NULL end
    return o
end
'''


def test_the_class_name_or_nil_never_a_null_object_asked(game):
    game.run(FAKES + 'alive = require("alive")')
    assert game.eval('alive.class(thing("BP_Boat_C"))') == "BP_Boat_C"
    for gone in ("nil", "NULL", "thing(nil)"):           # no object, a null one, one being cleared away
        assert game.eval(f'alive.class({gone})') is None
    assert game.eval('crashed') is None


@pytest.mark.parametrize("owner,on", [('thing("BP_Quay_C")', "now standing on BP_Quay_C"), ("NULL", None), ("thing(nil)", None)])
def test_a_ground_without_an_owner(game, owner, on):
    game.run(FAKES + '''
        StaticFindObject = function() return thing("Class") end
        notes = {}
        package.loaded.bugreport = { note = function(s) notes[#notes + 1] = s end, addHeader = function() end, addState = function() end }
        package.loaded.boat, package.loaded.vehicles = {}, {}
        for _, n in ipairs({ "gear", "faults", "latency", "drift" }) do package.loaded[n] = {} end
        pawn = thing("BP_FirstPersonCharacter_New_C")
        pawn.CharacterMovement, pawn.BasedMovement = { MovementMode = 1 }, { MovementBase = NULL }
        rs = require("reportstate")
        rs.init(function() return { Pawn = pawn } end, { list = {} }, function() end, function() end)
        rs.tick()''')
    game.clock += 2
    game.run(f'pawn.BasedMovement.MovementBase = thing("StaticMeshComponent", {owner}) rs.tick()')
    assert game.eval('crashed') is None
    assert list(game.eval('notes').values()) == ([on] if on else [])


def test_no_owner_is_asked_for_its_class_or_name_unchecked():
    bad = [f"{f.name}: {line.strip()}" for f in SCRIPTS.glob("*.lua")
           for line in f.read_text(encoding="utf-8").splitlines()
           if re.search(r":(GetOwner|GetAttachParent|GetAttachParentActor|GetParentActor)\(\):(GetClass|GetFName)\(", line.split("--")[0])]
    assert bad == []
