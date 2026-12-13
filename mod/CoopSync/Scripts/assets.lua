-- Assets loaded in the background.
--
-- LoadAsset holds the game until the asset is in: 57 ms for another player's
-- montage, 24 ms for a beam material (2026-12-11/12). The engine can load
-- beside the game, and the Blueprint node for it ("Async Load Asset",
-- KismetSystemLibrary.LoadAsset) can be called from here:
--
--   MakeSoftObjectPath(path) -> Conv_SoftObjPathToSoftObjRef -> LoadAsset
--
-- The engine builds the soft reference itself, nothing is laid out by hand.
-- LoadAsset gets no delegate and Linkage -1, so nothing is called back
-- (UE 5.8, LatentActionManager.cpp: a link of INDEX_NONE is skipped); whether
-- the asset is in is asked with Conv_SoftObjectReferenceToObject, the engine's
-- own answer, which does not hand out an object still being loaded.
-- Tried in the game alone on 2026-12-12 (bench/probe_asyncload.lua): three
-- materials came 15 to 24 ms after the call, the call itself took under 1 ms.
--
-- A caller asks with M.want(path) and gets the asset or nil; nil means "ask
-- again next tick" until M.failed(path). Whatever goes wrong ends in the old
-- LoadAsset: an asset that does not come in CFG.TIMEOUT seconds, and every
-- asset once one of the engine calls fails (M.background = false).
local log = require("log")
local alive = require("alive")

local M = {}

local CFG = {
    TIMEOUT = 5,     -- s a background load may take before the old way is used
    RETRY = 30,      -- s a path that would not load is left alone
    UUID = 715000,   -- first id of our latent actions
}
M.CFG = CFG

-- false once an engine call failed: every load is the old one from then on.
M.background = true

local function now() return os.clock() end
local pending = {}   -- path -> { ref = soft reference, at = asked at }
local failedAt = {}  -- path -> when it would not load
local uuid = 0

local function found(path)
    local o = StaticFindObject(path)
    if alive.of(o) then return o end
    return nil
end

local function oldLoad(path)
    local ok, o = pcall(LoadAsset, path)
    if ok and alive.of(o) then return o end
    -- LoadAsset answers with the asset, and a class path is not one: the
    -- class is there after its Blueprint was loaded.
    return found(path)
end

-- The engine's library and the player controller, or nil outside a world.
local function engine()
    local ok, ksl, pc = pcall(function()
        local helpers = require("UEHelpers")
        return helpers.GetKismetSystemLibrary(), helpers.GetPlayerController()
    end)
    if ok and alive.of(ksl) and alive.of(pc) then return ksl, pc end
    return nil
end

local function off(what, err)
    if not M.background then return end
    M.background = false
    log.warn("assets: %s failed, loading the old way from now on: %s", what, tostring(err))
end

-- Asks the engine for path in the background. False when that is not possible.
local function request(path)
    local ksl, pc = engine()
    if not ksl then return false end
    local ok, ref = pcall(function()
        local r = ksl:Conv_SoftObjPathToSoftObjRef(ksl:MakeSoftObjectPath(path))
        if ksl:IsValidSoftObjectReference(r) ~= true then error("the engine sees no path in the reference") end
        uuid = uuid + 1
        ksl:LoadAsset(pc, r, nil, { Linkage = -1, UUID = CFG.UUID + uuid, CallbackTarget = pc })
        return r
    end)
    if not ok then off("the background load of " .. path, ref) return false end
    pending[path] = { ref = ref, at = now() }
    return true
end

-- The asset when the engine has it ready, for a path asked for before.
local function arrived(path, p)
    local ksl = engine()
    if not ksl then return nil end
    local ok, o = pcall(function() return ksl:Conv_SoftObjectReferenceToObject(p.ref) end)
    if not ok then off("asking for " .. path, o) return nil end
    if alive.of(o) then return found(path) or o end
    return nil
end

local function fail(path, why)
    failedAt[path] = now()
    log.debug("assets: %s does not load (%s)", path, why)
end

-- The asset if it is loaded, without asking for it.
function M.find(path)
    if type(path) ~= "string" or pending[path] then return nil end
    return found(path)
end

-- The asset, or nil while it is being loaded (ask again) or when it does not
-- load (M.failed). Only from the mod loop: never from a frame hook.
function M.want(path)
    if type(path) ~= "string" or path == "" then return nil end
    local p = pending[path]
    if p then return nil end
    local o = found(path)
    if o then return o end
    if failedAt[path] then
        if now() - failedAt[path] < CFG.RETRY then return nil end
        failedAt[path] = nil
    end
    if M.background and request(path) then return nil end
    o = oldLoad(path)
    if not o then fail(path, "the old way") end
    return o
end

function M.pending(path) return pending[path] ~= nil end
function M.failed(path) return failedAt[path] ~= nil and now() - failedAt[path] < CFG.RETRY end

-- Every tick of the mod loop: what came in, and what took too long.
function M.tick()
    for path, p in pairs(pending) do
        local waited = now() - p.at
        if not M.background then
            pending[path] = nil
            if not oldLoad(path) then fail(path, "the old way") end
        elseif arrived(path, p) then
            pending[path] = nil
            log.debug("assets: %s loaded in the background after %.0f ms", path:match("[^.]+$") or path, waited * 1000)
        elseif waited >= CFG.TIMEOUT then
            pending[path] = nil
            local t0 = now()
            if found(path) then
                -- It is in, and the engine did not say so: the question is
                -- broken here, not the load.
                off("the ready check for " .. path, "loaded, but never reported ready")
            elseif oldLoad(path) then
                log.warn("assets: %s did not come in %d s in the background, loaded the old way in %.0f ms", path, CFG.TIMEOUT, (now() - t0) * 1000)
            else
                fail(path, "neither way")
            end
        end
    end
end

-- A new world: what was asked for in the old one is no longer waited for.
function M.reset()
    pending, failedAt = {}, {}
end

return M
