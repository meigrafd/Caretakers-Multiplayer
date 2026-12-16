"""The arms' pose for another player's weapon (user 2026-12-14: the rifle hung
low at the hip, never raised to aim). The sender's gear line carries the hand
weapon's EquipmentAnimationBlueprint class and the pose type its own linked
layer computed (gear.lua); the receiver links that class into the puppet's
mesh (anim.setEquip / equipLayer), hooks its BlueprintUpdateAnimation from the
mod loop (anim.load) and writes PoseType, ADSAmount (eased from the pos
line's "A" flag), Pitch and Yaw into the linked instance; holstered, the
layer is unlinked again."""
from test_peers_frame import _setup

LAYER = "/Game/Weapons/Rifle/ABP_Rifle.ABP_Rifle_C"
BASE = "/Game/Characters/Equipment/ABP_Equipment_Base.ABP_Equipment_Base_C"

# ---------------------------------------------------------------- sender

SENDER = '''
clock = 100
SENT = {}
FName = function(s) return s end
StaticFindObject = function(path) return { IsValid = function() return true end, path = path } end
local function named(kind, path)
    return function() return kind .. " " .. path end
end
LAYER_CLS = { IsValid = function() return true end, GetFullName = named("BlueprintGeneratedClass", "%s") }
INST = { IsValid = function() return true end, PoseType = 1, ADSAmount = 0 }
body = { IsValid = function() return true end, GetAddress = function() return 50 end }
function body:GetSocketTransform() return {} end
function body:GetNumMaterials() return 0 end
-- The mesh's function takes the class only (Engine.hpp USkeletalMeshComponent);
-- UE4SS refuses a second argument, as in play (2026-12-14).
function body:GetLinkedAnimLayerInstanceByClass(c, ...)
    if select("#", ...) > 0 then error("UFunction expected 1 parameters, received 2") end
    asked = (asked or 0) + 1
    if c == LAYER_CLS then return INST end
end
local root = { IsValid = function() return true end }
function root:GetAttachParent() return body end
function root:GetAttachSocketName() return { ToString = function() return SOCKET end } end
SOCKET = "hand_r"
rifle = { IsValid = function() return true end, RootComponent = root, bHidden = false,
    EquipmentAnimationBlueprint = LAYER_CLS }
function rifle:IsA(c) return c.path == "/Script/Voyage.VoyageEquipmentActor" end
function rifle:GetFullName() return "BP_Weapon_Rifle_C /Game/L.L:PersistentLevel.Rifle" end
function rifle:K2_GetComponentsByClass() return {} end
pawn = { IsValid = function() return true end, Mesh = body }
function pawn:K2_GetComponentsByClass() return {} end
function pawn:GetAttachedActors(out) out[1] = rifle end
setEquips = {}
package.loaded.anim = { mesh = function(p) return p.body end,
    setEquip = function(id, path, pose) setEquips[#setEquips + 1] = { id = id, path = path, pose = pose } end }
gear = require("gear")
gear.init({ send = function(...) SENT[#SENT + 1] = { ... } end }, function() end,
    function() return {} end, function() return clock end, function() end)
gear.body = function() return pawn end
function poll() clock = clock + 1.1 gear.tick() end
'''


def _sender(game):
    game.run(SENDER.replace('"%s"', f'"{LAYER}"'))


def test_the_gear_line_carries_the_hand_weapons_layer_and_pose_type(game):
    _sender(game)
    game.run('poll()')
    assert game.eval('#SENT') == 1
    assert game.eval('SENT[1][1]') == 'gear'
    assert game.eval('SENT[1][3]') == LAYER
    assert game.eval('SENT[1][4]') == '1'
    assert game.eval('gear.handLayerInst == INST')


def test_a_holstered_weapon_sends_no_layer_and_a_changed_pose_goes_again(game):
    _sender(game)
    game.run('poll() INST.PoseType = 2 poll()')
    assert game.eval('#SENT') == 2 and game.eval('SENT[2][4]') == '2'
    game.run('SOCKET = "spine_holster" poll()')
    assert game.eval('SENT[3][3]') == '-' and game.eval('SENT[3][4]') == '-'
    assert game.eval('gear.handLayerInst') is None


def test_the_received_layer_goes_to_anim_and_an_older_line_has_none(game):
    _sender(game)
    game.run(f'gear.handle({{ "gear", "1", "-", "{LAYER}", "1", from = 3 }})')
    assert game.eval('setEquips[1].id') == 3 and game.eval('setEquips[1].path') == LAYER
    assert game.eval('setEquips[1].pose') == 1
    game.run('gear.handle({ "gear", "1", "-", from = 3 })')
    assert game.eval('setEquips[2].path') is None and game.eval('setEquips[2].pose') is None


# ---------------------------------------------------------------- receiver

RECEIVER = '''
function cls(name, path, super)
    local c = { name = name, path = path, super = super }
    function c:IsValid() return true end
    function c:GetFName() return { ToString = function() return self.name end } end
    function c:GetFullName() return "BlueprintGeneratedClass " .. self.path end
    function c:GetSuperStruct() return self.super end
    return c
end
BASE_CLS = cls("ABP_Equipment_Base_C", "%BASE%", cls("AnimInstance", "/Script/Engine.AnimInstance", nil))
RIFLE_CLS = cls("ABP_Rifle_C", "%LAYER%", BASE_CLS)
local sfo = StaticFindObject
StaticFindObject = function(path) if path == "%LAYER%" then return RIFLE_CLS end return sfo(path) end
a = makeChar(2) st = anim.newState()
anim.stateOf = function(id) if id == 2 then return st end end
linked, unlinked = {}, {}
layerInst = { addr = 9100, IsValid = function() return true end, GetAddress = function() return 9100 end }
a.Mesh.LinkAnimClassLayers = function(_, c) linked[#linked + 1] = c end
a.Mesh.UnlinkAnimClassLayers = function(_, c) unlinked[#unlinked + 1] = c end
a.Mesh.GetLinkedAnimLayerInstanceByClass = function(_, c, ...)
    if select("#", ...) > 0 then error("UFunction expected 1 parameters, received 2") end
    if c == RIFLE_CLS and #linked > #unlinked then return layerInst end
end
function frame(dt)
    clock = clock + (dt or 1 / 60)
    anim.applyPawn(st, a, nil, 0, false, nil, a.Mesh)
end
function hooked(path)
    for _, h in ipairs(hooks) do if h.path == path then return true end end
    return false
end
'''


