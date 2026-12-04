-- The language of the mod's own log lines (console and log file). The lines
-- are written in Swedish, as the mod's author writes them; with "en" each
-- line's format is looked up in logtext.lua and written in English instead.
-- The values that go into a line are looked up too (logwords.lua): the
-- code's own words and small sub-formats are translated, names and errors
-- from the game stay as they are, and anything without a translation stays
-- Swedish.
--
-- This game's own choice, kept in a small file in its io folder like the
-- player name, switched in the Multiplayer menu. Swedish by default: the logs
-- stay as the author's builds write them.
local M = {}

M.english = false
local path
local table_      -- logtext.lua, loaded the first time English is on

function M.init(ioName)
    path = "ue4ss/Mods/CoopSync/io/" .. ioName .. "/loggsprak.txt"
    local f = io.open(path, "r")
    if not f then return end
    local s = f:read("l")
    f:close()
    M.english = s ~= nil and s:match("^%s*en%s*$") ~= nil
end

-- The format to write for fmt.
function M.format(fmt)
    if not M.english then return fmt end
    if not table_ then
        local ok, t = pcall(require, "logtext")
        table_ = ok and type(t) == "table" and t or {}
    end
    return table_[fmt] or fmt
end

-- logwords.lua, split up the first time English is on: whole words, sub-
-- formats as anchored patterns, and tails glued onto other values.
local words, patterns, pieces
local PH = "%%[-+ #0]*%d*%.?%d*[a-zA-Z%%]"
local CAPTURE = { d = "([%+%-]?%d+)", i = "([%+%-]?%d+)", x = "(%x+)", s = "(.-)" }

local function escape(s)
    return (s:gsub("[%^%$%(%)%%%.%[%]%*%+%-%?]", "%%%0"))
end

-- The Lua pattern for a sub-format and the kinds of its placeholders.
local function compile(sv, anchored)
    local pat, kinds, at = {}, {}, 1
    while true do
        local a, b = sv:find(PH, at)
        if not a then break end
        pat[#pat + 1] = escape(sv:sub(at, a - 1))
        local kind = sv:sub(b, b)
        if kind == "%" then
            pat[#pat + 1] = "%%"
        else
            pat[#pat + 1] = CAPTURE[kind] or "([%+%-]?[%d%.]+)"
            kinds[#kinds + 1] = kind
        end
        at = b + 1
    end
    pat[#pat + 1] = escape(sv:sub(at))
    local body = table.concat(pat)
    return anchored and ("^" .. body .. "$") or body, kinds
end

local function loadWords()
    local ok, t = pcall(require, "logwords")
    words = ok and type(t) == "table" and t or {}
    patterns, pieces = {}, {}
    for sv, en in pairs(words) do
        if sv:find(PH) then
            -- Anchored for a whole value; one starting with text is also
            -- looked for inside a longer value.
            local pat, kinds = compile(sv, true)
            patterns[#patterns + 1] = { pat = pat, inner = not sv:find("^" .. PH) and pat:sub(2, -2) or nil,
                kinds = kinds, en = en }
        elseif #sv >= 3 then
            pieces[#pieces + 1] = { sv = sv, en = en }
        end
    end
    -- Longer first, so a shorter one inside a longer one is not cut up.
    table.sort(pieces, function(a, b) return #a.sv > #b.sv end)
    table.sort(patterns, function(a, b) return #a.pat > #b.pat end)
end

-- en with its placeholders filled by the captured pieces, in order; a
-- captured %s that is one of the words is translated as well.
local function fill(p, caps)
    local i = 0
    return (p.en:gsub(PH, function(ph)
        if ph == "%%" then return "%" end
        i = i + 1
        local c = caps[i] or ""
        if p.kinds[i] == "s" then c = words[c] or c end
        return c
    end))
end

-- Whether byte position i of s is outside a word: before the start, after
-- the end, or a space or punctuation other than "_" (a name like BP_x_C is
-- one word). Bytes of å, ä, ö count as letters.
local function edge(s, i)
    if i < 1 or i > #s then return true end
    local c = s:byte(i)
    return c < 128 and c ~= 95 and not string.char(c):find("%w")
end

-- s with every whole occurrence of piece p replaced. A piece starting or
-- ending with a space or punctuation needs no word edge on that side.
local function replacePiece(s, p)
    local sv, out, at = p.sv, {}, 1
    local openL, openR = edge(sv, 1), edge(sv, #sv)
    while true do
        local a, b = s:find(sv, at, true)
        if not a then break end
        if (openL or edge(s, a - 1)) and (openR or edge(s, b + 1)) then
            out[#out + 1] = s:sub(at, a - 1)
            out[#out + 1] = p.en
        else
            out[#out + 1] = s:sub(at, b)
        end
        at = b + 1
    end
    if at == 1 then return s end
    out[#out + 1] = s:sub(at)
    return table.concat(out)
end

local function word(s)
    local w = words[s]
    if w then return w end
    for _, p in ipairs(patterns) do
        local caps = { s:match(p.pat) }
        if caps[1] ~= nil then return fill(p, caps) end
    end
    -- A value put together from several pieces: each known piece inside it.
    for _, p in ipairs(patterns) do
        if p.inner and s:find(p.inner) then
            s = s:gsub(p.inner, function(...) return fill(p, { ... }) end)
        end
    end
    for _, p in ipairs(pieces) do
        if s:find(p.sv, 1, true) then s = replacePiece(s, p) end
    end
    return s
end

-- The values for a line: unchanged in Swedish, string values looked up in
-- logwords.lua in English. A lookup that fails leaves the value as it is.
function M.args(...)
    if not M.english then return ... end
    if not words then loadWords() end
    local n = select("#", ...)
    local v = { ... }
    for i = 1, n do
        if type(v[i]) == "string" and #v[i] <= 400 then
            local ok, r = pcall(word, v[i])
            if ok and r then v[i] = r end
        end
    end
    return table.unpack(v, 1, n)
end

function M.toggle()
    M.english = not M.english
    local f = path and io.open(path, "w")
    if f then
        f:write(M.english and "en" or "sv", "\n")
        f:close()
    end
    return M.english
end

return M
