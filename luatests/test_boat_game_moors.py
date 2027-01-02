"""boat.lua with the game mooring (M.gameMoors, user 2026-12-14,
docs/mooring-by-the-game.md): in the game that moves the boat, host or
guest, a moored boat is left to the game's own lines. No hold (hull physics
stays on), no anchor lift because of the lines, no damage guard; a boat taken
over at the quay is not held either.

The real module; inner functions are reached by upvalue name and the game
calls replaced by recorders."""
import pytest

SETUP = '''
package.preload.UEHelpers = function() return {} end
function LoopInGameThreadWithDelay() end
function RegisterHook() return 1, 1 end
clock = 100
logs = {}
sent = {}
net = { HOST = 1, me = 1 }
function net.send(...) sent[#sent + 1] = table.concat({ ... }, "|") end
function net.sendTo() end
boat = require("boat")
boat.init(net, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end, function() return {} end,
    function() return clock end, true)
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
function replace(name, with)
    local _, fn, i = find(name)
    assert(fn, name)
    debug.setupvalue(fn, i, with)
end
K = "id42"
lines = { "line" }
function boat.linesOf() return lines end
physics = {}
replace("setHullPhysics", function(key, actor, on) physics[#physics + 1] = on end)
replace("inheritMotion", function() end)
replace("restartRaisedAnchors", function() return 0 end)
replace("stowRaisedAnchors", function() end)
lifts = 0
replace("keepAnchorsUp", function() lifts = lifts + 1 end)
overrides = 0
HULL = { Health = 9955 }
function HULL:IsValid() return true end
function HULL:OverrideHealth(h) overrides = overrides + 1 self.Health = h end
ACTOR = { thr = 0, AnchorsDropped = false, DestructibleObjectComponent = HULL }
function ACTOR:IsValid() return true end
function ACTOR:GetThrottleActual() return self.thr end
function ACTOR:GetAddress() return 42 end
find("boats")[K] = ACTOR
'''


@pytest.fixture
def b(game):
    game.run(SETUP)
    return game


def test_the_game_moors_by_default(b):
    assert b.eval("boat.gameMoors") is True


def test_no_anchor_lift_while_moored(b):
    b.run('anchorRules = find("anchorRules") anchorRules(K, ACTOR) clock = 200 anchorRules(K, ACTOR)')
    assert b.eval("lifts") == 0


def test_the_old_mooring_still_lifts_the_anchor(b):
    b.run('boat.gameMoors = false anchorRules = find("anchorRules") clock = 200 anchorRules(K, ACTOR)')
    assert b.eval("lifts") == 1


def test_no_damage_guard_while_moored(b):
    b.run('guardHull = find("guardHull") guardHull() HULL.Health = 9000 clock = 101 guardHull()')
    assert b.eval("overrides") == 0
    assert b.eval("HULL.Health") == 9000
    assert not any("protected from damage" in l for l in b.eval("logs").values())


def test_the_old_mooring_still_guards(b):
    b.run('boat.gameMoors = false guardHull = find("guardHull") guardHull() HULL.Health = 9000 clock = 101 guardHull()')
    assert b.eval("HULL.Health") == 9955


def test_a_moored_boat_taken_over_is_not_held(b):
    b.run('''
        net.me = 5
        boat.reset()
        boat.init(net, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end, function() return {} end,
            function() return clock end, false)
        find("boats")[K] = ACTOR
        replace("sendState", function() end)
        boat.handle({ "bstate", K, "x", from = 4 })
    ''')
    b.run('function boat.peerControls() return true end boat.claim("mooring")')
    assert b.eval('find("hold")[K]') is None
    assert b.eval("physics[#physics]") is True


def test_the_old_mooring_holds_a_boat_taken_over(b):
    b.run('''
        boat.gameMoors = false
        net.me = 5
        boat.reset()
        boat.init(net, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end, function() return {} end,
            function() return clock end, false)
        find("boats")[K] = ACTOR
        replace("sendState", function() end)
        replace("startHold", function(key) find("hold")[key] = { x = 0 } end)
        function boat.peerControls() return true end
        boat.claim("mooring")
    ''')
    assert b.eval('find("hold")[K]') is not None


def test_the_games_rule_for_a_left_boat_is_off_while_another_moves_it(b):
    # The anchors fell again in a game whose player was elsewhere (AgentKush, upstream pull request 32).
    b.run('ACTOR.bKillSwitch = true boat.dropWhenLeft(K, ACTOR, true)')
    assert b.eval('ACTOR.bKillSwitch') is False
    b.run('boat.dropWhenLeft(K, ACTOR, false)')
    assert b.eval('ACTOR.bKillSwitch') is True
    b.run('ACTOR.bKillSwitch = false boat.dropWhenLeft(K, ACTOR, true) boat.dropWhenLeft(K, ACTOR, false)')
    assert b.eval('ACTOR.bKillSwitch') is False          # a boat that never had the rule


@pytest.mark.parametrize("metres, off", [(10, True), (60, False)])
def test_a_boat_run_here_is_not_left_while_another_player_is_near_it(b, metres, off):
    """The host's game runs the boat up to 220 m away from the host; the others' figures are
    nobody to the game's rule, and it dropped the anchors under the friend who sailed."""
    b.run(f"""
        ACTOR.bKillSwitch = true
        find("lastSent")[K] = {{ l = {{ X = 1000, Y = 0, Z = 0 }}, t = 99.9 }}
        boat.peers = {{ nearest2 = function(x) return (x - 1000 + {metres} * 100) ^ 2 end }}
        boat.dropWhenLeft(K, ACTOR, false)
    """)
    assert b.eval("ACTOR.bKillSwitch") is (not off)
    b.run("boat.peers = { nearest2 = function() return math.huge end } boat.dropWhenLeft(K, ACTOR, false)")
    assert b.eval("ACTOR.bKillSwitch") is True
