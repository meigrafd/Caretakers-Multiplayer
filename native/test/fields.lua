-- fields.hpp in the host: pawns with Number (4 bytes), Pair (2 x 4) and Wide
-- (8 bytes, here a pointer to another pawn).
local function check(ok, what) if not ok then error("failed: " .. tostring(what), 2) end end

-- All that is told now: { [object] = kind }, and how many.
local function told(w)
    local all, n = {}, 0
    while true do
        local t = table.pack(CoopNativeFieldsChanged(w))
        if t.n == 0 then return all, n end
        for i = 1, t.n, 2 do all[t[i + 1]] = t[i] n = n + 1 end
    end
end

local a, pawnClass = FakeCreate("pawn", 1, false)
local part = FakeCreate("pawn", 1, false)
FakePoke(a, "Number", 5)
check(CoopNativeFieldsWatch("Pawn", 120, pawnClass, "Number;Nothing") == nil, "a field that is not there")
check(CoopNativeFieldsWatch("Pawn", 120, pawnClass, "Number>Pair") == nil, "a part that is no pointer")
check(CoopNativeFieldsWatch("Pawn", 120, 5, "Number") == nil and CoopNativeFieldsWatch("Pawn", 120, pawnClass, "") == nil, "no class, no fields")
check(select("#", CoopNativeFieldsChanged(0)) == 0 and select("#", CoopNativeFieldsChanged(-1)) == 0, "no watch, nothing told")
local w, n = CoopNativeFieldsWatch("Pawn", 120, pawnClass, "Number;Pair;Wide;Wide>Timer")
check(w == 0 and n == 2, "watched, the two there are")
check(select(2, told(w)) == 0, "those there are not told")

-- Changed: told once; an element of an array, too; a field not named is not.
FakePoke(a, "Number", 6)
local t, k = told(w)
check(k == 1 and t[a] == 2 and select(2, told(w)) == 0, "changed, once")
FakePoke(a, "Pair", 3, 1)
check(told(w)[a] == 2, "the second element")
FakePoke(a, "Timer", 1)
check(select(2, told(w)) == 0, "not asked for")

-- A part: the pointer, then the field of what it holds.
FakePoke(a, "Wide", part)
check(told(w)[a] == 2, "a part set")
FakePoke(part, "Timer", 9)
t, k = told(w)
check(k == 1 and t[a] == 2, "the part's field")
FakeKill(part)
check(told(w)[a] == 2 and select(2, told(w)) == 0, "the part gone: read as zeros, told once")
FakePoke(a, "Wide", 0)
told(w)

-- Made: told once as new, though it changes before that; changed after.
local b = FakeCreate("pawn", 1, true)
FakePoke(b, "Number", 2)
t, k = told(w)
check(k == 1 and t[b] == 1, "made")
FakePoke(b, "Number", 3)
check(told(w)[b] == 2, "then changed")
FakeCreate("actor", 3, false)
check(select(2, told(w)) == 0, "other classes are not its")

-- More than fit in one answer; gone ones never.
local many = {}
for i = 1, 20 do many[i] = FakeCreate("pawn", 1, false) end
FakeKill(many[3])
FakeKillOn(many[4])
FakePoke(a, "Number", 70)
t, k = told(w)
check(k == 19 and t[a] == 2 and t[many[1]] == 1 and not t[many[3]] and not t[many[4]], "nineteen: " .. k)
check(select(2, told(w)) == 0, "all once")

-- Watched anew: the state now is the one compared with.
FakePoke(a, "Number", 71)
w, n = CoopNativeFieldsWatch("Pawn", 120, pawnClass, "Number")
check(w == 1 and n == 20 and select(2, told(w)) == 0, "a second watch of the class: " .. tostring(n))
check(CoopNativeFieldsWatch("Pawn", 120, pawnClass, "Number") == 1, "the same class and fields: the same watch")
FakePoke(a, "Number", 72)
check(told(0)[a] == 2 and told(1)[a] == 2, "each tells its own")

-- More made than the list of changes keeps: still every one of them.
FakeCreate("pawn", 20000, false)
t, k = told(w)
check(k == 20000, "after too many: " .. k)

-- One byte inside a field, only of an object that is there and a field of that size.
FakePoke(a, "Wide", 0x0102030405060708)
check(CoopNativeFieldByte(a, "Wide", 8, 0) == 8 and CoopNativeFieldByte(a, "Wide", 8, 7) == 1, "the bytes of a field")
FakePoke(a, "Pair", 0x0A, 1)
check(CoopNativeFieldByte(a, "Pair", 8, 4) == 10, "the second element's")
check(CoopNativeFieldByte(a, "Wide", 4, 0) == nil and CoopNativeFieldByte(a, "Wide", 8, 8) == nil, "another size, past its end")
check(CoopNativeFieldByte(a, "Wide", 8, -1) == nil and CoopNativeFieldByte(a, "Nothing", 8, 0) == nil, "before it, no such field")
check(CoopNativeFieldByte(5, "Wide", 8, 0) == nil and CoopNativeFieldByte() == nil, "no object")
check(CoopNativeFieldByte(many[3], "Wide", 8, 0) == nil, "a gone one")
FakePoke(a, "Wide", 0)

-- The cost.
w = CoopNativeFieldsWatch("Pawn", 120, pawnClass, "Number;Pair;Wide;Timer")
local t0 = CoopNativeTime()
for _ = 1, 20 do CoopNativeFieldsChanged(w) end
print(string.format("fields: %.2f us an object", (CoopNativeTime() - t0) / 20 / 20020))
print("done")
