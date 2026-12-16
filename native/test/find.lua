-- CoopNativeFind in the host: by path through UE4SS' object tables.
local function check(ok, what) if not ok then error("failed: " .. tostring(what), 2) end end

local a = FakeMake("actor")
FakePath(a, "/Game/Maps/World.World:PersistentLevel.Door_1")
check(CoopNativeFind("/Game/Maps/World.World:PersistentLevel.Door_1") == a, "found")
check(CoopNativeFind("/Game/Maps/World.World:PersistentLevel.Door_2") == nil, "not there: nil")
check(CoopNativeFind("") == false and CoopNativeFind("/Game/T\xC3\xBCr") == false, "not answered: false")
FakeKill(a)
check(CoopNativeFind("/Game/Maps/World.World:PersistentLevel.Door_1") == nil, "gone: nil")
-- UE4SS' tables not in use: not answered, and not asked.
local asked = FakeTables(false)
check(CoopNativeFind("/Game/Maps/World.World:PersistentLevel.Door_2") == false, "no tables: false")
check(FakeTables(true) == asked, "the tables were not asked")
check(CoopNativeFind("/Game/Maps/World.World:PersistentLevel.Door_2") == nil, "tables back")
local N = 200000
local t0 = CoopNativeTime()
for _ = 1, N do CoopNativeFind("/Game/Maps/World.World:PersistentLevel.Door_2") end
print(string.format("find: %.2f us a lookup that finds nothing", (CoopNativeTime() - t0) / N))
print("done")
