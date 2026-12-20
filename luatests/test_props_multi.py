"""props.lua with more than one other player (audit #64): which stream of a
crate is followed, whose word about it is stale, who sets it down when a
carrier lets go or stops, what happens to what a leaving player carried, the
host's id map for a joiner and its back lines, and the two watch rules. The
other props tests only ever hear from slot 2 and have no peers module.

Private state is read through the upvalues of props.reset (it assigns every
table it clears), looked up again on each read because reset replaces them."""
from test_props_gone_race import SETUP as BASE

PEERS = '''
-- The others in the session: slot -> true. leave(slot) is peers.onLeave.
PEERS = { list = { [1] = true, [3] = true }, leaveFns = {} }
function PEERS.count() local n = 0 for _ in pairs(PEERS.list) do n = n + 1 end return n end
function PEERS.find(slot) return PEERS.list[slot] end
function PEERS.onLeave(fn) PEERS.leaveFns[#PEERS.leaveFns + 1] = fn end
function leave(slot)
    PEERS.list[slot] = nil
    for _, fn in ipairs(PEERS.leaveFns) do fn(slot) end
end
'''

EXTRA = '''
package.loaded.boat = {
    list = function() return {} end, find = function() return nil end,
    keyOf = function() return nil end, peerControls = function() return false end,
    poseNow = function() end,
    moveActor = function(a, loc) a.at = loc end,
}
-- Things by path, for stillHere (the remote entry's component is looked up again).
OBJ = {}
local classOf = StaticFindObject
StaticFindObject = function(path) return OBJ[path] or classOf(path) end
toSlot = {}
NET.sendTo = function(slot, kind, ...) toSlot[#toSlot + 1] = slot .. ">" .. kind .. "|" .. table.concat({ ... }, "|") end
function crate(id)
    local a, pc, root = piece(id, 1)
    a.hidden = false
    function a:SetActorHiddenInGame(h) self.hidden = h end
    function root:K2_GetComponentLocation() return { X = 0, Y = 0, Z = 0 } end
    function root:IsBeingDestroyed() return false end
    OBJ["/Game/L.L:Piece" .. id .. ".Mesh"] = root
    COMPS[#COMPS + 1] = pc
    props.indexStep()
    return a, pc, root
end
-- A pose: hand "1" while carried, "0" while a watch streams it to its rest.
function pose(id, from, hand, stamp)
    props.handle({ "prop", "1", tostring(id), "10", "20", "30", "0", "0", "0", "", stamp and tostring(stamp) or "", hand and "1" or "0", from = from })
end
-- The fields after the id: a vararg before "from =" would pass only the first.
function word(kind, id, from, ...)
    local m = { kind, "1", tostring(id), ... }
    m.from = from
    props.handle(m)
end
-- props.reset's upvalues are the module's tables (found again after a reset).
function up(name)
    local i = 1
    while true do
        local n, v = debug.getupvalue(props.reset, i)
        if not n then return nil end
        if n == name then return v end
        i = i + 1
    end
end
function rem(id) return up("remote")[tostring(id)] end
'''


def _setup(game, me=2, host=False, others=(1, 3)):
    src = BASE.replace('props = require("props")\n', PEERS + 'props = require("props")\nprops.peers = PEERS\n', 1)
    assert src != BASE
    game.run(src)
    game.run(EXTRA)
    game.run('NET.me = %d props.isHost = %s' % (me, "true" if host else "false"))
    game.run('PEERS.list = {} ' + " ".join('PEERS.list[%d] = true' % s for s in others))
    return game.lua.globals()


def _src(game, id_):
    return game.eval('rem(%d) and rem(%d).src' % (id_, id_))


# The prop handler's two-stream rule ---------------------------------------

def test_of_two_carriers_the_lower_slot_is_followed(game):
    _setup(game, me=4, others=(1, 2, 3))
    game.run('crate(-500)')
    game.run('pose(-500, 3, true)')
    assert _src(game, -500) == 3
    game.run('clock = clock + 0.05 pose(-500, 1, true)')
    assert _src(game, -500) == 1
    game.run('clock = clock + 0.05 pose(-500, 3, true)')        # higher slot, stream live
    assert _src(game, -500) == 1
    game.run('clock = clock + 0.05 pose(-500, 2, false)')       # a watch never beats a carrier
    assert _src(game, -500) == 1
    game.run('clock = clock + 0.5 pose(-500, 3, true)')         # the followed stream stopped
    assert _src(game, -500) == 3


