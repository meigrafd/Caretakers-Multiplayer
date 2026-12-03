-- Line-based link to coopnet.py through append-only files.
-- out.log: written here, read by coopnet. in.log: written by coopnet, read here.
--
-- Up to eight players: every game has a slot, the host 1 and guests 2..8
-- (coopnet/session.py). A line from another game arrives as "<slot>><line>";
-- the slot is kept in msg.from, and msg[1], msg[2], ... are the line's own
-- fields as before. coopnet's own lines (sequence 0) have no msg.from.
--
-- M.send goes to every other player. M.sendHost goes to the host only (a
-- question only the host answers); M.sendTo(slot, ...) to one player.
local M = {}

local DIR, OUT, IN
local inOffset = 0
local seq = 0
-- Both files stay open: opening a file that another process is writing cost
-- about 10 ms a time on Windows (each tick, and each message sent).
local outFile, inFile

M.HOST = 1
-- The own slot, once coopnet has said it (steam|0|slot): 1 while hosting,
-- 2..8 as a guest that the host has let in. M.max is the host's player limit.
M.me, M.max = nil, 8

-- Kinds only the own coopnet may say. From another player they would pass for
-- its word (a made-up "savefile" loads a world, "steam|..|clipcode" joins a
-- host), so they are dropped; so is anything from a player with sequence 0.
local LOCAL_ONLY = {
    steam = true, save = true, mouse = true, update = true, report = true, rotate = true,
    savefile = true, fileprogress = true, filesent = true, fileerror = true,
}

local function fileSize(path)
    local f = io.open(path, "rb")
    if not f then return 0 end
    local size = f:seek("end")
    f:close()
    return size
end

-- coopnet moves on to in.<n>.log when a file has grown large (rotate|0|<n>).
local function inName(n)
    return DIR .. ((n == 0) and "in.log" or ("in." .. n .. ".log"))
end

local function currentIndex()
    local n = 0
    local f = io.open(DIR .. "in.cur", "r")
    if f then
        n = tonumber(f:read("*l") or "") or 0
        f:close()
    end
    return n
end

-- Skip whatever is already in in.log so a hot reload does not replay old messages.
function M.init(role)
    DIR = "ue4ss/Mods/CoopSync/io/" .. role .. "/"
    OUT = DIR .. "out.log"
    IN = inName(currentIndex())
    inOffset = fileSize(IN)
end

-- While the test bench replays a recording here (uppspela.lua), nothing that
-- changes the world reaches the other game: replayed recycler output was
-- sent on as drops and threw the host's boat about (2026-11-15).
local QUIET_ALLOWED = { pos = true, ping = true, pong = true, hello = true, welcome = true }
M.quietUntil = 0

local function write(dest, kind, ...)
    if os.clock() < M.quietUntil and not QUIET_ALLOWED[kind] then return true end
    seq = seq + 1
    local parts = { kind, tostring(seq) }
    for _, v in ipairs({ ... }) do parts[#parts + 1] = tostring(v) end
    if not outFile then outFile = io.open(OUT, "ab") end
    if not outFile then return false end
    local line = table.concat(parts, "|")
    if dest then line = "@" .. dest .. "|" .. line end
    local ok = pcall(function()
        outFile:write(line, "\n")
        outFile:flush()
    end)
    if not ok then pcall(function() outFile:close() end) outFile = nil return false end
    return true
end

-- To every other player (a guest's line goes through the host).
function M.send(kind, ...)
    return write(nil, kind, ...)
end

-- To the host only; nothing happens when this game is the host.
function M.sendHost(kind, ...)
    if M.me == M.HOST then return true end
    return write(M.HOST, kind, ...)
end

-- To one player by slot (msg.from of what is being answered).
function M.sendTo(slot, kind, ...)
    slot = tonumber(slot)
    if not slot or slot < 1 or slot > 8 or slot % 1 ~= 0 then return false end
    if slot == M.me then return true end
    return write(string.format("%d", slot), kind, ...)
end

function M.isHost() return M.me == M.HOST end

local function switchFile(n)
    local old = IN
    if inFile then pcall(inFile.close, inFile) end
    inFile = nil
    IN, inOffset = inName(n), 0
    if old ~= IN then os.remove(old) end
end

-- Returns a list of messages, each a table {kind, seq, field1, ..., from = slot}.
function M.receive()
    if not inFile then inFile = io.open(IN, "rb") end
    if not inFile and IN ~= inName(0) then
        -- The rotated file this run started on is gone (a coopnet of the last
        -- run): go by in.cur again, else back to in.log from its start.
        IN, inOffset = inName(currentIndex()), 0
        inFile = io.open(IN, "rb")
        if not inFile then
            IN = inName(0)
            inFile = io.open(IN, "rb")
        end
    end
    local f = inFile
    if not f then return {} end
    local okS, size = pcall(f.seek, f, "end")
    if not okS or not size then pcall(f.close, f) inFile = nil return {} end
    if size < inOffset then inOffset = 0 end
    if size == inOffset then return {} end
    f:seek("set", inOffset)
    local data = f:read(size - inOffset)
    if not data then return {} end
    local lastNewline = data:match(".*()\n")
    if not lastNewline then return {} end
    inOffset = inOffset + lastNewline
    local msgs = {}
    local rotateTo
    for line in data:sub(1, lastNewline):gmatch("([^\n]*)\n") do
        local from
        local b1, b2 = line:byte(1, 2)
        if b2 == 62 and b1 and b1 >= 49 and b1 <= 56 then
            from = b1 - 48
            line = line:sub(3)
        end
        local fields = {}
        for part in (line .. "|"):gmatch("([^|]*)|") do fields[#fields + 1] = part end
        if #fields >= 2 then
            if from then
                if not LOCAL_ONLY[fields[1]] and fields[2] ~= "0" then
                    fields.from = from
                    msgs[#msgs + 1] = fields
                end
            elseif fields[1] == "rotate" then
                rotateTo = tonumber(fields[3])
            else
                if fields[1] == "steam" and fields[3] == "slot" then
                    M.me = tonumber(fields[4])
                    M.max = tonumber(fields[5]) or M.max
                end
                msgs[#msgs + 1] = fields
            end
        end
    end
    -- The last line of a full file: what follows is in the next one.
    if rotateTo then switchFile(rotateTo) end
    return msgs
end

-- The session is over (lobby): the slot belonged to it.
function M.reset()
    M.me = nil
end

return M
