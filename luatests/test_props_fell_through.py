"""props.lua, IX.fellThrough: a watched crate that falls through the boat is put back
on it (upstream 0.2.82: three large containers saved 125 m under the sea). One thrown
over the side stays in the water."""
import pytest

from test_props_watch import BOAT

FELL = BOAT + """
-- The boat stands at AX, its frame is moved by that much; its hull is 8 m wide, its
-- bottom at FLOOR, its deck at DECK (what lies on it is 1 cm over it). A place under DECK_MIN_Z (-420) counts as off the boat.
AX, HULL_HALF, MINE, traces, DECK, FLOOR = 0, 400, true, 0, 57, -300
boatActor.K2_GetActorLocation = function() return { X = AX, Y = 0, Z = 0 } end
boatActor.GetActorBounds = function(_, _, o, e) o.X, o.Y, o.Z = AX, 0, 0 e.X, e.Y, e.Z = 1000, 1000, 500 end
-- HEEL: how much the deck rises per cm along X.
HEEL = 0
lib.InverseTransformLocation = function(_, _, l) return { X = l.X - AX, Y = l.Y, Z = l.Z - (l.X - AX) * HEEL } end
lib.TransformLocation = function(_, _, l) return { X = l.X + AX, Y = l.Y, Z = l.Z + l.X * HEEL } end
hull.GetPhysicsLinearVelocityAtPoint = function() return { X = 0, Y = 0, Z = BOATV or 0 } end
lib.MakeRelativeTransform = function() return { Translation = { X = c.at.X - AX, Y = c.at.Y, Z = c.at.Z }, Rotation = c.rot } end
lib.Quat_Rotator = function(_, q) return q end
lib.TransformRotation = function(_, _, r) local t = Rot(r.Pitch, r.Yaw, r.Roll) t.heel = HEEL ~= 0 return t end
lib.LineTraceSingle = function(_, _, from, to, _, _, skip, _, o)
    if from.Z - to.Z <= 121 and from.X == to.X and not THROUGH then return true end       -- supported
    traces = traces + 1
    if TRACE_FAILS then error("no trace") end
    -- The uppermost of the pieces in the way, the deck and the bottom.
    local best, at, inside
    local function see(what, z, within)
        if z < from.Z and z > to.Z and (not at or z > at) then best, at, inside = what, z, within end
    end
    for _, p in ipairs(PIECES or {}) do
        local seen = not p.x or math.abs(from.X - AX - p.x) <= (p.wide or 50)
        for _, a in ipairs(skip) do if a == p.owner then seen = false end end
        if seen then see(p, p.z, p.inside and from.Z <= p.inside) end   -- inside: from here down it is in it
    end
    if math.abs(from.X - AX) <= HULL_HALF then
        see(hull, DECK + (from.X - AX) * HEEL) see(hull, FLOOR + (from.X - AX) * HEEL)
    end
    if not best then return false end
    hull.GetFullName = function() return "StaticMeshComponent /Game/L.L:Boat.VehicleMesh" end
    o.OutHit = { Component = { get = function() return best end }, bStartPenetrating = true,
        -- In the game that one reads true for every hit (2026-12-29); the way there is 0 from inside.
        Distance = inside and 0 or from.Z - at,
        ImpactPoint = { X = from.X, Y = from.Y, Z = inside and from.Z or at } }
    return true
end
package.loaded.boat.list = function() return { id1 = boatActor } end
package.loaded.boat.find = function(k) return k == "id1" and FOUND ~= false and boatActor or nil end
package.loaded.boat.peerControls = function() return not MINE end
-- A piece in the column at height z, hanging on parent (an actor) or loose.
function inTheWay(z, parent)
    local owner = { IsValid = function() return true end, GetAddress = function() return 7000 + z end,
        GetAttachParentActor = function() return parent end }
    PIECES = PIECES or {}
    PIECES[#PIECES + 1] = { z = z, owner = owner, GetOwner = function() return owner end,
        GetFullName = function() return "StaticMeshComponent /Game/L.L:Piece.Mesh" end,
        IsSimulatingPhysics = function() return parent == nil end,
        GetPhysicsLinearVelocity = function(self) return { X = 0, Y = 0, Z = self.vz or 0 } end }
    return owner
end
function crate(x, z)
    local c = boatPiece()
    c.at = { X = x, Y = 0, Z = z }
    c.sim, c.rot = true, Rot(0, 0, 0)
    function c:K2_GetComponentLocation() return { X = self.at.X, Y = self.at.Y, Z = self.at.Z } end
    function c:IsSimulatingPhysics() return self.sim end
    function c:SetSimulatePhysics(on) self.sim = on end
    function c:K2_AttachToComponent(p) self.parent = p end
    local o = c:GetOwner()
    o.RootComponent = c
    function o:GetAddress() return 4000 end
    function o:SetActorEnableCollision() end
    function o:K2_SetActorLocationAndRotation(l, r) o:K2_SetActorLocation(l) c.rot = r end
    -- Its lowest point is LOW under its origin; no collision, no bounds.
    function o:GetActorBounds(_, p, e)
        if BARE then p.X, p.Y, p.Z = 0, 0, 0 e.X, e.Y, e.Z = 0, 0, 0 return end
        -- Heeling, a corner is 17 lower still.
        p.X, p.Y, p.Z = c.at.X, c.at.Y, c.at.Z - (LOW or 0) - (c.rot.heel and 17 or 0) + 20
        e.X, e.Y, e.Z = 20, 20, 20
    end
    function o:K2_SetActorLocation(l) c.at = { X = l.X, Y = l.Y, Z = l.Z } end
    return c
end
c = crate(100, 120)
props.watch("h9", c, true)
function go(x, z) c.at.X, c.at.Z = x, z THROUGH = z < 0 clock = clock + 0.05 props.watchTick("h9") end
"""