def test_a_carrier_beats_a_watch_from_a_lower_slot(game):
    _setup(game, me=4, others=(1, 2, 3))
    game.run('crate(-501) pose(-501, 3, false)')
    game.run('clock = clock + 0.05 pose(-501, 2, true)')
    assert _src(game, -501) == 2
    assert game.eval('rem(-501).hand') is True


def test_a_new_sender_has_its_own_clock_offset(game):
    _setup(game, me=4, others=(1, 3))
    game.run('crate(-502) pose(-502, 3, true, 40)')
    game.run('clock = clock + 0.5 pose(-502, 1, true, 7)')
    assert round(game.eval('require("rt").lag(3, clock) - require("rt").BASE'), 3) == 60
    assert round(game.eval('require("rt").lag(1, clock) - require("rt").BASE'), 3) == 93.5


# staleWord: rest and letgo from a player whose stream is not followed -------

def test_rest_and_letgo_from_another_than_the_followed_carrier_are_stale(game):
    _setup(game, me=4, others=(1, 3))
    game.run('crate(-503) pose(-503, 1, true)')
    game.run('word("rest", -503, 3) word("letgo", -503, 3, "0", "0", "0", "")')
    assert _src(game, -503) == 1 and game.eval('rem(-503).released') is None
    game.run('word("rest", -503, 1)')
    assert game.eval('rem(-503)') is None                       # settled


def test_after_the_stream_stopped_the_next_word_is_anyones(game):
    _setup(game, me=4, others=(1, 3))
    game.run('crate(-504) pose(-504, 1, true) clock = clock + 0.5')
    game.run('word("rest", -504, 3)')
    assert game.eval('rem(-504)') is None


# letgo and the timeout: who sets the crate down ---------------------------

def test_letgo_in_a_third_game_waits_for_the_simulating_games_stream(game):
    _setup(game, me=4, others=(1, 3))
    game.run('crate(-505) pose(-505, 3, true)')
    game.run('word("letgo", -505, 3, "1", "2", "3", "")')
    r = game.eval('rem(-505)')
    assert r is not None and r.released is True and r.waited is True and r.src is None


def test_letgo_with_one_other_player_is_taken_over_at_once(game):
    _setup(game, me=2, others=(1,))
    game.run('crate(-506) pose(-506, 1, true)')
    game.run('word("letgo", -506, 1, "1", "2", "3", "")')
    assert game.eval('rem(-506)') is None


def test_letgo_off_a_boat_is_taken_over_by_the_host(game):
    _setup(game, me=1, host=True, others=(2, 3))
    game.run('crate(-507) pose(-507, 3, true)')
    game.run('word("letgo", -507, 3, "1", "2", "3", "")')
    assert game.eval('rem(-507)') is None
    assert game.eval('props.watching("-507")') is True         # the host streams it to its rest


def test_a_stopped_stream_waits_a_grace_with_more_players(game):
    _setup(game, me=4, others=(1, 3))
    game.run('crate(-508) pose(-508, 3, true)')
    game.run('clock = clock + 1.6 tick()')
    assert game.eval('rem(-508)') is not None and game.eval('rem(-508).waited') is True
    game.run('clock = clock + 2.1 tick()')
    assert game.eval('rem(-508)') is None


def test_a_stopped_stream_is_taken_over_at_once_with_one_other(game):
    _setup(game, me=2, others=(1,))
    game.run('crate(-509) pose(-509, 1, true)')
    game.run('clock = clock + 1.6 tick()')
    assert game.eval('rem(-509)') is None


# yieldId: two carriers at once --------------------------------------------

def _hold(game, id_):
    game.run('a, pc, root = crate(%d) holding = root tick() tick()' % id_)


def test_a_carrier_from_a_lower_slot_makes_this_game_let_go(game):
    _setup(game, me=2, others=(1, 3))
    _hold(game, -510)
    game.run('pose(-510, 1, true) tick()')
    assert game.eval('released') == 1
    assert game.eval('rem(-510)') is None                       # nothing followed yet: its next pose


