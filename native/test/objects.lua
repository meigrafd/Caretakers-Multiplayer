-- objects.hpp in the host: handles, FindFirstOf kept, the setters.
local function check(ok, what) if not ok then error("failed: " .. what, 2) end end

local actor = FakeMake("actor")
local h = CoopNativeHold(actor)
check(h and h > 0, "hold")
check(CoopNativeAlive(h) == true, "alive")
check(CoopNativeObject(h) == actor, "object back")
check(CoopNativeSet(h, 1, 1.5, -2, 3e5, 10, 200.25, -30, true) == true, "actor setter")
local name, x, y, z, p, yw, r, tp, calls = FakeLast()
check(name == "K2_SetActorLocationAndRotation" and x == 1.5 and y == -2 and z == 3e5, "location")
check(p == 10 and yw == 200.25 and r == -30 and tp == true and calls == 1, "rotation and teleport")

-- A component: relative, world, relative rotation only.
local comp = FakeMake("comp")
local c = CoopNativeHold(comp)
check(CoopNativeSet(c, 2, 1, 2, 3, 4, 5, 6, false) == true, "relative")
name, x, y, z, p, yw, r, tp = FakeLast()
check(name == "K2_SetRelativeLocationAndRotation" and z == 3 and r == 6 and tp == false, "relative values")
check(CoopNativeSet(c, 3, 7, 8, 9, 1, 2, 3, true) == true, "world")
check(select(1, FakeLast()) == "K2_SetWorldLocationAndRotation", "world name")
check(CoopNativeSet(c, 4, 0, 0, 0, 11, 22, 33, true) == true, "relative rotation")
name, x, y, z, p, yw, r = FakeLast()
check(name == "K2_SetRelativeRotation" and p == 11 and yw == 22 and r == 33, "relative rotation values")

-- Not for this object: an actor setter on a component, a vector of floats,
-- a class without the function, a setter number out of range.
check(CoopNativeSet(c, 1, 0, 0, 0, 0, 0, 0, true) == false, "actor setter on a component")
-- A value that is missing or no finite number: nothing is set (it was read as
-- 0 with all after it, the object went to the world's origin).
check(CoopNativeSet(c, 3, 7, nil, 9, 1, 2, 3, true) == false, "a nil among the numbers")
check(CoopNativeSet(c, 3, 7, 8, 9, 1, 2) == false, "a number short")
check(CoopNativeSet(c, 3, 7, 8, 0 / 0, 1, 2, 3, true) == false, "not a number")
check(CoopNativeSet(c, 3, 7, 8, math.huge, 1, 2, 3, true) == false, "infinite")
check(CoopNativeSet(CoopNativeHold(FakeMake("floaty")), 1, 0, 0, 0, 0, 0, 0, true) == false, "floats refused")
check(CoopNativeSet(CoopNativeHold(FakeMake("bare")), 1, 0, 0, 0, 0, 0, 0, true) == false, "no function")
check(CoopNativeSet(h, 9, 0, 0, 0, 0, 0, 0, true) == false, "setter out of range")

-- Gone: the handle answers nil, never the freed object.
FakeKill(actor)
check(CoopNativeAlive(h) == false and CoopNativeObject(h) == nil, "gone")
local before = select(9, FakeLast())
check(CoopNativeSet(h, 1, 0, 0, 0, 0, 0, 0, true) == nil, "set on a gone object")
check(select(9, FakeLast()) == before, "nothing called for a gone object")
check(CoopNativeHold(actor) == nil, "no handle for a gone object")
check(CoopNativeHold(12) == nil and CoopNativeHold("x") == nil, "no handle for a bad address")

-- Put aside: the game renames an actor it unloads to a GUID and leaves its
-- component's own name; both are gone then, though valid. Another name (one
-- the game gives a thing it keeps) is still the same object, not its path.
local level = FakeMake("bare") FakeName(level, "PersistentLevel")
local function part()
    local a, m = FakeMake("actor"), FakeMake("comp")
    FakeName(a, "BP_SUModule_Battery_C-584540013", level) FakeName(m, "ModuleComponent", a)
    return a, m, CoopNativeHold(a), CoopNativeHold(m)
end
local a1, m1, ha, hm = part()
check(CoopNativeObject(hm, true) == m1 and CoopNativeObject(ha, true) == a1, "same path")
FakeName(a1, "0658339644964EB9958458A15995C726", level)
check(CoopNativeAlive(hm) == false and CoopNativeObject(hm) == nil, "a part of what was put aside")
check(CoopNativeAlive(ha) == false and CoopNativeSet(ha, 1, 0, 0, 0, 0, 0, 0, true) == nil, "put aside")
local a2, m2, hb, hn = part()
FakeName(a2, "BP_SUModule_Battery_C-584540014", level)
check(CoopNativeObject(hn) == m2 and CoopNativeObject(hb) == a2, "renamed and kept")
check(CoopNativeObject(hn, true) == nil and CoopNativeObject(hb, true) == nil, "not at its path any more")
check(CoopNativeObject(hn, true) == nil and CoopNativeAlive(hn) == true, "and stays so")
FakeName(a2, "0658339644964EB9958458A15995C72", level)
check(CoopNativeAlive(hn) == true, "31 digits are no GUID")
FakeName(a2, "0658339644964EB9958458A15995C72G", level)
check(CoopNativeAlive(hn) == true, "a G is no hex digit")
-- One found with such a name is what it is (an asset may be named so).
local g = FakeMake("actor") FakeName(g, "0658339644964EB9958458A15995C726", level)
check(CoopNativeAlive(CoopNativeHold(g)) == true, "named so from the start")
for _, x in ipairs({ ha, hm, hb, hn }) do CoopNativeDrop(x) end

-- Dropped handles are used again.
CoopNativeDrop(c)
local again = CoopNativeHold(FakeMake("comp"))
check(again == c, "slot used again")

-- FindFirstOf once while the object lives, again once it is gone.
local sub = FakeMake("sub")
check(CoopNativeFirst("VoyagePersistentSubsystem") == sub, "first")
local finds = select(10, FakeLast())
for _ = 1, 100 do CoopNativeFirst("VoyagePersistentSubsystem") end
check(select(10, FakeLast()) == finds, "kept, not looked up again")
FakeKill(sub)
check(CoopNativeFirst("VoyagePersistentSubsystem") == nil, "gone subsystem")
check(CoopNativeFirst("Nothing") == nil, "unknown class")

-- Cost of one call through Lua into the setter (the game's part is not in it).
local t0 = CoopNativeTime()
local hc = CoopNativeHold(FakeMake("actor"))
for i = 1, 100000 do CoopNativeSet(hc, 1, i, i, i, 0, i, 0, true) end
print(string.format("set: %.2f us a call", (CoopNativeTime() - t0) / 100000))
local hm2 = select(4, part())
t0 = CoopNativeTime()
for _ = 1, 100000 do CoopNativeAlive(hm2) end
print(string.format("alive: %.3f us a call", (CoopNativeTime() - t0) / 100000))
print("done")
