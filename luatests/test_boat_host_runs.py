"""boat.lua, own.HR (host setting "hostboat"): the host's game runs the
boat whoever steers. A friend at the wheel sends the levers ("helm") and follows; the
host moves its levers, says who is at the wheel (field 23) and that it runs the boat
(24); far from the boat the driver's game runs it as without the setting."""
import pytest

from test_boat_owner import SETUP

KEY = "id77"
MORE = '''
K = "id77"
ON = true
package.loaded.hostset = { get = function(k) if k == "hostboat" then return ON end end }
own = upval(boat.claim, "own")
remote = upval(boat.handle, "remote")
boats = upval(boat.claim, "boats")
taken, zeroed, notices = {}, 0, {}
package.loaded.notice = { steers = function(n) notices[#notices + 1] = n end }
package.loaded.lobby = { nameOf = function(s) return "P" .. s end }
AT = { X = 0, Y = 0, Z = 0 }
ACTOR = { AnchorsDropped = false, RootComponent = { IsValid = function() return true end } }
function ACTOR:IsValid() return true end
function ACTOR:GetAddress() return 77 end
function ACTOR:K2_GetActorLocation() return AT end
function ACTOR:GetThrottleActual() return 0 end
function ACTOR:DropAnchors() self.AnchorsDropped = true end
function ACTOR:LiftAnchors() self.AnchorsDropped = false end
PAWN = { IsValid = function() return true end, K2_GetActorLocation = function() return { X = 0, Y = 0, Z = 0 } end }
-- The levers as controlLevers keeps them.
LEVERS = { { key = "idT", boat = K, lever = { Value = 0 } }, { key = "idS", boat = K, lever = { Value = 0 } },
    { key = "idX", boat = "id5", lever = { Value = 0.7 } } }
for _, l in ipairs(LEVERS) do l.lever.SetValue = function(s, v) s.Value = v end end
local i = select(2, upval(own.applyHelm, "controlLevers"))
debug.setupvalue(own.applyHelm, i, function() return LEVERS end)
own.anchorList = function() return {} end
own.zeroThrottle = function() zeroed = zeroed + 1 LEVERS[1].lever.Value = 0 return 1 end
TAKE = upval(own.takeNow, "take")
own.takeNow = function(key, a, why) TAKE(key) taken[#taken + 1] = why end
function begin(me, host)
    start(me, host)
    boat.init(net, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end, function() return { Pawn = PAWN } end,
        function() return clock end, host)
    remote, boats = upval(boat.handle, "remote"), upval(boat.claim, "boats")
    boats[K] = ACTOR
end
function host_says(runs, driver, st)
    seq = seq + 1
    clock = clock + 0.05
    boat.handle({ "boat", tostring(seq), K, "100", "200", "0", "0", "90", "0", "0", "0", "0", "0", "0", driver ~= 0 and "1" or "0",
        string.format("%.3f", clock), "0", "0", "0", "", "3", "0", tostring(driver), runs and "1" or "0", from = 1, seq = seq })
end
function helm(from, n, what, levers) boat.handle({ "helm", "1", K, tostring(n), what, levers, from = from }) end
'''


@pytest.fixture
def g(game):
    game.run(SETUP)
    game.run(MORE)
    return game


def host(g):
    g.run('begin(1, true) own.runsTick(K, ACTOR)')


def guest(g):
    g.run('begin(2, false) host_says(true, 0)')


def sent(g):
    return list(g.eval('sent').values())


def test_the_host_runs_it_while_it_is_near_and_not_beyond(g):
    host(g)
    assert g.eval('own.runs[K]') is True
    for x, runs in ((21000, True), (23000, None), (16000, None), (14000, True)):
        g.run(f'AT.X = {x} own.runsTick(K, ACTOR)')
        assert g.eval('own.runs[K]') is runs, x
    g.run('ON = false own.runsTick(K, ACTOR)')
    assert g.eval('own.runs[K]') is None


def test_the_host_takes_it_from_a_friend_at_the_wheel_who_goes_on_steering(g):
    host(g)
    g.run('state(2, K, 1) remote[K].driving = true')
    g.run('clock = clock + 1 remote[K].t = clock own.takeToRun(K, ACTOR)')
    assert g.eval('#taken') == 0                                      # it has just changed hands
    g.run('clock = clock + 2 remote[K].t = clock own.takeToRun(K, ACTOR)')
    assert g.eval('#taken') == 1 and g.eval('boat.peerControls(K)') is False
    assert g.eval('own.helmNow(K).slot') == 2                         # still at the wheel for everybody


