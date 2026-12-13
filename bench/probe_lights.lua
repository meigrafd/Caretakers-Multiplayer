-- Probe: which lights does a player carry or use, and do the jet ski light and
-- the glow stick show the same in every game? lamp.lua shows only the head
-- light of the other players.
--
-- Reads only, changes nothing: safe in any world, alone or in a session.
-- Copy this file to ue4ss/Mods/CoopSync/io/main/cmd.lua while standing in the
-- world. For 90 s it writes, once a second, what changed to
-- ue4ss/Mods/CoopSync/io/main/lights_probe.txt.
--
-- What to do meanwhile:
--   * switch the head light on and off once,
--   * throw a glow stick, walk away from it and back,
--   * get on a jet ski, drive a little, get off.
-- In a session: a guest runs it while the host throws a glow stick and walks
-- to it, so the file says whether the host's figure here wakes it.
--
-- Fields read are the ones named in the header dump (BP_Glowstick.hpp,
-- BP_JetSkiLight.hpp, BP_LightBase.hpp, VoyageEquipmentActor); no loop over a
-- broad base class, FindAllOf only on the two classes themselves.
local OUT = "ue4ss/Mods/CoopSync/io/main/lights_probe.txt"
local RUN_S, EVERY_MS = 90, 1000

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

local function pc() return require("UEHelpers").GetPlayerController() end

local function valid(o) return o and o.IsValid and o:IsValid() end
local function cls(a) return a:GetClass():GetFName():ToString() end
local function short(a)
    local ok, n = pcall(function() return a:GetFName():ToString() end)
    return ok and n or "?"
end
local function where(a)
    local ok, v = pcall(function() return a:K2_GetActorLocation() end)
    return ok and v or nil
end
local function dist(a, b)
    if not (a and b) then return nil end
    local dx, dy, dz = a.X - b.X, a.Y - b.Y, a.Z - b.Z
    return math.sqrt(dx * dx + dy * dy + dz * dz) / 100
end
local function m(d) return d and string.format("%.1f m", d) or "-" end

local function lightText(c)
    if not valid(c) then return "no light" end
    local ok, t = pcall(function()
        return string.format("%s %.0f", c:IsVisible() and "visible" or "hidden", c.Intensity or -1)
    end)
    return ok and t or "unreadable"
end

-- The other players' figures here (peers.lua), for the distance to a glow stick.
local function puppets()
    local out = {}
    local ok, peers = pcall(require, "peers")
    if not (ok and type(peers) == "table" and peers.puppet) then return out end
    for id = 1, 8 do
        local okP, p = pcall(peers.puppet, id)
        if okP and valid(p) then out[#out + 1] = { id = id, at = where(p) } end
    end
    return out
end

local function wornLights()
    local lines = {}
    local pawn = pc().Pawn
    if not valid(pawn) then return { "no pawn" } end
    local equip = StaticFindObject("/Script/Voyage.VoyageEquipmentActor")
    local spotClass = StaticFindObject("/Script/Engine.SpotLightComponent")
    local att = {}
    pawn:GetAttachedActors(att, true, false)
    for _, x in ipairs(att) do
        local a = x.get and x:get() or x
        if valid(a) then
            local isEq = valid(equip) and a:IsA(equip) or false
            local cs = valid(spotClass) and a:K2_GetComponentsByClass(spotClass) or {}
            if #cs > 0 or cls(a):lower():find("light", 1, true) then
                local parts = {}
                for _, e in ipairs(cs) do parts[#parts + 1] = lightText(e.get and e:get() or e) end
                -- The actor's own name too: several head lights of one class can hang on a pawn.
                lines[#lines + 1] = string.format("worn %s %s (equipment %s): %d spot light(s) %s",
                    cls(a), short(a), tostring(isEq), #cs, table.concat(parts, ", "))
            end
        end
    end
    if #lines == 0 then lines[1] = "worn: no light" end
    return lines
end

local function jetSkiLights()
    local lines = {}
    local me = where(pc().Pawn)
    for _, l in ipairs(FindAllOf("BP_JetSkiLight_C") or {}) do
        if valid(l) then
            local ok, t = pcall(function()
                local parent = l:GetAttachParentActor()
                local linked = l.LinkedModule
                return string.format("jet ski light %s on %s, %s: %s, power needed %s, from parent %s, linked %s",
                    short(l), valid(parent) and cls(parent) or "nothing", m(dist(me, where(l))),
                    lightText(l.RectLight), tostring(l.RequiresPower), tostring(l.UseAttachParentModulePower),
                    valid(linked) and cls(linked) or "none")
            end)
            lines[#lines + 1] = ok and t or ("jet ski light " .. short(l) .. ": " .. tostring(t))
        end
    end
    if #lines == 0 then lines[1] = "jet ski light: none loaded" end
    return lines
end

local function glowSticks()
    local lines = {}
    local me = where(pc().Pawn)
    local others = puppets()
    for _, g in ipairs(FindAllOf("BP_Glowstick_C") or {}) do
        if valid(g) then
            local at = where(g)
            local near = {}
            for _, p in ipairs(others) do near[#near + 1] = string.format("player %d %s", p.id, m(dist(p.at, at))) end
            local ok, t = pcall(function()
                return string.format("glow stick %s: awake %s, overlapping %s, wake by nearness %s, under water %s, radius %.0f; light %s; me %s%s",
                    short(g), tostring(g.StickAwake), tostring(g.Overlapping), tostring(g.EnableProximityWake),
                    tostring(g.EnableUnderwaterWake), g.ActivationRadius or -1, lightText(g.PointLight),
                    m(dist(me, at)), #near > 0 and (", " .. table.concat(near, ", ")) or "")
            end)
            lines[#lines + 1] = ok and t or ("glow stick " .. short(g) .. ": " .. tostring(t))
        end
    end
    if #lines == 0 then lines[1] = "glow stick: none loaded" end
    return lines
end

-- Each line is keyed by what it is about; only changes are written. Distances
-- are left out of the comparison (they change every step while walking).
local last = {}
local function report(lines)
    for _, l in ipairs(lines) do
        local key = l:match("^(.-):") or l
        local cmp = l:gsub("[%d.]+ m", "")
        if last[key] ~= cmp then
            last[key] = cmp
            say("%s", l)
        end
    end
end

say("probe: lights the players carry or use, %d s", RUN_S)
Coop.wait(RUN_S * 1000 + 15000)
local t0 = os.time()
local function step()
    local ok, err = pcall(function()
        report(wornLights())
        report(jetSkiLights())
        report(glowSticks())
    end)
    if not ok then
        say("RESULT ERROR (no crash, the step refused): %s", tostring(err))
        return Coop.done(err)
    end
    if os.time() - t0 >= RUN_S then
        say("RESULT done: send me this file")
        return Coop.done()
    end
    Coop.after(EVERY_MS, step)
end
step()
