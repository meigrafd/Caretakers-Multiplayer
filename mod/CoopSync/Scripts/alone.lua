-- A guest far from the host (user 2026-12-08: the guest sailed away, broke an
-- egg sack and no swarm came; no creature at all, not at night either).
-- Creatures, swarms, egg sacks and floating loot are the host's: the guest's
-- own spawners are stopped and what its game makes anyway is removed, and the
-- host's game sends what it has. Far from the host, the host's game has
-- nothing loaded there, so the guest had nothing.
--
-- A guest more than FAR cm from the host's puppet for HOLD s is alone: its own
-- game makes and keeps its creatures and loot there again (npc.lua,
-- swarms.lua, ocean.lua ask M.on()). Back within NEAR cm it is the host's
-- again, and the modules' usual clean-up removes the guest's own ones (an own
-- swarm creature right beside the guest goes to the host as its doing). The
-- host's game simulates around its own player only: well within FAR.
--
-- Up to eight players: each guest decides for itself. Two guests far from the
-- host together each have their own creatures there, not shared.
local M = { FAR = 30000, NEAR = 20000, HOLD = 5 }

local log, localPC, roleFn, peers, hostSlot
local S = { alone = false, farSince = nil }

function M.init(logFn, localPCFn, roleFunction, peersModule, hostId)
    log, localPC, roleFn, peers, hostSlot = logFn, localPCFn, roleFunction, peersModule, hostId or 1
end

function M.on() return S.alone end

-- The distance to the host's puppet, or nil when either is not there.
local function hostDistance()
    local me = localPC().Pawn
    local host = peers.puppet(hostSlot)
    if not (me and me:IsValid() and host) then return nil end
    local a, b = me:K2_GetActorLocation(), host:K2_GetActorLocation()
    return math.sqrt((a.X - b.X) ^ 2 + (a.Y - b.Y) ^ 2 + (a.Z - b.Z) ^ 2)
end

function M.tick(now)
    if roleFn() ~= "guest" then S.alone, S.farSince = false, nil return end
    local ok, d = pcall(hostDistance)
    if not ok or not d then return end
    if S.alone then
        if d < M.NEAR then
            S.alone, S.farSince = false, nil
            log("ensam: nära värden igen (%.0f m), värdens varelser gäller", d / 100)
        end
        return
    end
    if d <= M.FAR then S.farSince = nil return end
    S.farSince = S.farSince or now
    if now - S.farSince >= M.HOLD then
        S.alone = true
        log("ensam: %.0f m från värden, egna varelser och eget skräp här", d / 100)
    end
end

function M.reset() S.alone, S.farSince = false, nil end

return M
