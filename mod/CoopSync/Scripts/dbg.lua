-- Debug output, apart from the mod's other log lines (user 2026-12-03).
--
-- Every log call site says what it is: log(...) for what always matters
-- (errors, warnings, the session: roles, players, joins, kicks, worlds,
-- saves, settings) and dbg.log(...) for debugging (traces, measurements,
-- object discoveries, hooks set up, per-event chatter). With up to eight
-- players performance comes before debugging, so debug output is off by
-- default: dbg.log then returns before formatting anything, and work done
-- only for debug lines asks dbg.on first.
--
-- On/off: the host setting "debuglog" (hostset.lua), in a session the host's
-- value for everyone; outside one, this game's own, also switchable in the
-- Multiplayer menu. Debug lines carry "[debug]" in the console and the file.
local M = {}

M.on = false

-- Set by main.lua: writes one line (debug = true marks it).
M.sink = nil

function M.log(fmt, ...)
    if not M.on or not M.sink then return end
    M.sink(true, fmt, ...)
end

-- The UE4SS text console (ConsoleEnabled = 1) shows the UTF-8 of åäö as
-- two broken characters; the log files are UTF-8 and stay as they are. The
-- console gets the letters without accents instead, anything else outside
-- ASCII as "?".
local ASCII = {
    ["å"] = "a", ["ä"] = "a", ["ö"] = "o", ["Å"] = "A", ["Ä"] = "A", ["Ö"] = "O",
    ["ü"] = "u", ["Ü"] = "U", ["ß"] = "ss", ["é"] = "e", ["è"] = "e", ["ê"] = "e",
    ["É"] = "E", ["à"] = "a", ["â"] = "a", ["ç"] = "c", ["ô"] = "o", ["î"] = "i",
    ["ï"] = "i", ["ñ"] = "n", ["ó"] = "o", ["á"] = "a", ["í"] = "i", ["ú"] = "u",
    ["ø"] = "o", ["Ø"] = "O", ["æ"] = "ae", ["Æ"] = "AE", ["…"] = "...", ["–"] = "-", ["—"] = "-",
}
function M.ascii(s)
    if not s:find("[\128-\255]") then return s end
    return (s:gsub("[\192-\247][\128-\191]*", function(c) return ASCII[c] or "?" end):gsub("[\128-\255]", "?"))
end

return M