def _go(game, xs):
    for x, z in xs:
        game.run(f"go({x}, {z})")


def _fall(game, xs):
    game.run("go(100, 60) go(100, 58)")                  # on deck, all but still
    _go(game, xs)


def test_a_crate_that_falls_through_is_put_back_and_fastened(game):
    game.run(FELL)
    _fall(game, [(100, -200), (100, -400), (100, -600)])
    assert (game.eval("c.at.X"), game.eval("c.at.Z")) == (100, 58)
    assert game.eval("c.sim") is False and game.eval("c.parent == hull") is True
    assert game.eval('props.watching("h9")') is False
    assert game.eval('has("rest")') is True
    assert "|58.0|" in [s for s in game.eval("sent").values() if s.startswith("prop|")][-1]


def test_it_comes_back_to_the_boat_that_sailed_on(game):
    game.run(FELL + "FLOOR = -203")
    # From the hold: off the boat at 230 cm below, not yet far enough down.
    game.run("go(100, -200) go(100, -202) go(100, -430)")
    assert game.eval("c.at.Z") == -430
    game.run("AX = 900 go(100, -520)")                   # nothing of the boat above it now
    assert (game.eval("c.at.X"), game.eval("c.at.Z")) == (1000, -202)
    assert game.eval("traces") == 6                       # once leaving, five where it goes


def test_a_crate_thrown_over_the_side_stays_there(game):
    game.run(FELL)
    # Beside the hull, inside the box round it, and down past its keel.
    _fall(game, [(600, 100), (700, -300), (700, -450), (700, -900)])
    assert game.eval("c.at.Z") == -900
    assert game.eval('props.watching("h9")') is True
    assert game.eval("traces") == 1                       # asked once


def test_a_crate_carried_off_level_with_the_deck_is_left(game):
    game.run(FELL)
    _fall(game, [(1500, 60), (1500, 300)])
    assert game.eval("c.at.X") == 1500


def test_a_trace_that_fails_keeps_the_crate(game):
    game.run(FELL + "TRACE_FAILS = true")
    _fall(game, [(100, -200), (100, -600)])
    assert game.eval("c.at.Z") == 58


def test_a_boat_that_is_gone_is_not_asked(game):
    game.run(FELL)
    game.run("go(100, 60) go(100, 58) FOUND = false go(100, -600)")
    assert game.eval("c.at.Z") == -600


def test_a_boat_that_changed_hands_gets_the_crate_handed_over(game):
    game.run(FELL + "FLOOR = -203")
    game.run("go(100, -200) go(100, -202) go(100, -430) MINE = false go(100, -520)")
    assert game.eval("c.at.Z") == -202
    assert any(s.startswith("letgo|h9|") and s.endswith("|id1") for s in game.eval("sent").values())
    assert game.eval('has("rest")') is False


