-- settings.hpp in the host: the pawn saves Number (4 bytes), Pair (2 x 4) and
-- Timer (named as state); Wide is not saved, SavedByActor is the base Actor's.
local function check(ok, what) if not ok then error("failed: " .. tostring(what), 2) end end

local a, b, plain = FakeMake("pawn"), FakeMake("pawn"), FakeMake("comp")
check(CoopNativeSettingsIgnore("Timer;Runtime") == 2, "two names")
check(CoopNativeSettingsWatch(12, 1) == nil, "no address")
check(CoopNativeSettingsWatch(a, 0) == nil, "no tag")
check(CoopNativeSettingsWatch(plain, 9) == 0 and CoopNativeSettingsCount() == 0, "nothing saved, not watched")
check(CoopNativeSettingsWatch(a, 1) == 2, "two compared")
check(CoopNativeSettingsNames(1) == "Number;Pair", "names: " .. tostring(CoopNativeSettingsNames(1)))
check(CoopNativeSettingsWatch(b, 2) == 2 and CoopNativeSettingsCount() == 2, "two watched")
check(CoopNativeSettingsLook(1) == "", "nothing changed")
check(select("#", CoopNativeSettingsScan(1000)) == 0, "a scan finds nothing")

-- Changed, told once; the second element of an array counts too.
FakePoke(a, "Number", 7)
check(CoopNativeSettingsLook(1) == "Number" and CoopNativeSettingsLook(1) == "", "told once")
FakePoke(a, "Pair", 5, 1)
FakePoke(b, "Number", 3)
local t1, n1, t2, n2, more = CoopNativeSettingsScan(1000)
check(t1 == 1 or t1 == 2, "a tag")
local got = { [t1] = n1, [t2] = n2 }
check(got[1] == "Pair" and got[2] == "Number" and more == nil, "both told")
check(select("#", CoopNativeSettingsScan(1000)) == 0, "and kept")

-- State, what the game does not save and the base Actor's are never told.
FakePoke(a, "Timer", 1)
FakePoke(a, "Wide", 1)
FakePoke(a, "SavedByActor", 1)
check(CoopNativeSettingsLook(1) == "", "not a setting")

-- No time: one actor a call, the next one at the next call.
FakePoke(a, "Number", 8)
FakePoke(b, "Number", 8)
local x = CoopNativeSettingsScan(0)
local y = CoopNativeSettingsScan(0)
check(x and y and x ~= y, "goes round: " .. tostring(x) .. " " .. tostring(y))

-- Watched anew under another tag: the old one is let go, the state now counts.
FakePoke(a, "Number", 9)
check(CoopNativeSettingsWatch(a, 5) == 2 and CoopNativeSettingsCount() == 2, "one watch per actor")
check(CoopNativeSettingsLook(1) == nil and CoopNativeSettingsLook(5) == "", "the new tag")

-- Gone: told with nil once, then no more.
FakeKill(b)
local tag, names = CoopNativeSettingsScan(1000)
check(tag == 2 and names == nil, "gone")
check(CoopNativeSettingsCount() == 1 and select("#", CoopNativeSettingsScan(1000)) == 0, "told once")
CoopNativeSettingsDrop(5)
CoopNativeSettingsDrop(5)
check(CoopNativeSettingsCount() == 0, "dropped")
check(FakeValues() == 0, "every copy taken apart: " .. FakeValues())

-- The cost.
for i = 1, 200 do CoopNativeSettingsWatch(FakeMake("pawn"), i) end
local t0 = CoopNativeTime()
for _ = 1, 100 do CoopNativeSettingsScan(1000000) end
print(string.format("settings: %.2f us an actor", (CoopNativeTime() - t0) / 20000))
for i = 1, 200 do CoopNativeSettingsDrop(i) end
check(FakeValues() == 0, "every copy taken apart at the end")
-- The store's hash, as net.lua's Lua one gives it (FNV-1a's published values).
check(CoopNativeFnv("") == 0x811c9dc5 and CoopNativeFnv("a") == 0xe40c292c and CoopNativeFnv("foobar") == 0xbf9cf968, "hash")
print("done")
