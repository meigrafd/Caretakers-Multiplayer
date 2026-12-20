"""power.lua: a part of a thing that is an actor of its own (the button of a
standing light, the switch of a cable extender) is named by the thing and the
component that holds it. Its own save id is another number in every game
(build test over all items, 2026-12-19)."""
from test_power_p17 import SETUP

LAMP = '''
local PERSIST, CHILD = "/Script/Voyage.VoyagePersistentActorComponent", "/Script/Engine.ChildActorComponent"
obj(PERSIST) obj(CHILD)
BYID = {}
function thing(name, id)
    local a = obj("/Game/W.W:PersistentLevel." .. name, { holders = {} })
    local pc = { IsValid = function() return true end, PersistentUniqueId = id, GetOwner = function() return a end }
    function a:GetComponentByClass(c) if c == objects[PERSIST] then return pc end end
    function a:K2_GetComponentsByClass(c) return c == objects[CHILD] and self.holders or {} end
    BYID[tostring(id)] = pc
    return a
end
-- `part` is held by the component `name` of `owner`.
function hold(owner, name, part)
    local c = { IsValid = function() return true end, GetOwner = function() return owner end, ChildActor = part,
        GetFName = function() return { ToString = function() return name end } end }
    owner.holders[#owner.holders + 1] = { get = function() return c end }
    if part then part.ParentComponent = { Get = function() return c end } end
end
lamp, button, other = thing("Lamp_C_1", -5), thing("Switch_C_2", -6), thing("Switch_C_3", -7)
hold(lamp, "Button", button) hold(lamp, "Button2", other)
package.loaded.props = nil
'''


def _game(game):
    game.run(SETUP.replace("{ wire = function(s) return s end }",
                           "{ wire = function(s) return 'h' .. s end, findById = function(id) return BYID[(id:gsub('^h', ''))] end }"))
    game.run(LAMP)


def test_a_part_is_named_by_its_thing_and_its_component(game):
    _game(game)
    assert game.eval("power.keyOf(lamp)") == "ih-5"
    assert game.eval("power.keyOf(button)") == "cih-5/Button"


def test_the_key_finds_that_part_and_not_its_neighbour(game):
    _game(game)
    assert game.eval('power.resolveKey("cih-5/Button") == button') is True
    assert game.eval('power.resolveKey("cih-5/Button2") == other') is True


def test_a_part_of_a_part_is_found_through_both(game):
    _game(game)
    game.run('inner = thing("Bulb_C_4", -8) hold(button, "Bulb", inner)')
    assert game.eval("power.keyOf(inner)") == "ccih-5/Button/Bulb"
    assert game.eval("power.resolveKey(power.keyOf(inner)) == inner") is True


def test_nothing_is_found_for_a_thing_or_part_not_here(game):
    _game(game)
    game.run('hold(lamp, "Empty", nil)')
    for key in ("cih-99/Button", "cih-5/Nothing", "cih-5/Empty", "c", "cih-5"):
        assert game.eval('power.resolveKey("%s")' % key) is None


def test_a_thing_whose_holder_is_gone_goes_by_its_own_id(game):
    _game(game)
    game.run("button.ParentComponent = { Get = function() return { IsValid = function() return false end } end }")
    assert game.eval("power.keyOf(button)") == "ih-6"


def test_the_id_waited_for_is_the_things(game):
    _game(game)
    assert game.eval('power.NP.idAsked("ih-5")') == "h-5"
    assert game.eval('power.NP.idAsked("cih-5/Button")') == "h-5"
    assert game.eval('power.NP.idAsked("ccih-5/Button/Bulb")') == "h-5"
