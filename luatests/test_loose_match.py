"""Loose loot the games do not share (user 2026-12-08): pieces the game lays
about as an area loads have no save id, or one each game gave at its own save.
Carried by one player they were seen by nobody, a grab made a second piece
beside the others' own, and a piece picked up or recycled by one stayed with
the others. Such pieces are now matched by item and place:

- a grabbed piece goes out as an "a" drop; a game without that id takes its own
  unshared piece of the item at the place (drops.linkLoose) instead of a copy,
  and a game that knows the id does nothing;
- the host's new world loot ("w") takes the guest's own piece at the place too;
- a gone for an id the others may not know carries item and place, and the
  receiver removes its own piece there, without sending that removal back."""
from conftest import table
from test_drops_bind import SETUP as DROPS_SETUP, _errors
from test_props_adopt import SETUP as PROPS_SETUP

DROPS = DROPS_SETUP + '''
FindObjects = function(_, cls)
    local out = {}
    if cls ~= "VoyageDynamicMeshActor" then return out end
    for _, o in pairs(objects) do if o.CurrentVisualizeItem then out[#out + 1] = o end end
    return out
end
WIRED, KNOWN, HELD = {}, {}, nil
function props.wire(id) return WIRED[id] or id end
function props.findByIdNow(id) return KNOWN[id] end
function props.giveId(a) a.id = "777" return "777" end
function props.grabbedOwnerAddr() return HELD end
ROPE = "/Game/Items/DA_Rope.DA_Rope"
objects[ROPE] = item(ROPE)
function dropm(id, x, mode, path)
    drops.LOOSE.at = -100       -- the test clock stands still: a fresh list each time
    drops.handle({ "drop", "1", id, path or IRON, tostring(x), "0", "0", "0", "0", "0", "1", mode, "", "", "", "", "", "", "",
        from = 3 })
end
'''


def _drops(game):
    game.run(DROPS)


def test_a_grab_over_there_takes_the_own_piece_at_the_place(game):
    _drops(game)
    game.run('mine = looseItem("Mine", IRON, 150) dropm("g3x1_-9223354000000000001", 100, "a") tick() tick()')
    assert game.eval('#copies') == 0
    assert table(game.eval('aliases')) == ["g3x1_-9223354000000000001=" + game.eval('mine.id')]
    assert game.eval('props.claimedPaths["/Game/L.L:PersistentLevel.Mine"]') is True
    assert game.eval('mine.placed') is True                 # put where the carrier's is
    assert _errors(game) == []


def test_an_own_piece_without_an_id_gets_one_and_is_taken(game):
    _drops(game)
    game.run('mine = looseItem("Mine", IRON, 150) mine.id = nil dropm("g3x1_-5", 100, "a") tick() tick()')
    assert game.eval('#copies') == 0
    assert table(game.eval('aliases')) == ["g3x1_-5=777"]


def test_no_own_piece_near_or_another_item_makes_a_copy(game):
    _drops(game)
    game.run('far = looseItem("Far", IRON, 800) rope = looseItem("Rope", ROPE, 110)')
    game.run('dropm("g3x1_-5", 100, "a") tick() tick()')
    assert game.eval('#copies') == 1
    assert not game.eval('props.claimedPaths["/Game/L.L:PersistentLevel.Far"]')
    assert not game.eval('props.claimedPaths["/Game/L.L:PersistentLevel.Rope"]')


def test_the_only_own_piece_some_metres_off_is_taken_for_a_lifted_one(game):
    # The same grate, fallen 4.5 m apart in two games (2026-12-15).
    _drops(game)
    game.run('mine = looseItem("Mine", IRON, 550) dropm("g3x1_-5", 100, "a") tick() tick()')
    assert game.eval('#copies') == 0
    assert table(game.eval('aliases')) == ["g3x1_-5=" + game.eval('mine.id')]
    assert _errors(game) == []


