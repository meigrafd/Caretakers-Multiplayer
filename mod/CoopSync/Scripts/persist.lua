-- The game's own persistence (docs/world-changes-stock-take.md, 2026-12-14).
--
-- The host's world is what the game saves. A change the mod makes there with a
-- plain engine call is not known to the game's persistent subsystem
-- (UVoyagePersistentSubsystem), so the save keeps the old state: an actor taken
-- away with K2_DestroyActor came back after load (egg sacks, creatures, items),
-- and a helper the mod spawned could be saved into the world. This module makes
-- those changes through the subsystem, as the game does:
--   destroy(a)   the actor goes, and the save knows (DestroyActor)
--   keepOut(a)   the actor is never saved (SetActorNonPersistent)
--   keepWhole(a) the actor is never taken apart (the game's tag NoRecycle)
--   attach / detach   through the subsystem (AttachActor / DetachActor)
-- The subsystem is looked up per call, never kept: a UObject kept to a later
-- tick has crashed UE4SS (npc.lua). The calls are rare (a removal, a spawn).
local M = {}

-- FindFirstOf walks the object list (cost measured with the debug log on).
-- Several removals in one tick (a recycler run, a burst of gone lines) share
-- one lookup: kept for SAME_TICK seconds of os.clock, never into a later tick.
M.SAME_TICK = 0.004
local lastPs, lastAt = nil, -100
local log = require("log")

local function sub()
    local t = os.clock()
    if lastPs and t - lastAt < M.SAME_TICK then return lastPs end
    -- Kept in the DLL as a weak pointer (native.lua): no walk of the object
    -- list per removal; Lua's FindFirstOf where there is no DLL.
    local ok, ps = pcall(function()
        local x = require("native").first("VoyagePersistentSubsystem")
        return x and x:IsValid() and x or nil
    end)
    local took = os.clock() - t
    if took > 0.002 and log.debugOn then log.debug("persist: subsystem looked up in %.1f ms", took * 1000) end
    lastPs, lastAt = ok and ps or nil, t
    return lastPs
end

-- Removes a saved actor so that the save knows it is gone. Returns
-- "persistent", or "plain" where the subsystem is missing or refused (then
-- K2_DestroyActor, as before). Not for actors that only this game has for a
-- while and must come back (a guest's hidden weather volumes): those stay plain.
function M.destroy(a)
    local ps = sub()
    if ps and pcall(function() ps:DestroyActor(a, 0) end) then return "persistent" end
    a:K2_DestroyActor()
    return "plain"
end

-- An actor the mod spawned for multiplayer only (puppets, crates, ghosts,
-- batteries): never saved. True when the game took it.
function M.keepOut(a)
    local ps = sub()
    return ps ~= nil and pcall(function() ps:SetActorNonPersistent(a) end)
end

-- A helper the mod hangs on another player's puppet is not the players' to
-- take apart. The hidden crate that holds a copy of the other player's
-- backpack (peerinv.lua) is a player box like any other to the game: a guest
-- working with the dismantle tool while the host walked past took the crate on
-- the host's puppet apart (BP_Container_Base_C:DoDismantle in the guest's
-- log), and the copy of the host's whole backpack, 50 stacks, lay on the
-- ground as real items in both games, the host's own backpack untouched
-- (user 2026-12-20, report 20261220-211952).
-- The game's own mark, read in its blueprints: BP_VoyageEffectSubsystem's
-- CanRecycle answers false in its first line for an actor with the tag
-- NoRecycle (so does BP_Physical_Recycler_Factory's), and every way of
-- taking something apart asks it first: the dismantle tool
-- (BP_ToolAbility_Maintenance_Dismantle, CanInteractWith, IsValidTarget and
-- before Recycle), the Rhino grinder (BP_Weapon_Petrol_Grinder) and the
-- recycler module (BP_Module_MasterRecycler through the factory's Recycle).
-- The tag is on the one actor, nothing shared is written. True when the actor
-- wears it.
M.NO_RECYCLE = "NoRecycle"
function M.keepWhole(a)
    local ok, err = pcall(function()
        local has = false
        a.Tags:ForEach(function(_, e)
            if e:get():ToString() == M.NO_RECYCLE then has = true end
        end)
        if not has then a.Tags[#a.Tags + 1] = FName(M.NO_RECYCLE) end
    end)
    if not ok then log.error("persist: an actor could not be marked %s, it can be taken apart: %s", M.NO_RECYCLE, tostring(err)) end
    return ok
end

-- Attaches child to the parent component through the subsystem, which records
-- the parent for the save. False when the subsystem is missing or refused.
function M.attach(child, parent)
    local ps = sub()
    return ps ~= nil and pcall(function() ps:AttachActor(child, parent, false) end)
end

-- Tells an actor what it hangs on, as AttachActor does (the game's VoyageWeldInterface).
-- Unreal's own attach does not: a data port learns from this alone which module it
-- belongs to. Without it the host's copies of a guest's ports had no module, the cables
-- in them were joined to nothing and nobody there could use them (2027-01-02).
-- True when the actor takes such word and hangs on something.
function M.tell(a)
    local root = a.RootComponent
    local parent = root and root:IsValid() and root:GetAttachParent()
    if not (parent and parent:IsValid()) then return false end
    if not StaticFindObject("/Script/Engine.Default__KismetSystemLibrary"):DoesImplementInterface(a,
        StaticFindObject("/Script/Voyage.VoyageWeldInterface")) then return false end
    a:OnAttach(parent)
    return true
end

function M.detach(child)
    local ps = sub()
    return ps ~= nil and pcall(function() ps:DetachActor(child, false) end)
end

-- The record the game keeps of an actor for the save, written anew from the
-- actor as it is now (the save's own call, through the DLL). The kept record
-- names what the actor hangs on, and neither AttachActor nor DetachActor
-- writes it: read in the host's game 2026-12-19, a human pod a guest had
-- carried from a pallet on the boat to the rocket, lying loose there for ten
-- minutes and through a save, still had the pallet as its parent in the kept
-- record, and stood on the boat again after the save was loaded ("after save
-- and restart a filled human pod was put onto the boat"). Written anew in
-- that game, the record named no parent. So what is taken off its parent
-- has its record written right away. False when there is no subsystem, no
-- save component on the actor, or no DLL.
M.COMPONENT = "/Script/Voyage.VoyagePersistentActorComponent"
function M.rewrite(a)
    local ps = sub()
    if not ps then return false end
    local ok, done = pcall(function()
        local pc = a:GetComponentByClass(StaticFindObject(M.COMPONENT))
        if not (pc and pc:IsValid()) then return false end
        return require("native").saveBytes(ps, pc, true) ~= nil
    end)
    return ok and done or false
end

return M
