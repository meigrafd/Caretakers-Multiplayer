"""pingmark.lua: a ping (user 2026-12-20). The middle mouse button marks the
place the player aims at for 10 s; the others see it while it is within
their marker range; on a boat it stays on the boat. UE4SS' key bind, the
trace and the widgets are fakes (test_marks.py's)."""
import pytest

from test_marks import SETUP as MARKS

SETUP = MARKS + '''
clock, sent, role, hitAt, traced = 100, {}, "guest", nil, nil
local find = StaticFindObject
StaticFindObject = function(path)
    local o = find(path)
    function o:LineTraceSingle(_, from, to, _, _, ignore, _, out)
        traced = { from = from, to = to, ignore = ignore }
        if not hitAt then return false end
        out.OutHit = { ImpactPoint = hitAt }
        return true
    end
    -- A boat's frame here: the boat's place added or taken off.
    function o:InverseTransformLocation(tf, l) return { X = l.X - tf.X, Y = l.Y - tf.Y, Z = l.Z - tf.Z } end
    function o:TransformLocation(tf, l) return { X = l.X + tf.X, Y = l.Y + tf.Y, Z = l.Z + tf.Z } end
    return o
end
function pawn:GetAddress() return 1 end
fwd = { X = 1, Y = 0, Z = 0 }
pc.PlayerCameraManager.GetActorForwardVector = function() return fwd end
pc.GetViewTarget = function() return pawn end
boatPos = nil
package.loaded.props = { boatAt = function(l) if boatPos then return { IsValid = function() return true end }, "id7", boatPos end end }
package.loaded.boat = { get = function(key) if key == "id7" and boatPos then return { GetTransform = function() return boatPos end } end end }
fakeNet = { me = 2, send = function(...) sent[#sent + 1] = table.concat({ ... }, "|") end }
fakeLobby = { role = function() return role end }
keys = {}
Key = { MIDDLE_MOUSE_BUTTON = 4 }
RegisterKeyBind = function(key, fn) keys[key] = fn end
ExecuteInGameThread = function(fn) fn() end
package.loaded.pingmark = nil
ping = require("pingmark")
ping.init(fakeNet, fakeLobby, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end, function() return pc end,
    function() return clock end, function(slot) return slot == 3 and { name = "Eve", colour = 2 } or nil end)
ping.worldLeft()
function from(slot, x, y, z, key) return ping.handle({ "pmark", "1", tostring(x), tostring(y), tostring(z), key or "", from = slot }) end
-- The ring's canvas of the ping whose text is shown, and that text.
function shown()
    local out = {}
    for _, w in ipairs(made) do
        for _, k in ipairs(w.kids) do
            if k.text and w.vis == 3 then out[#out + 1] = string.format("%s @ %.0f %.0f", k.text, w.at.X, w.at.Y) end
        end
    end
    table.sort(out)
    return table.concat(out, "; ")
end
function frame() ping.frame(pc, clock) end
'''


def _clean(game):
    game.run('ping.reset() package.loaded.props, package.loaded.boat, package.loaded.pingmark = nil, nil, nil')


def test_the_key_marks_the_place_aimed_at_and_sends_it(game):
    game.run(SETUP)
    assert game.eval('keys[4] ~= nil')
    game.run('hitAt = { X = 5000, Y = 0, Z = 500 } keys[4]()')
    assert game.eval('sent[1]') == "pmark|5000|0|500|" and game.eval('#sent') == 1
    # Aimed from 60 cm in front of the camera along the view, as far as the
    # largest marker range (2000 m), past the own character.
    assert game.eval('traced.from.X') == 60 and game.eval('traced.to.X') == 200000
    assert game.eval('#traced.ignore') == 1
    game.run('frame()')
    assert game.eval('shown()') == "50 m @ 500 500"
    assert game.eval('hudWidget.z') == -1 and game.eval('hudWidget.vis') == 3
    _clean(game)


@pytest.mark.parametrize("why", ['role = nil', 'pc.bShowMouseCursor = true', 'hitAt = nil', 'pc.Pawn = nil'])
def test_no_ping_outside_a_session_in_a_menu_or_into_the_sky(game, why):
    game.run(SETUP)
    game.run('hitAt = { X = 5000, Y = 0, Z = 500 } ' + why + ' keys[4]() frame()')
    assert game.eval('#sent') == 0 and game.eval('ping.count()') == 0 and game.eval('shown()') == ""
    game.run('pc.bShowMouseCursor, pc.Pawn = nil, pawn')
    _clean(game)


