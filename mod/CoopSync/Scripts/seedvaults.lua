-- The seed storages (BP_HumanSeedVaultUnit2_C): open or shut for everyone.
--
-- A press turned the lid round in the presser's game only (user 2027-01-01).
-- Read in the game's program: InteractAction starts the lid's way unless one is
-- on (IsAnimating), and IsOpened, which the save keeps, turns round at its end.
-- The word that counts for each storage is in net.lua's store ("svault"), so
-- one that loads later, or a player who comes later, gets it too.
local native = require("native")
local log = require("log")
local M = {}

M.CLASS = "BP_HumanSeedVaultUnit2_C"
M.FN = "/Game/Blueprints/Items/HumanGrow/BP_HumanSeedVaultUnit2.BP_HumanSeedVaultUnit2_C:InteractAction"
M.EVERY = 0.5

local net, lobby
local at, version, todo, hookedAt = -100, nil, false, nil

-- "1" open, "0" shut: where the lid is, or where it is going.
local function goal(v) return v.IsOpened ~= v.IsAnimating and "1" or "0" end
local function pathOf(v) return v:GetFullName():match("%S+%s+(%S+)") end

local function heard(v)
    local role = lobby.role()
    if role ~= "host" and role ~= "guest" or not (v and v:IsValid()) then return end
    local path, is = pathOf(v), goal(v)
    if net.stateValue("svault", path) == is then return end      -- put so by M.tick, or an idle press
    net.send("svault", path, is)
    log.debug("seed storage %s: %s here, sent", v:GetFName():ToString(), is == "1" and "opened" or "shut")
end

local function hook()
    local f = StaticFindObject(M.FN)
    if not (f and f:IsValid()) or f:GetAddress() == hookedAt then return end
    if native.onCall(M.FN, heard) then hookedAt = f:GetAddress() end
end

-- Brings one to the word that counts; true when its lid is still on another way.
local function settle(v)
    local want = net.stateValue("svault", pathOf(v))
    if not want or goal(v) == want then return false end
    if v.IsAnimating then return true end
    v:InteractAction(nil, 0, 0)       -- its program never looks at who pressed
    log.debug("seed storage %s: %s, as another player did", v:GetFName():ToString(), want == "1" and "opened" or "shut")
end

function M.tick(t)
    if t - at < M.EVERY then return end
    at = t
    local role = lobby.role()
    if role ~= "host" and role ~= "guest" then return end
    local all, ver = native.all(M.CLASS, 0x30)
    if ver == version and not todo then return end
    if #all > 0 then hook() end
    version, todo = ver, false
    for _, v in ipairs(all) do
        local ok, more = pcall(function() return v:IsValid() and settle(v) end)
        if not ok then log.error("seed storage: %s", tostring(more)) end
        todo = todo or (ok and more)
    end
end

function M.handle(msg)
    if msg[1] ~= "svault" then return false end
    at, todo = -100, true             -- net.lua has noted the word already
    return true
end

function M.init(netModule, lobbyModule, logFn) net, lobby, log = netModule, lobbyModule, log.of(logFn) end
function M.reset() at, version, todo = -100, nil, false end

return M
