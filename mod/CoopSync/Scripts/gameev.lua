-- The game's own calls that change something a module here finds by looking
-- at it every so often: a ladder dropped, the boat's phone ringing, a hoop's
-- score, a terminal's style, the head lamp switched, a rocket's hatches, door
-- and console. Each was read in the game's program (2026-12-18): the function that
-- sets the value the module reads. Heard through the DLL (native.onCall),
-- the module looks at once (its soon()) instead of up to its interval later.
-- The looks stay as they are: what a call the mod itself makes on another
-- player's word changes is handled there already, and whether every change
-- comes with its call is not known before a session's log shows it (each
-- call's count is logged when the world is left). From that it is decided
-- which looks can go.
--
-- The journal: which call belongs to which change had to be read out of the
-- game's program one thing at a time, and what nobody looked up was not
-- shared and left no trace (the rocket's console: a field was read as its
-- state that the game never sets, report 20261218-222208; power gone in one
-- game and 30 s later in the others, nothing in any log, 20261218-222501).
-- So the DLL counts every call the game makes and keeps those of functions
-- called seldom (a button, a countdown, a door, power going; not a tick),
-- and they are written to the log with their time, in every player's game.
-- A report then shows what the game did on each side and when.
local M = {}

local CFG = {
    HOOK_EVERY = 10,    -- s between tries to hook what is not loaded yet
    -- { module, the function's path }
    WATCH = {
        { "ladders", "/Game/Blueprints/Props/BP_Ladder_Extendable.BP_Ladder_Extendable_C:Extend" },
        { "phone", "/Game/Blueprints/Modules/Utility/BP_Module_Boat_Phone.BP_Module_Boat_Phone_C:StartRinging" },
        { "phone", "/Game/Blueprints/Modules/Utility/BP_Module_Boat_Phone.BP_Module_Boat_Phone_C:StopRinging" },
        { "hoop", "/Game/AssetSets/CoreModularPieces/Decorations/DecoBlueprints/Interior/BP_BasketBall_Hoop.BP_BasketBall_Hoop_C:UpdateScoreboards" },
        { "hoop", "/Game/Blueprints/Modules/Utility/BP_ScoreBoard.BP_ScoreBoard_C:UpdateDistance" },
        { "terminals", "/Game/Blueprints/Modules/Utility/Screens/BP_Module_Terminal.BP_Module_Terminal_C:OnStyleChanged" },
        { "lamp", "/Game/Blueprints/Equipment/BP_Equipment_Headlight.BP_Equipment_Headlight_C:ToggleLight" },
        { "rocket", "/Game/Blueprints/Rocket/BP_Rocket_Functional.BP_Rocket_Functional_C:ToggleFuelHatch_01" },
        { "rocket", "/Game/Blueprints/Rocket/BP_Rocket_Functional.BP_Rocket_Functional_C:ToggleFuelHatch_02" },
        { "rocket", "/Game/Blueprints/Rocket/BP_Rocket_Functional.BP_Rocket_Functional_C:ToggleFuelHatch_03" },
        { "rocket", "/Game/Blueprints/Rocket/BP_Rocket_Functional.BP_Rocket_Functional_C:ToggleDoor" },
        -- The payload capsule put on or taken off (in the host's journal at
        -- 22:25:46 when a fabricated capsule was done, report 20261219-222626).
        { "rocket", "/Game/Blueprints/Rocket/BP_Rocket_Functional.BP_Rocket_Functional_C:SetRocketTopVisible" },
        -- The rocket's console: what the rocket binds to its state component's
        -- delegates (countdown started or stopped, its end, launch, return).
        { "rocket", "/Game/Blueprints/Rocket/BP_Rocket_Functional.BP_Rocket_Functional_C:OnRequestLaunchSequence" },
        { "rocket", "/Game/Blueprints/Rocket/BP_Rocket_Functional.BP_Rocket_Functional_C:OnAbortLaunchSequence" },
        { "rocket", "/Game/Blueprints/Rocket/BP_Rocket_Functional.BP_Rocket_Functional_C:OnRequestLaunch_Event" },
        { "rocket", "/Game/Blueprints/Rocket/BP_Rocket_Functional.BP_Rocket_Functional_C:OnLaunched_Event" },
        { "rocket", "/Game/Blueprints/Rocket/BP_Rocket_Functional.BP_Rocket_Functional_C:OnLanding_Event" },
        { "rocket", "/Game/Blueprints/Rocket/BP_Rocket_Functional.BP_Rocket_Functional_C:OnLanded_Event" },
        -- A socket joined, let go or turned (balance, in, out): the game's
        -- SetSocketDirectionType calls it on the module. In a guest's journal
        -- when they turned a mounted cable (23:54:37, report 20261221-235503).
        { "mounted", "/Script/Voyage.ConnectableInterface:ConnectionsChanged" },
    },
    -- The journal. Only with debug lines on (the host's setting).
    JOURNAL = {
        on = true,
        LEVEL = 2,      -- 1: calls through ProcessEvent; 2: a blueprint's calls of its own functions too
        -- Seldom: at most RARE calls in this window and the one before. First
        -- values, to be set from a session's log: a timer every 20 s or
        -- faster is out, a button pressed three times in a row is in.
        WINDOW = 60,    -- s
        RARE = 3,
        EVERY = 5,      -- s between two writes to the log
        PER_LINE = 12,  -- calls in one log line
        -- Classes whose calls are not written: weather and sky. In a minute
        -- of play recorded at the host (2026-12-18, 23:04) 154 functions
        -- were called at most three times; 37 of them were these, each
        -- game's own weather, and none a player's doing. Their number is
        -- said when the world is left.
        SKIP = { "^Ultra_Dynamic_", "^UDW_", "^UDS_", "^WeatherVolumeActor", "^BP_DynamicWeatherSpawner", "^BP_CloudMaskGenerator" },
    },
}
M.CFG = CFG

local log = require("log")
local hookedAt = {}     -- index in WATCH -> the function's address it was hooked at (kept over worlds)
local done, heard = {}, {}
local tryAt, left = -100, nil

local JR = { asked = false, on = false, at = -100, lost = 0, unjudged = 0, kept = 0, skipped = 0 }

function JR.skip(fn)
    for _, pat in ipairs(CFG.JOURNAL.SKIP) do
        if fn:find(pat) then return true end
    end
    return false
end

-- "HH:MM:SS Class:Function (object)", the same one in a row with its count.
function JR.write(list)
    local wall = os.time()
    local parts, last, n = {}, nil, 0
    local function flush()
        if last then parts[#parts + 1] = n > 1 and (last .. " x" .. n) or last end
        last, n = nil, 0
    end
    for _, e in ipairs(list) do
        if JR.skip(e[2]) then
            JR.skipped = JR.skipped + 1
            goto next
        end
        local text = string.format("%s %s (%s)", os.date("%H:%M:%S", math.floor(wall - e[1] + 0.5)), e[2], e[3])
        if text ~= last then flush() last = text end
        n = n + 1
        if #parts >= CFG.JOURNAL.PER_LINE then
            log.debug("game calls: %s", table.concat(parts, ", "))
            parts = {}
        end
        ::next::
    end
    flush()
    if #parts > 0 then log.debug("game calls: %s", table.concat(parts, ", ")) end
end

function JR.tick(t, native)
    local J = CFG.JOURNAL
    local want = J.on and log.debugOn == true
    if want ~= JR.on or not JR.asked then
        JR.asked = true
        local ok = native.journalOn and native.journalOn(want and J.LEVEL or 0, J.WINDOW, J.RARE)
        JR.on = want and ok == true
        if JR.on then
            log.debug("game calls: seldom ones are written here (at most %d in %d s, level %d)", J.RARE, 2 * J.WINDOW, J.LEVEL)
        end
    end
    if not JR.on or t - JR.at < J.EVERY then return end
    JR.at = t
    local list, lost, unjudged = native.journal()
    JR.kept, JR.lost, JR.unjudged = JR.kept + #list, JR.lost + lost, JR.unjudged + unjudged
    if #list > 0 then JR.write(list) end
    if lost > 0 then log.debug("game calls: %d more than the DLL keeps between two writes, not written", lost) end
end

local function on(i)
    local mod = CFG.WATCH[i][1]
    return function()
        heard[i] = (heard[i] or 0) + 1
        local ok, err = pcall(function() require(mod).soon() end)
        if not ok then log.error("game event for %s: %s", mod, tostring(err)) end
    end
end

-- Hooked once a class is loaded; again only when it was loaded anew at
-- another place. Without the DLL's hooks the modules look as before.
function M.tick(t)
    local native = package.loaded.native or require("native")
    if native.hooks() then JR.tick(t, native) end
    if left == 0 or t - tryAt < CFG.HOOK_EVERY then return end
    tryAt = t
    if not native.hooks() then left = 0 return end
    local n = 0
    for i, w in ipairs(CFG.WATCH) do
        if not done[i] then
            local f = StaticFindObject(w[2])
            if f and f:IsValid() then
                local addr = f:GetAddress()
                if hookedAt[i] == addr or native.onCall(w[2], on(i)) then
                    hookedAt[i], done[i] = addr, true
                    log.debug("game event: %s heard through the DLL (%s)", w[2]:match("[^:]+$"), w[1])
                end
            end
            if not done[i] then n = n + 1 end
        end
    end
    left = n
end

-- Leaving the world: how often each call was heard, for the reports.
function M.reset()
    local out = {}
    for i, w in ipairs(CFG.WATCH) do
        if heard[i] then out[#out + 1] = w[2]:match("[^:]+$") .. " " .. heard[i] end
    end
    if #out > 0 then log("game events heard in this world: %s", table.concat(out, ", ")) end
    if JR.kept > 0 or JR.lost > 0 or JR.unjudged > 0 then
        log("game calls in this world: %d written, %d of weather and sky left out, %d lost, %d of functions the DLL had no room to count",
            JR.kept - JR.skipped, JR.skipped, JR.lost, JR.unjudged)
    end
    JR.kept, JR.lost, JR.unjudged, JR.skipped, JR.at = 0, 0, 0, 0, -100
    done, heard, tryAt, left = {}, {}, -100, nil
end

function M.init(logFn) log = log.of(logFn) end

return M
