-- Error folding and parking (needle idea 2). A module that failed every tick
-- wrote up to 20 error lines a second, and main.lua flushes every error
-- line to disk at once: a flooded log and small hitches. Here the
-- first error of a key is logged; the same text again within WINDOW s is
-- only counted, and the counts go out with the 5 s diagnosis (repeats). A
-- new text, or the same one after WINDOW s, is logged at once.
-- A world module that has failed PARK_AFTER runs in a row, for at least
-- PARK_SECONDS, is parked and said so once: after a game update the log
-- reads that module X is parked, with its error, instead of a line every tick, and the
-- module's cost is gone. A parked module still gets a test run every
-- PROBE_SECONDS: many fail for a while and then recover by themselves (a
-- puppet or widget missing, a peer still loading), and several carry shared
-- state (inv, build, boxes, machines, ...), so one parked for the rest of a
-- host's session would have stopped that sync for hours. The first run that
-- goes through unparks it, said in the log. A new world unparks all.
-- Only the callers that ask (due/result) park; message handlers are folded
-- but never parked, since a dropped reliable event would leave the games
-- apart for the session.
-- What failed and what is parked go into the bug report (reportstate.lua):
-- reports did not show which modules were broken.
local M = {}

M.WINDOW = 5
M.PARK_AFTER = 200
M.PARK_SECONDS = 20
M.PROBE_SECONDS = 30
-- Keys in the report's line, most failures first.
local REPORT_MAX = 8

local log = require("log")
-- key -> { text, at }: the text last logged and when (os.clock).
local folded = {}
-- key -> { label, n }: repeats counted, not logged, since the last diagnosis.
local repeated = {}
-- key -> { label, n, text, at }: every failure this run (for the report).
local total = {}
-- key -> { n, since }: failures in a row (fail/ok).
local streak = {}
-- key -> { label, text, at, n, probeAt }: probeAt is the next test run (os.clock).
local parked = {}

local function now() return os.clock() end

function M.init(logFn) log = log.of(logFn) end

-- An error under key (a module, "m:<kind>" for a message); label is the
-- start of the log line ("power-fel", "fel i boxd"). True when it was logged.
-- quiet: only counted, whatever the window says (internal).
local function fold(key, label, err, quiet)
    local text = tostring(err)
    local t = now()
    local tot = total[key]
    if not tot then
        tot = { label = label, n = 0 }
        total[key] = tot
    end
    tot.n, tot.text, tot.at = tot.n + 1, text, os.date("%H:%M:%S")
    local f = folded[key]
    if quiet or (f and f.text == text and t >= f.at and t - f.at < M.WINDOW) then
        local r = repeated[key]
        if not r then
            r = { label = label, n = 0 }
            repeated[key] = r
        end
        r.n = r.n + 1
        return false
    end
    folded[key] = { text = text, at = t }
    log.error("%s: %s", label, text)
    return true
end

function M.fold(key, label, err) return fold(key, label, err, false) end

-- A failed run of a module that may be parked. True when it was parked now.
function M.fail(key, label, err)
    local p = parked[key]
    -- A failed test run with the error it was parked for: counted (the
    -- diagnosis and the report show it), not a log line every PROBE_SECONDS.
    fold(key, label, err, p ~= nil and p.text == tostring(err))
    local t = now()
    local s = streak[key]
    if not s then
        s = { n = 0, since = t }
        streak[key] = s
    end
    s.n = s.n + 1
    if parked[key] or s.n < M.PARK_AFTER or t - s.since < M.PARK_SECONDS then return false end
    parked[key] = { label = label, text = tostring(err), at = os.date("%H:%M:%S"), n = s.n, probeAt = t + M.PROBE_SECONDS }
    log.error("module %s parked after %d errors in a row over %.0f s, trial run every %d s: %s", key, s.n, t - s.since, M.PROBE_SECONDS, tostring(err))
    return true
end

-- A run that went through: the count in a row starts over, and a parked
-- module (its test run went through) runs again.
function M.ok(key)
    if streak[key] then streak[key] = nil end
    local p = parked[key]
    if p then
        parked[key] = nil
        log("module %s runs again: trial run succeeded (parked since %s)", key, p.at)
    end
end

function M.parked(key) return parked[key] ~= nil end

-- Whether a module runs now: always unless parked; parked, once every
-- PROBE_SECONDS (the test run).
function M.due(key)
    local p = parked[key]
    if not p then return true end
    local t = now()
    -- os.clock went back (a test, a wrap): the next run is a test run.
    if t >= p.probeAt or p.probeAt - t > M.PROBE_SECONDS then
        p.probeAt = t + M.PROBE_SECONDS
        return true
    end
    return false
end

-- The outcome of a run the caller made after due(): ok, or a failure.
function M.result(key, label, ok, err)
    if ok then M.ok(key) else M.fail(key, label, err) end
end

-- "power-fel x97, fel i boxd x3" for the diagnosis, and the counts start
-- over; nil when nothing was folded.
function M.repeats()
    local list = {}
    for _, r in pairs(repeated) do list[#list + 1] = r end
    if #list == 0 then return nil end
    repeated = {}
    table.sort(list, function(a, b) if a.n ~= b.n then return a.n > b.n end return a.label < b.label end)
    for i, r in ipairs(list) do list[i] = string.format("%s x%d", r.label, r.n) end
    return table.concat(list, ", ")
end

-- A world was left: every module runs again in the next one, from a clean
-- count. The run's totals stay for the report.
function M.reset()
    local names = {}
    for k in pairs(parked) do names[#names + 1] = k end
    if #names > 0 then
        table.sort(names)
        log("parked modules run again after world change: %s", table.concat(names, ", "))
    end
    parked, streak, folded = {}, {}, {}
end

-- The pause menu's "retry" (host settings page): every parked module runs
-- again now, from a clean count, as after a world change. True when any was.
function M.retry()
    local names = M.parkedNames()
    if #names == 0 then return false end
    log("parked modules run again at player's request: %s", table.concat(names, ", "))
    for _, k in ipairs(names) do
        parked[k], streak[k], folded[k] = nil, nil, nil
    end
    return true
end

local function oneLine(s) return (tostring(s):gsub("[\r\n]+", " ")) end

-- For the bug report: the keys that failed this run, most failures first.
function M.describeErrors()
    local list = {}
    for _, e in pairs(total) do list[#list + 1] = e end
    if #list == 0 then return "none" end
    table.sort(list, function(a, b) if a.n ~= b.n then return a.n > b.n end return a.label < b.label end)
    local out = {}
    for i = 1, math.min(REPORT_MAX, #list) do
        local e = list[i]
        out[i] = string.format("%s x%d (last %s: %s)", e.label, e.n, e.at, oneLine(e.text))
    end
    if #list > REPORT_MAX then out[#out + 1] = string.format("and %d more", #list - REPORT_MAX) end
    return table.concat(out, "; ")
end

-- The parked keys, sorted (the host settings page lists them by name).
function M.parkedNames()
    local names = {}
    for k in pairs(parked) do names[#names + 1] = k end
    table.sort(names)
    return names
end

function M.describeParked()
    local names = {}
    for k in pairs(parked) do names[#names + 1] = k end
    if #names == 0 then return "none" end
    table.sort(names)
    for i, k in ipairs(names) do
        local p = parked[k]
        names[i] = string.format("%s (%s, after %d errors: %s)", k, p.at, p.n, oneLine(p.text))
    end
    return table.concat(names, "; ")
end

return M
