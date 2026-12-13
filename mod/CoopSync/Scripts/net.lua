-- Line-based link to coopnet.py through append-only files.
-- out.log: written here, read by coopnet. in.log: written by coopnet, read here.
--
-- Up to MAX_PLAYERS (maxplayers.lua): every game has a slot, the host 1 and
-- guests 2..MAX_PLAYERS (coopnet/session.py). A line from another game arrives as "<slot>><line>";
-- the slot is kept in msg.from, and msg[1], msg[2], ... are the line's own
-- fields as before. coopnet's own lines (sequence 0) have no msg.from.
--
-- M.send goes to every other player. M.sendHost goes to the host only (a
-- question only the host answers); M.sendTo(slot, ...) to one player.
-- M.sendSure is M.send for the line that ends a state stream (see GUARD_KEY),
-- M.sendToSure the same for one player.
local M = {}
local MAX_PLAYERS = require("maxplayers")

local DIR, OUT, IN
local inOffset = 0
local seq = 0
-- Both files stay open: opening a file that another process is writing cost
-- about 10 ms a time on Windows (each tick, and each message sent).
local outFile, inFile

M.HOST = 1
-- The own slot, once coopnet has said it (steam|0|slot): 1 while hosting,
-- 2..MAX_PLAYERS as a guest that the host has let in. M.max is the host's player limit.
M.me, M.max = nil, MAX_PLAYERS
-- "<slot>>" in front of a line from another game: the slot is one digit,
-- "1" up to the last slot (byte values, the reader works on bytes).
local DIGIT_0 = string.byte("0")
local DIGIT_1, DIGIT_MAX = DIGIT_0 + 1, DIGIT_0 + MAX_PLAYERS

