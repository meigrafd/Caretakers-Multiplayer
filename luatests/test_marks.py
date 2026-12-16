"""marks.lua: the other players' names in their colour and the arrow where the
character cannot be seen (user 2026-12-16), its settings, and the double click
on a host in the Multiplayer window."""
import pytest

from conftest import SCRIPTS, table

SETUP = '''
logs, traces, made = {}, 0, {}
FText, FName = function(s) return s end, function(s) return s end
store = require("store") store.init("main", function() end)
marks, colors = require("marks"), require("colors")
marks.init(function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end)
wall, ahead, projections = false, true, 0
inViewport = true
function widget(path)
    local w = { path = path, kids = {}, vis = 0 }
    function w:IsValid() return true end
    function w:SetVisibility(v) self.vis = v end
    function w:AddToViewport(z) self.z = z end
    function w:IsInViewport() return inViewport end
    function w:RemoveFromParent() self.removed = true end
    function w:SetRenderTransformAngle(a) self.angle = a end
    function w:SetRenderTranslation(t) self.at = t end
    function w:SetBrushColor(c) self.colour = c end
    function w:AddChildToCanvas(k)
        self.kids[#self.kids + 1] = k
        return { SetPosition = function(_, p) k.pos = p end, SetSize = function(_, s) k.size = s end }
    end
    made[#made + 1] = w
    return w
end
StaticConstructObject = function(cls) return widget(cls.path) end
StaticFindObject = function(path)
    local o = { path = path, IsValid = function() return true end }
    function o:Create() hudWidget = widget("hud") hudWidget.WidgetTree = {} return hudWidget end
    function o:LineTraceSingle(_, from, to) traces = traces + 1 lastFrom = from return type(wall) == "function" and wall(to) or wall == true end
    function o:ProjectWorldLocationToWidgetPosition(_, l, out)
        projections = projections + 1
        out.ScreenPosition = { X = l.X / 10, Y = l.Z }
        return ahead
    end
    return o
end
pawn = { IsValid = function() return true end }
pc = { Pawn = pawn, IsValid = function() return true end,
    PlayerCameraManager = { GetCameraLocation = function() return { X = 0, Y = 0, Z = 0 } end } }
list, info = {}, {}
function player(id, metres, name)
    local tag = { sets = 0, IsValid = function() return true end }
    function tag:SetTextRenderColor(c) self.colour = c self.sets = self.sets + 1 end
    function tag:SetVisibility(v) self.shown = v end
    local p = { id = id, name = name or ("P" .. id), tag = tag, target = {}, m = metres }
    p.puppet = { IsValid = function() return true end, K2_GetActorLocation = function() return { X = p.m * 100, Y = 0, Z = 0 } end }
    list[id] = p
    return p
end
t = 100
-- Two looks: what is blocked is believed at the second.
function frames(n) for _ = 1, n or 2 do t = t + marks.LOOK_EVERY marks.frame(list, pc, t, 0, function(id) return info[id] end) end end
function what(p) return p.tag.shown and "name" or p.markOn and "arrow" or "nothing" end
'''


def _setup(game, extra=""):
    game.run(SETUP + extra)


@pytest.mark.parametrize("metres,wall,expect", [
    (20, False, "name"), (20, True, "arrow"), (99, False, "name"), (150, False, "arrow"),
    (150, True, "arrow"), (499, True, "arrow"), (600, True, "nothing"), (600, False, "name"),
])
def test_name_when_seen_near_and_arrow_behind_walls_or_far(game, metres, wall, expect):
    _setup(game, f'p = player(2, {metres}) wall = {str(wall).lower()} frames()')
    assert game.eval('what(p)') == expect


def test_without_through_walls_only_open_view_gives_an_arrow(game):
    _setup(game, 'marks.setMany({ markwalls = false }) p, q = player(2, 150), player(3, 150)')
    game.run('wall = true frames()')
    assert game.eval('what(p)') == "nothing"
    game.run('wall = false frames()')
    assert game.eval('what(p)') == "arrow"


def test_no_range_or_a_hidden_player_keeps_the_name_only(game):
    _setup(game, 'p, q = player(2, 150, "Anna"), player(3, 150, "Bo") marks.setHidden("Anna", true) frames()')
    assert game.eval('what(p)') == "name" and game.eval('what(q)') == "arrow"
    game.run('wall = true frames()')
    assert game.eval('what(p)') == "nothing" and game.eval('what(q)') == "arrow"
    game.run('marks.setMany({ markrange = 0 }) frames()')
    assert game.eval('what(q)') == "nothing"


def test_one_blocked_look_does_not_take_the_name(game):
    _setup(game, 'p = player(2, 20) frames() wall = true frames(1) one = what(p) frames(1)')
    assert game.eval('one') == "name" and game.eval('what(p)') == "arrow"


def test_the_chest_counts_when_the_head_is_covered(game):
    _setup(game, 'wall = function(to) return to.Z > 50 end p = player(2, 20) frames()')
    assert game.eval('what(p)') == "name"
    # From in front of the camera, past the own hands.
    assert game.eval('lastFrom.X') == pytest.approx(60, abs=1)


def test_name_and_arrow_have_the_players_colour(game):
    _setup(game, 'info[2] = { colour = 5 } p = player(2, 20) frames()')
    assert table(game.eval('{ p.tag.colour.R, p.tag.colour.G, p.tag.colour.B }')) == [255, 90, 200]
    game.run('frames(5)')
    assert game.eval('p.tag.sets') == 1
    game.run('wall = true frames() n = 0 for _, w in ipairs(made) do if w.colour and w.colour.A == 1 then n = n + 1 red = w.colour.R end end')
    assert game.eval('n') == 2 and game.eval('red') == pytest.approx(1)


