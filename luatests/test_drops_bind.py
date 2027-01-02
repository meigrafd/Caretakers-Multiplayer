"""drops.lua (audit #57), beyond the queue: the copy of another player's drop
is tied to that drop when it begins play inside the spawn call (spawning /
bound) and linked to the dropper's id; a drop of this player's own at the
same spot, of the same item, is not taken for the copy and goes out as an
own drop; a copy that begins play later is found by item and place; and a
copy whose drop has gone meanwhile is neither linked nor sent.

Every test also fails on a caught "drop error" line: a missing fake shows
only there."""
import pytest
from conftest import table

SETUP = '''
clock = 100
logs, sent, aliases = {}, {}, {}
objects = {}
StaticFindObject = function(path) return objects[path] end
LoadAsset = function() end
beginHook = nil
RegisterBeginPlayPostHook = function(fn) beginHook = fn end
RegisterHook = function() end
FName = function(s) return s end
Rot = function(p, y, r) return { Pitch = p, Yaw = y, Roll = r } end
RotP = function(r) return r.Pitch end
local function obj(t) t = t or {} function t:IsValid() return true end return t end
function item(path)
    local o = obj({ path = path })
    function o:GetFullName() return "VoyageItem " .. self.path end
    function o:GetFName() return { ToString = function() return self.path:match("([^.]+)$") end } end
    return o
end
IRON = "/Game/Items/DA_Iron.DA_Iron"
objects[IRON] = item(IRON)
DYN = obj({ name = "dyn" })
objects["/Script/Voyage.VoyageDynamicMeshActor"] = DYN
PERSIST = obj({ name = "persist" })
objects["/Script/Voyage.VoyagePersistentActorComponent"] = PERSIST
INV = obj({ name = "inv" })
objects["/Script/Voyage.VoyageBaseInventoryComponent"] = INV
local cls = obj({ GetAddress = function() return 42 end,
    GetFName = function() return { ToString = function() return "BP_DynamicMeshActor_C" end } end })
nextId = 500
-- A loose item actor as the game makes it (a dropped stack or a copy).
function looseItem(name, path, x)
    nextId = nextId + 1
    local a = obj({ name = name, at = { X = x, Y = 0, Z = 0 }, id = tostring(nextId), physics = true })
    a.CurrentVisualizeItem = objects[path]
    function a:GetFullName() return "BP_DynamicMeshActor_C /Game/L.L:PersistentLevel." .. self.name end
    local addr = nextId
    function a:GetAddress() return addr end
    function a:GetClass() return cls end
    function a:IsA(c) return c == DYN end
    function a:K2_GetActorLocation() return { X = self.at.X, Y = self.at.Y, Z = self.at.Z } end
    function a:K2_GetActorRotation() return { Pitch = 0, Yaw = 0, Roll = 0 } end
    function a:K2_SetActorLocationAndRotation(l) self.at = { X = l.X, Y = l.Y, Z = l.Z } self.placed = true end
    function a:GetComponentByClass(c)
        -- 0: no save id yet (it is set a moment after BeginPlay).
        if c == PERSIST then return obj({ PersistentUniqueId = tonumber(a.id) or 0 }) end
        if c == INV then return obj({ GetNumItems = function() return 1 end }) end
    end
    a.RootComponent = obj({ SetSimulatePhysics = function(_, on) a.physics = on end,
        K2_GetComponentLocation = function() return a.at end })
    objects["/Game/L.L:PersistentLevel." .. name] = a
    return a
end
function begin(a) beginHook({ get = function() return a end }) end
-- The game's spawn: the copy begins play inside the call (or later, LATE).
copies, LATE = {}, false
utils = obj()
function utils:SpawnActorsForItems(world, transform, items)
    for it in pairs(items) do
        local a = looseItem("Copy" .. (#copies + 1), it.path, transform.Translation.X)
        copies[#copies + 1] = a
        if not LATE then begin(a) end
    end
end
objects["/Script/Voyage.Default__VoyageInventoryUtils"] = utils
pawn = obj({ K2_GetActorLocation = function() return { X = 0, Y = 0, Z = 0 } end })
props = { claimedPaths = {}, sentDrops = {} }
function props.alias(theirs, ours) aliases[#aliases + 1] = theirs .. "=" .. ours end
function props.wire(id) return "1:" .. id end
for _, k in ipairs({ "claimed", "noteBegin", "registerOwn", "markOwn", "suppressGone", "sendProp", "watch", "canBeCarried" }) do
    props[k] = function() end
end
function props.onBoat() return false end
function props.taken() return false end
function props.ownsPhysicsAt() return false end
function props.deckBoat() return nil end
function props.flies() return false end
function props.goneSince() return nil end
net = { send = function(...) sent[#sent + 1] = table.concat({ ... }, "|") end }
drops = require("drops")
PLAYER = pawn
drops.init(net, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end,
    function() return { Pawn = pawn, GetWorld = function() return {} end } end, function() return clock end, props)
function tick() clock = clock + 0.05 drops.tick() end
function drop(id, x, from)
    drops.handle({ "drop", "1", id, IRON, tostring(x), "0", "0", "0", "0", "0", "1", "", "", "", "", "", "", "", "",
        from = from or 3 })
end
function drops_sent()
    local out = {}
    for _, s in ipairs(sent) do if s:sub(1, 5) == "drop|" then out[#out + 1] = s:match("^drop|([^|]+)") end end
    return out
end
tick()      -- armed, the world counts as loaded
'''


