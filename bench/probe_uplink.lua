-- Probe, read only: what the uplink towers (navigation beacons) loaded in
-- this game hold. For the test of uplink.lua's switched-off part: run it in
-- the host's and in a guest's game before and after one of them charges and
-- activates a tower, and compare.
--
-- Copy this file to ue4ss/Mods/CoopSync/io/main/cmd.lua while standing in
-- the world, near a tower. The result is in
-- ue4ss/Mods/CoopSync/io/main/uplink_probe.txt. It changes nothing: it reads
-- the three flags the tower's own blueprint declares (UplinkCharged,
-- UplinkActivated, bIsCharging) and its switch's IsLocked.
local OUT = "ue4ss/Mods/CoopSync/io/main/uplink_probe.txt"
os.remove(OUT)
local function say(fmt, ...)
    local f = io.open(OUT, "a")
    if f then f:write(string.format(fmt, ...), "\n") f:close() end
end

local towers = FindAllOf("BP_Uplink_Tower_V2_C") or {}
say("%d tower(s) loaded", #towers)
for _, t in ipairs(towers) do
    local ok, err = pcall(function()
        if not t:IsValid() then return end
        local path = t:GetFullName():match("%S+%s+(%S+)")
        local sw = t.Switch
        local locked = sw ~= nil and sw:IsValid() and tostring(sw.IsLocked) or "no switch"
        say("%s  charged=%s activated=%s charging=%s switchLocked=%s", path, tostring(t.UplinkCharged),
            tostring(t.UplinkActivated), tostring(t.bIsCharging), locked)
    end)
    if not ok then say("error: %s", tostring(err)) end
end
say("done")
