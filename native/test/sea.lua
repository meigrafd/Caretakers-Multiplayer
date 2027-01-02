-- sea.hpp in the host: host.cpp registers a float under the name of the sea's clock, as the game does.
local function check(ok, what) if not ok then error("failed: " .. tristate(ok) .. " " .. tostring(what), 2) end end
function tristate(v) return v == nil and "nil" or tostring(v) end

-- Nothing asked for: nothing is looked for, and the switch is as it was.
check(CoopNativeSeaClock(-1) == true and FakeSea() == -1, "the game's own clock")

-- Looked for a slice per call, then set.
local n, ok, why = 0, false, nil
while ok == false and n < 1000 do n = n + 1 ok, why = CoopNativeSeaClock(600.25) end
check(ok == true, "found: " .. tostring(why))
check(n > 1 and FakeSea() == 600.25, "set")
check(CoopNativeSeaClock(601.5) == true and FakeSea() == 601.5, "set again")

-- What is no time is the game's own clock.
for _, v in ipairs({ -1, 1e9, 0 / 0 }) do
    CoopNativeSeaClock(5)
    check(CoopNativeSeaClock(v) == true and FakeSea() == -1, "no time: " .. tostring(v))
end
CoopNativeSeaClock(5)
check(CoopNativeSeaClock("no number") == true and FakeSea() == -1, "no number")

-- Told and then nothing for three seconds: the sea would stand still.
CoopNativeSeaClock(700)
FakeUpdate()
check(FakeSea() == 700, "left alone while it is told")
Sleep(2000)
FakeUpdate()
check(FakeSea() == 700, "a loading screen is no silence yet")
Sleep(1300)
FakeUpdate()
check(FakeSea() == -1, "the game's own clock after the silence")
check(CoopNativeSeaClock(702) == true and FakeSea() == 702, "and told again")
print("done")