def _receiver(game, flags="G"):
    _setup(game)
    game.run(RECEIVER.replace('%BASE%', BASE).replace('%LAYER%', LAYER))
    game.run(f'anim.stamped(st, {{ fwd = 0, right = 0, up = 0, flags = "{flags}", ladder = 0, aimP = -25, aimY = 4 }})')


def test_the_layer_is_loaded_hooked_and_linked_once(game):
    _receiver(game)
    game.run(f'anim.setEquip(2, "{LAYER}", 1)')
    game.run('frame()')                          # not loaded yet: no link in the frame
    assert game.eval('#linked') == 0
    game.run('anim.load()')                      # the mod loop takes it in and hooks it
    assert game.eval(f'hooked("{LAYER}:BlueprintUpdateAnimation")')
    assert game.eval(f'hooked("{BASE}:BlueprintUpdateAnimation")')
    assert not game.eval('hooked("/Script/Engine.AnimInstance:BlueprintUpdateAnimation")')
    for _ in range(5):
        game.run('frame()')
    assert game.eval('#linked') == 1 and game.eval('linked[1] == RIFLE_CLS')


def test_the_hook_writes_pose_type_aim_and_sights_into_the_layer(game):
    _receiver(game, flags="GA")
    game.run(f'anim.setEquip(2, "{LAYER}", 1) anim.load()')
    for _ in range(40):                          # 0.67 s into the sights
        game.run('frame()')
    game.run('runHooks(layerInst) runHooks(a.ai)')
    assert game.eval('layerInst.PoseType') == 1
    assert game.eval('layerInst.Pitch') == -25 and game.eval('layerInst.Yaw') == 4
    assert game.eval('layerInst.ADSAmount') > 0.99
    # The body blueprint is told an item is in the hand while the layer is on.
    assert game.eval('a.ai.bHasActiveSlotActor') is True


def test_out_of_the_sights_eases_back(game):
    _receiver(game, flags="GA")
    game.run(f'anim.setEquip(2, "{LAYER}", 1) anim.load()')
    for _ in range(40):
        game.run('frame()')
    game.run('anim.stamped(st, { fwd = 0, right = 0, up = 0, flags = "G", ladder = 0 })')
    game.run('frame() frame() runHooks(layerInst)')
    mid = game.eval('layerInst.ADSAmount')
    assert 0 < mid < 1
    for _ in range(40):
        game.run('frame()')
    game.run('runHooks(layerInst)')
    assert game.eval('layerInst.ADSAmount') == 0


def test_holstered_the_layer_is_unlinked_and_nothing_written(game):
    _receiver(game)
    game.run(f'anim.setEquip(2, "{LAYER}", 1) anim.load() frame() frame()')
    game.run('anim.setEquip(2, nil, nil) frame()')
    assert game.eval('#unlinked') == 1 and game.eval('unlinked[1] == RIFLE_CLS')
    game.run('layerInst.PoseType = nil runHooks(layerInst) runHooks(a.ai)')
    assert game.eval('layerInst.PoseType') is None
    assert game.eval('a.ai.bHasActiveSlotActor') is None


def test_a_class_that_is_no_equipment_layer_is_not_hooked(game):
    _receiver(game)
    game.run('RIFLE_CLS.super = cls("AnimInstance", "/Script/Engine.AnimInstance", nil)')
    game.run(f'anim.setEquip(2, "{LAYER}", 1) anim.load()')
    assert not game.eval(f'hooked("{LAYER}:BlueprintUpdateAnimation")')
    assert not game.eval('hooked("/Script/Engine.AnimInstance:BlueprintUpdateAnimation")')


def test_a_frame_without_a_layer_asks_the_game_nothing(game):
    _receiver(game)
    game.run('asks = 0 a.Mesh.GetLinkedAnimLayerInstanceByClass = function() asks = asks + 1 end')
    for _ in range(30):
        game.run('frame()')
    assert game.eval('asks') == 0 and game.eval('#linked') == 0


def test_the_sender_flags_aiming_from_its_own_layer(game):
    _setup(game)
    game.run('''
        package.loaded.gear = { weaponInHand = true, handLayerInst = { IsValid = function() return true end, ADSAmount = 0.8 } }
        pawnAi = { IsValid = function() return true end, GroundSpeedForward = 0, GroundSpeedRight = 0,
            GroundSpeedUp = 0, IsAlive = true, CraftWeight = 0, ClimbLadderSpeed = 0 }
        me = { IsValid = function() return true end, GetAddress = function() return 1 end,
            Mesh = { GetAnimInstance = function() return pawnAi end } }
    ''')
    assert game.eval("(select(4, anim.fields(me, 1)))") == "GA"
    game.run('package.loaded.gear.handLayerInst.ADSAmount = 0.1 clock = clock + 2')
    assert game.eval("(select(4, anim.fields(me, 1)))") == "G"