def test_one_of_two_thrown_over_the_side_does_not_come_back_for_the_other(game):
    game.run(FELL)
    game.run("inTheWay(-250)")                            # the second, loose, right above
    _fall(game, [(700, 100), (700, -450), (700, -900)])
    assert game.eval("c.at.Z") == -900 and game.eval('has("rest")') is False


def test_loose_pieces_above_do_not_hide_the_hull(game):
    game.run(FELL)
    game.run("inTheWay(80) inTheWay(-100)")
    _fall(game, [(100, -450)])
    assert game.eval("c.at.Z") == 58


def test_a_piece_on_a_pallet_on_the_boat_is_part_of_it(game):
    game.run(FELL)
    # Beside the hull, so only what hangs on the boat can answer.
    game.run("local pallet = { IsValid = function() return true end, GetAddress = function() return 1 end,"
             " GetAttachParentActor = function() return boatActor end } inTheWay(57, pallet)")
    _fall(game, [(700, 60), (700, 58), (700, -450)])
    assert (game.eval("c.at.X"), game.eval("c.at.Z")) == (700, 58)


def test_a_part_of_the_boats_own_level_is_part_of_it(game):
    game.run(FELL)
    game.run("""local far = { IsValid = function() return true end, GetAddress = function() return 2 end,
        GetAttachParentActor = function() end }
        inTheWay(57, far)
        PIECES[1].GetFullName = function() return "StaticMeshComponent /Game/BoatLevelInstance_1.L:Deck.Mesh" end""")
    _fall(game, [(700, 60), (700, 58), (700, -450)])
    assert (game.eval("c.at.X"), game.eval("c.at.Z")) == (700, 58)


def test_one_that_never_lay_still_is_set_down_on_the_deck(game):
    game.run(FELL + "DECK, LOW = 40, 15")
    # First seen 80 cm over the deck, falling all the way (in the game it hung there).
    _go(game, [(100, 120), (100, 90), (100, -200), (100, -600)])
    assert (game.eval("c.at.X"), game.eval("c.at.Z")) == (100, 40 + 15 + 1)
    assert game.eval("c.parent == hull") is True


def test_the_top_of_a_throw_is_no_place_to_put_it(game):
    game.run(FELL + "DECK, LOW = 40, 15")
    _go(game, [(100, 150), (100, 180), (100, 181), (100, 180), (100, 120), (100, -200), (100, -600)])
    assert game.eval("c.at.Z") == 56


def test_one_that_lay_on_a_loose_crate_goes_back_on_it(game):
    game.run(FELL + "DECK, LOW = 40, 0 inTheWay(90)")
    _go(game, [(100, 91), (100, 91), (100, -200), (100, -600)])
    assert game.eval("c.at.Z") == 91


def test_one_first_seen_over_a_loose_crate_goes_on_it(game):
    game.run(FELL + "DECK, LOW = 40, 0 inTheWay(90)")
    _go(game, [(100, 200), (100, 160), (100, -200), (100, -600)])
    assert game.eval("c.at.Z") == 91


def test_something_else_under_the_place_is_looked_through(game):
    # A player: neither the boat's nor a piece with physics.
    game.run(FELL + "DECK, LOW = 40, 0 inTheWay(90) PIECES[1].IsSimulatingPhysics = function() return false end")
    _go(game, [(100, 120), (100, -200), (100, -600)])
    assert game.eval("c.at.Z") == 41


def test_a_place_inside_something_goes_on_what_it_went_through(game):
    game.run(FELL + "DECK = 40 inTheWay(60, boatActor) PIECES[1].inside = 70")
    _go(game, [(100, 60), (100, 58), (100, -200), (100, -600)])
    assert game.eval("c.at.Z") == 61


def test_a_piece_without_bounds_goes_down_by_its_origin(game):
    game.run(FELL + "DECK, BARE = 40, true")
    _go(game, [(100, 120), (100, -200), (100, -600)])
    assert game.eval("c.at.Z") == 41


def test_one_that_came_past_the_side_goes_on_what_it_went_through(game):
    game.run(FELL + "DECK, LOW = 40, 0")
    # First seen beside the hull (nothing under it there), gone in under the deck.
    _go(game, [(600, 120), (300, -430)])
    assert (game.eval("c.at.X"), game.eval("c.at.Z")) == (300, 41)


