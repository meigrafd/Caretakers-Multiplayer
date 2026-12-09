-- A small JSON reader and writer for the mod's own files (store.lua).
--
-- encode writes objects with their keys sorted and two spaces of indent, so the
-- file reads well and a diff shows only what changed. A table with the keys
-- 1..n is an array; an empty table is an object unless json.array marked it.
-- Numbers: whole numbers without a point, others with up to 10 decimals; NaN
-- and infinity are written as null. Strings are UTF-8 and only the characters
-- JSON requires are escaped.
--
-- decode returns the value, or nil and a message. null becomes nil (a key with
-- null is simply absent).
local M = {}

local ARRAY = {}

-- Marks t as an array, so it is written as [] when empty.
function M.array(t)
    return setmetatable(t or {}, ARRAY)
end

local ESC = { ['"'] = '\\"', ["\\"] = "\\\\", ["\b"] = "\\b", ["\f"] = "\\f", ["\n"] = "\\n", ["\r"] = "\\r", ["\t"] = "\\t" }

local function quote(s)
    return '"' .. s:gsub('[%c"\\]', function(c)
        return ESC[c] or string.format("\\u%04x", c:byte())
    end) .. '"'
end

local function number(n)
    if n ~= n or n == math.huge or n == -math.huge then return "null" end
    if math.type(n) == "integer" then return string.format("%d", n) end
    if n == math.floor(n) and math.abs(n) < 2 ^ 53 then return string.format("%d", math.floor(n)) end
    local s = string.format("%.10f", n):gsub("0+$", ""):gsub("%.$", "")
    return s
end

local function isArray(t)
    if getmetatable(t) == ARRAY then return true end
    local n = #t
    if n == 0 then return false end
    local count = 0
    for k in pairs(t) do
        if math.type(k) ~= "integer" or k < 1 or k > n then return false end
        count = count + 1
    end
    return count == n
end

local encodeValue

