-- What a bug report carries besides the logs (user 2026-12-02): header fields
-- (fps, round trip, window), a picture of the game when it is sent (the own
-- player, the boats) and what the player did in the last 30 s. Most reports
-- needed a question back about these.
local M = {}
local bugreport = require("bugreport")
local boat = require("boat")
local gear = require("gear")
local vehicles = require("vehicles")
local faults = require("faults")
local latency = require("latency")
local drift = require("drift")
local alive = require("alive")

local localPC, peers, roleFn, levelFn
local WINDOW_MODES = { [0] = "fullscreen", [1] = "borderless", [2] = "windowed" }
local GRAB = "/Script/Voyage.PhysicsGrabComponent"

local function heldClass(pawn)
    local g = pawn:GetComponentByClass(StaticFindObject(GRAB))
    if not (g and g:IsValid() and g:IsGrabbing()) then return nil end
    local c = g.GrabbedComponent:Get()
    local o = c and c:IsValid() and c:GetOwner()
    return alive.class(o) or "?"
end

-- The own player as short words; each change is noted for the report.
local function playerState()
    local pawn = localPC().Pawn
    if not (pawn and pawn:IsValid()) then return { pawn = "none" } end
    local st = { pawn = alive.class(pawn) or "none" }
    pcall(function() st.held = heldClass(pawn) end)
    pcall(function()
        -- EMovementMode: 3 falling, 4 swimming (IsSwimming is not callable through UE4SS).
        local mode = pawn.CharacterMovement.MovementMode
        st.swim = mode == 4 or nil
        st.fall = mode == 3 or nil
        local mb = pawn.BasedMovement.MovementBase
        -- The ground's owner may be gone while the ground is not (alive.lua).
        st.on = alive.of(mb) and alive.class(mb:GetOwner()) or nil
    end)
    st.weapon = gear.weaponInHand and true or nil
    return st
end

local function describePlayer()
    local st = playerState()
    local parts = { st.pawn }
    if st.held then parts[#parts + 1] = "holding " .. st.held end
    if st.weapon then parts[#parts + 1] = "weapon in hand" end
    if st.swim then parts[#parts + 1] = "simmar" end
    if st.fall then parts[#parts + 1] = "falling" end
    parts[#parts + 1] = "standing on " .. (st.on or "nothing")
    local pawn = localPC().Pawn
    if pawn and pawn:IsValid() then
        local l = pawn:K2_GetActorLocation()
        parts[#parts + 1] = string.format("position %.0f %.0f %.0f", l.X, l.Y, l.Z)
        -- Every other player's distance, by slot (up to 7).
        local far = {}
        for id, p in pairs(peers.list) do
            local pup = p.puppet
            if pup and pup:IsValid() then
                local q = pup:K2_GetActorLocation()
                far[#far + 1] = string.format("%d: %.1f m", id, math.sqrt((l.X - q.X) ^ 2 + (l.Y - q.Y) ^ 2 + (l.Z - q.Z) ^ 2) / 100)
            end
        end
        table.sort(far)
        if #far > 0 then parts[#parts + 1] = "distance to others " .. table.concat(far, ", ") end
    end
    if vehicles.peerSeated() then parts[#parts + 1] = "another player is in a vehicle" end
    return table.concat(parts, ", ")
end

local NOTE_WORDS = {
    pawn = function(v) return "now steering " .. v end,
    held = function(v) return v and ("took " .. v) or "dropped what was held" end,
    swim = function(v) return v and "started swimming" or "stopped swimming" end,
    on = function(v) return "now standing on " .. (v or "nothing") end,
    weapon = function(v) return v and "drew weapon" or "put weapon away" end,
}
local noteWas, noteAt, mooredWas = nil, 0, nil

-- Once a second while in a world.
function M.tick()
    if os.clock() - noteAt < 1 then return end
    noteAt = os.clock()
    local st = playerState()
    if noteWas then
        for k, words in pairs(NOTE_WORDS) do
            if st[k] ~= noteWas[k] then bugreport.note(words(st[k])) end
        end
    end
    noteWas = st
    if mooredWas ~= nil and boat.moored ~= mooredWas then bugreport.note(boat.moored and "boat moored" or "mooring released") end
    mooredWas = boat.moored
end

function M.init(localPCFn, peersModule, roleFunc, levelFunc)
    localPC, peers, roleFn, levelFn = localPCFn, peersModule, roleFunc, levelFunc
    bugreport.addHeader(function() return boat.fps and string.format("fps=%.0f", boat.fps) end)
    -- Every guest's round trip by slot (latency.lua), in the host's report
    -- and, from the host's table, in each guest's: the old rtt= was the
    -- host's average over all guests and only in the host's report.
    bugreport.addHeader(function()
        local p = latency.describe()
        return p and ("pings=" .. p)
    end)
    bugreport.addHeader(function()
        local s = StaticFindObject("/Script/Engine.Default__GameUserSettings"):GetGameUserSettings()
        local r = s:GetScreenResolution()
        return string.format("window=%s %dx%d", WINDOW_MODES[s:GetFullscreenMode()] or "?", r.X, r.Y)
    end)
    bugreport.addState("roll", function() return string.format("%s, world %s", tostring(roleFn()), tostring(levelFn())) end)
    bugreport.addState("me", describePlayer)
    bugreport.addState("boat", boat.describe)
    -- Which parts failed this run and which are parked (faults.lua): the log
    -- only has each error's first line, folded.
    bugreport.addState("modulfel", faults.describeErrors)
    bugreport.addState("parked", faults.describeParked)
    -- Whether the worlds still agree (drift.lua): the guest's comparison with
    -- the host's ledger digests, the host's own digests.
    bugreport.addState("drift", drift.describe)
    -- The host settings in effect (hostset.lua): a kick limit or the console
    -- echo switched off explains a report's gaps.
    bugreport.addState("host settings", function() return require("hostset").describe() end)
    -- What this player wears as its game lists it, and what each puppet was
    -- given (gear.lua): a tool on a puppet its player does not have could not
    -- be told from either log.
    bugreport.addState("worn", function() return require("gear").describe() end)
end

return M