def test_two_own_pieces_some_metres_off_are_not_guessed_at(game):
    _drops(game)
    game.run('a = looseItem("A", IRON, 450) b = looseItem("B", IRON, 550) dropm("g3x1_-5", 100, "a") tick() tick()')
    assert game.eval('#copies') == 1
    assert not game.eval('props.claimedPaths["/Game/L.L:PersistentLevel.A"]')
    # Nor kept for later: nothing is to be removed there.
    assert game.eval('#drops.LOOSE.lifted') == 0


def test_the_own_piece_that_comes_after_the_lift_goes(game):
    # Lifted while this player's game had not loaded the area.
    _drops(game)
    game.run('gone = {} function props.removeQuiet(a) gone[#gone + 1] = a objects[a] = nil end')
    game.run('dropm("g3x1_-5", 100, "a") tick() tick()')
    assert game.eval('#copies') == 1 and game.eval('#drops.LOOSE.lifted') == 1
    game.run('props.sentDrops[copies[1].id] = true')         # the copy is known by their id
    game.run('rope = looseItem("Rope", ROPE, 110) away = looseItem("Away", IRON, 500)')
    game.run('drops.LOOSE.at, drops.LOOSE.lookAt = -100, -100 tick()')
    assert game.eval('#gone') == 0
    game.run('mine = looseItem("Mine", IRON, 130)')
    game.run('drops.LOOSE.at, drops.LOOSE.lookAt = -100, -100 tick()')
    assert game.eval('#gone') == 0                           # perhaps just dropped, not sent yet
    game.run("clock = clock + 3.1")
    game.run('drops.LOOSE.at, drops.LOOSE.lookAt = -100, -100 tick()')
    assert game.eval('#gone') == 1 and game.eval('gone[1] == mine') is True
    assert game.eval('#drops.LOOSE.lifted') == 0
    assert _errors(game) == []


def test_a_piece_the_others_know_already_is_never_taken(game):
    # A copy of someone's drop (its wire id is theirs), a drop sent from here,
    # or the piece in the own hand.
    _drops(game)
    game.run('''copy = looseItem("Copy", IRON, 110) WIRED[copy.id] = "h-1"
        sentOne = looseItem("Sent", IRON, 120) props.sentDrops[sentOne.id] = true
        held = looseItem("Held", IRON, 130) function held:GetAddress() return 99 end HELD = 99''')
    game.run('dropm("g3x1_-5", 100, "a") tick() tick()')
    assert game.eval('#copies') == 1
    assert table(game.eval('aliases')) == ["g3x1_-5=" + game.eval('copies[1].id')]


def test_the_nearest_own_piece_is_taken(game):
    _drops(game)
    game.run('a = looseItem("A", IRON, 260) b = looseItem("B", IRON, 140)')
    game.run('dropm("g3x1_-5", 100, "a") tick() tick()')
    assert table(game.eval('aliases')) == ["g3x1_-5=" + game.eval('b.id')]


def test_a_grab_of_a_piece_known_here_needs_nothing(game):
    _drops(game)
    game.run('mine = looseItem("Mine", IRON, 100) KNOWN["-42"] = mine dropm("-42", 100, "a") tick() tick()')
    assert game.eval('#copies') == 0
    assert table(game.eval('aliases')) == []


def test_world_loot_takes_the_own_piece_only_close_by(game):
    _drops(game)
    game.run('near = looseItem("Near", IRON, 160) dropm("h-7", 100, "w") tick() tick()')
    assert game.eval('#copies') == 0
    assert table(game.eval('aliases')) == ["h-7=" + game.eval('near.id')]
    assert game.eval('near.physics') is True                 # world loot lies with physics
    game.run('other = looseItem("Other", ROPE, 260) dropm("h-8", 100, "w", ROPE) tick() tick()')
    assert game.eval('#copies') == 1                         # 160 cm: too far for world loot