def test_the_place_it_went_through_sails_with_the_boat(game):
    game.run(FELL + "DECK, LOW = 40, 0")
    game.run("AX = 50")
    _go(game, [(650, -150), (350, -425)])
    assert game.eval("c.at.Z") == -425                    # not yet far enough down
    game.run("AX = 900 go(350, -460)")
    assert (game.eval("c.at.X"), game.eval("c.at.Z")) == (1200, -299)


def _lies(game, z, n=6):
    _go(game, [(100, z)] * (n + 1))


def test_one_that_lay_there_goes_back_exactly_there(game):
    # Across a gap: nothing under its middle but the bottom of the hold.
    game.run(FELL + "DECK, FLOOR = -400, -410 c.rot = Rot(1, 2, 3)")
    _lies(game, 58)
    game.run("c.rot = Rot(40, 50, 60)")
    _go(game, [(100, -200), (100, -600)])
    assert game.eval("c.at.Z") == 58
    assert [game.eval(f"c.rot.{k}") for k in ("Pitch", "Yaw", "Roll")] == [1, 2, 3]


def test_one_asleep_in_the_air_did_not_lie(game):
    game.run(FELL + "DECK, THROUGH = 40, true function go(x, z) c.at.X, c.at.Z = x, z clock = clock + 0.05"
             " props.watchTick('h9') end")
    _lies(game, 200)
    _go(game, [(100, -200), (100, -600)])
    assert game.eval("c.at.Z") == 41


def test_one_that_lay_and_was_thrown_up_is_set_down(game):
    game.run(FELL + "DECK = 40")
    _lies(game, 41)
    _go(game, [(100, 100), (100, 150), (100, 151), (100, 100), (100, -200), (100, -600)])
    assert game.eval("c.at.Z") == 41


def test_a_loose_piece_in_the_air_is_no_place(game):
    game.run(FELL + "DECK = 40 inTheWay(90) PIECES[1].vz = -300")
    _go(game, [(100, 200), (100, 160), (100, -200), (100, -600)])
    assert game.eval("c.at.Z") == 41


def test_a_loose_piece_that_heaves_with_the_deck_is_one(game):
    game.run(FELL + "DECK, BOATV = 40, 100 inTheWay(90) PIECES[1].vz = 110")
    _go(game, [(100, 200), (100, 160), (100, -200), (100, -600)])
    assert game.eval("c.at.Z") == 91


def test_a_loose_piece_counts_where_the_hulls_speed_is_not_known(game):
    game.run(FELL + "DECK = 40 hull.GetPhysicsLinearVelocityAtPoint = nil inTheWay(90)")
    _go(game, [(100, 200), (100, 160), (100, -200), (100, -600)])
    assert game.eval("c.at.Z") == 91


def test_on_a_heeling_boat_the_tilt_counts_once(game):
    game.run(FELL + "DECK, LOW, HEEL = 40, 0, 0.2")
    _go(game, [(100, 200), (100, 160), (100, -200), (100, -600)])
    assert game.eval("c.at.Z") == pytest.approx(41 + 100 * 0.2)
    assert game.eval("c.rot.heel") is True                # and it lies along the deck


def test_one_on_its_way_down_when_the_watch_ends_is_followed(game):
    # Still in the boat's box; and out of it from the hold, less than FELL_BELOW down.
    for first, last, back in ((120, -100, 41), (-200, -430, -299)):
        game.run(FELL + "DECK = 40")
        _go(game, [(100, first), (100, first - 30)])
        game.run(f"clock = clock + 14.8 go(100, {last + 5}) clock = clock + 0.3")
        _go(game, [(100, last)])
        assert game.eval('props.watching("h9")') is True
        _go(game, [(100, -600)])
        assert game.eval("c.at.Z") == back


def test_one_that_never_gets_far_enough_down_is_not_followed_for_good(game):
    game.run(FELL + "DECK = 40")
    _go(game, [(100, 120), (100, 90)])
    game.run("clock = clock + 21")
    _go(game, [(100, -100)])
    assert game.eval('props.watching("h9")') is False


def test_one_that_lay_on_another_boat_did_not_lie_on_this(game):
    game.run(FELL + "DECK = 40")
    _lies(game, 41)
    game.run("package.loaded.boat.list = function() return { id2 = boatActor } end"
             " package.loaded.boat.find = function() return boatActor end")
    _go(game, [(100, 150), (100, -200), (100, -600)])
    assert game.eval("c.at.Z") == 41


