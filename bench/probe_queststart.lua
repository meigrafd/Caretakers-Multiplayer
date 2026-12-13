-- Probe: does VoyageQuestSubsystem.StartQuest with an empty state start a
-- quest the way the game does? quests.lua calls it when another player got a
-- quest (queststart).
--
-- Run it ALONE in a test world and do not save that world afterwards: it
-- starts one quest the world has not started yet. Copy this file to
-- ue4ss/Mods/CoopSync/io/main/cmd.lua while standing in the world. The result
-- is in ue4ss/Mods/CoopSync/io/main/queststart_probe.txt, one line per step,
-- written before the step runs.
--
-- It reads the quest states exactly as quests.lua does every 3 s (named
-- fields only), lists the quest assets that are loaded, and starts the first
-- one (by name) that is not in the player's state or is Available there.
local OUT = "ue4ss/Mods/CoopSync/io/main/queststart_probe.txt"
local STATUS = { [0] = "None", "Available", "Unavailable", "Starting", "InProgress", "Ready", "Completed", "Failed", "Aborted" }
local AFTER_S = 4

os.remove(OUT)
local function say(fmt, ...)
    local line = string.format(fmt, ...)
    local f = io.open(OUT, "a")
    if f then
        f:write(string.format("%9.3f  %s\n", os.clock(), line))
        f:close()
    end
    Coop.say("%s", line)
end

local function guarded(fn)
    local ok, err = pcall(fn)
    if not ok then
        say("RESULT ERROR (no crash, the step refused): %s", tostring(err))
        Coop.done(err)
    end
end

local function pc() return require("UEHelpers").GetPlayerController() end

-- quest name -> "Status tasks", as quests.lua reads it.
local function read()
    local out = {}
    pc().PlayerState.PlayerGameProgress.Quests.QuestState:ForEach(function(k, v)
        local name = k:get().PrimaryAssetName:ToString()
        local d = v:get()
        local tasks = {}
        d.TaskProgress:ForEach(function(i, n) tasks[#tasks + 1] = i:get() .. "=" .. n:get() end)
        table.sort(tasks)
        out[name] = (STATUS[d.Status] or tostring(d.Status)) .. (#tasks > 0 and (" " .. table.concat(tasks, ",")) or "")
    end)
    return out
end

local function main()
    say("probe: starting a quest on another player's word")
    say("step 1: the player's quest states")
    local before = read()
    local names = {}
    for name in pairs(before) do names[#names + 1] = name end
    table.sort(names)
    for _, name in ipairs(names) do say("  %s: %s", name, before[name]) end

    say("step 2: the quest assets that are loaded")
    local assets = {}
    for _, q in ipairs(FindObjects(0, "VoyageQuest", "", 0, 0, false) or {}) do
        local ok, name = pcall(function()
            if q:IsValid() and not q:GetFullName():find("Default__", 1, true) then return q:GetFName():ToString() end
        end)
        if ok and name then assets[name] = q end
    end
    local free = {}
    for name in pairs(assets) do
        local status = before[name] and before[name]:match("^%S+")
        if status == nil or status == "Available" then free[#free + 1] = name end
    end
    table.sort(free)
    say("step 2 ok: %d assets, not started yet: %s", (function() local n = 0 for _ in pairs(assets) do n = n + 1 end return n end)(),
        #free > 0 and table.concat(free, ", ") or "none")
    if #free == 0 then
        say("RESULT nothing to test: every loaded quest is started or finished in this world. Use a newer or fresh world.")
        return
    end
    say("step 3: the quest subsystem")
    local sub = FindFirstOf("VoyageQuestSubsystem")
    if not (sub and sub:IsValid()) then
        say("RESULT stopped: no VoyageQuestSubsystem")
        return
    end

    -- A quest the game itself would let the player accept (CanAcceptQuest with
    -- the prerequisites checked), of the main line first. The runs before
    -- (2026-12-12) took 01_FindRespawnChamber and Access_The_Seed_Chamber,
    -- whose prerequisites were not met, and no call started them. The case
    -- from the session: "Echoes in the Grave" finished by one player unlocked
    -- "Seeds of the Future" for that player only.
    say("step 3b: which of them the game lets the player accept")
    local can, cannot = {}, {}
    for _, n in ipairs(free) do
        if n:find("^DA_Quest_") then
            local ok, yes = pcall(function() return sub:CanAcceptQuest(pc(), assets[n], true) end)
            if ok and yes == true then can[#can + 1] = n else cannot[#cannot + 1] = n .. (ok and "" or " (refused)") end
        end
    end
    say("step 3b ok: can be accepted: %s", #can > 0 and table.concat(can, ", ") or "none")
    local name = can[1]
    if not name then
        for _, prefix in ipairs({ "^DA_Quest_Main_NEW_", "^DA_Quest_New_Main_", "^DA_Quest_CU", "^DA_Quest_", "" }) do
            for _, n in ipairs(free) do
                if n:find(prefix) then name = n break end
            end
            if name then break end
        end
        say("none can be accepted here: trying %s all the same", name)
    end
    local quest = assets[name]

    -- The ways to start it, tried one after the other on the same quest until
    -- one shows in the player's state. Status 3 is Starting, 4 InProgress.
    local WAYS = {
        { "BeginQuest", function() sub:BeginQuest(pc(), quest) end },
        { "StartQuest with an empty state", function() sub:StartQuest(pc(), quest, {}) end },
        { "StartQuestByName, prerequisites not checked", function() sub:StartQuestByName(pc(), name, {}, false) end },
        { "StartQuest with the state Starting", function() sub:StartQuest(pc(), quest, { Status = 3 }) end },
        { "StartQuest with the state InProgress", function() sub:StartQuest(pc(), quest, { Status = 4 }) end },
    }
    Coop.wait((AFTER_S + 2) * #WAYS * 1000 + 20000)

    local function try(i)
        local way = WAYS[i]
        if not way then
            say("RESULT DOES NOT START: none of the %d ways put %s into the player's state", #WAYS, name)
            return Coop.done()
        end
        say("step 4.%d: %s (%s)", i, way[1], name)
        local t0 = os.clock()
        local ok, err = pcall(way[2])
        say("step 4.%d %s: %.1f ms", i, ok and "ok" or ("refused: " .. tostring(err)), (os.clock() - t0) * 1000)
        local function later()
            guarded(function()
                if os.clock() - t0 < AFTER_S then return Coop.after(200, later) end
                local now = read()
                for n, st in pairs(now) do
                    if before[n] ~= st then say("  %s: %s -> %s", n, before[n] or "new", st) end
                end
                local status = now[name] and now[name]:match("^%S+")
                if status == "Starting" or status == "InProgress" or status == "Ready" then
                    say("RESULT WORKS with way %d (%s): %s is %s now. Look whether it shows in the quest log like a quest you got yourself.",
                        i, way[1], name, now[name])
                    return Coop.done()
                end
                say("step 4.%d: %s later %s is %s", i, AFTER_S .. " s", name, now[name] or "still not in the player's state")
                before = now
                try(i + 1)
            end)
        end
        Coop.after(200, later)
    end
    try(1)
end

guarded(main)