def test_the_list_of_pieces_is_read_once_per_pass(game):
    _drops(game)
    game.run('n = 0 local f = FindObjects FindObjects = function(...) n = n + 1 return f(...) end')
    game.run('drops.LOOSE.at = -100 drops.nearLoose(IRON, { X = 0, Y = 0, Z = 0 }, 100) drops.nearLoose(IRON, { X = 0, Y = 0, Z = 0 }, 100)')
    assert game.eval('n') == 1
    game.clock += 0.05
    game.run('drops.nearLoose(IRON, { X = 0, Y = 0, Z = 0 }, 100)')
    assert game.eval('n') == 2


def test_only_places_of_lying_pieces_are_kept_between_passes(game):
    _drops(game)
    game.run('''a = looseItem("A", IRON, 0) reads = 0
        function a:K2_GetActorLocation() reads = reads + 1 return { X = self.at.X, Y = 0, Z = 0 } end
        far = { X = 90000, Y = 0, Z = 0 }
        function look() local n = reads drops.LOOSE.at = -100 drops.nearLoose(IRON, far, 100) return reads - n end''')
    assert [game.eval('look()') for _ in range(4)] == [1, 1, 0, 0]     # lies since the second reading
    game.clock += 6
    assert game.eval('look()') == 1                                    # read again now and then
    # Moving: its place is read in every pass.
    game.run('a.at.X = 50')
    game.clock += 6
    assert game.eval('look()') == 1
    game.run('a.at.X = 400')
    assert game.eval('look()') == 1
    # Found at its new place at once.
    game.run('drops.LOOSE.at = -100 hit = drops.nearLoose(IRON, { X = 400, Y = 0, Z = 0 }, 100)')
    assert game.eval('hit == a') is True


def test_a_plain_drop_never_takes_an_own_piece(game):
    # Dropped from an inventory: a new piece, also beside an own one of the item.
    _drops(game)
    game.run('mine = looseItem("Mine", IRON, 110) dropm("3:77", 100, "") tick() tick()')
    assert game.eval('#copies') == 1
    assert not game.eval('props.claimedPaths["/Game/L.L:PersistentLevel.Mine"]')


def test_an_adopted_grab_goes_out_as_an_a_drop_and_a_bare_id_is_announced(game):
    _drops(game)
    game.run('mine = looseItem("Mine", IRON, 10) props.wire = function(id) return "g9x1_" .. id end drops.adopt(mine)')
    line = [s for s in table(game.eval('sent')) if s.startswith("drop|")][-1]
    assert line.split("|")[10] == "a"
    game.run('sent = {} other = looseItem("Other", IRON, 20) ok = drops.announce(other, "-9223372031000000000")')
    assert game.eval('ok') is True
    f = table(game.eval('sent'))[0].split("|")
    assert f[1] == "-9223372031000000000" and f[2] == IRON_PATH and f[10] == "a"


IRON_PATH = "/Game/Items/DA_Iron.DA_Iron"


# props.lua: gones by item and place.

PROPS = PROPS_SETUP + '''
sentLines = {}
PAWN = { IsValid = function() return true end, K2_GetActorLocation = function() return { X = 0, Y = 0, Z = 0 } end,
    GetComponentByClass = function() return nil end }
props.init({ send = function(...) sentLines[#sentLines + 1] = table.concat({ ... }, "|") end, sendSure = function() end },
    function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end,
    function() return { Pawn = PAWN } end,
    function() return clock end)
RegisterHook = function() end
RegisterEndPlayPreHook = function(fn) endPlay = fn end
props.arm()
DYN = { IsValid = function() return true end }
local real = StaticFindObject
StaticFindObject = function(path)
    if path == "/Script/Voyage.VoyageDynamicMeshActor" then return DYN end
    local o = real(path)
    o.IsValid = function() return true end
    return o
end
IRON = { IsValid = function() return true end, GetFullName = function() return "VoyageItem /Game/Items/DA_Iron.DA_Iron" end }
-- A loose piece of iron at x with save id id (0: none), at its own address.
nextAddr = 5000
function iron(id, x)
    local comp, pc = loot(id)
    local a = pc:GetOwner()
    nextAddr = nextAddr + 8
    local addr = nextAddr
    function pc:GetAddress() return addr end
    function a:GetAddress() return addr + 1 end
    function a:IsA(c) return c == DYN end
    function a:K2_GetActorLocation() return { X = x, Y = 0, Z = 0 } end
    a.CurrentVisualizeItem = IRON
    function a:K2_DestroyActor() self.destroyed = true ends(pc, 0) end
    return a, pc
end
function ends(pc, reason)
    endPlay({ get = function() return pc:GetOwner() end }, { get = function() return reason end })
end
NEAR = nil
package.loaded.drops = { LOOSE = { GONE = 100 },
    nearLoose = function(path, loc, r) if NEAR and path == "/Game/Items/DA_Iron.DA_Iron" then return NEAR, 20, 1 end end }
function gones()
    props.tick()
    local out = {}
    for _, s in ipairs(sentLines) do if s:sub(1, 5) == "gone|" then out[#out + 1] = s end end
    return out
end
'''


