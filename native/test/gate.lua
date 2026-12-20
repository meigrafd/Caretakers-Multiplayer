-- gate.hpp in the host: a pawn's function held for single pawns with a byte
-- of another pawn (AutoPossessAI, 1 byte), and a float (InitialLifeSpan) that
-- falls with an actor.
local function check(ok, what) if not ok then error("failed: " .. tostring(what), 2) end end

local AUTO, LIFE, SIXTY = 0x2B9, 0x64, 0x42700000
local pod = FakeCreate("pawn", 1, false)
local other = FakeCreate("pawn", 1, false)
local rack = FakeCreate("pawn", 1, false)
local seed = FakeCreate("pawn", 1, false)
local fn = FakeFn(pod, "ReceiveTick")
local function run(o, name, noEnd) return FakeNative(o, name or "ReceiveTick", rack, AUTO, not noEnd) end
local function byte() return FakeRead(rack, AUTO, 1) end
FakePoke(rack, "AutoPossessAI", 0)

-- Nothing asked for: the function sees the byte as it is.
check(run(pod) == 0 and select("#", CoopNativeGateTold()) == 2, "nothing held")

-- What is refused, and why.
local ok, why = CoopNativeGate(0, pod, rack, "AutoPossessAI")
check(ok == nil and why == "no object", "no function")
check(CoopNativeGate(fn, 0, rack, "AutoPossessAI") == nil and CoopNativeGate(fn, pod, 0, "AutoPossessAI") == nil, "no object, no holder")
ok, why = CoopNativeGate(fn, pod, rack, "Nothing")
check(ok == nil and why == "no such bool", "a field that is not there")
check(CoopNativeGate(fn, pod, rack, "InitialLifeSpan") == nil, "four bytes are no bool")
check(run(pod) == 0, "nothing held after the refusals")

-- Held: set for the length of the call, as it was after it; only for this
-- object and this function.
check(CoopNativeGate(fn, pod, rack, "AutoPossessAI") == true, "held")
check(run(pod) == 1 and byte() == 0, "set inside the call, back after it")
check(run(other) == 0 and byte() == 0, "another object runs")
check(run(pod, "OnNumber") == 0, "another function runs")
FakePoke(rack, "AutoPossessAI", 1)
check(run(pod) == 1 and byte() == 1, "a holder that is set stays set")
FakePoke(rack, "AutoPossessAI", 0)
local held, unpaired = CoopNativeGateTold()
check(held == 2 and unpaired == 0, "two calls held")

-- Given again: once, not twice.
check(CoopNativeGate(fn, pod, rack, "AutoPossessAI") == true and run(pod) == 1 and byte() == 0, "given again")
check(CoopNativeGate(fn, other, rack, "AutoPossessAI") == true and run(other) == 1 and byte() == 0, "a second object")

-- Taken out: the function runs again.
CoopNativeGateClear()
check(run(pod) == 0 and run(other) == 0, "cleared")

-- A holder that is gone is not written to.
local gone = FakeCreate("pawn", 1, false)
check(CoopNativeGate(fn, pod, gone, "AutoPossessAI") == true, "held by one that goes")
FakeKill(gone)
FakeNative(pod, "ReceiveTick", gone, AUTO, true)
check(FakeRead(gone, AUTO, 1) == 3, "the gone holder is left alone")
CoopNativeGateClear()

-- The ward: only its own actor, only destroyed, only above 0.
ok, why = CoopNativeWard(seed, pod, "AutoPossessAI")
check(ok == nil and why == "no such float", "one byte is no float")
check(CoopNativeWard(0, pod, "InitialLifeSpan") == nil and CoopNativeWard(seed, 0, "InitialLifeSpan") == nil, "no actor, no object")
check(CoopNativeWard(seed, pod, "InitialLifeSpan") == true, "warded")
FakeEndPlay(seed, 3, false)
check(FakeRead(pod, LIFE, 4) == 60, "unloaded: the float stays")
FakeEndPlay(other, 0, false)
check(FakeRead(pod, LIFE, 4) == 60, "another actor destroyed: the float stays")
FakeEndPlay(seed, 0, false)
check(FakeRead(pod, LIFE, 4) == 0, "destroyed: the float falls")
local t = table.pack(CoopNativeGateTold())
check(t.n == 3 and t[3] == pod, "told once")
check(select("#", CoopNativeGateTold()) == 2, "and not again")
FakePoke(pod, "InitialLifeSpan", SIXTY)
FakeEndPlay(seed, 0, false)
check(FakeRead(pod, LIFE, 4) == 60, "the ward was for one end")

-- At 0 already: nothing to tell.
FakePoke(pod, "InitialLifeSpan", 0)
check(CoopNativeWard(seed, pod, "InitialLifeSpan") == true, "warded again")
FakeEndPlay(seed, 0, false)
check(select("#", CoopNativeGateTold()) == 2, "nothing fell")

-- Cleared: no ward.
FakePoke(pod, "InitialLifeSpan", SIXTY)
check(CoopNativeWard(seed, pod, "InitialLifeSpan") == true, "warded a third time")
CoopNativeGateClear()
FakeEndPlay(seed, 0, false)
check(FakeRead(pod, LIFE, 4) == 60, "cleared: the float stays")

-- An object that is gone is not written to.
local dead = FakeCreate("pawn", 1, false)
check(CoopNativeWard(seed, dead, "InitialLifeSpan") == true, "a ward for one that goes")
FakeKill(dead)
FakeEndPlay(seed, 0, false)
check(FakeRead(dead, LIFE, 4) == 60 and select("#", CoopNativeGateTold()) == 2, "the gone object is left alone")

-- The end of a held call is not heard: the byte is put back at the next
-- call, nothing is held after that, and a new hold is refused.
check(CoopNativeGate(fn, pod, rack, "AutoPossessAI") == true, "held for the last part")
check(run(pod, nil, true) == 1 and byte() == 1, "the end did not come: still set")
check(run(pod) == 0 and byte() == 0, "put back at the next call, and not held")
held, unpaired = CoopNativeGateTold()
check(unpaired == 1, "counted")
check(run(pod) == 0, "not held any more")
ok, why = CoopNativeGate(fn, pod, rack, "AutoPossessAI")
check(ok == nil and why == "the end of a held call was not heard", "refused from then on")

print("done")
