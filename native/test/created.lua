-- created.hpp in the host: new objects of one class, told by the engine.
local function check(ok, what) if not ok then error("failed: " .. what, 2) end end

check(select(1, FakeListeners()) == 0, "no listener before a watch")
-- Before a watch nothing is noted; an object made then tells its class.
local _, compClass = FakeCreate("comp", 1, false)
local _, actorClass = FakeCreate("actor", 1, false)
check(CoopNativeWatchNew(0) == nil and CoopNativeWatchNew("x") == nil, "no watch on a bad address")
local mark = CoopNativeWatchNew(compClass)
check(mark == 0 and select(1, FakeListeners()) == 1, "watch puts the listener in")
check(CoopNativeWatchNew(compClass) == 0 and select(1, FakeListeners()) == 1, "a second watch adds no listener")

-- Only the watched class, newest first.
local a = FakeCreate("comp", 1, false)
FakeCreate("actor", 5, false)
local b = FakeCreate("comp", 1, false)
local t = table.pack(CoopNativeNewSince(mark, 32))
check(t.n == 3 and t[1] == 2 and t[2] == b and t[3] == a, "the two new components, newest first")
check(select("#", CoopNativeNewSince(t[1], 32)) == 1, "nothing since the new mark")
check(select(2, CoopNativeNewSince(mark, 1)) == b and select("#", CoopNativeNewSince(mark, 1)) == 2, "max")

-- Made on another thread (loading): noted the same.
local c = FakeCreate("comp", 1, true)
check(select(2, CoopNativeNewSince(2, 32)) == c, "made on another thread")

-- A gone one is not handed out.
FakeKill(c)
check(select("#", CoopNativeNewSince(2, 32)) == 1, "gone object left out")

-- Many: only the last 256 are kept, the newest come back.
local m0 = CoopNativeNewSince(0, 0)
local last = FakeCreate("comp", 1000, false)
local u = table.pack(CoopNativeNewSince(m0, 32))
check(u[1] == m0 + 1000 and u.n == 13 and u[2] == last, "newest of many, at most 12")

-- Another class: the list starts anew.
local m1 = CoopNativeWatchNew(actorClass)
local d = FakeCreate("actor", 1, false)
FakeCreate("comp", 3, false)
local v = table.pack(CoopNativeNewSince(m1, 32))
check(v.n == 2 and v[2] == d, "the new class only")

-- Cost of a creation the listener does not keep, and of an empty ask.
local t0 = CoopNativeTime()
FakeCreate("comp", 100000, false)
local made = (CoopNativeTime() - t0) / 100000
t0 = CoopNativeTime()
for _ = 1, 100000 do CoopNativeNewSince(v[1] + 100000, 32) end
print(string.format("created: %.2f us to make (fake) and hear of one object, %.2f us an ask", made, (CoopNativeTime() - t0) / 100000))
print("done")
