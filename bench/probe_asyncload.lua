-- Probe: can the engine load an asset in the background, called from Lua?
--
-- Run it ALONE in a test world, never in a session with others: copy this file
-- to ue4ss/Mods/CoopSync/io/main/cmd.lua while standing in the world. The mod
-- picks it up within a second (main.lua, the test engine). The result is in
-- ue4ss/Mods/CoopSync/io/main/asyncload_probe.txt, one line per step, written
-- before the step runs: after a crash the last line names the step.
--
-- What it does, with the engine's own functions only (KismetSystemLibrary):
--   1. MakeSoftObjectPath(path) and Conv_SoftObjPathToSoftObjRef: the engine
--      builds the soft reference, nothing is laid out by hand.
--   2. IsValidSoftObjectReference: the reference goes back into the engine as
--      a parameter, with a function that only reads it. Stops here if false.
--   3. LoadAsset (the Blueprint node "Async Load Asset") with no delegate and
--      Linkage -1: UE 5.8's LatentActionManager then calls nothing back.
--   4. Looks every frame whether the asset is there, and how long the frames
--      were meanwhile. An asset that does not come is loaded the old way
--      afterwards: that tells a wrong path from a load that does not work.
--      For comparison one more asset is loaded the old way only.
--
-- First run (2026-12-12): no crash, the call went through, the one asset
-- left to test never came, and nothing told why. Hence the engine's own text
-- of the reference (step 4) and the old load of the same path (step 6).
local UEHelpers = require("UEHelpers")