def test_a_carrier_from_a_higher_slot_does_not(game):
    _setup(game, me=2, others=(1, 3))
    _hold(game, -511)
    game.run('pose(-511, 3, true) tick()')
    assert game.eval('released') == 0


# A player who leaves ------------------------------------------------------

def test_what_a_leaving_carrier_held_is_released(game):
    _setup(game, me=4, others=(1, 3))
    game.run('crate(-512) pose(-512, 3, true, 40)')
    game.run('leave(3)')
    r = game.eval('rem(-512)')
    assert r.src is None and r.hand is None and r.released is True


def test_a_guest_shows_the_crate_from_a_leavers_back_and_follows(game):
    _setup(game, me=4, others=(1, 3))
    game.run('a = crate(-513) word("onback", -513, 3)')
    assert game.eval('a.hidden') is True and game.eval('up("hiddenOnBack")["-513"]') == 3
    game.run('leave(3)')
    assert game.eval('a.hidden') is False
    r = game.eval('rem(-513)')
    assert r is not None and r.released is True and r.waited is True
    assert game.eval('up("hiddenOnBack")["-513"]') is None


def test_the_host_takes_the_crate_from_a_leavers_back_over(game):
    _setup(game, me=1, host=True, others=(2, 3))
    game.run('a = crate(-514) word("onback", -514, 3)')
    game.run('leave(3)')
    assert game.eval('a.hidden') is False
    assert game.eval('rem(-514)') is None and game.eval('props.watching("-514")') is True


def test_another_players_back_is_kept_when_one_leaves(game):
    _setup(game, me=4, others=(1, 3))
    game.run('a = crate(-515) word("onback", -515, 1) leave(3)')
    assert game.eval('a.hidden') is True and game.eval('up("hiddenOnBack")["-515"]') == 1


# onback with a carrier named by the host ----------------------------------

def test_onback_from_the_host_names_the_carrier(game):
    _setup(game, me=4, others=(1, 2, 3))
    game.run('a = crate(-516) word("onback", -516, 1, "3")')
    assert game.eval('up("hiddenOnBack")["-516"]') == 3
    game.run('pose(-516, 2, true)')                             # not the carrier: stays hidden
    assert game.eval('a.hidden') is True and game.eval('rem(-516)') is None
    game.run('pose(-516, 3, true)')                             # its carrier takes it off
    assert game.eval('a.hidden') is False and _src(game, -516) == 3


def test_onback_naming_this_game_is_ignored(game):
    _setup(game, me=4, others=(1, 3))
    game.run('a = crate(-517) word("onback", -517, 1, "4")')
    assert game.eval('a.hidden') is False
    game.run('word("onback", -517, 3, "4")')                    # only the host names another
    assert game.eval('a.hidden') is True and game.eval('up("hiddenOnBack")["-517"]') == 3


def test_a_pose_from_anyone_shows_the_crate_once_its_carrier_left(game):
    _setup(game, me=4, others=(1, 2, 3))
    game.run('a = crate(-518) word("onback", -518, 1, "3")')
    game.run('PEERS.list[3] = nil pose(-518, 2, true)')
    assert game.eval('a.hidden') is False and _src(game, -518) == 2


# The host's id map for a joiner (queueForJoiner) and the guest's side -------

def _sent_to(game, slot):
    return [l.split(">", 1)[1] for l in game.eval('toSlot').values() if l.startswith("%d>" % slot)]


def test_ready_sends_the_joiner_the_names_made_before_its_save(game):
    _setup(game, me=1, host=True, others=(2, 4))
    game.run('props.markOwn("-700") clock = clock + 1 props.noteSave(4) clock = clock + 1 props.markOwn("-701")')
    game.run('a = crate(-519) word("onback", -519, 2)')
    game.run('props.handle({ "ready", "1", from = 4 })')
    for _ in range(4):
        game.run('tick()')
    lines = _sent_to(game, 4)
    assert lines[0] == "idmap|h-700|-700"
    assert "idmap|end" in lines and "onback|-519|2" in lines
    assert not any("-701" in l for l in lines)                  # made after its save


def _map_to(game, slot):
    game.run('props.handle({ "ready", "1", from = %d })' % slot)
    for _ in range(4):
        game.run('tick()')
    return [l for l in _sent_to(game, slot) if l.startswith("idmap|") and l != "idmap|end"]


