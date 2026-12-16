"""hoop.lua: the basketball hoop's score and the boards' longest throw."""
import pytest

SETUP = '''
HOOPS, BOARDS, VER = {}, {}, 1
local addr = 0
function thing(cls, path)
    addr = addr + 1
    local o = { path = path, id = addr, valid = true, shown = 0 }
    function o:IsValid() return self.valid end
    function o:GetAddress() return self.id end
    function o:GetFullName() return cls .. " " .. self.path end
    return o
end
function newHoop(path, h, g)
    local o = thing("BP_BasketBall_Hoop_C", path)
    o.HomeScore, o.GuestScore = h or 0, g or 0
    function o:UpdateScoreboards() self.shown = self.shown + 1 end
    HOOPS[#HOOPS + 1] = o VER = VER + 1
    return o
end
function newBoard(path, d)
    local o = thing("BP_ScoreBoard_C", path)
    o.ThrowDistance = d or 0
    function o:UpdateDistance() self.shown = self.shown + 1 end
    BOARDS[#BOARDS + 1] = o VER = VER + 1
    return o
end
CALLS = 0
KNOWN = true
package.loaded.native = { liveOn = true, LIVE_BANNED = 0x30, known = function() return KNOWN end,
    all = function(cls) CALLS = CALLS + 1 local t = {} for i, o in ipairs(cls == "BP_ScoreBoard_C" and BOARDS or HOOPS) do t[i] = o end return t, VER end }
sent = {}
hoop = require("hoop")
hoop.init({ send = function(...) sent[#sent + 1] = table.concat({ ... }, ">") end }, function() end)
function msg(path, v, from) return hoop.handle({ "hoop", "1", path, v, from = from or 2 }) end
H = "/Game/M.M:PersistentLevel.Hoop_1"
B = "/Game/M.M:PersistentLevel.Board_1"
'''


@pytest.fixture
def g(game):
    game.run(SETUP)

    def step(s=0.3):
        game.clock += s
        game.run("hoop.tick()")
    game.step = step
    return game


def _sent(g):
    return list(g.eval("sent").values())


def test_what_the_world_loads_with_is_not_sent_and_a_hit_is(g):
    g.run("h = newHoop(H, 3, 2) b = newBoard(B, 4.5)")
    g.step()
    g.step()
    assert _sent(g) == []
    g.run("h.HomeScore = 4 b.ThrowDistance = 5.5")
    g.step()
    g.step()
    assert sorted(_sent(g)) == ["hoop>/Game/M.M:PersistentLevel.Board_1>d,5.50", "hoop>/Game/M.M:PersistentLevel.Hoop_1>s,4,2"]


def test_anothers_hit_is_shown_here_and_not_sent_back(g):
    g.run("h = newHoop(H) b = newBoard(B)")
    g.step()
    g.run('msg(H, "s,0,1") msg(B, "d,5.50")')
    assert g.eval("h.GuestScore") == 1 and g.eval("h.HomeScore") == 0 and g.eval("h.shown") == 1
    assert g.eval("b.ThrowDistance") == 5.5 and g.eval("b.shown") == 1
    g.step()
    g.step()
    assert _sent(g) == []


def test_one_hit_each_is_one_all(g):
    g.run("h = newHoop(H)")
    g.step()
    g.run('msg(H, "s,0,1")')
    g.step(5)
    g.run("h.HomeScore = 1")
    g.step()
    assert _sent(g) == ["hoop>/Game/M.M:PersistentLevel.Hoop_1>s,1,1"]


def test_the_copy_of_anothers_ball_does_not_count_twice(g):
    g.run("h = newHoop(H)")
    g.step()
    g.run('msg(H, "s,1,0")')
    g.run("h.HomeScore = 2")              # its copy goes through this hoop too
    g.step()
    assert g.eval("h.HomeScore") == 1 and _sent(g) == []
    g.run("h.HomeScore = 2")              # a throw of this player's own
    g.step()
    assert _sent(g) == ["hoop>/Game/M.M:PersistentLevel.Hoop_1>s,2,0"]


def test_a_hit_here_at_the_same_moment_is_added(g):
    g.run("h = newHoop(H)")
    g.step()
    g.run('h.GuestScore = 1 msg(H, "s,1,0")')     # both scored before either heard of it
    assert (g.eval("h.HomeScore"), g.eval("h.GuestScore")) == (1, 1)
    assert _sent(g) == ["hoop>/Game/M.M:PersistentLevel.Hoop_1>s,1,1"]
    g.step()
    assert len(_sent(g)) == 1


def test_a_reset_goes_out_too(g):
    g.run("h = newHoop(H, 3, 1)")
    g.step()
    g.run("h.HomeScore, h.GuestScore = 0, 0")
    g.step()
    assert _sent(g) == ["hoop>/Game/M.M:PersistentLevel.Hoop_1>s,0,0"]


def test_a_hoop_that_comes_later_gets_what_was_said(g):
    g.step()
    g.run('msg(H, "s,2,1")')
    g.run("h = newHoop(H)")
    g.step()
    assert (g.eval("h.HomeScore"), g.eval("h.GuestScore")) == (2, 1)
    # Gone and loaded again, empty: the same.
    g.run("h.valid = false HOOPS = {} VER = VER + 1")
    g.step()
    g.run("h = newHoop(H)")
    g.step()
    assert g.eval("h.HomeScore") == 2 and _sent(g) == []


def test_no_list_is_asked_for_a_class_the_game_does_not_know(g):
    g.run("KNOWN = false")
    g.step()
    g.step()
    assert g.eval("CALLS") == 0


def test_nonsense_is_taken_and_changes_nothing(g):
    g.run("h = newHoop(H)")
    g.step()
    g.run('msg(H, "x") msg(H, nil) msg(H, "s,a,b") msg(H, "d,")')
    assert g.eval("h.HomeScore") == 0 and g.eval("h.shown") == 0