def _errors(game):
    return [l for l in table(game.eval('logs')) if "error" in l]


def test_the_copy_is_tied_to_its_drop_and_linked_to_the_droppers_id(game):
    game.run(SETUP)
    game.run('drop("3:77", 100) tick() tick()')
    assert game.eval('#copies') == 1
    assert table(game.eval('aliases')) == ["3:77=501"]
    assert game.eval('props.claimedPaths["/Game/L.L:PersistentLevel.Copy1"]') is True
    assert game.eval('copies[1].placed') is True
    assert table(game.eval('drops_sent()')) == []
    assert _errors(game) == []


def test_an_own_drop_of_the_same_item_at_the_spot_is_sent_not_taken_for_the_copy(game):
    # The own drop began play first and waits for its save id; the copy is
    # made in the same tick. Examined first, the own drop must not take the
    # copy's place (it did, by item and place, before the copy was tied).
    game.run(SETUP)
    game.run('own = looseItem("Mine", IRON, 120) own.id = nil begin(own)')
    game.run('drop("3:77", 100) tick() tick()')
    assert table(game.eval('aliases')) == ["3:77=502"]
    game.run('own.id = "900" tick()')
    assert table(game.eval('drops_sent()')) == ["1:900"]
    assert not game.eval('props.claimedPaths["/Game/L.L:PersistentLevel.Mine"]')
    assert _errors(game) == []


def test_a_copy_that_begins_play_later_is_found_by_item_and_place(game):
    game.run(SETUP)
    game.run('LATE = true drop("3:77", 100) tick()')
    game.run('begin(copies[1]) tick() tick()')
    assert table(game.eval('aliases')) == ["3:77=501"]
    assert table(game.eval('drops_sent()')) == []
    assert _errors(game) == []


def test_two_drops_of_one_item_at_one_spot_each_get_their_own_copy(game):
    game.run(SETUP)
    game.run('drop("3:77", 100) drop("5:12", 110, 5) tick() tick()')
    assert sorted(table(game.eval('aliases'))) == ["3:77=501", "5:12=502"] or \
        sorted(table(game.eval('aliases'))) == ["3:77=502", "5:12=501"]
    got = {a.split("=")[0]: a.split("=")[1] for a in table(game.eval('aliases'))}
    # Each copy is linked to the drop it was spawned for (its place).
    for peer, copy in got.items():
        x = game.eval(f'objects["/Game/L.L:PersistentLevel.Copy{int(copy) - 500}"].at.X')
        assert x == (100 if peer == "3:77" else 110)
    assert _errors(game) == []


def test_a_copy_whose_drop_timed_out_is_neither_linked_nor_sent(game):
    game.run(SETUP)
    game.run('LATE = true drop("3:77", 100) tick()')
    game.run('clock = clock + 6 tick()')              # given up (PENDING_TIMEOUT)
    assert any("never arrived" in l for l in table(game.eval('logs')))
    game.run('begin(copies[1]) tick() tick()')
    assert table(game.eval('aliases')) == []
    # Now an unknown item at the spot: the dropper's id is gone, it goes out
    # as this game's own (it is near this player).
    assert table(game.eval('drops_sent()')) == ["1:501"]


def test_a_tied_copy_without_its_save_id_yet_waits_for_it(game):
    # The copy's save id comes a moment after BeginPlay: claimed without it,
    # the copy was never linked and went out again as this game's own drop.
    game.run(SETUP)
    game.run('drop("3:77", 100) tick()')
    assert game.eval('#copies') == 1
    game.run('copies[1].id = nil tick() tick()')
    assert table(game.eval('aliases')) == []
    game.run('copies[1].id = "501" tick()')
    assert table(game.eval('aliases')) == ["3:77=501"]
    game.run('clock = clock + 10 tick()')
    assert table(game.eval('drops_sent()')) == []
    assert _errors(game) == []


