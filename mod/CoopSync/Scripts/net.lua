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
-- M.sendSure is M.send for the line that ends a state stream (see GUARD_KEY),
-- M.sendToSure the same for one player.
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

-- Written lines wait in the file's buffer (one WriteFile per flush instead of
-- one per line: the flush alone was 4 us of a 4-7 us send, and a burst of a
-- thousand lines took 6.5 ms in one tick). They go out at the latest when the
-- next line comes FLUSH_AGE after the first waiting one, and at every
-- M.flush: the end of each frame (boat.lua) and tick (main.lua), and the
-- start of each M.receive. Lines for coopnet itself (LOCAL_ONLY) go at once.
local FLUSH_AGE = 0.004
local OUT_BUFFER = 65536
local dirty, dirtyAt = false, 0

-- out.log moves on to out.<n>.log past OUT_ROTATE bytes, the way coopnet
-- moves in.log on (in.cur / rotate|0|<n>): a long session left a log of
-- hundreds of MB. coopnet removes the old file once it has read to the end.
M.OUT_ROTATE = 32 << 20
local outIndex, outBytes = 0, 0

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

local function outName(n)
    return DIR .. ((n == 0) and "out.log" or ("out." .. n .. ".log"))
end

-- The index in in.cur or out.cur (0 without one).
local function readCur(name)
    local n = 0
    local f = io.open(DIR .. name, "r")
    if f then
        n = tonumber(f:read("*l") or "") or 0
        f:close()
    end
    return n
end

local function currentIndex() return readCur("in.cur") end

-- Skip whatever is already in in.log so a hot reload does not replay old messages.
function M.init(role)
    if outFile then
        pcall(outFile.flush, outFile)
        pcall(outFile.close, outFile)
        outFile, dirty = nil, false
    end
    DIR = "ue4ss/Mods/CoopSync/io/" .. role .. "/"
    outIndex = readCur("out.cur")
    OUT = outName(outIndex)
    outBytes = fileSize(OUT)
    IN = inName(currentIndex())
    inOffset = fileSize(IN)
end

-- While the test bench replays a recording here (uppspela.lua), nothing that
-- changes the world reaches the other game: replayed recycler output was
-- sent on as drops and threw the host's boat about (2026-11-15).
local QUIET_ALLOWED = { pos = true, ping = true, pong = true, hello = true, welcome = true }
M.quietUntil = 0

local function openOut(path, mode)
    local f = io.open(path, mode)
    -- A full buffer, never MSVC's small default: a line is never cut in two
    -- (coopnet reads only up to the last newline anyway).
    if f then f:setvbuf("full", OUT_BUFFER) end
    return f
end

-- Lines written so far out to coopnet. A failed flush loses what waited (as a
-- failed write lost its line before); the file is opened again on the next line.
function M.flush()
    if not dirty then return end
    dirty = false
    if not outFile then return end
    if not outFile:flush() then
        pcall(outFile.close, outFile)
        outFile = nil
    end
end

-- On to out.<n>.log, between two lines. The new file and out.cur come first:
-- a coopnet that starts in between then reads the new file (out.cur), or
-- the old one up to the marker, never the old one past its end.
local function rotateOut()
    local n = outIndex + 1
    local new = openOut(outName(n), "wb")
    if not new then
        outBytes = 0        -- tried again after another OUT_ROTATE
        return
    end
    local cur = io.open(DIR .. "out.cur", "w")
    if cur then
        cur:write(tostring(n))
        cur:close()
    end
    outFile:write("rotate|0|", tostring(n), "\n")
    outFile:flush()
    pcall(outFile.close, outFile)
    outFile, OUT, outIndex, outBytes, dirty = new, outName(n), n, 0, false
end

-- Reused for every line: a table and a closure per line were 1.1 KB of garbage.
local parts = {}
local partsN = 0

