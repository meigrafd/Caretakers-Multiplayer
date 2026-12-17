-- persist.hpp in the host: the fake game has no save record, so every call is
-- refused with a reason and the game is never called.
local function check(ok, what) if not ok then error("failed: " .. tostring(what), 2) end end

local sub, actor = FakeMake("sub"), FakeMake("actor")

local b, why = CoopNativeSaveBytes(sub, actor)
check(b == nil and why == "the game's save record is not there", "save bytes: " .. tostring(why))
b, why = CoopNativeApplyProps(sub, actor, "0a0b")
check(b == nil and why == "the game's save record is not there", "apply props: " .. tostring(why))
b, why = CoopNativeApplyProps(sub, 12345, "0a0b")
check(b == nil and why == "an object is gone", "apply props to no object: " .. tostring(why))
b, why = CoopNativeRestore(sub, actor, 5)
check(b == nil and why == "the game's save record is not there", "restore bytes: " .. tostring(why))
b, why = CoopNativeRestore(sub, actor, 0)
check(b == nil and why == "no save id", "restore without an id: " .. tostring(why))
b, why = CoopNativeSaveBytes(0, actor)
check(b == nil and why == "an object is gone", "no subsystem: " .. tostring(why))
b, why = CoopNativeSaveBytes(sub, 12345)
check(b == nil and why == "an object is gone", "an address that is no object: " .. tostring(why))
b, why = CoopNativeApplyProps(sub, actor, "abc")
check(b == nil and why == "the record is not hex", "apply props, odd hex: " .. tostring(why))
print("done")
