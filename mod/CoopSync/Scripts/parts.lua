-- Time per part of a module's tick, logged every 5 s when a part took SLOW ms:
-- the diagnosis line has only one number for a whole module.
--   local part = require("parts").new("power")
--   part("sweep", fn)      -- pcall(fn), timed
--   part.add("loop", ms)  -- time measured by the caller (many small pieces)
--   part.log()             -- once a tick
local log = require("log")
local M = { EVERY = 5, SLOW = 5 }

function M.new(name)
    local cost, at = {}, os.clock()
    local p = {}
    function p.log()
        if os.clock() - at < M.EVERY then return end
        local secs = os.clock() - at
        at = os.clock()
        if log.debugOn then
            local out, slow = {}, false
            for n, e in pairs(cost) do
                out[#out + 1] = string.format("%s %.1f/%.0f", n, e.sum / secs, e.max)
                if e.max >= M.SLOW then slow = true end
            end
            if slow then
                table.sort(out)
                log.debug("%s parts (ms per s/max): %s", name, table.concat(out, ", "))
            end
        end
        cost = {}
    end
    function p.add(part, ms)
        local e = cost[part]
        if not e then e = { sum = 0, max = 0 } cost[part] = e end
        e.sum = e.sum + ms
        if ms > e.max then e.max = ms end
    end
    return setmetatable(p, { __call = function(_, part, fn)
        local c0 = os.clock()
        local ok, err = pcall(fn)
        p.add(part, (os.clock() - c0) * 1000)
        return ok, err
    end })
end

return M