local OUT = "ue4ss/Mods/CoopSync/io/main/asyncload_probe.txt"
local CANDIDATES = {
    -- Seen in real play (the mod's logs): weapon and gear parts a fresh world
    -- has usually not loaded.
    "/Game/AssetSets/Weapons/Weapon_Liquid_01/Weapon_Liquid_01_B/Material/M_stock_01_Flamer.M_stock_01_Flamer",
    "/Game/AssetSets/Weapons/Weapon_Liquid_01/Weapon_Liquid_01_B/Material/M_Weapon_Receiver_Canister_01_B.M_Weapon_Receiver_Canister_01_B",
    "/Game/AssetSets/Weapons/Weapon_Liquid_01/Weapon_Liquid_01_B/Material/M_Weapon_Liquid_Receiver_01_B.M_Weapon_Liquid_Receiver_01_B",
    "/Game/AssetSets/Weapons/Weapon_Liquid_01/Weapon_Liquid_01_B/Material/M_Weapon_Liquid_Frame_01_B.M_Weapon_Liquid_Frame_01_B",
    "/Game/AssetSets/Weapons/Weapon_Liquid_01/Material/M_receiver.M_receiver",
    "/Game/AssetSets/Weapons/Weapon_Bolt_01/Weapon_bolt_rifle/Materials/BoltCustomPaint/boltriflePaints/M_Boltgun_762_receiver_Custom_Default.M_Boltgun_762_receiver_Custom_Default",
    "/Game/AssetSets/Weapons/Weapon_Bolt_01/Weapon_bolt_rifle/Materials/Rifle_Gun_Metal.Rifle_Gun_Metal",
    "/Game/AssetSets/Weapons/Weapon_Bolt_01/Weapon_bolt_rifle/Materials/M_bolt_rifle_grip.M_bolt_rifle_grip",
    "/Game/AssetSets/Weapons/Weapon_Bolt_01/Weapon_bolt_rifle/Utilities/SM_WeaponAmmoDisplay_2.SM_WeaponAmmoDisplay_2",
    "/Game/AssetSets/Weapons/Weapon_Electric_Rifle/Materials/M_Electric_barrel_01.M_Electric_barrel_01",
    "/Game/AssetSets/Weapons/Weapon_Electric_Rifle/Materials/M_grip_01.M_grip_01",
    "/Game/AssetSets/Weapons/Weapon_Electric_Rifle/Materials/M_receiver_window_01.M_receiver_window_01",
    "/Game/AssetSets/Weapons/Weapon_Electric_Rifle/Materials/M_Electric_Gun_Display.M_Electric_Gun_Display",
    "/Game/Characters/PlayerCharacter/PlayerPaints/Skull/MI_Scarf_Skull.MI_Scarf_Skull",
    "/Game/Characters/Backpack_Enemy_Robot_01_A/Materials/M_Backpack_Enemy_Robot_01_A.M_Backpack_Enemy_Robot_01_A",
    "/Game/AssetSets/Workshop/Bench_A/Meshes/SM_Bench_A_short.SM_Bench_A_short",
    "/Game/AssetSets/Workshop/Bench_A/Materials/M_Bench_A_Color_1.M_Bench_A_Color_1",
    "/Game/Animations/Rifle/AS_Rifle_Aim.AS_Rifle_Aim",
    "/Game/Animations/UTA/AnimSeq_Traversal_Ladder_Climb_Up_Loop.AnimSeq_Traversal_Ladder_Climb_Up_Loop",
    "/Game/Animations/Crafting/AnimationSequence_Survival_Build_Crafting_GenericMovements_Loop.AnimationSequence_Survival_Build_Crafting_GenericMovements_Loop",
}
-- How many are loaded in the background one after the other; the next one
-- not loaded is loaded the old way for comparison.
local TARGETS = 3
local BASELINE_S, LOAD_TIMEOUT_S, KEPT_AFTER_S = 1, 5, 5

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

local function loaded(path)
    local o = StaticFindObject(path)
    if o and o:IsValid() then return o end
    return nil
end

local function short(path) return path:match("[^%.]+$") or path end

-- Frame lengths between two looks, in ms.
local function gaps()
    local g = { last = os.clock(), n = 0, max = 0, over30 = 0 }
    function g.mark()
        local now = os.clock()
        local ms = (now - g.last) * 1000
        g.last, g.n = now, g.n + 1
        if ms > g.max then g.max = ms end
        if ms > 30 then g.over30 = g.over30 + 1 end
    end
    function g.text() return string.format("%d frames, longest %.1f ms, %d over 30 ms", g.n, g.max, g.over30) end
    return g
end

-- An error ends the probe with a line in the file, too.
local function guarded(fn)
    local ok, err = pcall(fn)
    if not ok then
        say("RESULT ERROR (no crash, the step refused): %s", tostring(err))
        Coop.done(err)
    end
end

local function each(untilFn, doneFn)
    local function step()
        guarded(function()
            if untilFn() then doneFn() else Coop.after(1, step) end
        end)
    end
    Coop.after(1, step)
end

local function main()
    say("probe: background loading, second version")

    local free = {}
    for _, path in ipairs(CANDIDATES) do
        if not loaded(path) then free[#free + 1] = path end
    end
    say("not loaded yet: %d of %d", #free, #CANDIDATES)
    if #free == 0 then
        say("RESULT nothing to test: every candidate is loaded already. Start the game anew, load the world and run the probe before anything else.")
        return
    end

    say("step 1: KismetSystemLibrary and player controller")
    local ksl = UEHelpers.GetKismetSystemLibrary()
    local pc = UEHelpers.GetPlayerController()
    if not (ksl and ksl:IsValid() and pc and pc:IsValid()) then
        say("RESULT stopped: no KismetSystemLibrary or player controller (are you in a world?)")
        return
    end

    -- What UE4SS made of a value, for the file.
    local function show(v, depth)
        if type(v) == "table" then
            if (depth or 0) >= 3 then return "{...}" end
            local parts = {}
            for k, x in pairs(v) do parts[#parts + 1] = tostring(k) .. "=" .. show(x, (depth or 0) + 1) end
            table.sort(parts)
            return "{" .. table.concat(parts, ", ") .. "}"
        end
        if type(v) == "userdata" then
            local ok, text = pcall(function() return v:ToString() end)
            if ok and type(text) == "string" then return "<" .. text .. ">" end
            return "<userdata>"
        end
        return tostring(v)
    end

    -- The soft reference for a path, or nil with the reason in the file.
    local function reference(path)
        say("step 2: MakeSoftObjectPath(%s)", short(path))
        local softPath = ksl:MakeSoftObjectPath(path)
        say("step 2 ok: %s", show(softPath))
        say("step 3: Conv_SoftObjPathToSoftObjRef")
        local ref = ksl:Conv_SoftObjPathToSoftObjRef(softPath)
        say("step 3 ok: %s", type(ref))
        say("step 4: the reference back into the engine (IsValidSoftObjectReference, Conv_SoftObjectReferenceToString)")
        local valid = ksl:IsValidSoftObjectReference(ref)
        local text = ksl:Conv_SoftObjectReferenceToString(ref)
        if type(text) ~= "string" then text = show(text):gsub("^<(.*)>$", "%1") end
        say("step 4 ok: valid %s, the engine reads it as %s", tostring(valid), tostring(text))
        if valid ~= true then say("the engine does not see a path in the reference") return nil end
        if text ~= path then say("NOT the path asked for (%s), trying the load all the same", path) end
        if loaded(path) then say("building the reference already loaded the asset") return nil end
        return ref
    end

    Coop.wait((BASELINE_S + (LOAD_TIMEOUT_S + 2) * TARGETS + KEPT_AFTER_S + 30) * 1000)

    local results, first = {}, nil

    local function finish()
        local works, fails = 0, 0
        for _, r in ipairs(results) do if r.ok then works = works + 1 else fails = fails + 1 end end
        local lines = {}
        for _, r in ipairs(results) do lines[#lines + 1] = r.text end
        say("RESULT %s: %d of %d loaded in the background. %s", works > 0 and fails == 0 and "WORKS" or works > 0 and "PARTLY" or "DOES NOT WORK",
            works, #results, table.concat(lines, " | "))
        Coop.done()
    end

    local function keptCheck()
        if not first then return finish() end
        local at = os.clock()
        each(function() return os.clock() - at >= KEPT_AFTER_S end, function()
            say("%d s later the first background asset is %s", KEPT_AFTER_S, loaded(first) and "still there" or "gone again (unloaded)")
            finish()
        end)
    end

    local function compareSync(path)
        if not path or loaded(path) then
            say("no asset left to compare with the old way")
            return keptCheck()
        end
        say("step 7: the old way for comparison, LoadAsset(%s)", short(path))
        local t0 = os.clock()
        local ok, res = pcall(LoadAsset, path)
        say("step 7 ok: the old LoadAsset held the game for %.1f ms (%s)", (os.clock() - t0) * 1000,
            ok and (loaded(path) and "loaded" or "not loaded") or tostring(res))
        keptCheck()
    end

    local function request(i)
        local path = free[i]
        if i > TARGETS or not path then return compareSync(path) end
        say("asset %d: %s", i, path)
        local ref, why = reference(path)
        if not ref then
            results[#results + 1] = { ok = false, text = short(path) .. ": " .. (why or "no reference") }
            return request(i + 1)
        end
        say("step 5: LoadAsset in the background")
        local t0 = os.clock()
        ksl:LoadAsset(pc, ref, nil, { Linkage = -1, UUID = 715000 + i, CallbackTarget = pc })
        local callMs = (os.clock() - t0) * 1000
        say("step 5 ok: the call took %.1f ms, asset %s", callMs, loaded(path) and "there at once" or "not there yet")
        local g, found = gaps(), nil
        each(function()
            g.mark()
            found = loaded(path)
            return found ~= nil or os.clock() - t0 >= LOAD_TIMEOUT_S
        end, function()
            local waited = (os.clock() - t0) * 1000
            if found then
                first = first or path
                say("step 6 ok: there after %.0f ms; meanwhile %s", waited, g.text())
                results[#results + 1] = { ok = true, text = string.format("%s: call %.1f ms, there after %.0f ms, longest frame %.1f ms",
                    short(path), callMs, waited, g.max) }
            else
                say("step 6: not there after %d s; meanwhile %s", LOAD_TIMEOUT_S, g.text())
                local s0 = os.clock()
                local ok, res = pcall(LoadAsset, path)
                local old = ok and (loaded(path) and "loads the old way" or "does not load the old way either: wrong path") or tostring(res)
                say("step 6: the same path the old way: %s (%.1f ms)", old, (os.clock() - s0) * 1000)
                results[#results + 1] = { ok = false, text = short(path) .. ": never came, " .. old }
            end
            request(i + 1)
        end)
    end

    say("baseline: %d s of frames before anything is loaded", BASELINE_S)
    local base, baseAt = gaps(), os.clock()
    each(function()
        base.mark()
        return os.clock() - baseAt >= BASELINE_S
    end, function()
        say("baseline: %s", base.text())
        request(1)
    end)
end

guarded(main)
