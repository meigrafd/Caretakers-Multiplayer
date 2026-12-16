-- Edges of the ring; test.py answers with an echo after the line "go"
-- (it opens the memory by the name printed before).
local function all(want)
    local got, until_ = {}, CoopNativeTime() + 5e6
    local size = 0
    while size < want and CoopNativeTime() < until_ do
        local text = CoopNativeRecv()
        if text then got[#got + 1], size = text, size + #text else Sleep(1) end
    end
    return table.concat(got)
end
assert(CoopNativeSend("x") == false and CoopNativeRecv() == nil, "not open yet")
for _, bad in ipairs({ "", "a b", "a/b", string.rep("t", 33), 5 }) do
    assert(CoopNativeOpen(bad) == nil, "a bad tag opened: " .. tostring(bad))
end
local name = CoopNativeOpen("limits")
assert(name and name:match("^CoopSync%.%d+%.limits$"), "name " .. tostring(name))
assert(CoopNativeOpen("limits") == name, "opened again under another name")
assert(CoopNativePeer() == 0, "a peer before there is one")
print("name " .. name)
assert(CoopNativeRecv() == nil, "nothing came, yet there is text")
assert(CoopNativeSend() == false and CoopNativeSend(nil) == false and CoopNativeSend({}) == false, "no text")
assert(CoopNativeSend(string.rep("x", 1048577)) == false, "larger than the ring")
print("go")
local trips = {}
for i = 1, 300 do
    Sleep(16) -- one tick: the peer sleeps in between, as in the game
    local t0 = CoopNativeTime()
    CoopNativeSend("ping")
    repeat until CoopNativeRecv()
    trips[i] = CoopNativeTime() - t0
end
table.sort(trips)
print(string.format("there and back us: median %.0f, 99%% %.0f", trips[150], trips[297]))
-- Odd sizes walk the write position over the ring's end at many offsets.
local rng, total = 12345, 0
for round = 1, 400 do
    rng = (rng * 1103515245 + 12345) % 2147483648
    local size = round % 50 == 0 and 1048576 or 1 + rng % 60000
    local text = string.rep(string.format("%07d\n", round), size // 8 + 1):sub(1, size)
    assert(CoopNativeSend(text), "no room in an empty ring")
    assert(all(size) == text, "round " .. round .. " came back different")
    total = total + size
end
print("bytes " .. total)
print("full")
-- test.py has stopped the echo now: the ring fills up and says so.
Sleep(500)
local sent, text = 0, string.rep("y", 100000)
while CoopNativeSend(text) do sent = sent + 1 end
assert(sent == 10, "room for " .. sent .. " instead of 10")
assert(CoopNativeSend(string.rep("z", 48576)) and not CoopNativeSend("z"), "not filled to the last byte")
print("done")
