-- Loads the mod's own modules, so that a line number in an error is the line
-- in the file.
--
-- UE4SS 4 puts a searcher of its own in front of Lua's (LuaMod.cpp): it reads
-- the file and loads "return function()\n" .. text .. "\nend". That is one
-- line more at the top, so every line number Lua gives for a module loaded
-- with require was one too high: in an error's text, in a traceback, and in
-- the place of a "pcall error" line (host's log 2026-12-20: boat.lua:193 for
-- its line 192, and the pcall of line 190 named as 191). main.lua, which
-- UE4SS runs as a file, was right. Asked of the running game: log.line,
-- defined in line 31 of log.lua, was "linedefined 32" there.
--
-- This searcher goes in front of that one and loads the file as it is. main.lua
-- loads this file with loadfile before its first require. A module that is
-- not in the mod's Scripts folder (UEHelpers) is left to the next searcher.
--
-- The path is relative to the game's Win64 folder, like every file the mod
-- opens: Lua's own file calls cannot open a path with letters outside the
-- system's code page, and a relative one has none of the player's folders.
local M = { DIR = "ue4ss/Mods/CoopSync/Scripts/", own = 0, installed = false }

-- A searcher as require wants one: the loader and the file's path, or a text
-- saying why not.
function M.searcher(name)
    local path = M.DIR .. tostring(name) .. ".lua"
    local f = io.open(path, "rb")
    if not f then return "\n\tno file '" .. path .. "'" end
    f:close()
    local chunk, err = loadfile(path)
    -- There, but it does not compile: said here, with the right line (left to
    -- UE4SS's searcher the same error would come with the line after it).
    if not chunk then error(string.format("error loading module '%s' from file '%s':\n\t%s", tostring(name), path, tostring(err)), 0) end
    M.own = M.own + 1
    return chunk, path
end

function M.install()
    if M.installed then return end
    table.insert(package.searchers, 1, M.searcher)
    M.installed = true
end

return M
