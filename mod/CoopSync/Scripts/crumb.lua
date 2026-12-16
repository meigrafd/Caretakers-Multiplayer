-- Crash crumbs (needle idea 1). The main log is buffered and only flushed
-- at the end of a tick (main.lua flushLog), and pcall catches neither a crash
-- inside UE4SS nor one in the engine: after a hard crash the log's end, and
-- with it what the mod was doing, is gone. Here one short line goes to a file
-- of its own, with no buffer, before each rare message is handled and before
-- each risky part of the tick, and a "klar" line when that part returns;
-- done() closes the tick with an "ok" line. After a hard crash the last line
-- with no "klar" or "ok" after it names the handler or module the game died
-- in. A last line that is itself a "klar", "ok" or a closed frame line says
-- the game died outside the crumbed parts (or outside the mod): without the
-- "klar" lines, everything that ran after a crumbed part and wrote nothing
-- would have been blamed on that part.
-- The frame hook (boat.lua) is marked on entry and on exit with one line that
-- is written over in place ("bildruta: inne" / "bildruta: klar"), not one new
-- line each: two lines per frame would bury the tick's crumbs and roll the
-- file every few minutes. Only the hook as a whole is marked, not each frame
-- callback: they are pose streams that spawn nothing, and a mark per callback
-- would cost a write each, every frame.
-- A line written without a buffer is still in the system's file cache when
-- the process dies, so no flush to disk is needed (only a power cut loses it).
-- Stream kinds (dozens a second, the same pose again and again) are only
-- counted, in a table, and written as one line a second.
-- Nothing here may throw into the game loop: io.open, write, seek, close,
-- rename and remove return nil on failure, and every failure only stops the
-- crumbs for a while.
local M = {}

-- Crumbs between two done(); past this one "burst" line, the rest counted.
-- A join's snapshot is thousands of one-off lines in a few ticks.
M.BURST = 50
-- Past this size the file moves to .old.log and starts again: ~120 lines a
-- second in a busy world is ~3 KB/s, so it rolls every 10 minutes or so.
M.ROLL = 2 * 1024 * 1024
-- How often the counted stream kinds and the wall time are written.
M.SUMMARY = 1
-- After a failed open or write, how long until the file is tried again.
local RETRY = 5
-- The frame line, both the same length: it is written over in place.
local FRAME_IN, FRAME_OUT = "bildruta: inne\n", "bildruta: klar\n"

local path, oldPath
local file
local bytes = 0
local retryAt = -math.huge
-- A crumb since the last done(): only then is an "ok" line written.
local wrote = false
local inBurst, skipped = 0, 0
local counts = {}
local summaryAt
-- Where the frame line starts while it is the file's last line (nil once
-- anything else was written after it).
local frameAt
-- Hooks (and the frame hook) entered and not yet left, innermost last (see M.hookIn).
local inside = {}

local function now() return os.clock() end

local function giveUp()
    if file then file:close() end
    file, frameAt = nil, nil
    retryAt = now() + RETRY
end

-- When the rename fails (a virus scanner or another reader still holds the
-- file), the file starts over in place. Before, open() found the full file
-- again and every following write rolled once more: close, remove, rename and
-- open for each crumb. The tick took ~15 ms longer in both games from the
-- moment the file reached the limit, every fourth frame hitched, and it never
-- went away (user 2026-12-04, "Mikro-Ruckler").
local function roll()
    file:close()
    file, frameAt = nil, nil
    os.remove(oldPath)
    bytes = 0
    if os.rename(path, oldPath) then return end
    local f = io.open(path, "wb")
    if f then f:close() else giveUp() end
end

-- The file, open at its end. Binary and "r+" (not "a"): in append mode every
-- write goes to the end, so the frame line could not be written over.
local function open()
    if file then return file end
    if not path or now() < retryAt then return nil end
    local f = io.open(path, "r+b") or io.open(path, "wb")
    if not f then giveUp() return nil end
    f:setvbuf("no")
    file = f
    bytes = f:seek("end") or 0
    frameAt = nil
    return f
end

local function write(s)
    local f = open()
    if not f then return false end
    if not f:write(s) then giveUp() return false end
    bytes = bytes + #s
    frameAt = nil
    if bytes >= M.ROLL then roll() end
    return true
end

-- p: the crumb file. The last run's file becomes .prev.log (as main.lua
-- does with the log), for coopnet's report when that run left no snapshot.
function M.init(p)
    path = p
    oldPath = p:gsub("%.log$", ".old.log")
    local prev = p:gsub("%.log$", ".prev.log")
    if file then file:close() file = nil end
    os.remove(prev)
    os.rename(p, prev)
    os.remove(oldPath)
    bytes, retryAt, wrote, inBurst, skipped, counts, summaryAt, frameAt = 0, -math.huge, false, 0, 0, {}, nil, nil
    inside = {}
    write(string.format("-- startad %s\n", os.date("%Y-%m-%d %H:%M:%S")))
