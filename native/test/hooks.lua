-- hooks.hpp in the host: an actor's end with the calls around it, functions
-- as they are called, the recorder, and what it all costs per call.
local function check(ok, what) if not ok then error("failed: " .. tostring(what), 2) end end

-- Without ProcessEvent in UE4SS: no hooks, and nothing answers.
FakeHooks(false)
check(CoopNativeHooks() == false and FakeHooks() == 0, "no hooks without ProcessEvent")
check(CoopNativeWatchEnd(FakeMake("pawn"), 1) == false, "no watch without hooks")

-- A new start of the mod (the DLL forgets that it tried) is the host's
-- business; here the test turns UE4SS' answer and asks again through a
-- second state: the DLL tries once per load, so this run goes on with a
-- fresh DLL state by design of the host (see hooks2.lua).
print("done")