def test_the_levers_of_a_friend_at_the_wheel_move_the_hosts(g):
    host(g)
    g.run('helm(2, 1, "1", "idT=0.600,idS=-0.250") own.applyHelm()')
    assert [g.eval(f'LEVERS[{i}].lever.Value') for i in (1, 2, 3)] == [0.6, -0.25, 0.7]
    assert g.eval('own.helmNow(K).slot') == 2
    g.run('helm(2, 1, "1", "idT=0.100")')                             # an older line again
    assert g.eval('own.wantHelm') is None
    g.run('helm(3, 9, "1", "idT=1.000")')                             # another one: the first has it
    assert g.eval('own.wantHelm') is None and g.eval('own.helmNow(K).slot') == 2
    g.run('helm(2, 2, "0")')                                          # gets up: the levers stay
    assert g.eval('own.helm[K]') is None and g.eval('LEVERS[1].lever.Value') == 0.6
    g.run('helm(3, 9, "1", "idT=1.000") own.applyHelm()')
    assert g.eval('own.helmNow(K).slot') == 3 and g.eval('LEVERS[1].lever.Value') == 1


def test_a_driver_who_is_gone_leaves_no_throttle(g):
    host(g)
    g.run('helm(2, 1, "1", "idT=1.000") clock = clock + 1.5 own.runsTick(K, ACTOR)')
    assert g.eval('own.helmNow(K)') is None and g.eval('zeroed') == 0      # a hitch
    g.run('clock = clock + 3 own.runsTick(K, ACTOR)')
    assert g.eval('zeroed') == 1 and g.eval('own.helm[K]') is None
    g.run('helm(2, 5, "1", "idT=1.000") boat.peerLeft(2)')
    assert g.eval('zeroed') == 2 and g.eval('own.helm[K]') is None


def test_a_guest_at_the_wheel_tells_the_levers_and_takes_nothing(g):
    guest(g)
    assert g.eval('own.helmTick(K, ACTOR)') is True
    assert sent(g) == [f"all|helm|{KEY}|1|1|idT=0.000,idS=0.000"]
    g.run('clock = clock + 0.1 own.helmTick(K, ACTOR)')
    assert len(sent(g)) == 1
    g.run('LEVERS[1].lever.Value = 0.5 own.helmTick(K, ACTOR)')
    assert sent(g)[-1] == f"all|helm|{KEY}|2|1|idT=0.500,idS=0.000"
    g.run('clock = clock + 0.3 own.helmTick(K, ACTOR)')
    assert len(sent(g)) == 3
    g.run('boat.claim("mooring")')                                    # a line: the host holds the boat by it
    assert g.eval('#taken') == 0
    g.run('own.helmTick(nil, nil)')
    assert sent(g)[-1] == f"all|helm|{KEY}|4|0" and g.eval('own.steering') is None


def test_the_guest_runs_it_itself_when_the_host_does_not(g):
    guest(g)
    g.run('own.helmTick(K, ACTOR) host_says(false, 2)')
    assert g.eval('own.helmTick(K, ACTOR)') is False
    g.run('host_says(true, 0)')
    assert g.eval('own.hostRunsIt(K)') is True
    g.run('own.quiet[K] = 3.1')                                        # the host has fallen silent
    assert g.eval('own.hostRunsIt(K)') is False
    # A host without the setting never says it.
    g.run('ON = false begin(2, false) claim(1, K, 9)')
    assert g.eval('own.hostRunsIt(K)') is False


def test_one_at_the_wheel(g):
    guest(g)
    g.run('host_says(true, 2)')
    assert g.eval('own.atWheel(K)') is None                            # me
    g.run('host_says(true, 3)')
    assert g.eval('own.atWheel(K)') == 3
    g.run('host_says(true, 1)')
    assert g.eval('own.atWheel(K)') == 1
    host(g)
    g.run('helm(2, 1, "1", "")')
    assert g.eval('own.atWheel(K)') == 2                               # the host sits down second


def test_anchors_worked_by_a_friends_hand_go_to_the_host(g):
    guest(g)
    g.run('h = { state = false } function step(is, want) return own.anchorByHand(K, ACTOR, "*", h, is, want) end')
    assert g.eval('step(true, false)') is False                        # was never as the host has it: followed
    g.run('step(false, false)')
    assert g.eval('step(true, false)') is True
    assert sent(g)[-1] == f"all|banch|{KEY}|*|1"
    n = len(sent(g))
    assert g.eval('step(true, false)') is True and len(sent(g)) == n    # not told twice, not put back
    g.run('clock = clock + 5')
    assert g.eval('step(true, false)') is False                        # the host did not: followed again
    g.run('step(false, false) AT.X = 9000')
    assert g.eval('step(true, false)') is False                        # nobody of this game near it
    # One of them at its winch: the boat's own is not told, but is left alone too.
    g.run('own.anchorsAll = function() return false end AT.X = 0 h = { state = false } step(false, false)')
    n = len(sent(g))
    assert g.eval('step(true, false)') is True and len(sent(g)) == n
    host(g)
    g.run('boat.handle({ "banch", "1", K, "*", "1", from = 2 })')
    assert g.eval('ACTOR.AnchorsDropped') is True