end

-- True while a crumb would be written (not past the burst limit): callers
-- that build a tag only build it then.
local function admit()
    if not path then return false end
    local n = inBurst + 1
    inBurst = n
    if n <= M.BURST then return true end
    skipped = skipped + 1
    if n == M.BURST + 1 and write(string.format("%.2f burst: over %d crumbs, the rest is only counted\n", now(), M.BURST)) then
        wrote = true
    end
    return false
end

-- A crumb: what is about to run. True when it was written; then the caller
-- writes close() when that part returns.
function M.at(tag)
    if not admit() then return false end
    if write(string.format("%.2f %s\n", now(), tostring(tag))) then wrote = true return true end
    return false
end

-- A received message about to be handled: kind, sender's slot, field count.
-- True when written (close() after the handler).
function M.rx(kind, from, n)
    if not admit() then return false end
    if write(string.format("%.2f rx %s from %s n=%d\n", now(), tostring(kind), tostring(from or "-"), n or 0)) then
        wrote = true
        return true
    end
    return false
end

-- The part a written at()/rx() named has returned. Not under the burst limit:
-- it only ever follows a crumb that was written.
function M.close(tag)
    if not path then return end
    write(tag and ("klar " .. tostring(tag) .. "\n") or "klar\n")
end

-- A stream line: counted only, no file access.
function M.count(kind)
    counts[kind] = (counts[kind] or 0) + 1
end

local function summary()
    local names = {}
    for k in pairs(counts) do names[#names + 1] = k end
    table.sort(names)
    for i, k in ipairs(names) do names[i] = k .. " " .. counts[k] end
    counts = {}
    return string.format("-- %s counted: %s\n", os.date("%H:%M:%S"), #names > 0 and table.concat(names, ", ") or "-")
end

-- Puts the frame line: in place while it is still the last line, else as a
-- new line at the end.
local function frameLine(s)
    if frameAt and file then
        if file:seek("set", frameAt) and file:write(s) then return end
        giveUp()
        return
    end
    local f = open()
    if not f then return end
    local at = bytes
    if write(s) then frameAt = at end
end

-- The in-place line names what runs now: the frame hook or any other hook
-- (main.lua wraps RegisterHook). A crash outside the tick left "bildruta: klar"
-- as the last line with UE4SS running mod Lua (user 2026-12-13, the same crash
-- on 2026-12-12): one of the other hooks, but not which. Every hook writes its
-- name over the same line on entry and exit, so the line never grows; nested
-- (a hook inside the frame hook), the outer one is named again on exit.
-- All in-place lines have one length, padded with spaces.
M.SLOT_WIDTH = 63

local function slotText(s)
    if #s > M.SLOT_WIDTH then s = s:sub(1, M.SLOT_WIDTH) end
    return s .. string.rep(" ", M.SLOT_WIDTH - #s) .. "\n"
end

-- After a name has left: the outer one still inside, or that one done.
local function afterLeaving(name)
    local outer = inside[#inside]
    return slotText(outer and (outer .. ": inne") or (name .. ": klar"))
end

-- The frame hook was entered (boat.lua, every frame).
function M.frameIn()
    if not path then return end
    inside[#inside + 1] = "bildruta"
    frameLine(slotText(FRAME_IN:sub(1, -2)))
end

-- The frame hook returned: the frame line closed in place, or, when the frame
-- wrote crumbs of its own, closed with an "ok" like a tick.
function M.frameOut()
    if not path then return end
    if inside[#inside] == "bildruta" then inside[#inside] = nil end
    if frameAt then frameLine(afterLeaving(FRAME_OUT:match("^(%S+):"))) end
    M.done("bildruta")
end

-- Another hook was entered (main.lua's RegisterHook wrapper): name is the
-- hooked function's short name.
function M.hookIn(name)
    if not path then return end
    local tag = "hook " .. tostring(name)
    inside[#inside + 1] = tag
    frameLine(slotText(tag .. ": inne"))
end

-- That hook returned (or threw).
function M.hookOut(name)
    if not path then return end
    local tag = "hook " .. tostring(name)
    if inside[#inside] == tag then inside[#inside] = nil end
    frameLine(afterLeaving(tag))
end

-- The end of a tick or frame (where: "tick", "bildruta"). Writes "ok" only
-- when something was written since the last done, and once a second the
-- counted stream lines with the wall time (to find the place in the main log).
function M.done(where)
    if not path then return end
    if wrote then
        wrote = false
        write(skipped > 0 and string.format("ok %s (+%d without a crumb)\n", where, skipped) or ("ok " .. where .. "\n"))
    end
    inBurst, skipped = 0, 0
    local t = now()
    if not summaryAt or t < summaryAt then summaryAt = t end
    if t - summaryAt >= M.SUMMARY then
        summaryAt = t
        write(summary())
    end
end

return M
