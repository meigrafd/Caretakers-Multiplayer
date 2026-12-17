-- hooks.hpp with UE4SS' hooks there.
local function check(ok, what) if not ok then error("failed: " .. tostring(what), 2) end end

check(CoopNativeHooks() == true and FakeHooks() == 5, "five callbacks in")
check(CoopNativeHooks() == true and FakeHooks() == 5, "asked twice, in once")

local pawn, other = FakeMake("pawn"), FakeMake("pawn")
local spawner = FakeMake("pawn")

-- An end nobody watches, an address that is none.
FakeEndPlay(pawn, 0, false)
check(CoopNativeEnded() == nil, "nothing watched, nothing told")
check(CoopNativeWatchEnd(12, 1) == false, "no address")

-- Watched, ended outside any call, script calls not kept.
check(CoopNativeWatchEnd(pawn, 7) == true, "watch")
FakeEndPlay(pawn, 3, false)
local tag, reason, text = CoopNativeEnded()
check(tag == 7 and reason == 3, "tag and reason")
check(text:find("^script calls not kept | ") and text:find("+", 1, true), "native callers only: " .. text)
check(CoopNativeEnded() == nil, "told once")
FakeEndPlay(pawn, 3, false)
check(CoopNativeEnded() == nil, "watched until its end only")

-- With the calls kept: ended inside the spawner's tick, from another thread
-- no script call is running.
CoopNativeTrace(1)
check(CoopNativeWatchEnd(pawn, 8) and CoopNativeWatchEnd(other, 9), "watch two")
FakeCall(spawner, "ReceiveTick", false, pawn, 0)
tag, reason, text = CoopNativeEnded()
check(tag == 8 and reason == 0, "reason is the low byte")
check(text:find("^Pawn%.Pawn:ReceiveTick | "), "the call it ended in: " .. text)
FakeEndPlay(other, 0, true)
tag, reason, text = CoopNativeEnded()
check(tag == 9 and text:find("^no script call running | "), "another thread has its own calls: " .. text)

-- Script-to-script calls only at level 2, innermost first.
check(CoopNativeWatchEnd(pawn, 10), "watch again")
FakeCall(spawner, "ReceiveTick", false, pawn, 0, "ExecuteUbergraph")
tag, reason, text = CoopNativeEnded()
check(text:find("^Pawn%.Pawn:ReceiveTick | "), "level 1 keeps ProcessEvent only: " .. text)
CoopNativeTrace(2)
check(CoopNativeWatchEnd(pawn, 11), "watch again")
FakeCall(spawner, "ReceiveTick", false, pawn, 0, "ExecuteUbergraph")
tag, reason, text = CoopNativeEnded()
check(text:find("^Pawn%.Pawn:ExecuteUbergraph < Pawn%.Pawn:ReceiveTick | "), "innermost first: " .. text)
-- Unwound: after the calls returned nothing is running.
check(CoopNativeWatchEnd(pawn, 12), "watch again")
FakeEndPlay(pawn, 0, false)
tag, reason, text = CoopNativeEnded()
check(text:find("^no script call running | "), "unwound: " .. text)
-- Unwatched: not told.
check(CoopNativeWatchEnd(pawn, 13), "watch again")
CoopNativeUnwatchEnd(pawn)
FakeEndPlay(pawn, 0, false)
check(CoopNativeEnded() == nil, "unwatched")
-- With a tag only that watch ends: an older watch's late unwatch (its actor's
-- address taken over by a new one) leaves the new watch alone.
check(CoopNativeWatchEnd(pawn, 14), "watch again")
CoopNativeUnwatchEnd(pawn, 13)
FakeEndPlay(pawn, 0, false)
check(CoopNativeEnded() == 14, "another tag's unwatch")
check(CoopNativeWatchEnd(pawn, 15), "watch again")
CoopNativeUnwatchEnd(pawn, 15)
FakeEndPlay(pawn, 0, false)
check(CoopNativeEnded() == nil, "unwatched by its tag")
-- More than a call gives: four at a time, in order.
for i = 1, 6 do CoopNativeWatchEnd(FakeMake("pawn"), 100 + i) end
CoopNativeTrace(0)

