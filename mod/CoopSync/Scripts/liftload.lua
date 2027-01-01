-- Loose things on an elevator ride fixed to its floor.
--
-- Every game runs the ride itself (doors.lua) and each let the cargo's physics
-- ride on the moving floor: four human pods stood still for the host and hopped
-- and fell over for a guest at half the frames (user 2027-01-01). Now each
-- game fastens what stands loose on the floor to it while it moves, and lets it
-- go when it stands. Nothing is sent, and nothing of it gets into the save: the
-- engine's own attach, not the game's.
local alive = require("alive")
local native = require("native")
local log = require("log")
local stack = require("stack")
local M = {}

M.LOOSE = "VoyageDynamicCollisionComponent"     -- every piece a player can carry has one
M.NEAR, M.HIGH, M.DEPTH = 2000, 1000, 120       -- cm from the floor's place; under a piece's origin

local on = native.heldMap()     -- component address -> component that rides
local loads = {}                -- elevator path -> { floor = address, list = { component address } }

local function addrOf(o) return alive.of(o) and o:GetAddress() or nil end

-- Fastened here for the ride (props.lua: no weld to tell the others of).
function M.rides(comp) return next(loads) ~= nil and on[comp:GetAddress()] ~= nil end

-- The loose pieces near the floor, lowest first.
local function near(floor)
    local f, out = floor:K2_GetComponentLocation(), {}
    for _, c in ipairs(native.all(M.LOOSE, 0x30)) do
        pcall(function()
            local a = alive.of(c) and c:GetOwner()
            local root = alive.of(a) and a.RootComponent
            if not alive.of(root) or alive.of(root:GetAttachParent()) then return end
            -- On nothing: its relative place is its place in the world.
            local l = root.RelativeLocation
            if (l.X - f.X) ^ 2 + (l.Y - f.Y) ^ 2 > M.NEAR ^ 2 or math.abs(l.Z - f.Z) > M.HIGH then return end
            if not root:IsSimulatingPhysics(FName("None")) or require("props").boxBusy(root) then return end
            out[#out + 1] = { root = root, z = l.Z }
        end)
    end
    table.sort(out, function(p, q) return p.z < q.z end)
    return out
end

-- The elevator at path starts: what stands on it, or on a piece that does, comes along.
function M.start(path, lift, floor)
    M.stop(path)
    local t0 = os.clock()
    local base, list = { [lift:GetAddress()] = true }, {}
    for _, p in ipairs(near(floor)) do
        local under = stack.touching(p.root, M.DEPTH)
        local below = under and addrOf(under:GetOwner())
        if below and base[below] then
            base[p.root:GetOwner():GetAddress()] = true
            require("still").off(p.root)
            p.root:K2_AttachToComponent(floor, FName("None"), 1, 1, 1, false)
            local addr = p.root:GetAddress()
            on[addr], list[#list + 1] = p.root, addr
        end
    end
    if #list == 0 then return end
    loads[path] = { floor = floor:GetAddress(), list = list }
    log.debug("elevator %s: %d loose pieces ride along, found in %.1f ms", lift:GetFName():ToString(), #list, (os.clock() - t0) * 1000)
end

-- It stands, or is gone: what still hangs on the floor gets its physics back. One a
-- player took meanwhile is that player's.
function M.stop(path)
    local load = loads[path]
    if not load then return end
    loads[path] = nil
    for _, addr in ipairs(load.list) do
        local c = on[addr]
        on[addr] = nil
        local ok, err = pcall(function()
            if not alive.of(c) then return end
            local parent = addrOf(c:GetAttachParent())
            if parent == load.floor then c:K2_DetachFromComponent(1, 1, 1, false)
            elseif parent or require("props").boxBusy(c) then return end
            c:SetSimulatePhysics(true)
        end)
        if not ok then log.error("elevator cargo: %s", tostring(err)) end
    end
end

function M.reset()
    for addr in pairs(on) do on[addr] = nil end
    loads = {}
end

return M
