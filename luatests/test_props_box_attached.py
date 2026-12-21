"""props.lua's F-move poll: a box fastened to something is compared by its
place on that parent (USceneComponent.RelativeLocation, one read) before
anything else is asked. Every box was asked for its world place, the boat
there and its place on that boat every 0.5 s, about 20 game calls per box on a
boat, all in one tick."""
from test_props_watch import SETUP

ATTACHED = SETUP + '''
sent = {}
local function keep(kind, ...) sent[#sent + 1] = kind .. "|" .. table.concat({ ... }, "|") end
props.init({ send = keep, sendSure = keep }, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end,
    function() return { Pawn = nil } end, function() return clock end)
worldReads, asked = 0, 0
HULL = { IsValid = function() return true end, GetAddress = function() return 9000 end,
    GetOwner = function() return { GetFName = function() return { ToString = function() return "Boat" end } end } end }
HULL2 = { IsValid = function() return true end, GetAddress = function() return 9001 end, GetOwner = HULL.GetOwner }
function fastened(i, x)
    local a = makeBox(i, 3)
    local root = a.RootComponent
    root.parent = HULL
    root.RelativeLocation = { X = x, Y = 0, Z = 0 }
    function root:GetAttachParent() return self.parent end
    function root:K2_GetComponentLocation() worldReads = worldReads + 1 return { X = 0, Y = 0, Z = 0 } end
    -- Looked at further: asked for its save id, to send it.
    function a:GetComponentByClass() asked = asked + 1 return nil end
    boxes[#boxes + 1] = a
    return a
end
for i = 1, 30 do fastened(i, i * 100) end
function poll() clock = clock + 0.6 pcall(props.tick) end
poll()      -- the box list and the first places
worldReads, calls = 0, 0
'''


def _moves(game):
    return [l for l in game.eval('logs').values() if "moved with F" in l]


def test_still_fastened_boxes_are_not_asked_for_their_world_place(game):
    game.run(ATTACHED)
    game.run('require("log").debugOn = true poll() poll()')
    assert game.eval('worldReads') == 0
    assert _moves(game) == []


def test_a_fastened_box_moved_on_its_parent_is_looked_at_further(game):
    game.run(ATTACHED)
    game.run('boxes[4].RootComponent.RelativeLocation = { X = 400, Y = 300, Z = 0 } poll()')
    assert game.eval('asked') == 1
    # Not asked whether it is physics: fastened, it answers for the body it is
    # welded into (the simulated hull of a boat this game drives).
    assert game.eval('calls') == 0
    # And only once: its new place is the one kept.
    game.run('asked = 0 poll()')
    assert game.eval('asked') == 0


def test_a_fastened_box_is_looked_at_further_in_the_game_that_drives_its_boat(game):
    # There every box welded into the hull reads as physics: no fastened box
    # was ever looked at further (report 20261219-213146).
    game.run(ATTACHED)
    game.run('boxes[4].RootComponent.sim = true')
    game.run('boxes[4].RootComponent.RelativeLocation = { X = 400, Y = 300, Z = 0 } poll()')
    assert game.eval('asked') == 1


def test_a_fastened_box_on_another_parent_counts_as_moved(game):
    game.run(ATTACHED)
    game.run('boxes[4].RootComponent.parent = HULL2 poll()')
    assert game.eval('asked') == 1


def test_a_box_that_came_loose_is_compared_by_its_place_from_then_on(game):
    game.run(ATTACHED)
    game.run('boxes[4].RootComponent.parent = nil poll()')
    assert game.eval('calls') == 1            # the change of parent: loose now, asked whether physics moves it
    assert game.eval('asked') == 1
    game.run('calls, worldReads = 0, 0 poll()')
    assert game.eval('calls') == 0            # lies still, loose
    assert game.eval('worldReads') == 1


def test_a_loose_box_that_physics_moves_is_not_looked_at_further(game):
    game.run(ATTACHED)
    game.run('r = boxes[4].RootComponent r.parent = nil poll() asked = 0')
    game.run('r.sim = true function r:K2_GetComponentLocation() return { X = 500, Y = 0, Z = 0 } end poll()')
    assert game.eval('asked') == 0


# Debug lines go through log.lua itself.
DEBUG = '''
local LOG = require("log")
LOG.debugOn = true
LOG.sink = function(_, fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end
'''


def _loose(game):
    return [l for l in game.eval('logs').values() if "lies loose with physics now" in l]


def test_a_fastened_box_that_came_off_by_itself_is_said(game):
    # No game's log had a line about a crate that fell from the ceiling below
    # deck in a fight (report 20261221-221004): the game's own word of a
    # detach comes for what the game takes off.
    game.run(ATTACHED + DEBUG)
    game.run('r = boxes[4].RootComponent r.parent = nil r.sim = true poll()')
    assert len(_loose(game)) == 1 and "crate Box4 was fastened" in _loose(game)[0] and "collision 3" in _loose(game)[0]
    assert game.eval('asked') == 0            # and nothing is sent for it, as before
    game.run('poll() poll()')
    assert len(_loose(game)) == 1             # once: loose at the last look already


def test_a_loose_box_that_physics_moves_gets_no_such_line(game):
    game.run(ATTACHED + DEBUG)
    game.run('r = boxes[4].RootComponent r.parent = nil poll()')
    game.run('r.sim = true function r:K2_GetComponentLocation() return { X = 500, Y = 0, Z = 0 } end poll()')
    assert _loose(game) == []
    # The line itself is heard here: a held box that is let go gets none either.
    game.run('q = boxes[5].RootComponent q.parent = nil q.sim = true poll()')
    assert len(_loose(game)) == 1