-- Functions as they are called: by ProcessEvent and from script, after the
-- function returned, the object with it; a gone object is left out.
local tick, graph = FakeFn(pawn, "ReceiveTick"), FakeFn(pawn, "ExecuteUbergraph")
check(tick and tick ~= 0 and graph ~= tick, "two functions")
check(CoopNativeHookFn(tick, 1) == true and CoopNativeHookFn(graph, 2) == true, "hooked")
check(CoopNativeHookFn(0, 3) == false and CoopNativeHookFn(tick, 0) == false, "no address, no id")
check(select("#", CoopNativeFnEvents()) == 1, "none yet")
FakeCall(pawn, "ReceiveTick", false)
FakeCall(other, "ExecuteUbergraph", true)
FakeCall(pawn, "K2_SetActorLocationAndRotation", false)   -- not hooked
local gone = FakeMake("pawn")
FakeCall(gone, "ReceiveTick", false)
FakeKill(gone)
local lost, id1, o1, id2, o2, id3 = CoopNativeFnEvents()
check(lost == 0 and id1 == 1 and o1 == pawn and id2 == 2 and o2 == other and id3 == nil, "two events, the gone one left out")
check(CoopNativeHookFn(tick, 5) == true, "a new id for a hooked function")
FakeCall(pawn, "ReceiveTick", false)
lost, id1 = CoopNativeFnEvents()
check(id1 == 5, "the new id")
-- More than the DLL keeps: the oldest are lost, and it says how many.
for _ = 1, 2048 + 10 do FakeCall(pawn, "ReceiveTick", false) end
lost, id1 = CoopNativeFnEvents()
check(lost == 10 and id1 == 5, "lost counted: " .. tostring(lost))
local n = 6
while true do
    local t = table.pack(CoopNativeFnEvents())
    if t.n == 1 then break end
    n = n + (t.n - 1) / 2
end
check(n == 2048, "the rest in sixes: " .. n)

-- A native function given a name: however the name comes, in order.
local trig = FakeFn(pawn, "ExecuteUbergraph")
local before = FakeHooks()
FakeNamed(pawn, "ExecuteUbergraph", "Early", "const")
check(CoopNativeHookName(0, 1) == false and CoopNativeHookName(trig, 0) == false, "no address, no id")
check(CoopNativeHookName(trig, 3) == true and CoopNativeHookName(trig, 4) == true, "hooked, asked twice")
check(FakeHooks() == before + 1, "in once")
check(select("#", CoopNativeNameEvents()) == 1, "nothing from before")
FakeNamed(pawn, "ExecuteUbergraph", "ToolStart", "const")
FakeNamed(other, "ExecuteUbergraph", "ByEvent", "event")
FakeNamed(pawn, "ExecuteUbergraph", "Unread", "call")
FakeNamed(pawn, "ExecuteUbergraph", "InLocal", "local")
FakeNamed(pawn, "ExecuteUbergraph", "InMember", "member")
FakeNamed(pawn, "ReceiveTick", "NotHooked", "const")
local t = table.pack(CoopNativeNameEvents())
check(t.n == 13 and t[1] == 0, "four of them: " .. t.n)
check(t[2] == 4 and t[3] == pawn and t[4] == "ToolStart", "written in the script")
check(t[6] == other and t[7] == "ByEvent" and t[10] == "InLocal" and t[13] == "InMember", "the others")
for i = 1, 515 do FakeNamed(pawn, "ExecuteUbergraph", "T" .. i, "const") end
t = table.pack(CoopNativeNameEvents())
check(t[1] == 3 and t[4] == "T4" and t.n == 19, "the oldest lost, six at a time")
while select("#", CoopNativeNameEvents()) > 1 do end

-- The recorder: what was called at most twice while on.
CoopNativeRecord(true)
FakeCall(pawn, "ExecuteUbergraph", true)
for _ = 1, 50 do FakeCall(pawn, "ReceiveTick", false) end
CoopNativeRecord(false)
FakeCall(pawn, "K2_SetActorLocationAndRotation", false)
local rare = CoopNativeRecorded(2)
check(rare == "1 Pawn:ExecuteUbergraph\n", "rare ones by name: " .. rare)
check(CoopNativeRecorded(100):find("50 Pawn:ReceiveTick", 1, true), "all of them")

local pe, script = CoopNativeHookStats()
check(pe > 2000 and script >= 2, "calls counted")

-- The cost per call, before and after together.
local N = 2000000
local idle = FakeBench(other, "K2_SetActorLocationAndRotation", N, false)
CoopNativeTrace(1)
local traced = FakeBench(other, "K2_SetActorLocationAndRotation", N, false)
CoopNativeTrace(0)
local scriptIdle = FakeBench(other, "K2_SetActorLocationAndRotation", N, true)
print(string.format("hooks: %.0f ns a ProcessEvent call with functions hooked, %.0f ns with the calls kept, %.0f ns a script call", idle, traced, scriptIdle))
print("done")