def test_a_ping_on_a_boat_stays_on_the_boat(game):
    game.run(SETUP)
    game.run('boatPos = { X = 4000, Y = 0, Z = 100 } hitAt = { X = 5000, Y = 0, Z = 500 } keys[4]() frame()')
    assert game.eval('sent[1]') == "pmark|1000|0|400|id7"
    assert game.eval('shown()') == "50 m @ 500 500"
    game.run('boatPos = { X = 6000, Y = 0, Z = 100 } frame()')      # the boat sailed 20 m
    assert game.eval('shown()') == "70 m @ 700 500"
    game.run('boatPos = nil frame()')                               # the boat is not loaded here
    assert game.eval('shown()') == "" and game.eval('ping.count()') == 1
    _clean(game)


def test_another_players_ping_shows_within_the_own_marker_range(game):
    game.run(SETUP)
    assert game.eval('marks.get("markrange")') == 500
    game.run('from(3, 40000, 0, 500) frame()')
    assert game.eval('shown()') == "Eve  400 m @ 4000 500"
    game.run('from(3, 60000, 0, 500) from(4, 1000, 0, 200) frame()')        # 600 m: out of range; one a player
    assert game.eval('shown()') == "Player 4  10 m @ 100 200" and game.eval('ping.count()') == 2
    # Markers off: as far as the names, 100 m.
    game.run('marks.setMany({ markrange = 0 }) from(3, 9000, 0, 500) from(4, 11000, 0, 500) frame()')
    assert game.eval('shown()') == "Eve  90 m @ 900 500"
    # The own one always.
    game.run('hitAt = { X = 150000, Y = 0, Z = 500 } keys[4]() frame()')
    assert game.eval('shown()') == "1500 m @ 15000 500; Eve  90 m @ 900 500"
    game.run('marks.setMany({ markrange = 500 })')
    _clean(game)


def test_a_ping_goes_after_ten_seconds(game):
    game.run(SETUP)
    game.run('from(3, 5000, 0, 500) frame() clock = clock + 9.9 frame()')
    assert game.eval('shown()') == "Eve  50 m @ 500 500"
    game.run('clock = clock + 0.2 frame()')
    assert game.eval('shown()') == "" and game.eval('ping.count()') == 0
    # With none there a frame asks the game nothing.
    game.run('projections, traces = 0, 0 frame() frame()')
    assert game.eval('projections') == 0
    _clean(game)


def test_out_of_the_picture_it_sits_at_the_edge(game):
    game.run(SETUP)
    game.run('screenW = 1920 from(3, 5000, 0, 5000) frame()')         # below the screen
    assert game.eval('shown()') == "Eve  71 m @ 908 1046"
    game.run('ahead = false camRot = { Pitch = 0, Yaw = 0, Roll = 0 } from(3, -5000, 4000, 0) frame()')   # behind, to the right
    assert game.eval('shown()') == "Eve  64 m @ 1886 540"
    game.run('ahead, screenW = true, 100000')
    _clean(game)


@pytest.mark.parametrize("bad", ['from(2, 1, 2, 3)', 'from(3, "x", 2, 3)', 'from(3, 0/0, 2, 3)', 'from(3, 1e12, 2, 3)',
                                 'from(3, 1, 2, 3, "boat one")', 'from(nil, 1, 2, 3)'])
def test_a_bad_ping_line_is_left_out(game, bad):
    game.run(SETUP)
    assert game.eval(bad) is True
    assert game.eval('ping.count()') == 0
    assert game.eval('ping.handle({ "other", "1" })') is False
    _clean(game)


def test_the_world_left_takes_the_pings_along(game):
    game.run(SETUP)
    game.run('from(3, 5000, 0, 500) frame() ping.worldLeft() made = {} frame()')   # the widgets went with the world
    assert game.eval('ping.count()') == 0
    game.run('from(3, 5000, 0, 500) frame()')                         # the next world: drawn anew
    assert game.eval('shown()') == "Eve  50 m @ 500 500"
    _clean(game)
