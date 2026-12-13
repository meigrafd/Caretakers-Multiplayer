-- Finds out which game functions an action uses: hooks every function in
-- spy_functions.txt, learns what runs while idle, then logs only the rest.
local M = {}

-- Until 0.3.30 spion_funktioner.txt.
local LIST = require("store").renamed("ue4ss/Mods/CoopSync/spion_funktioner.txt", "ue4ss/Mods/CoopSync/spy_functions.txt")
local BASELINE_SECONDS = 20

local log = require("log")
local phase = "off"
local baseline, counts, hooked, pending = {}, {}, {}, {}
local startedAt, lastRetry = 0, 0

local function short(path)
    return (path:gsub("^/Script/Voyage%.", ""):gsub("^/Game/.-%.", ""))
end

local function onCall(path)
    local n = (counts[path] or 0) + 1
    counts[path] = n
    if phase == "baseline" then
        baseline[path] = true
    elseif phase == "watching" and not baseline[path] then
        if n <= 3 or n % 50 == 0 then log.debug("SPY %s #%d", short(path), n) end
    end
end

local function tryHook(path)
    local fn = StaticFindObject(path)
    if not (fn and fn:IsValid()) then return false end
    local ok = pcall(RegisterHook, path, function() onCall(path) end)
    if ok then hooked[#hooked + 1] = path end
    return true
end

-- Blueprint classes load on demand (the placement component only when the
-- build tool is used), so missing functions are retried.
local function retryPending()
    local still = {}
    for _, path in ipairs(pending) do
        if not tryHook(path) then still[#still + 1] = path end
    end
    local added = #pending - #still
    pending = still
    if added > 0 then log.debug("SPY: %d new hooks (total %d, pending %d)", added, #hooked, #pending) end
end

function M.start(logFn, list)
    if phase ~= "off" then return end
    log = log.of(logFn)
    list = list or LIST
    local f = io.open(list, "r")
    if not f then log.warn("SPY: cannot find %s", list) return end
    for line in f:lines() do
        local path = line:match("^%s*(.-)%s*$")
        if path ~= "" and not tryHook(path) then pending[#pending + 1] = path end
    end
    f:close()
    phase, startedAt = "baseline", os.time()
    log.debug("SPY: %d hooked, %d pending; baseline for %d s", #hooked, #pending, BASELINE_SECONDS)
end

function M.tick()
    if phase == "off" then return end
    if phase == "baseline" and os.time() - startedAt >= BASELINE_SECONDS then
        local n = 0
        for _ in pairs(baseline) do n = n + 1 end
        phase = "watching"
        log.debug("SPY: baseline done (%d functions run at idle), now watching", n)
    end
    -- Once every ten seconds (it ran on every tick of the tenth second).
    if #pending > 0 and os.time() - lastRetry >= 10 then
        lastRetry = os.time()
        retryPending()
    end
end

function M.mark(text)
    if log then log.debug("SPY ---- %s ----", text) end
end

return M
