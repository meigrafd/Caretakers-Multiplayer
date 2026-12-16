-- The real net.lua over the DLL against the real coopnet Bridge (test.py's
-- thread echoes every line as player 2's): starts on the files, moves to the
-- memory, and no line is lost or out of order on the way. Global: SCRIPTS.
package.path = SCRIPTS .. "/?.lua;" .. package.path
local net = require("net")
net.init("main")
local N, sent, got = 3000, 0, 0
local seen = {}
local deadline = CoopNativeTime() + 30e6
while got < N and CoopNativeTime() < deadline do
    for _ = 1, 10 do
        if sent < N then
            sent = sent + 1
            net.send("door", "x" .. sent)
        end
    end
    net.flush()
    Sleep(16)
    for _, m in ipairs(net.receive()) do
        if m[1] == "door" then
            assert(m.from == 2, "from " .. tostring(m.from))
            assert(m[3] == "x" .. (got + 1), "line " .. (got + 1) .. " came as " .. tostring(m[3]))
            got = got + 1
        end
    end
    seen[net.ringState() or "files"] = true
end
assert(got == N, "back " .. got .. " of " .. N)
assert(seen.files, "never on the files")
assert(net.ringState() == "both", "at the end on " .. tostring(net.ringState()))
print("done " .. got)
