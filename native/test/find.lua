-- CoopNativeFind in the host: by path through UE4SS' object tables.
local function check(ok, what) if not ok then error("failed: " .. tostring(what), 2) end end

local a = FakeMake("actor")
FakePath(a, "/Game/Maps/World.World:PersistentLevel.Door_1")
check(CoopNativeFind("/Game/Maps/World.World:PersistentLevel.Door_1") == a, "found")
check(CoopNativeFind("/Game/Maps/World.World:PersistentLevel.Door_2") == nil, "not there: nil")
check(CoopNativeFind("") == false and CoopNativeFind("/Game/T\xC3\xBCr") == false, "not answered: false")
for _, loading in ipairs({ 0x200, 0x400, 0x1000, 0x2000 }) do
    FakeFlags(a, loading | 0x8)
    check(CoopNativeFind("/Game/Maps/World.World:PersistentLevel.Door_1") == nil, "still loading: nil")
end
-- Its own flags gone, the rest of its package still loading (a blueprint class
-- before its functions): said as loading, not as "not there".
for _, internal in ipairs({ 0x08000000, 0x00400000, 0x04000000 }) do
    FakeFlags(a, 0x8, internal)
    local o, loading = CoopNativeFind("/Game/Maps/World.World:PersistentLevel.Door_1")
    check(o == nil and loading == true, "its package still loading: nil, true")
end
check(select("#", CoopNativeFind("/Game/Maps/World.World:PersistentLevel.Door_2")) == 1, "not there: nil alone")
FakeFlags(a, 0x8, 0x00100000)
check(CoopNativeFind("/Game/Maps/World.World:PersistentLevel.Door_1") == a, "loaded: found")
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
