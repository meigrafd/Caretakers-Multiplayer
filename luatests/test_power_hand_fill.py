"""power.lua, a store a player fills by hand (NP.HAND). User 2026-12-21,
report 20261221-204105: a guest threw biomass into a plant bed, his game
showed "soil volume 102 %" and the host's 0 %. The bed's blueprint added the
soil in his game alone, and his own change of a level is otherwise found only
when a line of the host's comes for that type: the host says a 0 once."""
from test_power_p17 import SETUP
from test_power_chargeback import GUEST
from conftest import table

SOIL, WATER = 10, 4
FN = ("/Game/Blueprints/Farming/New/BP_FarmingSeedBed.BP_FarmingSeedBed_C:"
      "BndEvt__BP_FarmingSeedBed_SoilCollider_K2Node_ComponentBoundEvent_0_ComponentHitSignature__DelegateSignature")

# The bed: the tank of the chargeback tests with a level per type, found
# through its actor the way the game's call names it.
BED = '''
levels = { [4] = 0, [10] = 0 }
function tank:GetTotalResourcesAmountForType(t) return levels[t] or 0 end
function tank:GetMaxResourceAmount(t) return levels[t] and 100 or 0 end
function tank:ForceAddResource(t, d) levels[t] = (levels[t] or 0) + d end
function tank:AddResource(t, d) levels[t] = (levels[t] or 0) + d end
function tank:RemoveResource(t, d) levels[t] = (levels[t] or 0) - d end
bed = idsStub.findById("T1"):GetOwner()
function bed:K2_GetComponentsByClass() return { tank } end
function bed:GetFullName() return "BP_Eden_FarmingSeedBed_Small_C /Game/L.L:PersistentLevel.Bed_1" end
function bed:GetClass()
    return { IsValid = function() return true end, GetFullName = function() return "Class /Game/BP_Bed.BP_Bed_C" end,
        GetFName = function() return { ToString = function() return "BP_Bed_C" end } end }
end
local persist = { IsValid = function() return true end, PersistentUniqueId = "T1" }
function bed:GetComponentByClass(c) return c == "persist" and persist or tank end
objects["/Script/Voyage.VoyagePersistentActorComponent"] = "persist"
function hit(types) power.NP.HAND.filled(bed, types or { 10 }) end
function word(list) power.handle({ "charge", "1", "iT1=" .. list, from = 1 }) end
'''


def _guest(game, host=False):
    game.run(SETUP)
    game.run(GUEST.replace("idsStub, function() end, false, nil)", "idsStub, function() end, %s, nil)" % ("true" if host else "false")))
    game.run(BED)


def test_soil_thrown_in_goes_to_the_host_though_it_is_silent(game):
    _guest(game)
    game.run('word("4:3.0,10:0.0")')                     # the host's one word about the soil
    game.run('clock = clock + 300 levels[10] = 102 hit()')
    assert table(game.eval('backs')) == ["chargeback|iT1=10:102.0"]


def test_a_bed_the_host_never_spoke_of_counts_as_empty(game):
    _guest(game)
    game.run('levels[10] = 40 hit()')
    assert table(game.eval('backs')) == ["chargeback|iT1=10:40.0"]


def test_a_hit_that_adds_nothing_sends_nothing(game):
    _guest(game)
    game.run('word("10:0.0") clock = clock + 60 hit()')  # a stone on an empty bed
    assert game.eval('#backs') == 0
    game.run('levels[10] = 50 hit() hit() clock = clock + 1 hit()')
    assert game.eval('#backs') == 1                      # told once, not for each bounce
    game.run('levels[10] = 50.5 hit()')                  # within what the host would put in
    assert game.eval('#backs') == 1
    game.run('levels[10] = 80 hit()')
    assert game.eval('backs[2]') == "chargeback|iT1=10:80.0"


def test_only_the_types_the_call_fills_are_compared(game):
    _guest(game)
    game.run('word("4:0.0,10:0.0") clock = clock + 60 levels[4] = 30 levels[10] = 50 hit()')   # rain fell here too
    assert table(game.eval('backs')) == ["chargeback|iT1=10:50.0"]
    game.run('backs = {} hit({ 10, 12 })')               # a type the module has no room for
    assert game.eval('#backs') == 0


