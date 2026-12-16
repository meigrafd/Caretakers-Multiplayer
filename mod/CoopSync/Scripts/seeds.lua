-- The human seed outside its capsule (user 2026-12-16).
--
-- A seed inside a capsule (BP_Module_Human_Pod) carries the actor tag "NoGrab".
-- One that came out another way than through the game, such as pushed out by a
-- second seed, kept the tag and lay there for good: nobody could pick it up.
-- A seed that lies loose loses the tag here, in each game for itself.
--
-- Loose means: attached to nothing, with collision, its body simulated. One in
-- a capsule has the capsule as parent and neither of the other two (looked at in
-- the game 2026-12-16). A capsule takes a seed in over half a second, so it
-- must be found loose in two looks in a row.
local alive = require("alive")
local native = require("native")
local log = require("log")
local M = {}

M.CLASS, M.TAG = "BP_Item_HumanSeed_C", "NoGrab"
-- Seconds between two looks. From the DLL's live list a look costs a few calls
-- for the one or two seeds of a world. Without the DLL it is a walk over all
-- objects of the game, some ms each: rarer then.
M.EVERY, M.PLAIN_EVERY = 5, 30
local last = -100
local loose = {}            -- full name -> true: tagged and loose at the last look

local function isLoose(a)
    if alive.of(a:GetAttachParentActor()) then return false end
    local root = a.RootComponent
    return alive.of(root) and root:GetCollisionEnabled() ~= 0 and root:IsSimulatingPhysics(FName("None")) == true
end

-- Takes the tag off; the others stay in their order.
function M.free(a)
    local keep = {}
    a.Tags:ForEach(function(_, e)
        local n = e:get():ToString()
        if n ~= M.TAG then keep[#keep + 1] = n end
    end)
    a.Tags:Empty()
    for i, n in ipairs(keep) do a.Tags[i] = FName(n) end
end

function M.sweep(now)
    if now - last < (native.liveOn and M.EVERY or M.PLAIN_EVERY) then return end
    last = now
    local before = loose
    loose = {}
    for _, a in ipairs(native.all(M.CLASS, 0x30)) do
        local ok, err = pcall(function()
            if not alive.of(a) or not a:ActorHasTag(FName(M.TAG)) or not isLoose(a) then return end
            local name = a:GetFullName()
            if not before[name] then loose[name] = true return end
            M.free(a)
            log("seed %s lay loose and could not be picked up: freed", a:GetFName():ToString())
        end)
        if not ok then log.error("seed: %s", tostring(err)) end
    end
end

function M.reset() last, loose = -100, {} end

return M
