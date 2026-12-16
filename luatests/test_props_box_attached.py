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
worldReads = 0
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
    # Looked at further: whether physics moved it (the fake counts that read).
    assert game.eval('calls') == 1
    # And only once: its new place is the one kept.
    game.run('calls = 0 poll()')
    assert game.eval('calls') == 0


def test_a_fastened_box_on_another_parent_counts_as_moved(game):
    game.run(ATTACHED)
    game.run('boxes[4].RootComponent.parent = HULL2 poll()')
    assert game.eval('calls') == 1


def test_a_box_that_came_loose_is_compared_by_its_place_from_then_on(game):
    game.run(ATTACHED)
    game.run('boxes[4].RootComponent.parent = nil poll()')
    assert game.eval('calls') == 1            # the change of parent
    game.run('calls, worldReads = 0, 0 poll()')
    assert game.eval('calls') == 0            # lies still, loose
    assert game.eval('worldReads') == 1