def test_a_late_copy_without_its_save_id_yet_waits_for_it(game):
    game.run(SETUP)
    game.run('LATE = true drop("3:77", 100) tick()')
    game.run('copies[1].id = nil begin(copies[1]) tick() tick()')
    assert table(game.eval('aliases')) == []
    game.run('copies[1].id = "501" tick()')
    assert table(game.eval('aliases')) == ["3:77=501"]
    game.run('clock = clock + 10 tick()')
    assert table(game.eval('drops_sent()')) == []
    assert _errors(game) == []


# drops.replaceFrozen (props.lua's land sweep, 2026-12-08): a piece loaded
# frozen from the save is removed and spawned anew at its place with physics.

def test_a_frozen_piece_is_removed_and_spawned_anew(game):
    game.run(SETUP)
    game.run('''ghost = looseItem("Ghost", IRON, 700) ghost.physics = false
        local g = ghost.GetComponentByClass
        function ghost:GetComponentByClass(c)
            if c == INV then return { IsValid = function() return true end, GetNumItems = function() return 1 end,
                IsSlotOccupied = function() return false end } end
            return g(self, c)
        end
        function ghost:K2_DestroyActor() self.destroyed = true end''')
    assert game.eval('drops.replaceFrozen(ghost)') is True
    assert game.eval('ghost.destroyed') is True
    assert game.eval('#copies') == 1
    assert game.eval('copies[1].at.X') == 700


def test_a_stack_is_left(game):
    game.run(SETUP)
    game.run('''stack = looseItem("Stack", IRON, 700)
        local g = stack.GetComponentByClass
        function stack:GetComponentByClass(c)
            if c == INV then return { IsValid = function() return true end, GetNumItems = function() return 5 end } end
            return g(self, c)
        end
        function stack:K2_DestroyActor() self.destroyed = true end''')
    assert game.eval('drops.replaceFrozen(stack)') is False
    assert game.eval('stack.destroyed') is None
    assert game.eval('#copies') == 0


BOAT = '''
    calls = {}
    local function obj(t) t = t or {} function t:IsValid() return true end return t end
    BOAT = obj({ GetFullName = function() return "BP_Boat_C /Game/L.L:PersistentLevel.Boat" end, GetTransform = function() return {} end,
        GetVelocity = function() return { X = SPEED or 0, Y = 0, Z = 0 } end })
    package.loaded.boat = { find = function(key) if key == "B1" then return BOAT end end }
    objects["/Script/Engine.Default__KismetMathLibrary"] = obj({
        TransformLocation = function(_, _, rel) return { X = rel.X, Y = rel.Y, Z = rel.Z } end })
    -- Like the engine: what a piece does is its own setting and the actor's.
    local make = looseItem
    function looseItem(...)
        local a = make(...)
        a.coll, a.actorColl = 3, true
        function a:SetActorEnableCollision(on) self.actorColl = on calls[#calls + 1] = "collision " .. tostring(on) end
        function a.RootComponent:GetCollisionEnabled() return a.actorColl and a.coll or 0 end
        function a.RootComponent:IsValid() return true end
        a.RootComponent.actor = a
        return a
    end
    function props.holdOnBoat(comp, b) calls[#calls + 1] = "hold" comp.actor.coll = 1 return b == BOAT end
    function props.fastenOnBoat(comp, b) calls[#calls + 1] = "fasten" comp.actor.coll = 1 return true end
    function props.unfasten(comp) calls[#calls + 1] = "unfasten" comp.actor.coll = 3 end
    function props.onBoat() return true end
    function props.ownsPhysicsAt() return true end
    function props.ownsBoat() return props.ownsPhysicsAt() end
    function props.watch(id, root) calls[#calls + 1] = "watch physics " .. tostring(copies[1].physics) end
    function give(mode)
        drops.handle({ "drop", "1", "3:77", IRON, "100", "0", "0", "0", "0", "0", "1", mode, "B1",
            "100", "0", "0", "", "", "", from = 3 })
    end
    -- The game sets the piece up after BeginPlay, its collision with it.
    local spawn = utils.SpawnActorsForItems
    function utils:SpawnActorsForItems(...)
        spawn(self, ...)
        if RESET then copies[#copies].coll = 3 end
    end
'''


def test_a_drop_copy_spawned_on_a_boat_is_held_to_it_until_placed(game):
    """Spawned without physics and not fastened, the copy of the guest's
    recycler output was a fixed block in the world, and the moving boat
    stopped dead against it (user 2026-12-12/13). It is held to the boat from
    the spawn and let go before it gets physics."""
    game.run(SETUP)
    game.run(BOAT + 'give("a") tick() tick()')
    assert game.eval('#copies') == 1
    assert table(game.eval('calls')) == ["hold", "collision false", "collision true", "unfasten", "watch physics true"]
    assert game.eval('copies[1].coll') == 3 and game.eval('copies[1].actorColl') is True
    assert _errors(game) == []