def test_a_line_from_before_the_host_heard_does_not_take_the_soil_out(game):
    _guest(game)
    game.run('word("10:30.0") clock = clock + 1 levels[10] = 80 hit()')
    assert game.eval('#backs') == 1
    game.run('clock = clock + 0.3 word("10:30.0")')      # sent before the host had the word
    assert game.eval('levels[10]') == 80 and game.eval('#backs') == 1
    game.run('clock = clock + 2 word("10:70.0")')        # the host's next round: its word counts again
    assert game.eval('levels[10]') == 70
    game.run('clock = clock + 2 word("10:60.0")')
    assert game.eval('levels[10]') == 60 and game.eval('#backs') == 1


def test_a_far_line_is_never_left_out(game):
    _guest(game)
    game.run('levels[10] = 80 hit()')
    game.run('power.handle({ "charge", "1", "iT1=10:20.0", "f", from = 1 }) power.NP.wishStep()')
    assert game.eval('levels[10]') == 20


def test_the_host_tells_nothing_back(game):
    _guest(game, host=True)
    game.run('levels[10] = 102 hit()')
    assert game.eval('#backs') == 0


def test_after_reset_a_line_is_taken_at_once(game):
    _guest(game)
    game.run('levels[10] = 80 hit() power.reset() word("10:10.0")')
    assert game.eval('levels[10]') == 10


HOOKS = '''
hooked, tries = {}, 0
local native = require("native")
native.hooks = function() return hooksOn end
native.onCall = function(path, fn) tries = tries + 1 hooked[path] = fn return true end
hooksOn = true
dbg = {}
local L = require("log") L.debugOn = true L.sink = function(lv, fmt, ...) dbg[#dbg + 1] = lv .. ": " .. string.format(fmt, ...) end
'''


def test_the_beds_hit_is_hooked_once_its_class_is_loaded(game):
    _guest(game)
    game.run(HOOKS)
    game.run('power.NP.HAND.tick()')
    assert game.eval('tries') == 0 and game.eval('power.NP.HAND.left') == 1   # no bed in the world yet
    game.run('clock = clock + 5 power.NP.HAND.tick()')
    game.run('fnObj = obj("%s", { addr = 4096 }) function fnObj:GetAddress() return self.addr end' % FN)
    game.run('power.NP.HAND.tick()')
    assert game.eval('tries') == 0                       # not asked before its time
    game.run('clock = clock + 5 power.NP.HAND.tick()')
    assert game.eval('tries') == 1 and game.eval('power.NP.HAND.left') == 0
    assert [l for l in game.eval('dbg').values() if "heard through the DLL (fills type 10 by hand)" in l]
    # What the DLL then calls with the bed tells the host.
    game.run('levels[10] = 55 hooked["%s"](bed)' % FN)
    assert table(game.eval('backs')) == ["chargeback|iT1=10:55.0"]
    # A new world: the DLL still holds the hook, it is not set a second time.
    game.run('power.reset() power.NP.HAND.tick()')
    assert game.eval('tries') == 1 and game.eval('power.NP.HAND.left') == 0
    # Loaded anew at another place: hooked again.
    game.run('fnObj.addr = 8192 power.reset() power.NP.HAND.tick()')
    assert game.eval('tries') == 2
    game.run('require("log").debugOn = false')


def test_without_the_dlls_hooks_nothing_is_asked(game):
    _guest(game)
    game.run(HOOKS)
    game.run('hooksOn = false')
    game.run('fnObj = obj("%s", { addr = 4096 }) function fnObj:GetAddress() return self.addr end' % FN)
    game.run('power.NP.HAND.tick() clock = clock + 60 power.NP.HAND.tick()')
    assert game.eval('tries') == 0 and game.eval('power.NP.HAND.left') == 0


def test_a_handler_that_fails_is_written_as_an_error(game):
    _guest(game)
    game.run(HOOKS)
    game.run('fnObj = obj("%s", { addr = 4096 }) function fnObj:GetAddress() return self.addr end power.NP.HAND.tick()' % FN)
    game.run('hooked["%s"]({ IsValid = function() return true end })' % FN)    # no actor at all
    said = list(game.eval('dbg').values()) + table(game.eval('logs'))
    assert len([l for l in said if "level filled by hand: " in l]) == 1, said
    game.run('require("log").debugOn = false')


def test_the_function_named_is_the_one_in_the_games_program():
    """The path as the guest's journal wrote the call (report 20261221-204105,
    20:31:15) and as the game's blueprint names it."""
    from pathlib import Path
    src = (Path(__file__).resolve().parent.parent / "mod" / "CoopSync" / "Scripts" / "power.lua").read_text(encoding="utf-8")
    assert '{ "%s", { 10 } }' % FN in src