local function write(dest, kind, ...)
    if os.clock() < M.quietUntil and not QUIET_ALLOWED[kind] then return true end
    seq = seq + 1
    if not outFile then outFile = openOut(OUT, "ab") end
    if not outFile then return false end
    parts[1], parts[2] = kind, seq
    local n = 2
    -- Up to the first nil, as before (ipairs).
    for i = 1, select("#", ...) do
        local v = select(i, ...)
        if v == nil then break end
        local t = type(v)
        if t ~= "string" and t ~= "number" then v = tostring(v) end
        n = n + 1
        parts[n] = v
    end
    for i = n + 1, partsN do parts[i] = nil end
    partsN = n
    local line = table.concat(parts, "|", 1, n)
    if dest then line = "@" .. dest .. "|" .. line end
    if not outFile:write(line, "\n") then
        pcall(outFile.close, outFile)
        outFile, dirty = nil, false
        return false
    end
    outBytes = outBytes + #line + 1
    local now = os.clock()
    if not dirty then
        dirty, dirtyAt = true, now
    elseif now - dirtyAt > FLUSH_AGE then
        M.flush()
    end
    if LOCAL_ONLY[kind] then M.flush() end
    if outBytes >= M.OUT_ROTATE then
        M.flush()
        if outFile then
            local okR = pcall(rotateOut)
            if not okR then
                if outFile then pcall(outFile.close, outFile) end
                outFile, dirty = nil, false
            end
        end
    end
    return true
end