-- Kinds only the own coopnet may say. From another player they would pass for
-- its word (a made-up "savefile" loads a world, "steam|..|clipcode" joins a
-- host, "key" types into the report box), so they are dropped; so is anything
-- from a player with sequence 0. luatests/test_net.py checks that every kind
-- coopnet writes as its own ("<kind>|0|") is here.
local LOCAL_ONLY = {
    steam = true, save = true, mouse = true, update = true, report = true, rotate = true,
    savefile = true, fileprogress = true, filesent = true, fileerror = true,
    typing = true, key = true, modpack = true,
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
-- hset (the host's settings, hostset.lua) changes nothing in a world.
local QUIET_ALLOWED = { pos = true, ping = true, pong = true, pings = true, hello = true, welcome = true, hset = true }
M.quietUntil = 0
-- Set by lobby.lua: hosting with no guest in. coopnet hands a game line to
-- every guest and keeps nothing for later ones, so with none in it read and
-- dropped every line the mod wrote (44 000 lines in a solo session,
-- 2026-12-03); they are not written at all now. Lines for coopnet itself
-- (LOCAL_ONLY, a save file to send) still go. A guest is never alone: its
-- hello must reach the host.
M.alone = false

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

-- States with a version -------------------------------------------------------------
-- These kinds say what one object is now: fields 3 to this one name it. Two
-- players changing it at once each got the other's word last, and the games
-- stayed apart. So each word carries a version, "~<number>.<slot>" as its last
-- field: the number is one above the highest anyone was heard to use, and with
-- equal numbers the lower slot counts. Every game ends with the same word,
-- whatever order they come in; an older one is dropped here.
local STATE_KEY = { switch = 3, mstate = 3, cdir = 3, sockst = 4, doorstate = 3, paint = 3, term = 3, lvl = 3, boxlid = 3 }
local stateTop = 0
local stateOf = {}          -- "kind|object" -> { n, slot }
M.outdated = 0

-- The highest number so far. The host's goes out with its round trip table
-- (latency.lua), so a guest that has just come in does not start at 1.
function M.stateTop() return stateTop end
function M.heardTop(n)
    if n and n > stateTop then stateTop = n end
end

-- For the fields 3.. of a line about to go out. To everyone it is a change; to
-- one player (a snapshot) it is the word that counts already, if there is one.
local function stateMark(dest, kind, a, b)
    local last = STATE_KEY[kind]
    if not last then return nil end
    local id = kind .. "|" .. tostring(a) .. (last == 4 and "|" .. tostring(b) or "")
    if not dest or dest == "*R" then
        stateTop = stateTop + 1
        stateOf[id] = { stateTop, M.me or 0 }
    end
    local v = stateOf[id]
    return v and ("~" .. v[1] .. "." .. v[2])
end

-- A line that came: the mark is taken off; false when a newer word counts.
local function stateTakes(fields, count)
    local last = STATE_KEY[fields[1]]
    if not last then return true end
    local n, slot = (fields[count] or ""):match("^~(%d+)%.(%d+)$")
    if not n then return true end
    fields[count] = nil
    n, slot = tonumber(n), tonumber(slot)
    M.heardTop(n)
    local id = fields[1] .. "|" .. (fields[3] or "") .. (last == 4 and "|" .. (fields[4] or "") or "")
    local v = stateOf[id]
    if v and (n < v[1] or (n == v[1] and slot > v[2])) then
        M.outdated = M.outdated + 1
        return false
    end
    stateOf[id] = { n, slot }
    return true
end

-- The world was left: its objects are gone. The number goes on.
function M.worldLeft() stateOf = {} end

-- Reused for every line: a table and a closure per line were 1.1 KB of garbage.
local parts = {}
local partsN = 0

local function write(dest, kind, ...)
    if M.alone and not LOCAL_ONLY[kind] and kind ~= "sendfile" then return true end
    if os.clock() < M.quietUntil and not QUIET_ALLOWED[kind] then return true end
    seq = seq + 1
    if not outFile then outFile = openOut(OUT, "ab") end
    if not outFile then return false end
    parts[1], parts[2] = kind, seq
    local n = 2
    -- A nil between fields becomes an empty field: stopping at the first nil
    -- (ipairs) silently dropped every field after it (upstream 0.2.43).
    -- Trailing nils are still left out, since receivers test those for nil.
    local last = select("#", ...)
    while last > 0 and select(last, ...) == nil do last = last - 1 end
    for i = 1, last do
        local v = select(i, ...)
        if v == nil then
            v = ""
        else
            local t = type(v)
            if t ~= "string" and t ~= "number" then v = tostring(v) end
        end
        n = n + 1
        parts[n] = v
    end
    local mark = stateMark(dest, kind, ...)
    if mark then
        n = n + 1
        parts[n] = mark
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
    if not slot or slot < 1 or slot > MAX_PLAYERS or slot % 1 ~= 0 then return false end
    if slot == M.me then return true end
    return write(string.format("%d", slot), kind, ...)
end

-- To one player, reliably whatever the kind (sendSure for one player: a
-- charge batch with a level fallen to 0 for one guest, power.lua).
function M.sendToSure(slot, kind, ...)
    slot = tonumber(slot)
    if not slot or slot < 1 or slot > MAX_PLAYERS or slot % 1 ~= 0 then return false end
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
-- A sender whose counter is this far back started over (a hot reload), if it is
-- low again as well: a reliable line held up by the link can be as far behind.
local RESTART_GAP = 1000
-- Nothing from a sender this long: what was kept for it is forgotten (a new
-- player in that slot, a game that started over, a world load).
local GUARD_QUIET = 3.0
local KEYS_MAX = 4096
-- slot -> { top, heard, n, last = {kind -> {key -> seq}}, closed = {kind -> {key -> seq}},
-- carried = {prop id -> seq of its latest carried pose} }
local guards = {}
M.dropped = 0

-- Starts of a sender's counter, counted over all senders: with the sequence
-- number it orders lines that a module handles later than they came (rt.newer).
local runs = 0

local function newGuard(now)
    runs = runs + 1
    return { run = runs, top = 0, heard = now, n = 0, last = {}, closed = {}, carried = {} }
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
    if not g or now - g.heard > GUARD_QUIET or (s < g.top - RESTART_GAP and s < RESTART_GAP) or g.n > KEYS_MAX then
        g = newGuard(now)
        guards[from] = g
    end
    g.heard = now
    fields.seq, fields.run, fields.at = s, g.run, now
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
        fields.run = guards[from].run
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

-- Latest-wins coalescing (P10) ------------------------------------------------
-- After a hitch (a loading stall, a lost datagram holding the channel) one
-- read holds seconds of every other player's streams, and all of it was split
-- and handled in one frame. Of a stream whose every line carries the whole
-- state, only the newest few per thing are needed: the rest is dropped here,
-- before the split, so the burst costs about the number of things, not the
-- length of the stall. Listed is only a kind whose handler takes each line as
-- the full state (newest wins):
--   pos     peers.onPos (one stream per sender; 4 keep the interpolation
--           buffer filled over the PUPPET_DELAY window, 0.16 s x 30 a second)
--   npc     npc.handle "npc" (a line with the class, field 4, is never dropped:
--           the class comes only every LIST_SECONDS and the copy waits for it)
--   boat    boat.handle "boat" (full 22-field state)
--   prop    props.handle "prop" (the pose; carried and not carried are kept
--           apart, the hand mark ends earlier rests in net.lua's guard)
--   veh     vehicles.handle "veh"; doorpos doors.handlePos; bctl the lever
--           value (boat.handle); dron drone.handle (the drone's place)
-- Wanted: how many lines of one thing are kept per read.
M.STREAM_KEEP = { pos = 4, npc = 3, boat = 3, prop = 1, veh = 1, doorpos = 1, bctl = 1, dron = 1 }
-- Lines that end a thing's stream (value: the stream they end). A pose sent
-- before one of them is never coalesced with a pose sent after it: the rest
-- or weld stands on the pose before it, the next carry starts after it.
M.STREAM_FENCE = { rest = "prop", letgo = "prop", weld = "prop", gone = "prop", doorstate = "doorpos" }
-- Steady reads hold a line or two per thing: below this many lines in a read
-- nothing is looked at (no work, the same messages as before).
M.COALESCE_MIN = 8
-- How much of in.log one call reads. Thousands of one-off lines (the loose
-- items of a new area) took one call and one frame; the rest waits for the
-- next call. A single longer line is still read whole.
M.MAX_READ = 131072
M.coalesced = 0

-- Reused per call: where each line starts and ends, its sender, drop marks.
local lineA, lineE, lineFrom, lineDrop = {}, {}, {}, {}

-- Start and end (inclusive) of field n (1-based) of the line data[a..e].
local function fieldAt(data, a, e, n)
    local s = a
    for _ = 2, n do
        local p = string.find(data, "|", s, true)
        if not p or p > e then return nil end
        s = p + 1
    end
    local p = string.find(data, "|", s, true)
    if not p or p > e then p = e + 1 end
    return s, p - 1
end

-- Marks the lines that a newer line of the same thing makes needless.
local function coalesce(data, n)
    local fenceGen, senderGen, globalGen = {}, {}, 0
    local keyOf, seqOf, count = {}, {}, {}
    local over = false
    for i = 1, n do
        local a, e, from = lineA[i], lineE[i], lineFrom[i]
        if not from then
            -- coopnet's own line (a slot, a player gone): nothing is
            -- coalesced across it.
            globalGen = globalGen + 1
        else
            local ks, ke = fieldAt(data, a, e, 1)
            local kind = ks and string.sub(data, ks, ke)
            local keep = kind and M.STREAM_KEEP[kind]
            local fence = kind and M.STREAM_FENCE[kind]
            if kind == "hello" then
                -- The sender's game started over: its new counter is not
                -- compared with the old one.
                senderGen[from] = (senderGen[from] or 0) + 1
            elseif fence then
                local s3, e3 = fieldAt(data, a, e, 3)
                if s3 then
                    local fk = from .. "|" .. fence .. "|" .. string.sub(data, s3, e3)
                    fenceGen[fk] = (fenceGen[fk] or 0) + 1
                end
            elseif keep then
                local s2, e2 = fieldAt(data, a, e, 2)
                local seq = s2 and tonumber(string.sub(data, s2, e2))
                local key
                if seq and (kind == "pos" or kind == "dron") then
                    key = from .. "|" .. kind
                elseif seq then
                    local s3, e3 = fieldAt(data, a, e, 3)
                    if s3 then
                        local base = from .. "|" .. kind .. "|" .. string.sub(data, s3, e3)
                        key = base .. "#" .. (fenceGen[base] or 0)
                        if kind == "npc" then
                            local s4, e4 = fieldAt(data, a, e, 4)
                            if s4 and e4 >= s4 then key = nil end
                        elseif kind == "prop" then
                            local s12, e12 = fieldAt(data, a, e, 12)
                            key = key .. "|" .. ((s12 and string.sub(data, s12, e12)) or "")
                        end
                    end
                end
                if key then
                    key = key .. "@" .. (senderGen[from] or 0) .. ":" .. globalGen
                    keyOf[i], seqOf[i] = key, seq
                    local c = (count[key] or 0) + 1
                    count[key] = c
                    if c > keep then over = true end
                end
            end
        end
    end
    if not over then return 0 end
    -- The newest K by the sender's counter, not by arrival: these kinds go
    -- unreliable and the last line of a stream reliably, so the newest may
    -- have come first. net.lua's guard drops anything older afterwards.
    local groups = {}
    for i = 1, n do
        local key = keyOf[i]
        if key and count[key] > M.STREAM_KEEP[string.match(key, "^%d+|(%a+)")] then
            local g = groups[key]
            if not g then g = {} groups[key] = g end
            g[#g + 1] = i
        end
    end
    local dropped = 0
    for key, g in pairs(groups) do
        local keep = M.STREAM_KEEP[string.match(key, "^%d+|(%a+)")]
        -- A sender whose counter started over inside the read (a hot reload
        -- without hello): which line is newest is not known, all are kept.
        -- Seen as a fall of more than RESTART_GAP in arrival order (g is in
        -- wire order), not by the group's span: the counter counts every line
        -- that game sends, so a host at 8 players spans over RESTART_GAP in a
        -- few seconds and a long stall's burst was never coalesced.
        local restarted, prev = false, nil
        for _, i in ipairs(g) do
            local s = seqOf[i]
            if prev and s < prev - RESTART_GAP then restarted = true break end
            prev = s
        end
        if not restarted then
            table.sort(g, function(x, y)
                if seqOf[x] ~= seqOf[y] then return seqOf[x] > seqOf[y] end
                return x > y
            end)
            for j = keep + 1, #g do
                lineDrop[g[j]] = true
                dropped = dropped + 1
            end
        end
    end
    return dropped
end

-- The fields of the line data[a..e], as the handlers get them.
local function split(data, a, e)
    -- Sized for the longest common lines (boat 22 fields): no regrowth.
    local fields = { nil, nil, nil, nil, nil, nil, nil, nil, nil, nil, nil,
        nil, nil, nil, nil, nil, nil, nil, nil, nil, nil, nil }
    local k, s = 0, a
    while true do
        local p = string.find(data, "|", s, true)
        if not p or p > e then
            k = k + 1
            fields[k] = string.sub(data, s, e)
            return fields, k
        end
        k = k + 1
        fields[k] = string.sub(data, s, p - 1)
        s = p + 1
    end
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
    local left = size - inOffset
    local want = math.min(left, M.MAX_READ)
    local data = f:read(want)
    if not data then return {} end
    -- The lines are walked in place (no copy of the block, of each line, or
    -- of each line with a "|" added: 1.7-2.7 KB of garbage per line, P4).
    local n, pos = 0, 1
    while true do
        local nl = string.find(data, "\n", pos, true)
        if not nl then
            -- One line longer than the cap: the rest of it is read too, or
            -- the reader would never get past it.
            if n == 0 and want < left then
                local more = f:read(left - want)
                if not more then return {} end
                data = data .. more
                want = left
                nl = string.find(data, "\n", pos, true)
                if not nl then break end
            else
                break
            end
        end
        n = n + 1
        local a, from = pos, nil
        local b1, b2 = string.byte(data, pos, pos + 1)
        if b2 == 62 and b1 and b1 >= DIGIT_1 and b1 <= DIGIT_MAX then
            from = b1 - DIGIT_0
            a = pos + 2
        end
        lineA[n], lineE[n], lineFrom[n] = a, nl - 1, from
        pos = nl + 1
    end
    if n == 0 then return {} end
    inOffset = inOffset + pos - 1
    if n >= M.COALESCE_MIN then
        local d = coalesce(data, n)
        M.coalesced = M.coalesced + d
    end
    local msgs = {}
    local rotateTo
    local now = os.clock()
    for i = 1, n do
        local from = lineFrom[i]
        local fields, count
        if lineDrop[i] then
            lineDrop[i] = nil
            count = 0
        else
            fields, count = split(data, lineA[i], lineE[i])
        end
        if count >= 2 then
            if from then
                if not LOCAL_ONLY[fields[1]] and fields[2] ~= "0" then
                    if admit(fields, from, now) and stateTakes(fields, count) then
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
    M.me, M.alone = nil, false
    forget()
    M.worldLeft()
end

return M