def test_a_copy_destroyed_before_the_joiners_save_is_not_named(game):
    # A copy made anew for its placer's newer state (placed.lua) keeps the name
    # and gets a new id. The old ids went to a joiner too, which keeps the first
    # it is told: a hose in its world had no name there, stayed when its placer
    # took it away, and every new hose into its socket was removed for everyone
    # (reports 20261219-204010; the host still had three ids under one name).
    _setup(game, me=1, host=True, others=(2, 4))
    game.run('a1, pc1 = crate(-601) props.alias("g2x5_-41", "-601", pc1) clock = clock + 1 pickUp(a1, 0)')
    game.run('a2, pc2 = crate(-602) props.alias("g2x5_-41", "-602", pc2) clock = clock + 1 pickUp(a2, 0)')
    game.run('a3, pc3 = crate(-603) props.alias("g2x5_-41", "-603", pc3)')
    game.run('clock = clock + 1 props.noteSave(4) clock = clock + 1')
    assert _map_to(game, 4) == ["idmap|g2x5_-41|-603"]


def test_a_copy_destroyed_after_the_joiners_save_is_still_named(game):
    # It is in the save the joiner loads: with its name the joiner can take it
    # away when it is told so (importId, goneAt).
    _setup(game, me=1, host=True, others=(2, 4))
    game.run('a1, pc1 = crate(-601) props.alias("g2x5_-41", "-601", pc1)')
    game.run('clock = clock + 1 props.noteSave(4) clock = clock + 1 pickUp(a1, 0)')
    assert _map_to(game, 4) == ["idmap|g2x5_-41|-601"]


def test_a_copy_only_unloaded_before_the_joiners_save_is_named(game):
    # Unloaded is not destroyed (reason 3): it is in the save.
    _setup(game, me=1, host=True, others=(2, 4))
    game.run('a1, pc1 = crate(-601) props.alias("g2x5_-41", "-601", pc1) clock = clock + 1 unload(a1)')
    game.run('clock = clock + 1 props.noteSave(4) clock = clock + 1')
    assert _map_to(game, 4) == ["idmap|g2x5_-41|-601"]


def test_the_names_of_destroyed_copies_do_not_outlast_the_world(game):
    _setup(game, me=1, host=True, others=(2, 4))
    game.run('a1, pc1 = crate(-601) props.alias("g2x5_-41", "-601", pc1) clock = clock + 1 pickUp(a1, 0)')
    assert game.eval('next(up("IX").endedAt) ~= nil') is True
    game.run('props.reset()')
    assert game.eval('next(up("IX").endedAt) == nil') is True


def test_ready_then_leave_sends_nothing(game):
    _setup(game, me=1, host=True, others=(2, 4))
    game.run('props.markOwn("-700") clock = clock + 1 props.noteSave(4) clock = clock + 1')
    game.run('props.handle({ "ready", "1", from = 4 }) leave(4)')
    for _ in range(4):
        game.run('tick()')
    assert _sent_to(game, 4) == []
    assert game.eval('up("saveAt")[4]') is None


def test_ready_from_the_host_or_at_a_guest_queues_nothing(game):
    _setup(game, me=1, host=True, others=(2, 4))
    game.run('props.handle({ "ready", "1", from = 1 })')
    assert game.eval('#up("sendQueue")') == 0
    _setup(game, me=2, others=(1, 4))
    game.run('props.handle({ "ready", "1", from = 4 })')
    assert game.eval('#up("sendQueue")') == 0


def test_a_guest_takes_names_only_from_the_host(game):
    _setup(game, me=3, others=(1, 2))
    game.run('props.handle({ "idmap", "1", "g2x5_-41", "-600", from = 2 })')
    assert game.eval('props.isCopy("-600")') is False
    game.run('props.handle({ "idmap", "1", "h-77", "-601", from = 1 })')
    assert game.eval('props.isCopy("-601")') is True and game.eval('props.wire("-601")') == "h-77"
    assert game.eval('props.idsReady()') is False
    game.run('props.handle({ "idmap", "1", "end", from = 2 })')
    assert game.eval('props.idsReady()') is False
    game.run('props.handle({ "idmap", "1", "end", from = 1 })')
    assert game.eval('props.idsReady()') is True


# The two watch rules (rest and prop while this game watches) ----------------

