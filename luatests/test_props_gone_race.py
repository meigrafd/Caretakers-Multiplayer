"""props.lua: two players take the same piece within the network delay
(audit #41). Each game removed its copy, put the item into its inventory and
sent gone; each other gone found nothing, and the item existed twice. Now
each game notes its own removal at EndPlay, and when another's gone crosses
it the lower slot keeps the item, the other takes back what its inventory
gained since. A piece in the hand yields to one taken into an inventory
(cables excepted: power.lua keeps them in the hand)."""

SETUP = '''
clock = 100
logs = {}
FName = function(s) return s end
RotP = function(r) return r.Pitch end
Rot = function(p, y, r) return { Pitch = p, Yaw = y, Roll = r } end
package.loaded.boat = { list = function() return {} end, find = function() return nil end }
CLASSES = {
    ["/Script/Voyage.VoyagePersistentActorComponent"] = "persist",
    ["/Script/Voyage.VoyageBaseInventoryComponent"] = "inv",
    ["/Script/Voyage.ModulesConnectCable"] = "cable",
    ["/Script/Voyage.PhysicsGrabComponent"] = "grab",
}
StaticFindObject = function(path)
    local c = CLASSES[path]
    if c then return { IsValid = function() return true end, name = c } end
    return nil
end
item = { IsValid = function() return true end, name = "Scrap" }
-- The player's inventory: what the pickup put in, what was taken back.
PINV = { n = 0, removed = {} }
function PINV:GetNumItems(it) return self.n end
function PINV:RemoveItem(it, k, slot, flag) self.removed[#self.removed + 1] = k self.n = self.n - k return k end
holding, grabbing, released = nil, false, 0
local grab = { IsValid = function() return true end }
grab.GrabbedComponent = { Get = function() return holding end }
grab.StowedComponent = { Get = function() return nil end }
function grab:IsGrabbing() return holding ~= nil end
function grab:GrabRelease() released = released + 1 holding = nil end
pawn = { IsValid = function() return true end, GetAddress = function() return 1 end,
    K2_GetActorLocation = function() return { X = 0, Y = 0, Z = 0 } end }
function pawn:GetComponentByClass(c) if c and c.name == "grab" then return grab end end
PC = { Pawn = pawn, GetInventoryComponent = function(_, t) if t == 1 then return PINV end end }
destroyed = {}
-- A loose piece with a save id, its stack in its own inventory.
function piece(id, count, cable)
    local a = { id = id }
    local pc = { PersistentUniqueId = id }
    function pc:IsValid() return true end
    function pc:GetOwner() return a end
    function pc:GetAddress() return 1000 - id end
    local own = { IsValid = function() return true end, GetNumItems = function() return count end }
    local root = { IsValid = function() return true end }
    function root:GetOwner() return a end
    function root:GetAddress() return 2000 - id end
    function root:GetFullName() return "StaticMeshComponent /Game/L.L:Piece" .. id .. ".Mesh" end
    a.RootComponent = root
    a.CurrentVisualizeItem = item
    function a:IsValid() return true end
    function a:GetAddress() return 3000 - id end
    function a:GetFName() return { ToString = function() return "Piece" .. id end } end
    function a:GetFullName() return "BP_DynamicMeshActor_C /Game/L.L:Piece" .. id end
    function a:GetClass() return { GetFName = function() return { ToString = function() return "BP_DynamicMeshActor_C" end } end } end
    function a:K2_GetActorLocation() return { X = 0, Y = 0, Z = 0 } end
    function a:IsA(c) return cable == true and c.name == "cable" end
    function a:GetComponentByClass(c)
        if c.name == "persist" then return pc end
        if c.name == "inv" then return own end
    end
    function a:K2_DestroyActor() destroyed[#destroyed + 1] = id end
    function a:SetActorEnableCollision() end
    return a, pc, root
end
COMPS = {}
FindObjects = function(_, cls)
    if cls == "VoyagePersistentActorComponent" then return COMPS end
    return {}
end
local hook
RegisterEndPlayPreHook = function(fn) hook = fn end
RegisterHook = function() end
sent = {}
local function keep(kind, ...) sent[#sent + 1] = kind .. "|" .. table.concat({ ... }, "|") end
NET = { send = keep, sendSure = keep, sendTo = function() end, me = 2, HOST = 1 }
props = require("props")
props.init(NET, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end,
    function() return PC end, function() return clock end)
props.arm()
-- This game takes the piece into its inventory: EndPlay as the game ends it,
-- then the item arrives in the player's inventory.
function pickUp(a, count)
    hook({ get = function() return a end }, { get = function() return 0 end })
    PINV.n = PINV.n + count
end
-- The world unloads it (EEndPlayReason 3): not destroyed.
function unload(a) hook({ get = function() return a end }, { get = function() return 3 end }) end
function tick() clock = clock + 0.05 pcall(props.tick) end
function goneFrom(id, slot) props.handle({ "gone", "1", tostring(id), from = slot }) end
'''


def _removed(game):
    return [game.eval("PINV.removed[%d]" % i) for i in range(1, game.eval("#PINV.removed") + 1)]


