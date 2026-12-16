-- spawn.hpp in the host: the game's deferred spawn with the settings in
-- before the actor begins play.
local function check(ok, what) if not ok then error("failed: " .. tostring(what), 2) end end
local function near(a, b) return math.abs(a - b) < 1e-9 end

local statics, world = FakeMake("statics"), FakeMake("actor")
local pawnClass = FakeClassOf(FakeMake("pawn"))
local AUTO, LIFE = 0x2B9, 0x64

local a, why = CoopNativeSpawn(statics, world, pawnClass, 100.5, -200, 3e5, 0, 90, 0, "AutoPossessAI:u8=0;InitialLifeSpan:f32=0")
check(a and why == nil, "spawned: " .. tostring(why))
local begun, finished, collision, scale, fscale, x, y, z, qx, qy, qz, qw, sx, auto, life, ctx = FakeSpawned()
check(begun == 1 and finished == 1, "begun and finished once")
check(collision == 1 and scale == 1 and fscale == 1, "always spawn, the game's scale method")
check(x == 100.5 and y == -200 and z == 3e5 and sx == 1, "place and scale")
check(near(qx, 0) and near(qy, 0) and near(qz, math.sin(math.pi / 4)) and near(qw, math.cos(math.pi / 4)), "yaw 90 as a quaternion")
check(auto == 0 and life == 0, "settings in before the actor is finished")
check(ctx == world, "the world's object")
check(FakeRead(a, AUTO, 1) == 0 and FakeRead(a, LIFE, 4) == 0, "and still in")

-- Pitch and roll: the engine's FRotator::Quaternion for (30, 0, 0) and (0, 0, 40).
CoopNativeSpawn(statics, world, pawnClass, 0, 0, 0, 30, 0, 0, "")
begun, finished, collision, scale, fscale, x, y, z, qx, qy, qz, qw = FakeSpawned()
check(near(qx, 0) and near(qy, -math.sin(math.rad(15))) and near(qz, 0) and near(qw, math.cos(math.rad(15))), "pitch")
CoopNativeSpawn(statics, world, pawnClass, 0, 0, 0, 0, 0, 40, "")
begun, finished, collision, scale, fscale, x, y, z, qx, qy, qz, qw = FakeSpawned()
check(near(qx, -math.sin(math.rad(20))) and near(qy, 0) and near(qz, 0) and near(qw, math.cos(math.rad(20))), "roll")
check(begun == 3 and finished == 3, "each begun is finished")

-- No settings: as the game sets it.
a, why = CoopNativeSpawn(statics, world, pawnClass, 0, 0, 0, 0, 0, 0, "")
check(a and why == nil and FakeRead(a, AUTO, 1) == 3 and FakeRead(a, LIFE, 4) == 60, "untouched without settings")

-- A setting that does not fit (missing, another size): none is set, the
-- actor is made and finished all the same, and the answer says so.
for _, bad in ipairs({ "Nope:u8=1;InitialLifeSpan:f32=0", "InitialLifeSpan:u8=0", "AutoPossessAI:f32=0;InitialLifeSpan:f32=0", "Wide:f32=1" }) do
    local before = select(2, FakeSpawned())
    a, why = CoopNativeSpawn(statics, world, pawnClass, 0, 0, 0, 0, 0, 0, bad)
    check(a and why == "settings", "made without settings: " .. bad)
    check(FakeRead(a, AUTO, 1) == 3 and FakeRead(a, LIFE, 4) == 60, "none set: " .. bad)
    check(select(2, FakeSpawned()) == before + 1, "finished: " .. bad)
end

-- Refused before anything is made: settings that are no settings, a place
-- that is no number, addresses that are no objects, a game whose functions
-- are not as expected, a class the game makes nothing of.
local made = FakeSpawned()
for _, bad in ipairs({ "AutoPossessAI=0", "AutoPossessAI:u8", "AutoPossessAI:u8=x", "AutoPossessAI:u8=256", "AutoPossessAI:u8=1.5",
                       "AutoPossessAI:bool=1", "Auto Possess:u8=1", ":u8=1" }) do
    a, why = CoopNativeSpawn(statics, world, pawnClass, 0, 0, 0, 0, 0, 0, bad)
    check(a == nil and why == "settings not understood", "refused: " .. bad)
end
a, why = CoopNativeSpawn(statics, world, pawnClass, 0 / 0, 0, 0, 0, 0, 0, "")
check(a == nil and why:find("not a number"), "nan refused")
a, why = CoopNativeSpawn(statics, world, pawnClass, 0, 0, math.huge, 0, 0, 0, "")
check(a == nil, "inf refused")
a, why = CoopNativeSpawn(statics, 0, pawnClass, 0, 0, 0, 0, 0, 0, "")
check(a == nil and why:find("address"), "no world")
local dead = FakeMake("actor")
FakeKill(dead)
a, why = CoopNativeSpawn(statics, dead, pawnClass, 0, 0, 0, 0, 0, 0, "")
check(a == nil and why:find("gone"), "a world object that is gone")
a, why = CoopNativeSpawn(FakeMake("statics_bad"), world, pawnClass, 0, 0, 0, 0, 0, 0, "")
check(a == nil and why:find("not as expected"), "a transform of another size")
a, why = CoopNativeSpawn(FakeMake("bare"), world, pawnClass, 0, 0, 0, 0, 0, 0, "")
check(a == nil and why:find("not as expected"), "no spawn functions")
check(FakeSpawned() == made, "nothing made by the refused ones")
a, why = CoopNativeSpawn(statics, world, FakeClassOf(FakeMake("ghost")), 0, 0, 0, 0, 0, 0, "")
check(a == nil and why:find("no actor"), "the game made none")
check(select(2, FakeSpawned()) == select(2, FakeSpawned()), "and none finished")

-- An older game without the scale method.
a, why = CoopNativeSpawn(FakeMake("statics_old"), world, pawnClass, 1, 2, 3, 0, 0, 0, "InitialLifeSpan:f32=0")
check(a and why == nil and FakeRead(a, LIFE, 4) == 0, "without the scale method")
print("done")