def test_a_copy_the_game_gave_collision_after_begin_play_is_held_again(game):
    """An anchored boat was thrown over as a copy came out over an earlier
    piece in the outlet (user 2026-12-15)."""
    game.run(SETUP)
    game.run(BOAT + 'RESET = true give("m") tick()')
    # Between the spawn and the claim nothing of it can touch the hull.
    assert game.eval('copies[1].coll') == 1 and game.eval('copies[1].actorColl') is False
    game.run('copies[1].id = nil tick() tick()')      # the claim waits for the save id
    assert game.eval('copies[1].actorColl') is False
    game.run('copies[1].coll = 3 SPEED = 100 copies[1].id = "501" tick()')
    assert table(game.eval('calls')) == ["hold", "hold", "collision false", "collision true", "hold", "fasten"]
    assert game.eval('copies[1].coll') == 1 and game.eval('copies[1].actorColl') is True
    assert _errors(game) == []


@pytest.mark.parametrize("mode", ["f", ""])
def test_what_a_guest_dropped_falls_where_the_boat_is_moved_and_waits_elsewhere(game, mode):
    """Welded where it appeared, a stack hung in the air, one inside the other (user 2027-01-01)."""
    game.run(SETUP)
    game.run(BOAT + """
        SPEED = 900
        local made = looseItem
        function looseItem(...)
            local a = made(...)
            function a.RootComponent:SetPhysicsLinearVelocity(v) SPEED_GIVEN = v.X end
            function a.RootComponent:WakeAllRigidBodies() end
            function a.RootComponent:GetOwner() return a end
            return a
        end
        objects["/Game/L.L:PersistentLevel.Boat"] = BOAT
        function props.grabbedOwnerAddr() end
        function props.weldOnBoat() calls[#calls + 1] = "weld" end
        give("%s") for _ = 1, 20 do tick() end
    """ % mode)
    assert _errors(game) == []
    calls = table(game.eval('calls'))
    assert "weld" not in calls and "fasten" not in calls and calls[-2:] == ["unfasten", "watch physics true"]
    assert game.eval("SPEED_GIVEN") == 900
    assert _errors(game) == []


def test_dropped_at_the_rail_it_falls_too(game):
    game.run(SETUP)
    game.run(BOAT + """
        function props.onBoat() return false end
        function props.grabbedOwnerAddr() end
        local made = looseItem
        function looseItem(...)
            local a = made(...)
            function a.RootComponent:SetPhysicsLinearVelocity() end
            function a.RootComponent:WakeAllRigidBodies() end
            function a.RootComponent:GetOwner() return a end
            return a
        end
        give("f") for _ = 1, 5 do tick() end
    """)
    assert _errors(game) == []
    assert table(game.eval('calls'))[-1] == "watch physics true"


def test_in_a_third_game_it_waits_for_the_one_that_moves_the_boat(game):
    game.run(SETUP)
    game.run(BOAT + """
        function props.ownsPhysicsAt() return false end
        function props.weldOnBoat() calls[#calls + 1] = "weld" end
        give("f") for _ = 1, 20 do tick() end
    """)
    assert "weld" not in table(game.eval('calls')) and game.eval("copies[1].physics") is not True
    assert _errors(game) == []


def test_a_hold_that_failed_at_begin_play_is_made_after_the_spawn(game):
    game.run(SETUP)
    game.run(BOAT + '''
        local hold, n = props.holdOnBoat, 0
        function props.holdOnBoat(...) n = n + 1 if n == 1 then error("no hull yet") end return hold(...) end
        give("m") tick()''')
    assert table(game.eval('calls')) == ["hold", "collision false"]
    assert _errors(game) == []


@pytest.mark.parametrize("mode, floats", [("w", True), ("", False)])
def test_what_the_world_made_is_born_with_physics_or_it_never_floats(game, mode, floats):
    """Each copy of a sea mine sank and was gone in 7 s. A player's drop has none until it is claimed."""
    game.run(SETUP)
    game.run('''local spawn = utils.SpawnActorsForItems
        function utils:SpawnActorsForItems(w, t, items, o) BORN = o.bSimulatePhysics return spawn(self, w, t, items) end''')
    game.run(f'drops.handle({{ "drop", "1", "3:77", IRON, "100", "0", "0", "0", "0", "0", "1", "{mode}", "", "", "", "", "", "", "", from = 3 }}) tick() tick()')
    assert game.eval("BORN") is floats
    if floats:
        assert game.eval("copies[1].physics") is True and game.eval("copies[1].bSimulatePhysics") is False    # still the game's to break
    assert _errors(game) == []
