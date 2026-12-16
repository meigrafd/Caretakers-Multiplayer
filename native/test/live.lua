-- live.hpp in the host: the live objects of watched classes, by the engine's
-- create and delete listeners.
local function check(ok, what) if not ok then error("failed: " .. what, 2) end end

-- Read all changes since a mark: { new = {objects}, gone = {addresses} }.
local function drain(slot, mark)
    local new, gone, lost = {}, {}, false
    while true do
        local t = table.pack(CoopNativeEvents(slot, mark))
        if t[2] then lost = true end
        for i = 3, t.n, 2 do
            if t[i] == 1 then new[#new + 1] = t[i + 1] else gone[#gone + 1] = t[i + 1] end
        end
        if t[1] == mark then break end
        mark = t[1]
    end
    return mark, new, gone, lost
end

-- Some that exist before the watch, one of them a class default object.
local before1, compClass = FakeCreate("comp", 1, false)
local before2 = FakeCreate("subcomp", 1, false)
FakeCreate("cdo", 1, false)
FakeCreate("actor", 2, false)
local l0, d0, f0 = FakeListeners()
check(l0 == 0 and d0 == 0, "no listener before a track")
check(CoopNativeTrack("Comp", 0, compClass) == nil and CoopNativeTrack("Comp", 102, 5) == nil, "bad index or anchor")

local slot, mark = CoopNativeTrack("Comp", 102, compClass)
check(slot == 0 and mark == 0, "first slot")
local l1, d1, f1 = FakeListeners()
check(l1 == 1 and d1 == 1 and f1 == f0 + 1, "both listeners in, the existing ones taken once")
check(select(1, CoopNativeTrack("Comp", 102, compClass)) == 0 and select(1, FakeListeners()) == 1, "the same class: same slot")

-- Nothing changed: one call, the same mark.
local t = table.pack(CoopNativeEvents(slot, mark))
check(t.n == 2 and t[1] == mark and t[2] == false, "no change")

-- Made: the class and its subclass, not other classes, not a default object.
local a = FakeCreate("comp", 1, false)
local b = FakeCreate("subcomp", 1, true)          -- on another thread
FakeCreate("actor", 3, false)
FakeCreate("cdo", 1, false)
local m2, new, gone = drain(slot, mark)
check(#new == 2 and new[1] == a and new[2] == b and #gone == 0, "new ones of the class and subclass, in order")

-- Gone: also one that existed before the watch, and one destroyed on another thread.
FakeKill(before1)
FakeKillOn(b)
FakeKill(FakeCreate("actor", 1, false))             -- not watched
local m3, new3, gone3 = drain(slot, m2)
check(#new3 == 0 and #gone3 == 2 and gone3[1] == before1 and gone3[2] == b, "gone ones by address")

-- Made and gone before Lua asks: the made one is left out, the gone one told.
local c = FakeCreate("comp", 1, false)
FakeKill(c)
local m4, new4, gone4 = drain(slot, m3)
check(#new4 == 0 and #gone4 == 1 and gone4[1] == c, "made and gone in between")

-- A second class has a slot of its own; changes of the first are not its.
local _, actorClass = FakeCreate("actor", 1, false)
local slot2, mark2 = CoopNativeTrack("Actor", 101, actorClass)
check(slot2 == 1, "second slot")
FakeCreate("comp", 2, false)
local d = FakeCreate("actor", 1, false)
local _, newA = drain(slot2, mark2)
check(#newA == 1 and newA[1] == d, "only the second class")
local _, newC = drain(slot, m4)
check(#newC == 2, "first class still told")

-- More changes than kept: lost, and the mark jumps to the newest.
local _, _, _, lostNow = drain(slot, m4)
check(not lostNow, "not lost yet")
local m5 = drain(slot, m4)
FakeCreate("comp", 20000, false)
local m6, _, _, lost = drain(slot, m5)
check(lost and m6 > m5, "lost after too many")

-- Cost: a change made and heard, and an ask with nothing new.
local t0 = CoopNativeTime()
FakeCreate("actor", 100000, false)
local made = (CoopNativeTime() - t0) / 100000
local m7 = drain(slot, m6)
t0 = CoopNativeTime()
for _ = 1, 100000 do CoopNativeEvents(slot, m7) end
print(string.format("live: %.2f us to make (fake) and hear of an object of another class, %.2f us an empty ask", made, (CoopNativeTime() - t0) / 100000))
print("done")
