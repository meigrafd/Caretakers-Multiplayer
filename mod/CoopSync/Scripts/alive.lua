-- Is this object still there? A dead one answers false, without a line in the
-- report log. Two shapes turn up: nil (the game returned nothing) and a null
-- wrapper, on which every call fails with "Tried calling a member function but
-- the UObject instance is nullptr". A merged-away crate keeps one, and props.lua
-- had to pcall every validity check because of it - eight such lines in the
-- report log of 2026-12-07 (0.2.44). A dead object is a question, not an error.
local M = {}

-- Taken at load time: main.lua replaces the global pcall with its logging one, and
-- it requires the modules before it does, so this is still the plain pcall.
local rawPcall = pcall

local function probe(o) return o:IsValid() end

function M.of(o)
    if not o then return false end
    local ok, valid = rawPcall(probe, o)
    return (ok and valid) and true or false
end

-- The name of o's class, or nil when o or its class is not there. GetClass and
-- GetFName on a null wrapper do not raise an error: they read address 0x10 or
-- 0x18 and the game is gone, past any pcall. A component can outlive its
-- owner, and an owner that is being cleared away has no class any more: a
-- guest set down at its old place was asked what it stands on just then (user
-- 2026-12-15), and four crashes of 2026-12-13 ended in the same spot of the
-- tick.
function M.class(o)
    if not M.of(o) then return nil end
    local c = o:GetClass()
    if not M.of(c) then return nil end
    return c:GetFName():ToString()
end

return M
