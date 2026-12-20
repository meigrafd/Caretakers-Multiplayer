-- proptext.hpp in the host: the pawn has Number, Pair (a fixed array) and the
-- struct Box { Inner = a number, Word = characters }.
local function check(ok, what) if not ok then error("failed: " .. tostring(what), 2) end end
local function refused(what, why, ...)
    local r, said = ...
    check(r == nil and tostring(said):find(why, 1, true), what .. ": " .. tostring(r) .. ", " .. tostring(said))
end

local a, made = FakeMake("pawn"), FakeValues()
FakePoke(a, "Number", 7)
check(CoopNativeTextGet(a, "Number") == "7", "a number")
check(CoopNativeTextGet(a, "Box.Inner") == "0", "within a struct")
check(CoopNativeTextSet(a, "Box.Inner", "12") == true and CoopNativeTextGet(a, "Box.Inner") == "12", "written")
for _, w in ipairs({ "plain", "Gr\u{FC}n", "\u{20AC}", "\u{1F600}", "" }) do
    check(CoopNativeTextSet(a, "Box.Word", w) == true and CoopNativeTextGet(a, "Box.Word") == w, "the word " .. w)
end
check(CoopNativeTextGet(a, "Number") == "7", "the rest is left alone")

refused("no address", "no object", CoopNativeTextGet(12, "Number"))
refused("no property", "no such property", CoopNativeTextGet(a, "Nothing"))
refused("no property in the struct", "no such property", CoopNativeTextGet(a, "Box.Nothing"))
refused("a number has no parts", "not a struct", CoopNativeTextGet(a, "Number.Inner"))
refused("a fixed array", "fixed array", CoopNativeTextGet(a, "Pair"))
refused("no text", "no text", CoopNativeTextSet(a, "Number"))
refused("not a number", "does not take", CoopNativeTextSet(a, "Number", "x"))
refused("half a number", "does not take", CoopNativeTextSet(a, "Number", "5x"))
check(CoopNativeTextGet(a, "Number") == "7", "refused text changes nothing")

local ok, out, ret, more = CoopNativeTextCall(a, "Mix", "41", "W\u{F6}rt")
check(ok == true and out == "42" and ret == "W\u{F6}rt" and more == nil, "called: " .. tostring(out) .. " " .. tostring(ret))
ok, out, ret = CoopNativeTextCall(a, "Mix", nil, "w")
check(ok == true and out == "1" and ret == "w", "nil is the default")
ok, out, ret = CoopNativeTextCall(a, "Mix")
check(ok == true and out == "1" and ret == "", "none given")
refused("no function", "no function", CoopNativeTextCall(a, "Nothing"))
refused("a bad input", "for A", CoopNativeTextCall(a, "Mix", "x", "w"))

check(CoopNativeTextWatch(a, "Box.Inner", 3) == true, "watched")
check(CoopNativeTextChanged(3) == false, "as it was")
CoopNativeTextSet(a, "Box.Inner", "13")
FakePoke(a, "Number", 8)
check(CoopNativeTextChanged(3) == true and CoopNativeTextChanged(3) == false, "told once")
refused("no tag", "no tag", CoopNativeTextWatch(a, "Number", 0))
check(CoopNativeTextWatch(a, "Number", 3) == true and CoopNativeTextChanged(3) == false, "another under the same tag")
CoopNativeTextDrop(3)
check(CoopNativeTextChanged(3) == nil, "dropped")
CoopNativeTextWatch(a, "Number", 4)
FakeKill(a)
check(CoopNativeTextChanged(4) == nil, "the object is gone")
refused("a gone one", "no object", CoopNativeTextGet(a, "Number"))
check(FakeValues() == made, "every value made was taken apart: " .. FakeValues() .. " " .. made)
print("done")