def test_a_rest_from_a_higher_slot_leaves_this_games_watch(game):
    _setup(game, me=2, others=(1, 3))
    game.run('a, pc, root = crate(-520) props.watch("-520", root)')
    game.run('word("rest", -520, 3)')
    assert game.eval('props.watching("-520")') is True
    game.run('word("rest", -520, 1)')
    assert game.eval('props.watching("-520")') is False


def test_a_watch_pose_from_a_higher_slot_is_dropped_a_carrier_is_not(game):
    _setup(game, me=2, others=(1, 3))
    game.run('a, pc, root = crate(-521) props.watch("-521", root)')
    game.run('pose(-521, 3, false)')
    assert game.eval('props.watching("-521")') is True and game.eval('rem(-521)') is None
    game.run('pose(-521, 3, true)')
    assert game.eval('props.watching("-521")') is False and _src(game, -521) == 3


def test_a_watch_pose_from_a_lower_slot_takes_over(game):
    _setup(game, me=2, others=(1, 3))
    game.run('a, pc, root = crate(-522) props.watch("-522", root)')
    game.run('pose(-522, 1, false)')
    assert game.eval('props.watching("-522")') is False and _src(game, -522) == 1


# Machine output hidden here (hideOutput) ----------------------------------------

def test_hidden_output_is_shown_with_the_first_pose_of_the_other_copy(game):
    _setup(game, me=2, others=(1,))
    game.run('a = crate(-530) function a:GetAddress() return 530 end a.SetActorEnableCollision = a.SetActorEnableCollision or function() end')
    game.run('props.hideOutput(a)')
    assert game.eval('a.hidden') is True
    game.run('pose(-530, 1, false, 40)')
    assert game.eval('a.hidden') is False


def test_a_pose_handed_over_late_does_not_put_the_piece_back(game):
    _setup(game, me=2, others=(1,))
    game.run('''crate(-531)
        function at(seq, x, stamp) props.handle({ "prop", "1", "-531", tostring(x), "20", "30", "0", "0", "0", "", tostring(stamp), "1",
            from = 1, seq = seq, run = 1 }) end
        at(50, 500, 41) at(51, 510, 41.05) at(3, 10, 40)''')
    assert game.eval('#rem(-531).buf') == 2 and game.eval('rem(-531).buf[2].loc.X') == 510


# reset ----------------------------------------------------------------------

def test_reset_forgets_every_players_state(game):
    _setup(game, me=1, host=True, others=(2, 4))
    game.run('a = crate(-523) pose(-523, 2, true, 40) word("onback", -523, 4)')
    game.run('props.noteSave(4) props.handle({ "ready", "1", from = 4 })')
    assert game.eval('#up("sendQueue")') > 0
    game.run('props.reset()')
    assert game.eval('next(up("remote"))') is None
    assert game.eval('next(up("hiddenOnBack"))') is None
    assert game.eval('#up("sendQueue")') == 0
    assert game.eval('next(up("saveAt"))') is None


# What npc.lua asks: whose hand moves an actor (a dead creature carried) ----------

def test_the_actor_another_players_stream_moves_is_named_with_that_player(game):
    _setup(game)
    assert game.eval('props.streamed()') is None
    game.run('a = crate(-518) pose(-518, 3, true)')
    assert game.eval('props.streamed()[a:GetAddress()]') == 3
    # Still that player's while it is watched there to its rest (hand "0").
    game.run('pose(-518, 3, false)')
    assert game.eval('props.streamed()[a:GetAddress()]') == 3
    game.run('word("rest", -518, 3)')
    assert game.eval('props.streamed()') is None


def test_the_actors_this_game_moves_by_hand_are_listed(game):
    _setup(game)
    assert game.eval('props.movedHere()') is None
    game.run('a, pc, root = crate(-518) props.watch("-518", root)')
    assert game.eval('props.movedHere()[1]') == game.eval('a:GetAddress()')
    assert game.eval('#props.movedHere()') == 1


def test_a_creatures_body_is_never_sent_again_as_moved_after_its_rest(game):
    # Where it lies comes from the game that runs the creature: sent again
    # from here, a dead shark ended at the world's origin (report 20261219-212202).
    _setup(game)
    game.run('CLASSES["/Script/Engine.Pawn"] = "pawn"')
    game.run('a, pc, root = crate(-518) b, pcb, rootb = crate(-519)')
    game.run('function b:IsA(c) return c.name == "pawn" end')
    game.run('function root:GetAttachParent() return nil end function rootb:GetAttachParent() return nil end')
    game.run('props.noteRested("-518", root) props.noteRested("-519", rootb)')
    assert game.eval('up("IX").rs.list["-518"] ~= nil') is True
    assert game.eval('up("IX").rs.list["-519"]') is None


