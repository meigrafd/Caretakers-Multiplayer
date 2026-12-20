"""props.lua: drops and copies the mod froze while it waited for the other
game were saved that way; after loading, a robot lay frozen as an empty shell
that neither player could grab (user 2026-12-08), physics switched on did not
help, spawned anew it worked. The host now replaces a piece loaded from the
save after being spawned while playing, frozen and unfastened at one place
near a player for LAND_SECONDS (drops.replaceFrozen); the level's own props,
pieces spawned in this run and the guest's game are left alone."""
from conftest import table
from test_loose_match import PROPS

FROZEN = PROPS + '''
ACTORS = {}
FindAllOf = function(cls)
    local out = {}
    for _, a in ipairs(ACTORS) do if a.cls == cls then out[#out + 1] = a end end
    return out
end
local nextA = 9000
function frozen(name, x, tags, cls)
    nextA = nextA + 8
    local addr = nextA
    local root = { phys = false }
    function root:IsValid() return true end
    function root:GetAddress() return addr + 1 end
    function root:IsSimulatingPhysics() return self.phys end
    function root:GetAttachParent() return nil end
    function root:SetSimulatePhysics(v) self.phys = v end
    function root:WakeAllRigidBodies() end
    local a = { cls = cls or "BP_DynamicSkeletalMeshActor_C", RootComponent = root, Tags = {} }
    for i, t in ipairs(tags) do a.Tags[i] = { ToString = function() return t end } end
    function a:IsValid() return true end
    function a:GetAddress() return addr end
    function a:K2_GetActorLocation() return { X = x, Y = 0, Z = 0 } end
    function a:GetActorEnableCollision() return true end
    function a:IsActorBeingDestroyed() return self.dying == true end
    function a:GetFullName() return "BP " .. name end
    ACTORS[#ACTORS + 1] = a
    return a
end
replaced = {}
package.loaded.drops = { replaceFrozen = function(a) replaced[#replaced + 1] = a:GetFullName() return true end }
props.isHost = true
function run(seconds)
    for _ = 1, seconds do clock = clock + 1 props.tick() props.tick() end
end
'''


def test_a_restored_piece_frozen_near_a_player_is_replaced_after_a_while(game):
    game.run(FROZEN)
    game.run('bag = frozen("Bag", 300, { "PersistentRuntime", "PersistentRuntimeSpawned", "Restored" })')
    game.run('run(20)')
    assert table(game.eval('replaced')) == []                   # the mod may still wait for the other game
    game.run('run(30)')
    assert table(game.eval('replaced')) == ["BP Bag"]
    assert game.eval('bag.RootComponent.phys') is False         # replaced, not switched on
    assert any("frozen pieces on land: 1 replaced" in l for l in table(game.eval('logs')))


def test_the_guest_and_pieces_spawned_this_run_are_left(game):
    game.run(FROZEN)
    game.run('new = frozen("New", 300, { "PersistentRuntimeSpawned" }) run(60)')
    assert table(game.eval('replaced')) == []
    game.run('props.isHost = false bag = frozen("Bag", 300, { "PersistentRuntimeSpawned", "Restored" }) run(60)')
    assert table(game.eval('replaced')) == []


def test_level_props_far_pieces_and_moving_ones_stay(game):
    game.run(FROZEN)
    game.run('''lvl = frozen("Shelf", 300, { "NotPersistent" }, "BP_DynamicMeshActor_C")
        far = frozen("Far", 900000, { "PersistentRuntimeSpawned", "Restored" })
        mov = frozen("Moving", 300, { "PersistentRuntimeSpawned", "Restored" })
        local x = 300
        function mov:K2_GetActorLocation() x = x + 50 return { X = x, Y = 0, Z = 0 } end''')
    game.run('run(60)')
    assert table(game.eval('replaced')) == []


def test_a_piece_already_removed_is_left(game):
    """Picked up, it is found until the next garbage collection, frozen and
    fastened to nothing (host logs 2026-12-14/15)."""
    game.run(FROZEN)
    game.run('bag = frozen("Bag", 300, { "PersistentRuntimeSpawned", "Restored" }) bag.dying = true run(60)')
    assert table(game.eval('replaced')) == []
    assert game.eval('bag.RootComponent.phys') is False


def test_a_plug_in_one_of_the_games_snap_sockets_is_not_replaced(game):
    """2026-12-19, 01:19:18: a continuity token locked on its pedestal stands
    without physics, fastened to nothing, on purpose; the host replaced it by a
    new one as a frozen piece from the save."""
    game.run(FROZEN)
    game.run('''CLASSES = CLASSES or {}
tok = frozen("Token", 300, { "PersistentRuntimeSpawned", "Restored" })
plugged = true
local sock = { IsValid = function() return true end, IsPlugged = function() return plugged end, IsPlugSocket = function() return true end }
local snap = { IsValid = function() return true end, Sockets = { ForEach = function(_, fn) fn(1, { get = function() return sock end }) end } }
function tok.RootComponent:GetOwner() return tok end
function tok:GetComponentByClass(c) return snap end
run(60)''')
    assert table(game.eval('replaced')) == []
    game.run('plugged = false run(60)')
    assert table(game.eval('replaced')) == ["BP Token"]
