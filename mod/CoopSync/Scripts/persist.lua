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

-- Attaches child to the parent component through the subsystem, which records
-- the parent for the save. False when the subsystem is missing or refused.
function M.attach(child, parent)
    local ps = sub()
    return ps ~= nil and pcall(function() ps:AttachActor(child, parent, false) end)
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
