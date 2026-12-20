"""props.lua: something the level made here (levelmade.lua) goes by its
builder's name, the same in every game, though each game has its own with a
save id of its own. Report 20261220-011746. Mocks from test_props_index.py."""
from test_props_index import SETUP

NAME = "L/Game/Maps/W/_Generated_/CELL.W:PersistentLevel.BP_CableBuilder_C_UAID_AA_1"

LEVEL = SETUP + f'''
RegisterHook = function() end
RegisterEndPlayPreHook = function(fn) endPlay = fn end
props.arm()
NAME = "{NAME}"
os.clock = function() return clock end
destroyed = {{}}
package.loaded.persist = {{ destroy = function(o) destroyed[#destroyed + 1] = o return "persistent" end }}
native = require("native")
function native.first() return {{}} end
function native.saveHas() return false end
'''


def test_it_is_sent_and_found_by_the_builders_name(game):
    game.run(LEVEL)
    game.run('a = addThing(-501) step() v = props.version props.levelName("-501", NAME)')
    assert game.eval('props.wire("-501")') == NAME
    assert game.eval('props.findById(NAME) == a') is True
    assert game.eval('props.localIdOf(NAME)') == "-501"
    assert game.eval('props.levelMade("-501")') is True and game.eval('props.levelMade("-502")') is False
    assert game.eval('props.version > v') is True          # power.lua reads its keys again


def test_it_is_nobodys_copy_to_hand_over_and_the_bare_id_still_finds_it(game):
    game.run(LEVEL)
    game.run('a = addThing(-501) step() props.levelName("-501", NAME)')
    assert game.eval('props.isCopy("-501")') is True       # power.lua: no refund, every game has its own
    assert game.eval('props.isOwnNew("-501")') is False
    # Where both games loaded one save the id is the same in both.
    assert game.eval('props.findById("-501") == a') is True


def test_the_name_stays_when_a_joiner_gets_the_world(game):
    # The joiner reads the same builders out of the same save.
    game.run(LEVEL)
    game.run('a = addThing(-501) step() props.levelName("-501", NAME) props.alias("g2x7_-77", "-600", a) props.peerJoined()')
    assert game.eval('props.wire("-501")') == NAME
    assert game.eval('props.localIdOf(NAME)') == "-501"
    assert game.eval('props.wire("-600")') == "-600"       # a pairing is forgotten as before


def test_one_taken_away_before_the_level_made_it_here_goes_when_it_is_made(game):
    # A guest alone in a room this game has never loaded picks a cable up.
    game.run(LEVEL)
    game.run('''
    props.handle({ "gone", "1", NAME, from = 2 })
    for _ = 1, 3 do props.noteBegin() clock = clock + 2.1 step() end
    ''')
    assert game.eval('#destroyed') == 0
    game.run('''
    b = addThing(-501) function b.owner:GetAddress() return 1 end
    function b.owner:GetClass() return { GetFName = function() return { ToString = function() return "BP_ModuleCable_Electric_C" end } end } end
    function b.owner:IsA() return false end
    props.noteBegin() clock = clock + 2.1 step() step()
    props.levelName("-501", NAME)
    for _ = 1, 3 do props.noteBegin() clock = clock + 2.1 step() end
    ''')
    assert game.eval('#destroyed') == 1 and game.eval('destroyed[1] == b.owner') is True


def test_a_new_world_has_no_level_names(game):
    game.run(LEVEL)
    game.run('a = addThing(-501) step() props.levelName("-501", NAME) props.reset()')
    assert game.eval('props.levelMade("-501")') is False
    assert game.eval('props.wire("-501")') == "-501"