def test_a_held_piece_without_an_id_sends_its_item_and_place(game):
    game.run(PROPS)
    game.run('a, pc = iron(0, 120) props.touch(a) ends(pc, 0)')
    assert table(game.eval('gones()')) == ["gone|0|BP_DynamicMeshActor_C|120|0|0|/Game/Items/DA_Iron.DA_Iron"]


def test_the_game_removing_untouched_loot_sends_no_place(game):
    # The guest's game removed id-less loot by itself, many pieces a second,
    # and the host removed its real pieces at those places (2026-12-08).
    game.run(PROPS)
    game.run('a, pc = iron(0, 120) ends(pc, 0)')
    assert table(game.eval('gones()')) == []
    game.run('b, pcb = iron(-9223372031000000003, 50) ends(pcb, 0)')
    out = table(game.eval('gones()'))
    assert out == ["gone|-9223372031000000003"]              # its id only, no place


def test_a_bare_id_goes_with_item_and_place_a_made_one_without(game):
    game.run(PROPS)
    game.run('a, pc = iron(-9223372031000000001, 50) props.touch(a) ends(pc, 0)')
    assert table(game.eval('gones()')) == ["gone|-9223372031000000001|BP_DynamicMeshActor_C|50|0|0|/Game/Items/DA_Iron.DA_Iron"]
    game.run('sentLines = {} b, pcb = iron(-9223372031000000002, 60) props.markOwn("-9223372031000000002") ends(pcb, 0)')
    out = table(game.eval('gones()'))
    assert len(out) == 1 and out[0].count("|") == 1          # the others know it by its tag


def test_a_gone_by_item_and_place_removes_the_own_piece_and_is_not_sent_back(game):
    game.run(PROPS)
    game.run('NEAR = iron(0, 130)')
    game.run('props.handle({ "gone", "1", "0", "BP_DynamicMeshActor_C", "120", "0", "0", "/Game/Items/DA_Iron.DA_Iron", from = 2 })')
    assert game.eval('NEAR.destroyed') is True
    assert table(game.eval('gones()')) == []


def test_an_unknown_bare_id_is_found_by_item_and_place(game):
    game.run(PROPS)
    game.run('NEAR = iron(-9223372032000000000, 130)')
    game.run('props.handle({ "gone", "1", "-9223372031999999999", "BP_DynamicMeshActor_C", "120", "0", "0",'
             ' "/Game/Items/DA_Iron.DA_Iron", from = 2 })')
    assert game.eval('NEAR.destroyed') is True
    assert table(game.eval('gones()')) == []


def test_nothing_at_the_place_removes_nothing(game):
    game.run(PROPS)
    game.run('props.handle({ "gone", "1", "0", "BP_DynamicMeshActor_C", "120", "0", "0", "/Game/Items/DA_Iron.DA_Iron", from = 2 })')
    assert table(game.eval('gones()')) == []
    assert not any("removing" in l for l in table(game.eval('logs')))
