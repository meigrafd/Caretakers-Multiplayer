-- Debug output on or off: the host setting "debuglog" (hostset.lua), off by
-- default (user 2026-12-03: with up to eight players performance comes before
-- debugging). Off, main.lua's log leaves out the routine debug lines (its
-- DEBUG_LINES: timings, memory, position, weather and menu traces) in the
-- UE4SS console and in the log file alike, and the work done only for them
-- is skipped (weather.lua's probe, repair.lua's overlap comparison, main.lua's
-- position line). Everything else (errors, joins, saves, events) is always
-- written and shown.
local M = {}

M.on = false

return M