def test_a_loose_piece_beside_the_boat_is_no_place(game):
    game.run(FELL + "DECK = 40 inTheWay(90) PIECES[1].x = 600")
    _go(game, [(600, 120), (300, -430)])
    assert (game.eval("c.at.X"), game.eval("c.at.Z")) == (300, 41)


def test_the_uppermost_of_two_loose_pieces(game):
    game.run(FELL + "DECK = 40 inTheWay(90) inTheWay(60)")
    _go(game, [(100, 200), (100, 160), (100, -200), (100, -600)])
    assert game.eval("c.at.Z") == 91


def test_on_a_loose_crate_on_a_part_of_the_boats_own_level(game):
    game.run(FELL + "DECK = -350 inTheWay(90) inTheWay(60, nil)")
    game.run('''PIECES[2].GetFullName = function() return "StaticMeshComponent /Game/BoatLevelInstance_1.L:Deck.Mesh" end''')
    _go(game, [(100, 200), (100, 160), (100, -200), (100, -600)])
    assert game.eval("c.at.Z") == 91


def test_a_gap_under_its_middle_only(game):
    game.run(FELL + "DECK = -350 inTheWay(70, boatActor) PIECES[1].x, PIECES[1].wide = 110, 5")
    _go(game, [(100, 120), (100, 100), (100, -200), (100, -600)])
    assert (game.eval("c.at.X"), game.eval("c.at.Z")) == (100, 71)


def test_it_is_turned_as_it_was_where_it_goes(game):
    game.run(FELL + "DECK = 40 c.rot = Rot(1, 2, 3)")
    _go(game, [(100, 120), (100, 90)])
    game.run("c.rot = Rot(40, 50, 60)")
    _go(game, [(100, -200), (100, -600)])
    assert game.eval("c.rot.Pitch") == 1 and game.eval("c.at.Z") == 41


def test_bounds_that_fail_leave_it_at_its_place(game):
    game.run(FELL + "DECK = 40 c:GetOwner().GetActorBounds = function() error('no') end")
    _go(game, [(100, 120), (100, 90), (100, -200), (100, -600)])
    assert game.eval("c.at.Z") == 120 and game.eval("c.parent == hull") is True


def _fast(game):
    # The game reads its speed right, also while it shows it in the same place.
    game.run("c.GetPhysicsLinearVelocity = function() return { X = 0, Y = 0, Z = FAST or 0 } end")


def test_a_falling_one_shown_twice_in_one_place_is_not_still(game):
    game.run(FELL + "DECK = 40 FAST = -900")
    _fast(game)
    _go(game, [(100, 120), (100, 90), (100, -163), (100, -163), (100, -200), (100, -600)])
    assert game.eval("c.at.Z") == 41


def test_one_that_lay_and_is_shown_twice_falling_goes_back_where_it_lay(game):
    game.run(FELL + "DECK = 40")
    _fast(game)
    _lies(game, 58)
    game.run("FAST = -900")
    _go(game, [(100, -163), (100, -163), (100, -163), (100, -600)])
    assert game.eval("c.at.Z") == 58


def test_one_first_seen_falling_and_shown_in_one_place_for_long_did_not_lie(game):
    game.run(FELL + "DECK, FAST = 40, -900")
    _fast(game)
    _go(game, [(100, 120)] * 8 + [(100, -200), (100, -600)])
    assert game.eval("c.at.Z") == 41


def test_one_lying_on_a_heaving_deck_lay_there(game):
    game.run(FELL + "DECK, FAST, BOATV = 40, 110, 100")
    _fast(game)
    _lies(game, 58)
    game.run("FAST = -900")
    _go(game, [(100, -200), (100, -600)])
    assert game.eval("c.at.Z") == 58


def test_lying_is_seen_a_tick_later_too(game):
    # Just at the fifth still tick the deck gives it a push.
    game.run(FELL + "DECK, FAST = 40, 0")
    _fast(game)
    _lies(game, 58, 4)
    game.run("FAST = 80")
    _go(game, [(100, 58)])
    game.run("FAST = 0")
    _go(game, [(100, 58)])
    _go(game, [(100, -200), (100, -600)])
    assert game.eval("c.at.Z") == 58
