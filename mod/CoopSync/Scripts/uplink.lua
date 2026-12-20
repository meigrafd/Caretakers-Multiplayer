-- Uplink towers (the navigation beacons): charged and activated for everyone.
-- Read in the game's program (BP_Uplink_Tower_V2, 2026-12-18): a tower with a
-- cable charges itself, OnUplinkCharged sets UplinkCharged; its switch thrown
-- while it is charged sets UplinkActivated, reveals its places on the map and
-- locks the switch. Both flags are in the save. The mod carries the cable and
-- the switch, not the flags: every game charges and activates its own tower.
-- A player who is elsewhere when it is activated does not have it activated,
-- nor its places on the map, until a rejoin brings the host's save; and where
-- nobody's tower but a far guest's was loaded, not even that.
-- Here the acting player's game says what its tower became (uplink: the
-- tower, 2 charged, 3 activated), heard through the DLL from the two
-- functions that set the flags. The others note it, per world and kept over
-- restarts (state.json "uplinks"), for a tower that is not loaded with them.
-- Setting the others' tower is prepared and switched off (CFG.APPLY): it
-- goes the way the game itself takes for a tower loaded from a save
-- (the flags, then OnPersistentActorPostLoad), which has not been tried in
-- a running game yet. Until then each game only logs what it was told and
-- what its own tower holds, which is what the test needs.
-- A tower is named by its path in the level, the same in every game; the
-- number of a level instance is left out, as doors.lua does.
local M = {}

local CFG = {
    APPLY = false,      -- set the tower here to what another player's became (not tried live yet)
    CLASS = "BP_Uplink_Tower_V2_C",
    PATH = "/Game/Blueprints/Modules/Utility/BP_Uplink_Tower_V2.BP_Uplink_Tower_V2_C:",
    -- function -> true: the tower was (re)loaded, what is noted for it is applied
    FNS = { OnUplinkCharged = false, OnActivationSwitchToggleState = false, ReceiveBeginPlay = true },
    HOOK_EVERY = 10,    -- s between tries to hook the class until it is loaded
}
M.CFG = CFG
local CHARGED, ACTIVATED = 2, 3

local log = require("log")
local net, store, lobby
local hookedAt = {}     -- function -> its address it was hooked at (kept over worlds)
local done, tryAt, left = {}, -100, nil
local said = {}         -- tower -> the state last sent or taken here

local function valid(o) return o ~= nil and o:IsValid() end

local function idOf(tower)
    local path = tower:GetFullName():match("%S+%s+(%S+)")
    return (path:gsub("_LevelInstance_%d+%.", "_LevelInstance_#."))
end

local function stateOf(tower)
    if tower.UplinkActivated == true then return ACTIVATED end
    if tower.UplinkCharged == true then return CHARGED end
    return tower.bIsCharging == true and 1 or 0
end

local function worldKey()
    if lobby.role() == "guest" then return lobby.guestKey() end
    return lobby.worldId()
end

local function noted(id)
    local k = worldKey()
    local all = k and store.getIn("uplinks", k)
    return all and all[id] or nil
end

local function note(id, state)
    local k = worldKey()
    if not k then return end
    local all = store.getIn("uplinks", k) or {}
    if (all[id] or 0) >= state then return end
    all[id] = state
    store.setIn("uplinks", k, all)
end

-- The tower here to what another player's became, the way the game sets up
-- a tower it loads from a save. Only up: a tower is never taken back.
local function apply(tower, id, want)
    local have = stateOf(tower)
    if have >= want then return "already " .. have end
    if not CFG.APPLY then return string.format("holds %d here, not set (apply is off)", have) end
    -- The DLL tells of these calls at the next pump: said[id] below keeps them from being sent back.
    local ok, err = pcall(function()
        if have < CHARGED then tower:OnUplinkCharged() end
        if want >= ACTIVATED then
            tower.UplinkActivated = true
            tower:OnPersistentActorPostLoad(0)
        end
    end)
    said[id] = math.max(want, stateOf(tower))
    if not ok then error(err, 0) end
    return string.format("set here, %d -> %d", have, said[id])
end

-- One of the tower's functions ran here (told by the DLL at the next pump).
local function heard(name, isLoad)
    return function(tower)
        local id = idOf(tower)
        local state = stateOf(tower)
        if isLoad then
            -- Loaded now: what another player's became while it was not here.
            local want = noted(id)
            if want and want > state then
                local ok, res = pcall(apply, tower, id, want)
                log("uplink %s: loaded here, noted as %d from another player: %s", id:match("[^.]+$"), want, tostring(res))
                if not ok then return end
            end
            said[id] = math.max(said[id] or 0, stateOf(tower))
            return
        end
        if state < CHARGED or (said[id] or 0) >= state then return end
        said[id] = state
        note(id, state)
        log("uplink %s: %s here (%s), sent", id:match("[^.]+$"), state == ACTIVATED and "activated" or "charged", name)
        net.send("uplink", id, state)
    end
end

function M.tick(t)
    if left == 0 or t - tryAt < CFG.HOOK_EVERY then return end
    tryAt = t
    local native = package.loaded.native or require("native")
    if not native.hooks() then left = 0 return end
    local n = 0
    for name, isLoad in pairs(CFG.FNS) do
        if not done[name] then
            local f = StaticFindObject(CFG.PATH .. name)
            if valid(f) then
                local addr = f:GetAddress()
                if hookedAt[name] == addr or native.onCall(CFG.PATH .. name, heard(name, isLoad)) then
                    hookedAt[name], done[name] = addr, true
                    log.debug("uplink: %s heard through the DLL", name)
                end
            end
            if not done[name] then n = n + 1 end
        end
    end
    left = n
end

function M.handle(msg)
    if msg[1] ~= "uplink" then return false end
    local id, want = msg[3], tonumber(msg[4])
    if not (id and (want == CHARGED or want == ACTIVATED)) then return true end
    note(id, want)
    said[id] = math.max(said[id] or 0, want)
    -- A message for a handful of towers in the world: the loaded ones are
    -- listed once per message, none is kept.
    local found
    for _, t in ipairs(FindAllOf(CFG.CLASS) or {}) do
        if valid(t) and idOf(t) == id then found = t break end
    end
    if not found then
        log("uplink %s: %d from player %s, not loaded here, noted", id:match("[^.]+$"), want, tostring(msg.from))
        return true
    end
    local ok, res = pcall(apply, found, id, want)
    log("uplink %s: %d from player %s: %s", id:match("[^.]+$"), want, tostring(msg.from), tostring(res))
    if not ok then log.error("uplink %s: %s", id, tostring(res)) end
    return true
end

function M.init(netModule, storeModule, lobbyModule, logFn)
    net, store, lobby, log = netModule, storeModule, lobbyModule, log.of(logFn)
end

function M.reset() done, tryAt, left, said = {}, -100, nil, {} end

return M