def test_a_crossing_gone_from_a_lower_slot_takes_the_item_back(game):
    game.run(SETUP)
    game.run("a = piece(-500, 3) pickUp(a, 3) tick()")
    assert any(l.startswith("gone|-500") for l in game.eval("sent").values())
    game.run("goneFrom(-500, 1)")
    assert _removed(game) == [3]


def test_a_copy_the_game_threw_out_itself_is_not_sent_as_gone(game):
    # placed.lua knows it (thrownOut): the thing is still there in its placer's
    # game, and the gone went out under the placer's name for it.
    game.run(SETUP)
    game.run('props.thrownOut = function(id) return id == "-500" end')
    game.run("a = piece(-500, 3) b = piece(-501, 3) pickUp(a, 0) pickUp(b, 0) tick()")
    gone = [l for l in game.eval("sent").values() if l.startswith("gone|")]
    assert gone == ["gone|-501"]


def test_a_crossing_gone_from_a_higher_slot_keeps_the_item(game):
    game.run(SETUP)
    game.run("a = piece(-500, 3) pickUp(a, 3) tick() goneFrom(-500, 3)")
    assert _removed(game) == []


def test_a_gone_after_the_window_is_no_race(game):
    game.run(SETUP)
    game.run("a = piece(-500, 3) pickUp(a, 3) tick() clock = clock + 10 goneFrom(-500, 1)")
    assert _removed(game) == []


def test_cables_are_not_taken_back(game):
    game.run(SETUP)
    game.run("a = piece(-500, 1, true) pickUp(a, 1) tick() goneFrom(-500, 1)")
    assert _removed(game) == []


def test_a_gone_before_the_own_flush_still_counts(game):
    game.run(SETUP)
    game.run("a = piece(-500, 2) pickUp(a, 2) goneFrom(-500, 1)")
    assert _removed(game) == [2]


def test_nothing_is_taken_back_without_inventory_growth(game):
    game.run(SETUP)
    # Destroyed some other way (the inventory did not grow): nothing to take back.
    game.run("a = piece(-500, 2) pickUp(a, 0) tick() goneFrom(-500, 1)")
    assert _removed(game) == []


def test_only_what_the_inventory_gained_is_taken_back(game):
    game.run(SETUP)
    game.run("PINV.n = 10 a = piece(-500, 5) pickUp(a, 2) tick() goneFrom(-500, 1)")
    assert _removed(game) == [2]


def test_a_piece_in_the_hand_yields_to_one_taken_into_an_inventory(game):
    game.run(SETUP)
    game.run('''
        a, pc, root = piece(-600, 1)
        COMPS = { pc }
        props.indexStep()
        holding = root
        tick() tick()
        goneFrom(-600, 3)
    ''')
    assert game.eval("released") == 1
    assert game.eval("#destroyed") == 0           # a tick later, not in the release
    game.run("tick()")
    assert game.eval("destroyed[1]") == -600
    assert not any(l.startswith("letgo|") for l in game.eval("sent").values())


def test_a_cable_in_the_hand_is_kept_as_before(game):
    game.run(SETUP)
    game.run('''
        a, pc, root = piece(-601, 1, true)
        COMPS = { pc }
        props.indexStep()
        props.heldGoneHook = function(actor) return true end
        holding = root
        tick() tick()
        goneFrom(-601, 3)
        tick()
    ''')
    assert game.eval("released") == 0 and game.eval("#destroyed") == 0


def test_a_failing_held_hook_keeps_the_piece_as_before(game):
    game.run(SETUP)
    game.run('''
        a, pc, root = piece(-602, 1)
        COMPS = { pc }
        props.indexStep()
        props.heldGoneHook = function(actor) error("boom") end
        holding = root
        tick() tick()
        goneFrom(-602, 3)
        tick()
    ''')
    assert game.eval("released") == 0 and game.eval("#destroyed") == 0


def _gone(game):
    return [l for l in game.eval("sent").values() if l.startswith("gone|")]


def test_the_end_of_a_creature_another_game_runs_is_not_sent_as_gone(game):
    # npc.lua knows it (endNotTold): a guest's own hidden arch angel, removed
    # there, took the wreck away in the host's game (report 20261221-221004).
    game.run(SETUP)
    game.run('require("log").debugOn = true')
    game.run('package.loaded.npc = { endNotTold = function(a) if a.id == -500 then return "hidden here" end end }')
    game.run("a = piece(-500, 0) b = piece(-501, 0) pickUp(a, 0) pickUp(b, 0) tick()")
    assert _gone(game) == ["gone|-501"]
    game.run('package.loaded.npc = nil')


def test_a_creature_this_game_runs_and_a_failing_question_are_sent(game):
    game.run(SETUP)
    game.run('package.loaded.npc = { endNotTold = function(a) if a.id == -500 then error("gone") end return nil end }')
    game.run("a = piece(-500, 0) b = piece(-501, 0) pickUp(a, 0) pickUp(b, 0) tick()")
    assert sorted(_gone(game)) == ["gone|-500", "gone|-501"]
    game.run('package.loaded.npc = nil')