def test_a_boat_loaded_again_has_its_anchors_found_again(game):
    """Two copies 2026-12-26: the level of the boat is loaded again under another number, the kept paths
    are found no more, and every look for them is a search of 25 to 60 ms."""
    game.run(SETUP)
    game.run('''
        own, now_ = upval(boat.claim, "own"), 0
        local native = upval(own.anchorList, "native")
        GONE = {}
        native.hold = function(o) return { o = o } end
        native.held = function(h) return h and not GONE[h.o] and h.o or nil end
        native.unhold = function() end
        local i = select(2, upval(own.anchorList, "now"))
        debug.setupvalue(own.anchorList, i, function() return now_ end)
        finds, n = 0, 1
        local function comp(name, o) return { GetFName = function() return { ToString = function() return name end } end,
            GetClass = function() return { GetFName = function() return { ToString = function() return "SceneComponent" end } end } end,
            GetFullName = function() return "C /Game/B_LevelInstance_" .. n .. ".B:P.Anchor_C_1." .. name end } end
        function load_boat(with)
            local o = { IsValid = function() return true end, GetAddress = function(s) return s end, GetFName = function() return { ToString = function() return "Anchor_C_1" end } end }
            o.GetFullName = function() return "A /Game/B_LevelInstance_" .. n .. ".B:P.Anchor_C_1" end
            o.K2_GetComponentsByClass = function() return { comp("Anchor", o), comp("Root", o) } end
            HERE = o
            ACTOR = { GetAddress = function() return AT_ or 1 end, RootComponent = { GetNumChildrenComponents = function() finds = finds + 1 return with and 1 or 0 end,
                GetChildComponent = function() return { GetOwner = function() return o end } end } }
        end
        StaticFindObject = function() return {} end
        load_boat(true)
        first = own.anchorList("idB", ACTOR)[1].module
        for _ = 1, 50 do own.anchorList("idB", ACTOR) end
    ''')
    assert game.eval("first") == "/Game/B_LevelInstance_1.B:P.Anchor_C_1" and game.eval("finds") == 1
    game.run('GONE[HERE] = true n = 5 load_boat(false) none = #own.anchorList("idB", ACTOR) load_boat(true) none2 = #own.anchorList("idB", ACTOR)')
    assert game.eval("none") == 0 and game.eval("none2") == 0 and game.eval("finds") == 2      # still being loaded: asked again after 5 s
    game.run('now_ = 6 again = own.anchorList("idB", ACTOR)[1].anchor')
    assert game.eval("again") == "/Game/B_LevelInstance_5.B:P.Anchor_C_1.Anchor" and game.eval("finds") == 3
    # Two copies 2027-01-02: the unloaded anchors are still in memory and say "down" for ever.
    game.run('AT_, n = 2, 6 load_boat(true) new = own.anchorList("idB", ACTOR)[1].module own.anchorList("idB", ACTOR)')
    assert game.eval("new") == "/Game/B_LevelInstance_6.B:P.Anchor_C_1" and game.eval("finds") == 4


@pytest.mark.parametrize("who", ["host", "guest"])
def test_no_zone_takes_a_boat_the_host_runs(g, who):
    """Nobody has claimed it: the one who leads the zone it lies in had it, a friend back from 300 m off for a moment."""
    (host if who == "host" else guest)(g)
    g.run('package.loaded.zone = { authorityAt = function() return 2 end } own.defaults = {} upval(boat.handle, "owner")[K] = nil')
    assert g.eval('boat.controller(K)') == 1
    g.run('own.runs, own.said, own.defaults = {}, {}, {}')             # the host is too far away: as before
    assert g.eval('boat.controller(K)') == 2


def test_a_silent_host_does_not_keep_it(g):
    guest(g)
    g.run('package.loaded.zone = { authorityAt = function() return 2 end } own.defaults = {} upval(boat.handle, "owner")[K] = nil own.quiet[K] = 3.5')
    assert g.eval('boat.controller(K)') == 2
