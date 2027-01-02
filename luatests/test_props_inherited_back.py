"""props.lua: a guest plays in a copy of the host's save, whose character is
the host's. A crate the host carried in the game's back slot hung on the
guest's back too (user 2026-12-12: the host's battery). The guest's game lets
it go once per world, hides it as on the host's back, and sends nothing."""

SETUP = '''
clock = 100
logs = {}
FName = function(s) return s end
RotP = function(r) return r.Pitch end
FindObjects = function() return {} end FindAllOf = FindObjects
package.loaded.boat = { list = function() return {} end, find = function() return nil end }
pawn = { IsValid = function() return true end, GetAddress = function() return 1 end, K2_GetActorLocation = function() return { X = 0, Y = 0, Z = 0 } end }
local pc = { PersistentUniqueId = -9223372031210930756 }
function pc:IsValid() return true end
crate = { hidden = false, collision = true }
function crate:IsValid() return true end
function crate:GetComponentByClass() return pc end
function crate:GetFullName() return "BP_DynamicMeshActor_C /Game/L.L:Battery" end
function crate:GetFName() return { ToString = function() return "Battery" end } end
function crate:IsA() return false end
function crate:GetAttachParentActor() return self.onPawn and pawn or nil end
function crate:SetActorEnableCollision(v) self.collision = v end
function crate:SetActorHiddenInGame(v) self.hidden = v HIDES = (HIDES or 0) + 1 end
function pc:GetOwner() return crate end
comp = {
    IsValid = function() return true end,
    GetOwner = function() return crate end,
    GetAddress = function() return 7 end,
    GetFullName = function() return "StaticMeshComponent /Game/L.L:Battery.Mesh" end,
    SetSimulatePhysics = function() end,
    K2_GetComponentLocation = function() return { X = 0, Y = 0, Z = 0 } end,
    K2_GetComponentRotation = function() return { Pitch = 0, Yaw = 0, Roll = 0 } end,
    GetCollisionObjectType = function() return 1 end,
    GetPhysicsLinearVelocity = function() return { X = 0, Y = 0, Z = 0 } end,
}
crate.RootComponent = comp
drops = 0
grab = {
    IsValid = function() return true end,
    GrabbedComponent = { Get = function() return nil end },
    StowedComponent = { Get = function() return stowedNow and comp or nil end },
    -- The game's DropStowed lets it go; "sticky" keeps it in the slot, to see
    -- that it is done once all the same.
    DropStowed = function() drops = drops + 1 if not sticky then stowedNow = false crate.onPawn = false end end,
}
function pawn:GetComponentByClass() return grab end
stowedNow, crate.onPawn = true, true
StaticFindObject = function(path)
    if path == "/Script/Voyage.Default__VoyageMiscBlueprintFunctionLibrary" then
        return { IsPrimitiveWelded = function() return false end }
    end
    if path == "/Script/Engine.Default__KismetSystemLibrary" then
        return { LineTraceSingle = function() return true end }
    end
    return { IsValid = function() return true end }
end
props = require("props")
sent = {}
local function keep(kind, ...) sent[#sent + 1] = kind .. "|" .. table.concat({ ... }, "|") end
props.init({ send = keep, sendSure = keep, sendTo = function() end, HOST = 1, me = 2 },
    function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end,
    function() if PAWN_GONE then return { Pawn = nil } end return { Pawn = pawn } end, function() return clock end)
function nSent(kind)
    local n = 0
    for _, l in ipairs(sent) do if l:sub(1, #kind + 1) == kind .. "|" then n = n + 1 end end
    return n
end
'''


def _guest(game):
    game.run(SETUP)
    game.run('props.isHost, props.isGuest = false, true')


def test_a_guest_lets_go_of_the_crate_inherited_from_the_hosts_save(game):
    _guest(game)
    game.run('pcall(props.tick)')
    assert game.eval('drops') == 1
    assert game.eval('crate.hidden') is True and game.eval('crate.collision') is False
    assert game.eval('nSent("onback")') == 0
    assert any("on the back of the host's character" in l for l in game.eval('logs').values())


def test_the_host_keeps_its_own_crate_on_the_back(game):
    game.run(SETUP)
    game.run('props.isHost, props.isGuest = true, false pcall(props.tick)')
    assert game.eval('drops') == 0
    assert game.eval('nSent("onback")') == 1


def test_it_is_done_once_per_world(game):
    _guest(game)
    game.run('sticky = true pcall(props.tick) clock = clock + 1 pcall(props.tick)')
    assert game.eval('drops') == 1
    game.run('props.reset() clock = clock + 1 pcall(props.tick)')
    assert game.eval('drops') == 2


def test_no_pawn_yet_is_tried_again_later(game):
    _guest(game)
    game.run('PAWN_GONE = true pcall(props.tick)')
    assert game.eval('drops') == 0
    game.run('PAWN_GONE = false clock = clock + 1 pcall(props.tick)')
    assert game.eval('drops') == 1


def test_after_the_drop_it_is_never_taken_for_the_guests_own(game):
    # Before, the guest's game reported it as on its own back (onback) and so
    # ignored the host's onback for it (inMyHands).
    _guest(game)
    for _ in range(5):
        game.run('pcall(props.tick) clock = clock + 1')
    assert game.eval('nSent("onback")') == 0
    assert game.eval('crate.hidden') is True and game.eval('drops') == 1


def test_the_hosts_onback_for_it_is_not_ignored_afterwards(game):
    """Not swallowed as in the guest's own hands: the copy is hidden again."""
    _guest(game)
    game.run('pcall(props.tick)')
    assert game.eval('HIDES') == 1
    game.run('pc = crate:GetComponentByClass() pc.GetAddress = function() return 8 end props.indexNow(pc)')
    game.run('crate.hidden = false props.handle({ "onback", "1", "-9223372031210930756", from = 1 })')
    assert game.eval('HIDES') == 2 and game.eval('crate.hidden') is True


POSE = 'props.handle({ "prop", "1", "-9223372031210930756", "0", "0", "0", "0", "0", "0", "", "100.000", "1", from = 1 })'


def test_the_hosts_first_pose_shows_it_before_this_game_has_listed_the_world(game):
    """Report 20261219-222533: the host carried a human pod in the hand while
    a guest joined. Its pose came a second after the pod was hidden here,
    before the list of the world's pieces was made: not found by its id, the
    mark was taken off without showing it, and it stayed invisible."""
    _guest(game)
    game.run('pcall(props.tick)')
    assert game.eval('crate.hidden') is True
    game.run(POSE)                      # FindObjects gives nothing: the list does not know it
    assert game.eval('crate.hidden') is False
    assert not any("pcall error" in l or "nil value" in l for l in game.eval('logs').values())


def test_another_players_leftover_pose_does_not_show_what_hangs_on_the_hosts_back(game):
    _guest(game)
    game.run('props.peers = { find = function() return {} end, count = function() return 2 end } pcall(props.tick)')
    game.run(POSE.replace("from = 1", "from = 3"))
    assert game.eval('crate.hidden') is True
    game.run(POSE)
    assert game.eval('crate.hidden') is False


def test_one_that_is_gone_meanwhile_stays_marked_and_nothing_breaks(game):
    _guest(game)
    game.run('pcall(props.tick) function crate:IsValid() return false end')
    game.run(POSE)
    assert game.eval('crate.hidden') is True
