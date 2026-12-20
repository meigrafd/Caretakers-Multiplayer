"""marks.lua: the other players' names in their colour up to 100 m (close by in
the world or on the screen) and a marker on the screen beyond (user 2026-12-16), its settings, and the double click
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
screenW = 100000
camRot = { Pitch = 0, Yaw = 0, Roll = 0 }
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
    function w:SetBrush(b) self.brush = b end
    function w:SetClipping(c) self.clip = c end
    function w:AddChildToCanvas(k)
        self.kids[#self.kids + 1] = k
        return { SetPosition = function(_, p) k.pos = p end, SetSize = function(_, s) k.size = s end,
            SetAutoSize = function(_, v) k.auto = v end, SetAlignment = function(_, v) k.align = v end }
    end
    function w:SetFontSize(v) self.font = v end
    function w:SetShadowOffset() end
    function w:SetShadowColorAndOpacity() end
    function w:SetText(s) self.text = s end
    function w:SetColorAndOpacity(c) self.ink = c.SpecifiedColor end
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
    function o:GetViewportSize() return { X = screenW, Y = 1080 } end
    function o:GetViewportScale() return 1 end
    return o
end
pawn = { IsValid = function() return true end }
pc = { Pawn = pawn, IsValid = function() return true end,
    PlayerCameraManager = { GetCameraLocation = function() return { X = 0, Y = 0, Z = 0 } end,
        GetCameraRotation = function() return camRot end } }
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
function what(p) return p.tag.shown and "name" or p.markOn and "marker" or p.labelOn and "label" or "nothing" end
function shown() local n = 0 for _, w in ipairs(made) do if w.at and w.vis == 3 and not w.removed then n = n + 1 end end return n end
'''


def _setup(game, extra="", edge=False):
    # The edge arrow (its own tests below) off unless asked for: the tests
    # before it count the widgets and projections of names and markers.
    game.run(SETUP + ("" if edge else 'marks.setMany({ markedge = false }) ') + extra)


@pytest.mark.parametrize("metres,wall,expect", [
    (5, False, "label"), (5, True, "label"), (20, True, "label"), (99, False, "label"), (99, True, "label"),
    (101, False, "marker"), (150, False, "marker"),
    (150, True, "marker"), (499, True, "marker"), (600, True, "name"), (600, False, "name"),
])
def test_name_up_to_100_m_and_a_marker_beyond_walls_or_not(game, metres, wall, expect):
    _setup(game, f'p = player(2, {metres}) wall = {str(wall).lower()} frames()')
    assert game.eval('what(p)') == expect


def test_near_players_cost_no_trace_and_do_not_flicker(game):
    # A player walking right beside the own character took turns between the
    # name and the arrow (user 2026-12-16): near ones are no longer traced.
    _setup(game, 'wall = function() return math.random() < 0.5 end p = player(2, 3) seen = {} for i = 1, 50 do frames(1) seen[what(p)] = true end')
    assert game.eval('traces') == 0
    assert game.eval('seen.marker') is None and game.eval('seen.name') is None and game.eval('seen.label') is True


def test_the_line_at_100_m_does_not_flicker(game):
    _setup(game, 'p = player(2, 99) frames() a = what(p) p.m = 101 frames() b = what(p) p.m = 98 frames() c = what(p) p.m = 94 frames()')
    assert [game.eval(x) for x in ("a", "b", "c", "what(p)")] == ["label", "marker", "marker", "label"]


def test_without_through_walls_only_far_players_in_view_have_a_marker(game):
    _setup(game, 'marks.setMany({ markwalls = false }) p = player(2, 150) wall = true frames()')
    assert game.eval('what(p)') == "name"
    game.run('wall = false frames(1)')
    assert game.eval('what(p)') == "marker"
    # One blocked look does not take it away, the second does.
    game.run('wall = true frames(1) one = what(p) frames(1)')
    assert game.eval('one') == "marker" and game.eval('what(p)') == "name"


def test_the_chest_counts_when_the_head_is_covered(game):
    _setup(game, 'marks.setMany({ markwalls = false }) wall = function(to) return to.Z > 50 end p = player(2, 150) frames()')
    assert game.eval('what(p)') == "marker"
    # From in front of the camera, past the own hands.
    assert game.eval('lastFrom.X') == pytest.approx(60, abs=1)


def test_no_range_or_a_hidden_player_keeps_the_name_only(game):
    _setup(game, 'p, q = player(2, 150, "Anna"), player(3, 150, "Bo") marks.setHidden("Anna", true) frames()')
    assert game.eval('what(p)') == "name" and game.eval('what(q)') == "marker"
    game.run('marks.setMany({ markrange = 0 }) frames()')
    assert game.eval('what(q)') == "name"


def test_name_and_marker_have_the_players_colour(game):
    _setup(game, 'info[2] = { colour = 5 } p = player(2, 20) frames()')
    assert table(game.eval('{ p.tag.colour.R, p.tag.colour.G, p.tag.colour.B }')) == [255, 90, 200]
    game.run('frames(5)')
    assert game.eval('p.tag.sets') == 1
    game.run('p.m = 150 frames() n = 0 for _, w in ipairs(made) do if w.colour and w.colour.A == 1 then n = n + 1 red = w.colour.R end end')
    assert game.eval('n') == 1 and game.eval('red') == pytest.approx(1)


def test_the_marker_follows_every_frame_but_the_view_is_looked_at_rarely(game):
    _setup(game, 'p = player(2, 150) frames() projections = 0')
    game.run('for i = 1, 10 do t = t + 0.016 p.m = 150 + i marks.frame(list, pc, t, 0, function() end) end')
    assert game.eval('projections') == 10
    game.run('for _, w in ipairs(made) do if w.at then at = w.at end end')
    assert game.eval('at.X') == 1600 and game.eval('at.Y') == 113


def test_behind_the_camera_and_gone_players_show_no_marker(game):
    _setup(game, 'p = player(2, 150) frames() a = shown() ahead = false frames(1) behind = shown() '
                 'ahead = true frames(1) again = shown() list[2] = nil frames(1)')
    assert [game.eval(x) for x in ("a", "behind", "again", "shown()")] == [1, 0, 1, 0]


def test_the_name_on_the_screen_can_be_read_at_any_light_and_angle(game):
    # In the world it was a dark line at night from below (user 2026-12-16).
    _setup(game, 'info[2] = { colour = 2 } p = player(2, 60, "Anna") frames() '
                 'for _, w in ipairs(made) do if w.text then label = w end end')
    assert game.eval('label.text') == "Anna" and game.eval('label.vis') == 3 and game.eval('p.tag.shown') is False
    assert game.eval('label.ink.G') == pytest.approx(game.eval('marks.linear(colors.LIST[2]).G'))
    assert game.eval('label.auto') is True and table(game.eval('{ label.align.X, label.align.Y }')) == [0.5, 1]
    assert game.eval('label.at.X') == 600 and game.eval('label.at.Y') == 113
    # Through walls off: the name in the world, which the wall covers.
    game.run('wall = true frames() through = what(p) marks.setMany({ markwalls = false }) frames()')
    assert game.eval('through') == "label"
    assert game.eval('what(p)') == "name" and game.eval('label.vis') == 1
    # Renamed, another colour, and gone.
    game.run('wall = false p.name, info[2].colour = "Bo", 6 frames()')
    assert game.eval('label.text') == "Bo" and game.eval('label.ink.R') == pytest.approx(1)
    game.run('list[2] = nil frames(1)')
    assert game.eval('label.vis') == 1


@pytest.mark.parametrize("metres,wall,expect", [(5, False, "name"), (20, False, "label"), (20, True, "name"), (150, True, "name")])
def test_through_walls_off_names_only_in_view(game, metres, wall, expect):
    _setup(game, f'marks.setMany({{ markwalls = false }}) p = player(2, {metres}) wall = {str(wall).lower()} frames()')
    assert game.eval('what(p)') == expect


def test_a_hidden_player_has_no_name_through_walls(game):
    _setup(game, 'marks.setHidden("Anna", true) wall = true p = player(2, 40, "Anna") frames()')
    assert game.eval('what(p)') == "name"


def test_names_go_through_walls_with_the_markers_off_too(game):
    _setup(game, 'marks.setMany({ markrange = 0 }) wall = true p = player(2, 40) frames()')
    assert game.eval('what(p)') == "label"


def test_settings_changed_back_and_forth_leave_name_and_marker(game):
    _setup(game, 'p, q = player(2, 60), player(3, 200) frames() '
                 'for i = 1, 6 do marks.setMany({ markstyle = i % 2 == 0 and "arrow" or "dot", mycolour = i, markrange = i % 2 == 0 and 500 or 0 }) frames() end')
    assert game.eval('what(p)') == "label" and game.eval('what(q)') == "marker" and game.eval('shown()') == 2


def test_no_range_is_offered_that_never_shows_a_marker(game):
    _setup(game)
    assert all(r == 0 or r > 100 for r in table(game.eval('marks.RANGE_STEPS')))


def _shape(game, style):
    game.run(f'made = {{}} parent = widget("parent") sh = marks.shape(StaticConstructObject, parent, 0, 0, "{style}", {{ R = 1, G = 0, B = 0, A = 1 }})')


def test_the_arrow_is_a_triangle_with_its_tip_at_the_place(game):
    # Two crossed bars met unevenly (user 2026-12-16): the lower half of a
    # turned square, cut off by a clipping canvas, with a dark edge behind.
    _setup(game)
    _shape(game, "arrow")
    game.run('clips, turned = {}, {} for _, w in ipairs(made) do '
             'if w.clip == 1 then clips[#clips + 1] = w end if w.angle then turned[#turned + 1] = w end end')
    assert game.eval('#clips') == 2 and game.eval('#turned') == 2
    h = game.eval('marks.TRI_H')
    # The coloured square: its corners reach the tip (0, 0) and the top edge's ends.
    game.run('front = clips[2] sq = front.kids[1]')
    fx, fy = game.eval('front.pos.X'), game.eval('front.pos.Y')
    assert (fx, fy) == (-h, -h) and game.eval('front.size.X') == 2 * h and game.eval('front.size.Y') == h
    cx = fx + game.eval('sq.pos.X + sq.size.X / 2')
    cy = fy + game.eval('sq.pos.Y + sq.size.Y / 2')
    half = game.eval('sq.size.X') / 2 ** 0.5
    assert cx == pytest.approx(0) and cy == pytest.approx(-h) and half == pytest.approx(h)
    assert game.eval('sq.angle') == 45 and game.eval('sh.paint[1] == sq') is True
    assert 2 * h <= 16          # small


def test_the_dot_is_round_and_small(game):
    _setup(game)
    _shape(game, "dot")
    game.run('d = sh.paint[1]')
    assert game.eval('d.brush.DrawAs') == 4 and game.eval('d.brush.OutlineSettings.RoundingType') == 1
    assert game.eval('d.size.X') == game.eval('marks.DOT_D') <= 12
    # Its lower edge at the tip.
    assert game.eval('d.pos.Y + d.size.Y') == pytest.approx(0)


def test_a_ping_is_a_ring_with_its_lower_corner_at_the_place(game):
    # pingmark.lua (user 2026-12-20): not to be taken for a player's marker,
    # and no style of the settings.
    _setup(game)
    _shape(game, "ping")
    game.run('sq = {} for _, w in ipairs(made) do if w.angle == 45 then sq[#sq + 1] = w end end')
    assert game.eval('#sq') == 3 and game.eval('sh.paint[1] == sq[2]') is True and game.eval('#sh.paint') == 1
    h, hole = game.eval('marks.PING_H'), game.eval('marks.PING_HOLE')
    for i, half in ((1, None), (2, h), (3, hole)):
        game.run(f'q = sq[{i}]')
        assert game.eval('q.pos.X + q.size.X / 2') == pytest.approx(0)
        assert game.eval('q.pos.Y + q.size.Y / 2') == pytest.approx(-h)          # the lower corner of the ring at (0, 0)
        if half:
            assert game.eval('q.size.X') / 2 ** 0.5 == pytest.approx(half)
    assert game.eval('sq[1].size.X > sq[2].size.X') and game.eval('sq[1].colour.A') == pytest.approx(0.7)
    assert game.eval('sq[3].colour.R') == 0 and game.eval('sq[2].colour.R') == 1
    assert table(game.eval('marks.STYLES')) == ["arrow", "dot"]


def test_a_new_style_makes_the_markers_anew(game):
    _setup(game, 'p = player(2, 150) frames() old = 0 for _, w in ipairs(made) do if w.brush then old = old + 1 end end')
    assert game.eval('old') == 0
    game.run('marks.setMany({ markstyle = "dot" }) frames(1) dots = 0 for _, w in ipairs(made) do if w.brush then dots = dots + 1 end end')
    assert game.eval('dots') == 2 and game.eval('shown()') == 1


def test_no_widget_until_a_marker_is_needed_and_anew_when_taken_away(game):
    _setup(game, 'marks.setMany({ markwalls = false }) p = player(2, 5) frames(10) none = hudWidget == nil p.m = 150 frames() first = hudWidget')
    assert game.eval('none') is True and game.eval('first.z') == -1 and game.eval('first.vis') == 3
    game.run('inViewport = false frames(6) inViewport = true')
    assert game.eval('hudWidget ~= first') is True
    game.run('marks.drop()')
    assert game.eval('hudWidget.removed') is True


def test_when_the_markers_cannot_be_drawn_the_names_stay_and_it_is_said_once(game):
    _setup(game, 'StaticConstructObject = function() error("no") end p = player(2, 150) frames(5)')
    assert game.eval('what(p)') == "name"
    assert len([l for l in table(game.eval('logs')) if "markers:" in l]) == 1


def test_settings_are_kept_and_wrong_ones_refused(game):
    _setup(game, 'changed = #marks.setMany({ markrange = 1000, markwalls = false, markstyle = "dot", mycolour = 6, zone = 300 }) '
                 'bad = #marks.setMany({ markrange = 123, markstyle = "star", mycolour = 9 }) marks.setHidden("Bo", true)')
    assert game.eval('changed') == 4 and game.eval('bad') == 0
    assert game.state()["playerMarks"] == {"rangeMeters": 1000, "throughWalls": False, "style": "dot", "colour": 6,
                                           "screenEdge": False, "hidden": {"Bo": True}}
    game.run('marks.init(function() end)')
    assert game.eval('marks.get("markrange")') == 1000 and game.eval('marks.get("markwalls")') is False
    assert game.eval('marks.get("markstyle")') == "dot" and game.eval('marks.get("mycolour")') == 6
    assert game.eval('marks.isHidden("Bo")') is True
    game.write_state({"playerMarks": {"rangeMeters": "x", "throughWalls": 3, "style": 1, "colour": 2.5, "hidden": 1}})
    game.run('package.loaded.store, package.loaded.marks = nil, nil require("store").init("main", function() end) m = require("marks") m.init(function() end)')
    assert game.eval('m.get("markrange")') == 500 and game.eval('m.get("markwalls")') is True
    assert game.eval('m.get("markstyle")') == "arrow" and game.eval('m.get("mycolour")') == 0
    assert game.eval('m.get("markedge")') is True


def test_the_window_has_the_markers_for_guests_too_and_every_colour_a_name():
    win = (SCRIPTS / "mpwindow.lua").read_text(encoding="utf-8")
    assert "elseif row.key and (host or row.mine) then" in win
    for key in ("markrange", "markwalls", "markstyle", "mycolour", "markedge"):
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


# --- the arrow at the screen's edge (user 2026-12-16) -------------------------

EDGE = '''
screenW = 1920
-- An edge arrow is the one shape moved on the screen and turned as a whole
-- (the diamonds inside every arrow are turned, but never moved).
function edgeShown() local n = 0 for _, w in ipairs(made) do if w.angle and w.at and w.vis == 3 then n = n + 1 end end return n end
function edgeArrow() for _, w in ipairs(made) do if w.angle and w.at then return w end end end
'''


def test_a_player_in_the_picture_has_no_edge_arrow(game):
    _setup(game, EDGE + 'p = player(2, 60) frames()', edge=True)
    assert game.eval('what(p)') == "label"
    assert game.eval('edgeShown()') == 0


def test_a_player_beside_the_view_gets_the_arrow_at_that_edge(game):
    # Projected 3000 units right of a 1920 screen: the arrow at the right edge,
    # pointing right (the triangle points down: turned -90 degrees).
    _setup(game, EDGE + 'p = player(2, 300) frames()', edge=True)
    a = 'edgeArrow()'
    assert game.eval('edgeShown()') == 1
    assert game.eval(f'{a}.at.X') == pytest.approx(1920 - 14)
    assert game.eval(f'{a}.angle') == pytest.approx(-90 + game.eval('math.deg(math.atan(113 - 540, 3000 - 960))'))


def test_a_player_behind_gets_the_arrow_too_near_ones_as_well(game):
    # Straight behind and a little to the right (camera looks along +X).
    _setup(game, EDGE + 'ahead = false p = player(2, 5) '
                 'p.puppet.K2_GetActorLocation = function() return { X = -500, Y = 100, Z = 0 } end frames()', edge=True)
    assert game.eval('what(p)') == "label"
    assert game.eval('edgeShown()') == 1
    x, y = game.eval('edgeArrow().at.X'), game.eval('edgeArrow().at.Y')
    assert x > 960                                  # to the right
    assert 14 <= y <= 1080 - 14


def test_the_edge_arrow_keeps_to_the_reach_hidden_players_and_its_switch(game):
    _setup(game, EDGE + 'ahead = false p = player(2, 499) q = player(3, 501, "Bo") frames()', edge=True)
    assert game.eval('p.edgeOn') is True and game.eval('q.edgeOn') is False
    game.run('marks.setHidden("P2", true) frames()')
    assert game.eval('p.edgeOn') is False
    game.run('marks.setHidden("P2", false) marks.setMany({ markrange = 0 }) frames()')
    assert game.eval('p.edgeOn') is False                    # 100 m with markers off
    game.run('p.m = 90 frames()')
    assert game.eval('p.edgeOn') is True
    game.run('marks.setMany({ markedge = false }) frames()')
    assert game.eval('p.edgeOn') is False and game.eval('edgeShown()') == 0


@pytest.mark.parametrize("dx,dy,x,y,deg", [
    (1, 0, 1906, 540, 0), (-1, 0, 14, 540, 180), (0, 1, 960, 1066, 90), (0, -1, 960, 14, -90),
    (0, 0, 960, 1066, 90),                       # straight behind: at the bottom
    (1000, 1000, 960 + 526, 1066, 45),           # the lower edge comes first
])
def test_the_point_on_the_edge(game, dx, dy, x, y, deg):
    game.run('marks = require("marks")')
    got = table(game.eval(f'{{ marks.edgePoint({dx}, {dy}, 1920, 1080, 14) }}'))
    assert got == pytest.approx([x, y, deg])


@pytest.mark.parametrize("yaw,pitch,to,right,down", [
    (0, 0, (100, 50, 0), 50, 0),                  # looking along +X, the player to the right
    (0, 0, (-100, -50, 0), -50, 0),               # behind and to the left
    (90, 0, (50, 100, 0), -50, 0),                # looking along +Y: +X is to the left
    (0, 0, (100, 0, 30), 0, -30),                 # above
    (0, 30, (100, 0, 0), 0, 50),                  # looking up: straight ahead seems below
])
def test_the_way_to_a_player_as_seen_on_the_screen(game, yaw, pitch, to, right, down):
    game.run('marks = require("marks")')
    got = table(game.eval('{ marks.viewDir({ X = 0, Y = 0, Z = 0 }, { Yaw = %s, Pitch = %s }, { X = %s, Y = %s, Z = %s }) }'
                          % (yaw, pitch, *to)))
    assert got == pytest.approx([right, down], abs=1e-6)
