"""props.lua: a copy of another player's thing that this world unloads and loads
again is found under the other's name as before. The component kept for the name
was gone with the unloaded one, and no message about the thing found it any more;
and the index answered with what the game leaves of it until its next collection
(two copies on one PC, 2026-12-19). Mocks from test_props_index.py."""
from test_props_index import SETUP

COPY = SETUP + '''
RegisterHook = function() end
RegisterEndPlayPreHook = function(fn) endPlay = fn end
props.arm()
function ends(pc, reason)
    local owner = pc:GetOwner()
    function owner:GetComponentByClass() return pc end
    function owner:GetClass() return { GetFName = function() return { ToString = function() return "BP_Barrel_C" end } end } end
    endPlay({ get = function() return owner end }, { get = function() return reason end })
end
a = addThing(-501)
step()
props.alias("g2x7_-77", "-501", a)
'''


def test_a_copy_loaded_again_is_found_under_the_others_name(game):
    game.run(COPY)
    assert game.eval('props.findById("g2x7_-77") == a') is True
    # Unloaded: what the game leaves of it stays valid, its owner gone.
    game.run('ends(a, 3) a.owner = nil')
    assert game.eval('props.findById("g2x7_-77")') is None
    game.run('b = addThing(-501) props.noteBegin() clock = clock + 2 step() step()')
    assert game.eval('props.findById("g2x7_-77") == b') is True
    assert game.eval('props.wire("-501")') == "g2x7_-77"


def test_the_save_id_of_a_name_is_known_while_it_is_not_loaded(game):
    game.run(COPY)
    game.run('ends(a, 3)')
    assert game.eval('props.localIdOf("g2x7_-77")') == "-501"
    assert game.eval('props.localIdOf("g2x7_-78")') is None      # never here
    assert game.eval('props.localIdOf("-9000")') == "-9000"      # of the save: the same in both


def test_a_copy_destroyed_is_not_looked_for_again(game):
    game.run(COPY)
    game.run('ends(a, 0)')
    assert game.eval('props.localIdOf("g2x7_-77")') is None


def test_one_taken_away_while_it_is_not_loaded_goes_when_it_is(game):
    game.run(COPY)
    game.run("""
    os.clock = function() return clock end
    destroyed = {}
    package.loaded.persist = { destroy = function(o) destroyed[#destroyed + 1] = o return "persistent" end }
    native = require("native")
    function native.first() return {} end
    function native.saveHas(_, id) return id == -501 end
    ends(a, 3) a.owner = nil
    props.handle({ "gone", "1", "g2x7_-77", from = 2 })
    for _ = 1, 3 do props.noteBegin() clock = clock + 2.1 step() end
    """)
    assert game.eval('require("pending").count()') == 1
    game.run("""
    b = addThing(-501) function b.owner:GetAddress() return 1 end
    for _ = 1, 3 do props.noteBegin() clock = clock + 2.1 step() require("pending").tick() end
    """)
    assert game.eval('#destroyed') == 1 and game.eval('destroyed[1] == b.owner') is True
    assert game.eval('require("pending").count()') == 0


def test_one_this_world_never_had_is_not_kept(game):
    game.run(COPY)
    game.run("""
    native = require("native")
    function native.first() return {} end
    function native.saveHas() return false end
    """)
    assert game.eval('props.keepGone("g2x7_-99")') is False
    assert game.eval('props.keepGone("-600")') is False
    assert game.eval('require("pending").count()') == 0


LEARN = '''
native = require("native")
function native.first(n) return n end
learnt = {}
function native.saveNames(sub, comp) learnt[#learnt + 1] = { sub, comp } end
'''


def test_the_dll_learns_what_is_here_after_each_pass(game):
    # First asked while the player was away from everything, it knew no cable.
    game.run(COPY)
    game.run(LEARN)
    game.run('addThing(-502) props.noteBegin() props.findById("-502") clock = clock + 2.1 step() step()')
    assert game.eval('#learnt') == 1
    assert game.eval('learnt[1][1]') == "VoyagePersistentSubsystem"


def test_the_dll_is_told_of_a_name_that_goes_for_the_first_time(game):
    game.run(COPY)
    game.run(LEARN)
    game.run('''
    function named(pc, n) function pc:GetFName() return { ToString = function() return n end } end return pc end
    b, c = named(addThing(-502), "ModuleComponent"), named(addThing(-503), "ModuleComponent")
    ends(named(a, "PersistentComponent"), 3) ends(b, 3) ends(c, 3)
    ''')
    assert game.eval('#learnt') == 2
    assert game.eval('learnt[1][2] == a and learnt[2][2] == b') is True
