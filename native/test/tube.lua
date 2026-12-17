-- tube.hpp in the host: the fake game has no procedural mesh structs, so every
-- call is refused with a reason and the game is never called.
local function check(ok, what) if not ok then error("failed: " .. tostring(what), 2) end end

local mesh = FakeMake("mesh")

local s, why = CoopNativeTubeRead(mesh)
check(s == nil and why == "the game's procedural mesh is not as expected", "read: " .. tostring(why))
s, why = CoopNativeTubeRead(12345)
check(s == nil and why == "an object is gone", "read no object: " .. tostring(why))
s, why = CoopNativeTubeDraw(mesh, 10, 6, "0,0,0;10,0,0")
check(s == nil and why == "the game's procedural mesh is not as expected", "draw: " .. tostring(why))
s, why = CoopNativeTubeDraw(0, 10, 6, "0,0,0;10,0,0")
check(s == nil and why == "an object is gone", "draw no object: " .. tostring(why))
print("done")