local function encodeTable(t, indent, seen)
    if seen[t] then error("json: a table contains itself") end
    seen[t] = true
    local inner = indent .. "  "
    local parts = {}
    local out
    if isArray(t) then
        for i = 1, #t do parts[i] = inner .. encodeValue(t[i], inner, seen) end
        out = #parts == 0 and "[]" or ("[\n" .. table.concat(parts, ",\n") .. "\n" .. indent .. "]")
    else
        local keys = {}
        for k in pairs(t) do
            if type(k) ~= "string" and type(k) ~= "number" then error("json: key of type " .. type(k)) end
            keys[#keys + 1] = tostring(k)
        end
        table.sort(keys)
        for _, k in ipairs(keys) do
            local v = t[k]
            if v == nil then v = t[tonumber(k)] end
            parts[#parts + 1] = inner .. quote(k) .. ": " .. encodeValue(v, inner, seen)
        end
        out = #parts == 0 and "{}" or ("{\n" .. table.concat(parts, ",\n") .. "\n" .. indent .. "}")
    end
    seen[t] = nil
    return out
end

encodeValue = function(v, indent, seen)
    local kind = type(v)
    if kind == "nil" then return "null" end
    if kind == "boolean" then return v and "true" or "false" end
    if kind == "number" then return number(v) end
    if kind == "string" then return quote(v) end
    if kind == "table" then return encodeTable(v, indent, seen) end
    error("json: cannot write a " .. kind)
end

function M.encode(v)
    return encodeValue(v, "", {})
end

-- Reading.

local function utf8char(cp)
    if cp < 0x80 then return string.char(cp) end
    return utf8.char(cp)
end

local decodeValue

local function skip(s, i)
    return s:find("[^ \t\r\n]", i) or #s + 1
end

local function fail(s, i, what)
    error({ msg = string.format("json: %s at character %d", what, i) })
end

local function decodeString(s, i)
    -- s:sub(i, i) == '"'
    local out = {}
    local j = i + 1
    while true do
        local c = s:sub(j, j)
        if c == "" then fail(s, j, "unfinished string") end
        if c == '"' then return table.concat(out), j + 1 end
        if c == "\\" then
            local e = s:sub(j + 1, j + 1)
            local simple = ({ ['"'] = '"', ["\\"] = "\\", ["/"] = "/", b = "\b", f = "\f", n = "\n", r = "\r", t = "\t" })[e]
            if simple then
                out[#out + 1] = simple
                j = j + 2
            elseif e == "u" then
                local hex = s:sub(j + 2, j + 5)
                if not hex:match("^%x%x%x%x$") then fail(s, j, "bad \\u escape") end
                local cp = tonumber(hex, 16)
                j = j + 6
                -- A surrogate pair.
                if cp >= 0xD800 and cp <= 0xDBFF and s:sub(j, j + 1) == "\\u" then
                    local lo = tonumber(s:sub(j + 2, j + 5), 16)
                    if lo and lo >= 0xDC00 and lo <= 0xDFFF then
                        cp = 0x10000 + (cp - 0xD800) * 0x400 + (lo - 0xDC00)
                        j = j + 6
                    end
                end
                out[#out + 1] = utf8char(cp)
            else
                fail(s, j, "bad escape")
            end
        else
            local k = s:find('["\\]', j) or #s + 1
            out[#out + 1] = s:sub(j, k - 1)
            j = k
        end
    end
end

local function decodeNumber(s, i)
    local num = s:match("^-?%d+%.?%d*[eE]?[-+]?%d*", i)
    if not num or num == "" or num == "-" then fail(s, i, "bad number") end
    local v
    if num:find("[%.eE]") then v = tonumber(num) else v = math.tointeger(tonumber(num)) or tonumber(num) end
    if v == nil then fail(s, i, "bad number") end
    return v, i + #num
end

decodeValue = function(s, i, depth)
    if depth > 100 then fail(s, i, "nested too deep") end
    i = skip(s, i)
    local c = s:sub(i, i)
    if c == "{" then
        local t = {}
        i = skip(s, i + 1)
        if s:sub(i, i) == "}" then return t, i + 1 end
        while true do
            i = skip(s, i)
            if s:sub(i, i) ~= '"' then fail(s, i, "expected a key") end
            local k
            k, i = decodeString(s, i)
            i = skip(s, i)
            if s:sub(i, i) ~= ":" then fail(s, i, "expected ':'") end
            local v
            v, i = decodeValue(s, i + 1, depth + 1)
            t[k] = v
            i = skip(s, i)
            local d = s:sub(i, i)
            if d == "}" then return t, i + 1 end
            if d ~= "," then fail(s, i, "expected ',' or '}'") end
            i = i + 1
        end
    elseif c == "[" then
        local t = M.array({})
        i = skip(s, i + 1)
        if s:sub(i, i) == "]" then return t, i + 1 end
        local n = 0
        while true do
            local v
            v, i = decodeValue(s, i, depth + 1)
            n = n + 1
            t[n] = v
            i = skip(s, i)
            local d = s:sub(i, i)
            if d == "]" then return t, i + 1 end
            if d ~= "," then fail(s, i, "expected ',' or ']'") end
            i = i + 1
        end
    elseif c == '"' then
        return decodeString(s, i)
    elseif c == "-" or c:match("%d") then
        return decodeNumber(s, i)
    elseif s:sub(i, i + 3) == "true" then
        return true, i + 4
    elseif s:sub(i, i + 4) == "false" then
        return false, i + 5
    elseif s:sub(i, i + 3) == "null" then
        return nil, i + 4
    end
    fail(s, i, c == "" and "unexpected end" or "unexpected character")
end

function M.decode(s)
    if type(s) ~= "string" then return nil, "json: not a string" end
    -- A UTF-8 byte order mark (an editor may add one).
    if s:sub(1, 3) == "\239\187\191" then s = s:sub(4) end
    local ok, v, i = pcall(decodeValue, s, 1, 0)
    if not ok then
        return nil, type(v) == "table" and v.msg or tostring(v)
    end
    i = skip(s, i)
    if i <= #s then return nil, string.format("json: extra text at character %d", i) end
    return v
end

return M