-- To every other player (a guest's line goes through the host).
function M.send(kind, ...)
    return write(nil, kind, ...)
end

-- To every other player, reliably whatever the kind: the last line of a state
-- stream (coopnet sends GUARD_KEY's kinds unreliable), which nothing repeats.
function M.sendSure(kind, ...)
    return write("*R", kind, ...)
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

-- To one player, reliably whatever the kind (sendSure for one player: a
-- charge batch with a level fallen to 0 for one guest, power.lua).
function M.sendToSure(slot, kind, ...)
    slot = tonumber(slot)
    if not slot or slot < 1 or slot > 8 or slot % 1 ~= 0 then return false end
    if slot == M.me then return true end
    return write(string.format("%dR", slot), kind, ...)
end

function M.isHost() return M.me == M.HOST end

-- Receiving state streams out of order ---------------------------------------
-- coopnet sends these kinds unreliable (session.STATE_KINDS): a line may be
-- lost, or come after a newer one of the same thing. Every line carries its
-- sender's sequence number (one counter per game), so a line older than one
-- already handled for the same thing from the same sender is dropped here.
-- Field that names the thing (0: one stream per sender). Not here: pos
-- (peers.lua orders it by its stamp), and swp/cflow/charge, batches whose
-- lines name different things each time.
local GUARD_KEY = { npc = 3, boat = 3, prop = 3, veh = 3, anim = 0, dron = 0, zap = 0 }
-- Reliable lines that end a prop's stream: a prop line sent before one of
-- them is dropped. A rest or letgo sent before that sender carried the thing
-- again (a newer prop line with the hand mark, field 12) is dropped too, so
-- a late one does not end the new carry. A weld or gone is never dropped:
-- the game welds a crate still in the hand, and its stream goes on after.
local CLOSES = { rest = "prop", letgo = "prop", weld = "prop", gone = "prop" }
local CARRY_ENDS = { rest = true, letgo = true }
local HAND_FIELD = 12
-- A sender whose counter is this far back started over (a hot reload).
local RESTART_GAP = 1000
-- Nothing from a sender this long: what was kept for it is forgotten (a new
-- player in that slot, a game that started over, a world load).
local GUARD_QUIET = 3.0
local KEYS_MAX = 4096
-- slot -> { top, heard, n, last = {kind -> {key -> seq}}, closed = {kind -> {key -> seq}},
-- carried = {prop id -> seq of its latest carried pose} }
local guards = {}
M.dropped = 0

local function newGuard(now)
    return { top = 0, heard = now, n = 0, last = {}, closed = {}, carried = {} }
end

local function forget(slot)
    if slot then guards[slot] = nil else guards = {} end
end
M.forgetStreams = forget

-- How many things are kept for a sender (diagnostics, tests).
function M.streamKeys(slot)
    local g = guards[slot]
    return g and g.n or 0
end

local function sub(t, kind)
    local s = t[kind]
    if not s then s = {} t[kind] = s end
    return s
end

-- npcs (the host's list of its NPCs) also ends streams: an npc line older
-- than the list for a key not on it is dropped, and a key the host has sent
-- a newer line for stays on the list (the list was made before it came).
local function npcList(g, fields, s)
    local last = g.last.npc
    if not last then return end
    local listed = {}
    for key in (fields[3] or ""):gmatch("[^,]+") do listed[key] = true end
    local closed = sub(g.closed, "npc")
    local extra
    for key, ls in pairs(last) do
        if not listed[key] then
            if ls > s then
                extra = extra or {}
                extra[#extra + 1] = key
            else
                closed[key] = s
                last[key] = nil
            end
        end
    end
    if extra then
        local list = fields[3] or ""
        fields[3] = list .. ((list == "") and "" or ",") .. table.concat(extra, ",")
    end
end

-- false: drop the line.
local function admit(fields, from, now)
    local s = tonumber(fields[2])
    if not s then return true end
    local g = guards[from]
    if not g or now - g.heard > GUARD_QUIET or s < g.top - RESTART_GAP or g.n > KEYS_MAX then
        g = newGuard(now)
        guards[from] = g
    end
    g.heard = now
    if s > g.top then g.top = s end
    local kind = fields[1]
    local field = GUARD_KEY[kind]
    if field then
        local key = (field == 0) and "" or (fields[field] or "")
        local closed = g.closed[kind]
        if closed and closed[key] and s < closed[key] then return false end
        local last = sub(g.last, kind)
        local ls = last[key]
        if ls and s <= ls then return false end
        if not ls then g.n = g.n + 1 end
        last[key] = s
        if field == 3 and fields[HAND_FIELD] == "1" and kind == "prop" then g.carried[key] = s end
        return true
    end
    local stream = CLOSES[kind]
    if stream then
        local key = fields[3] or ""
        local carried = g.carried[key]
        if CARRY_ENDS[kind] and carried and carried > s then return false end
        local closed = sub(g.closed, stream)
        if not closed[key] then g.n = g.n + 1 end
        if not closed[key] or closed[key] < s then closed[key] = s end
        return true
    end
    if kind == "npcs" then
        npcList(g, fields, s)
    elseif kind == "hello" then
        -- A guest's game says hello when it joins: a new player, or one
        -- that started over.
        guards[from] = newGuard(now)
    end
    return true
end

local function switchFile(n)
    local old = IN
    if inFile then pcall(inFile.close, inFile) end
    inFile = nil
    IN, inOffset = inName(n), 0
    if old ~= IN then os.remove(old) end
end

-- Returns a list of messages, each a table {kind, seq, field1, ..., from = slot}.
function M.receive()
    -- Called every frame and tick: what was sent since goes out here at the latest.
    M.flush()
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
    local now = os.clock()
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
                    if admit(fields, from, now) then
                        fields.from = from
                        msgs[#msgs + 1] = fields
                    else
                        M.dropped = M.dropped + 1
                    end
                end
            elseif fields[1] == "rotate" then
                rotateTo = tonumber(fields[3])
            else
                if fields[1] == "steam" then
                    if fields[3] == "slot" then
                        M.me = tonumber(fields[4])
                        M.max = tonumber(fields[5]) or M.max
                        forget()
                    elseif fields[3] == "peer" or fields[3] == "peerleft" then
                        forget(tonumber(fields[4]))
                    end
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
    forget()
end

return M
