"""boat.lua, the saved anchor (audit #53): a world saved moored with an anchor
down keeps it down until the lines are let go (LH). The rule runs only in
the game that moves the boat, and its "first pass" was that game's first
pass: for a game that took the boat over, the take-over counted as the
load, and a guest that took an anchored, unmoored boat by a line kept the
anchors down where the host lifted them. A take-over now decides from the
mooring state at the take: moored, the anchor it finds down stays down;
not moored, the anchors go up once lines are in.

The real module; anchorRules and take are reached through debug.getupvalue,
and the anchor-lifting calls are replaced by recorders."""
from conftest import table

SETUP = '''
package.preload.UEHelpers = function() return {} end
function LoopInGameThreadWithDelay() end
clock = 100
logs = {}
net = { HOST = 1, me = 3 }
function net.send() end
function net.sendTo() end
boat = require("boat")
-- The anchor lift while moored is the mod's own mooring (before 2026-12-14);
-- with the game mooring there is none: test_boat_game_moors.py.
boat.gameMoors = false
boat.init(net, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end, function() return {} end,
    function() return clock end, false)
-- Every function reachable from the module's own, by upvalue name.
function find(name)
    local seen = {}
    local function walk(fn)
        if seen[fn] then return end
        seen[fn] = true
        local i = 1
        while true do
            local n, v = debug.getupvalue(fn, i)
            if not n then return end
            if n == name then return v, fn, i end
            if type(v) == "function" then
                local a, b, c = walk(v)
                if a then return a, b, c end
            end
            i = i + 1
        end
    end
    for _, fn in pairs(boat) do
        if type(fn) == "function" then
            local a, b, c = walk(fn)
            if a then return a, b, c end
        end
    end
end
anchorRules = find("anchorRules")
take = find("take")
lifts = 0
local _, fn, i = find("keepAnchorsUp")
debug.setupvalue(fn, i, function(key, actor, why) lifts = lifts + 1 end)
local _, fs, j = find("stowRaisedAnchors")
debug.setupvalue(fs, j, function() end)
actor = { AnchorsDropped = true }
function actor:IsValid() return true end
throttle = 0
function actor:GetThrottleActual() return throttle end
function lines(n) boat.mooringCables = {} for k = 1, n do boat.mooringCables[k] = "c" .. k end end
-- One boat here: every line is its line (which line holds which boat: test_boat_lines.py).
function boat.linesOf() return boat.mooringCables end
function pass(s) clock = clock + (s or 0.05) anchorRules("id5", actor) end
'''


def _logs(game):
    return table(game.eval('logs'))


def test_a_world_loaded_moored_with_the_anchor_down_keeps_it(game):
    game.run(SETUP)
    game.run('lines(2) pass() pass(1) pass(70)')
    assert game.eval('lifts') == 0
    assert any("loaded moored with the anchor down" in l for l in _logs(game))


def test_a_take_over_of_an_unmoored_boat_is_no_load(game):
    # The reported case: the guest takes the anchored boat by a line (not
    # moored yet), the line is plugged in a moment later.
    game.run(SETUP)
    game.run('boat.moored = false take("id5") lines(0) pass()')
    game.run('lines(1) boat.moored = true pass(3)')
    assert game.eval('lifts') == 1
    assert not any("the anchor stays down" in l for l in _logs(game))


def test_a_boat_handed_over_moored_keeps_the_anchor_it_has_down(game):
    game.run(SETUP)
    game.run('lines(2) boat.moored = true take("id5") pass() pass(80)')
    assert game.eval('lifts') == 0
    assert any("taken over moored with the anchor down" in l for l in _logs(game))
    # Let go: the anchors follow the usual rule from then on.
    game.run('lines(0) boat.moored = false pass() lines(1) boat.moored = true pass()')
    assert game.eval('lifts') == 1


def test_a_boat_handed_over_moored_with_the_anchor_up_lifts_a_later_one(game):
    game.run(SETUP)
    game.run('actor.AnchorsDropped = false lines(2) boat.moored = true take("id5") pass()')
    game.run('actor.AnchorsDropped = true pass(2)')
    assert game.eval('lifts') == 2


def test_a_take_over_decides_again_after_this_games_own_load(game):
    # This game loaded the boat moored (kept), lost it, and takes it back
    # unmoored: the earlier decision does not carry over.
    game.run(SETUP)
    game.run('lines(2) pass()')
    assert game.eval('lifts') == 0
    game.run('lines(0) boat.moored = false pass(5) take("id5") pass()')
    game.run('lines(1) boat.moored = true pass(5)')
    assert game.eval('lifts') == 1