FASTENED = '''
ops = {}
HULL = { IsValid = function() return true end, GetAddress = function() return 500 end }
PS = { works = true, IsValid = function() return true end }
function PS:DetachActor(child)
    ops[#ops + 1] = "game detach"
    if self.works then child.RootComponent.parent = nil end
end
package.loaded.persist = {
    detach = function(child) return PS ~= nil and pcall(function() PS:DetachActor(child, false) end) end,
    attach = function() return false end, destroy = function() end,
    rewrite = function(a) ops[#ops + 1] = "record anew" WROTE = a return true end,
}
function fastened(id)
    local a, pc, root = crate(id)
    root.parent = HULL
    function root:GetAttachParent() return self.parent end
    function root:K2_DetachFromComponent() self.parent = nil ops[#ops + 1] = "unreal detach" end
    function root:SetSimulatePhysics(v) ops[#ops + 1] = "physics " .. tostring(v) end
    return a, pc, root
end
function did(what)
    for _, o in ipairs(ops) do if o == what then return true end end
    return false
end
'''


def test_a_fastened_copy_another_player_lifts_comes_off_through_the_game(game):
    """Report 20261219-223715: two human pods carried to the rocket stood on
    the boat again for the guest who joined next. The host's game had last
    fastened them on the boat, a guest lifted them, and this copy came off with
    Unreal's detach alone: the game's save still had the boat as the parent."""
    _setup(game)
    game.run(FASTENED)
    game.run('a, pc, root = fastened(-541) pose(-541, 3, true)')
    assert game.eval('root.parent') is None
    assert game.eval('did("game detach")') is True and game.eval('did("unreal detach")') is False
    assert game.eval('ops[#ops]') == "physics false"        # whatever the game's detach did to it
    assert game.eval('rem(-541) ~= nil') is True


def test_a_copy_the_games_detach_leaves_on_comes_off_as_before(game):
    _setup(game)
    game.run(FASTENED)
    game.run('PS.works = false a, pc, root = fastened(-542) pose(-542, 3, true)')
    assert game.eval('root.parent') is None
    assert game.eval('did("game detach")') is True and game.eval('did("unreal detach")') is True


def test_a_loose_copy_another_player_lifts_asks_the_game_for_nothing(game):
    _setup(game)
    game.run(FASTENED)
    game.run('a, pc, root = fastened(-543) root.parent = nil pose(-543, 3, true)')
    assert game.eval('did("game detach")') is False and game.eval('did("unreal detach")') is False
    assert game.eval('rem(-543) ~= nil') is True


def test_the_kept_record_of_a_piece_taken_off_is_written_anew(game):
    """User 2026-12-19, 23:34: after save and restart a filled human pod stood
    on the boat. A guest had carried it from a pallet on the boat to the
    rocket; the record the game keeps of it still named the pallet as its
    parent ten minutes and one save later (read in the host's game)."""
    _setup(game)
    game.run(FASTENED)
    game.run('a, pc, root = fastened(-544) pose(-544, 3, true)')
    assert game.eval('did("record anew")') is True and game.eval('WROTE == a') is True
    # After the detach: the record is of the piece as it is then.
    assert game.eval('(function() for i, o in ipairs(ops) do if o == "game detach" then return i end end end)()') \
        < game.eval('(function() for i, o in ipairs(ops) do if o == "record anew" then return i end end end)()')


def test_it_is_written_anew_too_where_only_unreals_detach_took_it_off(game):
    _setup(game)
    game.run(FASTENED)
    game.run('PS.works = false a, pc, root = fastened(-545) pose(-545, 3, true)')
    assert game.eval('did("unreal detach")') is True and game.eval('did("record anew")') is True


def test_a_loose_piece_lifted_has_no_record_written(game):
    _setup(game)
    game.run(FASTENED)
    game.run('a, pc, root = fastened(-546) root.parent = nil pose(-546, 3, true)')
    assert game.eval('did("record anew")') is False
