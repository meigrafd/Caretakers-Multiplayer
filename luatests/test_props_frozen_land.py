"""props.lua: drops and copies the mod froze while it waited for the other
game were saved that way; after loading, a robot and a bag lay frozen and
neither player could lift them (user 2026-12-08). A piece the game spawned
while playing, frozen and unfastened at one place near a player for
LAND_SECONDS, gets physics back; the level's own props are left alone."""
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
    function a:GetFullName() return "BP " .. name end
    ACTORS[#ACTORS + 1] = a
    return a
end
function run(seconds)
    for _ = 1, seconds do clock = clock + 1 props.tick() props.tick() end
end
'''


def test_a_spawned_piece_frozen_near_a_player_gets_physics_after_a_while(game):
    game.run(FROZEN)
    game.run('bag = frozen("Bag", 300, { "PersistentRuntime", "PersistentRuntimeSpawned", "Restored" })')
    game.run('run(20)')
    assert game.eval('bag.RootComponent.phys') is False         # the mod may still wait for the other game
    game.run('run(30)')
    assert game.eval('bag.RootComponent.phys') is True
    assert any("frusna bitar på land: 1" in l for l in table(game.eval('logs')))


def test_level_props_far_pieces_and_moving_ones_stay(game):
    game.run(FROZEN)
    game.run('''lvl = frozen("Shelf", 300, { "NotPersistent" }, "BP_DynamicMeshActor_C")
        far = frozen("Far", 900000, { "PersistentRuntimeSpawned" })
        mov = frozen("Moving", 300, { "PersistentRuntimeSpawned" })
        local x = 300
        function mov:K2_GetActorLocation() x = x + 50 return { X = x, Y = 0, Z = 0 } end''')
    game.run('run(60)')
    assert game.eval('lvl.RootComponent.phys') is False
    assert game.eval('far.RootComponent.phys') is False
    assert game.eval('mov.RootComponent.phys') is False