def test_the_arrow_follows_every_frame_but_the_view_is_traced_rarely(game):
    _setup(game, 'wall = true p = player(2, 150) frames() traces, projections = 0, 0')
    game.run('for i = 1, 10 do t = t + 0.016 p.m = 150 + i marks.frame(list, pc, t, 0, function() end) end')
    assert game.eval('projections') == 10 and game.eval('traces') == 0
    game.run('for _, w in ipairs(made) do if w.at then at = w.at end end')
    assert game.eval('at.X') == 1600 and game.eval('at.Y') == 113


def test_behind_the_camera_and_gone_players_show_no_arrow(game):
    _setup(game, '''wall = true p = player(2, 150) frames()
        function arrows() local n = 0 for _, w in ipairs(made) do if w.at and w.vis == 3 then n = n + 1 end end return n end
        shown = arrows() ahead = false frames(1) behind = arrows() ahead = true frames(1) again = arrows()
        list[2] = nil frames(1)''')
    assert [game.eval(x) for x in ("shown", "behind", "again", "arrows()")] == [1, 0, 1, 0]


def test_the_arrow_points_down_with_its_tip_at_the_place(game):
    _setup(game, 'wall = true player(2, 150) frames() bars = {} for _, w in ipairs(made) do if w.angle then bars[#bars + 1] = w end end')
    assert game.eval('#bars') == 4
    for i in range(1, 5):
        x, y = game.eval(f'bars[{i}].pos.X + bars[{i}].size.X / 2'), game.eval(f'bars[{i}].pos.Y + bars[{i}].size.Y / 2')
        # Left arm falls to the right, right arm to the left: a "V".
        assert y < 0 and game.eval(f'bars[{i}].angle') == (45 if x < 0 else -45)
        assert abs(x) == pytest.approx(-y)


def test_no_widget_until_an_arrow_is_needed_and_anew_when_taken_away(game):
    _setup(game, 'p = player(2, 20) frames(10) none = hudWidget == nil wall = true frames() first = hudWidget')
    assert game.eval('none') is True and game.eval('first.z') == -1 and game.eval('first.vis') == 3
    game.run('inViewport = false frames(6) inViewport = true')
    assert game.eval('hudWidget ~= first') is True
    game.run('marks.drop()')
    assert game.eval('hudWidget.removed') is True


def test_when_the_arrows_cannot_be_drawn_the_names_stay_and_it_is_said_once(game):
    _setup(game, 'StaticConstructObject = function() error("no") end wall = true p = player(2, 150) frames(5) wall = false frames()')
    assert game.eval('what(p)') == "name"
    assert len([l for l in table(game.eval('logs')) if "markers:" in l]) == 1


def test_settings_are_kept_and_wrong_ones_refused(game):
    _setup(game, 'changed = #marks.setMany({ markrange = 1000, markwalls = false, zone = 300 }) bad = #marks.setMany({ markrange = 123 }) marks.setHidden("Bo", true)')
    assert game.eval('changed') == 2 and game.eval('bad') == 0
    assert game.state()["playerMarks"] == {"rangeMeters": 1000, "throughWalls": False, "hidden": {"Bo": True}}
    game.run('marks.init(function() end)')
    assert game.eval('marks.get("markrange")') == 1000 and game.eval('marks.get("markwalls")') is False
    assert game.eval('marks.isHidden("Bo")') is True
    game.write_state({"playerMarks": {"rangeMeters": "x", "throughWalls": 3, "hidden": 1}})
    game.run('package.loaded.store, package.loaded.marks = nil, nil require("store").init("main", function() end) m = require("marks") m.init(function() end)')
    assert game.eval('m.get("markrange")') == 500 and game.eval('m.get("markwalls")') is True


def test_the_window_has_the_markers_for_guests_too_and_every_colour_a_name():
    win = (SCRIPTS / "mpwindow.lua").read_text(encoding="utf-8")
    assert "elseif row.key and (host or row.mine) then" in win
    for key in ("markrange", "markwalls"):
        line = next(l for l in win.splitlines() if '{ key = "%s"' % key in l)
        assert "mine = true" in line
    text = (SCRIPTS / "text.lua").read_text(encoding="utf-8")
    import re
    for key in re.findall(r'key = "(mp_c_\w+)"', (SCRIPTS / "colors.lua").read_text(encoding="utf-8")):
        assert text.count(" %s = " % key) == 2, key


def test_a_double_click_on_the_same_host_joins(game):
    game.run('package.preload.UEHelpers = function() return {} end w = require("mpwindow") S = {}')
    click = 'w.secondClick(S, "join", { kind = "friend", id = "%s" }, %s)'
    assert game.eval(click % ("7", 10)) is False
    assert game.eval(click % ("7", 10.4)) is True
    # A third click starts over, so one double click joins once.
    assert game.eval(click % ("7", 10.6)) is False
    assert game.eval(click % ("8", 10.7)) is False       # another host in between
    assert game.eval(click % ("7", 10.8)) is False
    assert game.eval(click % ("7", 11.5)) is False       # too slow


def test_only_hosts_answer_a_double_click(game):
    game.run('package.preload.UEHelpers = function() return {} end j = require("titlewin").JOIN.double')
    for kind, action in (("friend", "join"), ("lan", "join"), ("invite", "join"), ("update", None), ("mods", None), ("restart", None)):
        assert game.eval('j(nil, { kind = "%s" })' % kind) == action