def test_throttle_lifts_the_anchors_also_from_a_lever_already_forward(game):
    """The game alone does it (user 2026-12-11). With the rule that the lever
    had to be at 0 first, a boat loaded or anchored with it forward stayed."""
    game.run(SETUP)
    game.run('lines(0) throttle = 0.5 pass() pass(5)')
    assert game.eval('lifts') == 0                   # loaded like that: no throttle given
    game.run('throttle = 0.52 pass()')
    assert game.eval('lifts') == 0
    game.run('throttle = 0.8 pass()')
    assert game.eval('lifts') == 1
    # Dropped again under way: stays down until the lever is pushed on.
    game.run('pass(5) pass(5)')
    assert game.eval('lifts') == 1
    game.run('throttle = 0.7 pass() throttle = 0.8 pass()')
    assert game.eval('lifts') == 1                   # a dip is no push
    game.run('throttle = 0.3 pass() throttle = 0.6 pass()')
    assert game.eval('lifts') == 2


def test_the_first_throttle_after_a_take_over_is_measured_anew(game):
    game.run(SETUP)
    game.run('lines(0) pass()')                      # at 0 while it was ours
    game.run('throttle = 0.8 boat.moored = false take("id5") pass()')
    assert game.eval('lifts') == 0                   # the last driver's lever
    game.run('throttle = -0.1 pass() throttle = -0.4 pass()')
    assert game.eval('lifts') == 1


def test_lines_let_go_and_plugged_again_lift_the_saved_anchor(game):
    game.run(SETUP)
    game.run('lines(2) pass()')
    game.run('lines(0) pass(1)')
    game.run('lines(1) pass(1)')
    assert game.eval('lifts') == 1


def test_an_anchor_that_cannot_be_read_is_not_told_as_wound_up(game):
    # The boat is being loaded again after a flight, its modules not given out yet.
    game.run(SETUP)
    game.run("""
    moduleAnchors = find("moduleAnchors")
    local _, f, i = find("anchorParts")
    local parts = debug.getupvalue and select(2, debug.getupvalue(f, i))
    parts.id5 = { { module = "/Game/B.B:L.Anchor_1" }, { module = "/Game/B.B:L.Anchor_2" }, boat = 1 }
    actor = { GetAddress = function() return 1 end }
    StaticFindObject = function(p)
        if p:find("Anchor_1", 1, true) then
            return { VoyageAnchor = { AnchorDropped = true }, IsValid = function() return true end }
        end
    end""")
    assert game.eval('moduleAnchors("id5", actor)') == "Anchor_1=1"


def test_a_module_not_given_out_is_asked_nothing(game):
    # Host's log 2026-12-20, 01:21:52: "pcall error boat.lua:191 ... attempt to
    # index a nil value (local 'm')" when the boat streamed in through a portal.
    # main.lua writes the first failed pcall of each place into the log, so
    # the case the code is written for must not fail one.
    game.run(SETUP)
    game.run("""
    moduleAnchors = find("moduleAnchors")
    local _, f, i = find("anchorParts")
    local parts = select(2, debug.getupvalue(f, i))
    parts.id5 = { { module = "/Game/B.B:L.Anchor_1" }, { module = "/Game/B.B:L.Anchor_2" }, { module = "/Game/B.B:L.Anchor_3" }, boat = 1 }
    actor = { GetAddress = function() return 1 end }
    -- UE4SS gives a null value for every field of a dead object, and calling one fails.
    local null = setmetatable({}, { __index = function(_, k)
        if k == "IsValid" then return function() return false end end
        return setmetatable({}, { __index = function() return {} end })
    end })
    StaticFindObject = function(p)
        if p:find("Anchor_1", 1, true) then return nil end
        if p:find("Anchor_2", 1, true) then return null end
        return { VoyageAnchor = { AnchorDropped = false }, IsValid = function() return true end }
    end
    failed = 0
    local raw = pcall
    pcall = function(f, ...)
        local r = table.pack(raw(f, ...))
        if not r[1] then failed = failed + 1 end
        return table.unpack(r, 1, r.n)
    end""")
    # The first is not there, the second is dead: neither is told; the third is up.
    assert game.eval('moduleAnchors("id5", actor)') == "Anchor_3=0"
    assert game.eval('failed') == 0
