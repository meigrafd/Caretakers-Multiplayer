-- Line-based link to coopnet.py through append-only files.
-- out.log: written here, read by coopnet. in.log: written by coopnet, read here.
-- With CoopSync's DLL (dlls/main.dll, native/) both ways move to shared memory
-- once coopnet has opened it: no file per line, and coopnet wakes at once.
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
    typing = true, key = true, modpack = true, ring = true, selfupd = true,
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

-- Shared memory (the DLL) -----------------------------------------------------
-- CoopNativeOpen makes it and names it; the name goes to io/<role>/ring, where
-- coopnet looks for it. Each way starts on its file and moves over once: the
-- writer, when its reader has said it reads the memory (CoopNativePeer), writes
-- "ring|0|on" as its last file line, and its reader moves over after that line.
-- No line is lost or comes out of order, and an older coopnet (or none) keeps
-- both ways on the files.
local ring                  -- the memory's name, nil without the DLL
local outRing, inRing = false, false
local ringCheckAt, inCheckAt = 0, 0
M.RING_CHECK = 0.25         -- s between looks whether coopnet reads the memory
-- Lines go in pieces of RING_PIECE bytes. What the ring has no room for (coopnet
-- stalled) waits here, up to RING_WAIT_MAX bytes; then the oldest is dropped.
M.RING_PIECE = 262144
M.RING_BYTES = 1048576
M.RING_WAIT_MAX = 8 << 20
local ringLines, ringN, ringBytes = {}, 0, 0
local ringIn = ""           -- read from the memory, not yet handled
M.ringDropped = 0

local function peerBits()
    local okP, bits = pcall(CoopNativePeer)
    return okP and tonumber(bits) or 0
end

-- The memory's name for coopnet. After a fresh install the folder of this game
-- is not there yet when the mod loads (coopnet makes it): written again at the
-- next look (flush) until it stands. Written only once, that whole first
-- session ran on the files, without a word (test copies, 2026-12-19).
local ringNamed = false
local function nameRing()
    local f = io.open(DIR .. "ring", "w")
    if not f then return end
    f:write(ring)
    f:close()
    ringNamed = true
end

local function openRing(role)
    ring, outRing, inRing, ringIn, ringNamed = nil, false, false, "", false
    ringLines, ringN, ringBytes = {}, 0, 0
    if CoopNativeOpen then
        local tag = role:gsub("[^%w_-]", "_"):sub(1, 32)
        local okO, name = pcall(CoopNativeOpen, tag)
        if okO and type(name) == "string" then ring = name end
    end
    if not ring then
        os.remove(DIR .. "ring")
        return
    end
    nameRing()
    -- A Lua reload while coopnet writes to the memory already: in.log stays
    -- quiet, its lines come from there.
    if peerBits() >= 2 then inRing = true end
end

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
    openRing(role)
end

-- Whether the link runs on shared memory: "both", "out", "in" or nil.
function M.ringState()
    if outRing and inRing then return "both" end
    return (outRing and "out") or (inRing and "in") or nil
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
local flushRing

-- coopnet reads the memory now: the file gets its last line, the marker.
local function toRing()
    if outFile then
        outFile:write("ring|0|on\n")
        pcall(outFile.flush, outFile)
        pcall(outFile.close, outFile)
    else
        local f = io.open(OUT, "ab")
        if f then
            f:write("ring|0|on\n")
            f:close()
        end
    end
    outFile, dirty = nil, false
    pcall(CoopNativeWrites)
    outRing = true
end

function M.flush()
    if ring and not outRing then
        local now = os.clock()
        if now >= ringCheckAt then
            ringCheckAt = now + M.RING_CHECK
            if not ringNamed then nameRing() end
            if peerBits() % 2 >= 1 then
                if dirty and outFile then pcall(outFile.flush, outFile) end
                toRing()
            end
        end
    end
    if not dirty then return end
    dirty = false
    if outRing then
        flushRing()
        return
    end
    if not outFile then return end
    if not outFile:flush() then
        pcall(outFile.close, outFile)
        outFile = nil
    end
end

-- The waiting lines into the ring, in pieces; what has no room waits.
flushRing = function()
    local n = ringN
    local i = 1
    while i <= n do
        local j, size = i, #ringLines[i] + 1
        while j < n and size + #ringLines[j + 1] + 1 <= M.RING_PIECE do
            j = j + 1
            size = size + #ringLines[j] + 1
        end
        local okS, sent = pcall(CoopNativeSend, table.concat(ringLines, "\n", i, j) .. "\n")
        if not (okS and sent) and size <= M.RING_BYTES then break end
        if not (okS and sent) then M.ringDropped = M.ringDropped + (j - i + 1) end
        ringBytes = ringBytes - size
        i = j + 1
    end
    -- What is left moves to the front; past RING_WAIT_MAX the oldest goes.
    while i <= n and ringBytes > M.RING_WAIT_MAX do
        ringBytes = ringBytes - #ringLines[i] - 1
        M.ringDropped = M.ringDropped + 1
        i = i + 1
    end
    local k = 0
    for m = i, n do
        k = k + 1
        ringLines[k] = ringLines[m]
    end
    for m = k + 1, n do ringLines[m] = nil end
    ringN = k
    if k > 0 then dirty = true end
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

-- States with a version: the shared object store ---------------------------------
-- These kinds say what one object is now: fields 3 to this one name it. Two
-- players changing it at once each got the other's word last, and the games
-- stayed apart. So each word carries a version, "~<number>.<slot>" as its last
-- field: the number is one above the highest anyone was heard to use, and with
-- equal numbers the lower slot counts. Every game ends with the same word,
-- whatever order they come in; an older one is dropped here.
--
-- That is one rule for every such object, whichever module it belongs to, and
-- the word that counts is kept here with it: per kind, object -> { number,
-- slot, the fields after the object as they stand on the wire, when it was
-- set here (os.clock), the hash of all that }. So every kind can be compared
-- with the host's and mended from it the same way (drift.lua), where only
-- doors and machines had a ledger of their own (analysis 2026-12-14: no
-- shared model, and nothing mends itself).
local STATE_KEY = { switch = 3, mstate = 3, cdir = 3, sockst = 4, doorstate = 3, paint = 3, term = 3, lvl = 3, boxlid = 3, boxlook = 3, hoop = 3, cdoor = 3, sigset = 3, mdir = 3, svault = 3, cbag = 3 }
M.STATE_KINDS = {}
for k in pairs(STATE_KEY) do M.STATE_KINDS[#M.STATE_KINDS + 1] = k end
table.sort(M.STATE_KINDS)
-- Whether a kind is a state of the shared store (a world object's, not a player's).
function M.isState(kind) return STATE_KEY[kind] ~= nil end
local stateTop = 0
-- kind -> { e = { object -> entry }, n = entries, x = their hashes folded }.
-- n and x are kept as the entries change: the digest of a kind costs nothing.
local stateOf = {}
M.outdated = 0

-- 32-bit FNV-1a, as drift.lua's (luatests/test_net_states.py compares them).
-- A long line's hash is made in the DLL: a signal chip's program (sigset) is
-- 37 kB, 2 ms here.
local function fnv(s)
    if #s > 256 and type(CoopNativeFnv) == "function" then return CoopNativeFnv(s) end
    local h = 0x811c9dc5
    for i = 1, #s do
        h = ((h ~ s:byte(i)) * 0x01000193) & 0xffffffff
    end
    return h
end

-- An entry as text: what drift.lua folds and sends for a repair.
local function stateText(v) return v[3] .. "~" .. v[1] .. "." .. v[2] end

local function stateSet(kind, key, n, slot, value)
    local of = stateOf[kind]
    if not of then
        of = { e = {}, n = 0, x = 0 }
        stateOf[kind] = of
    end
    local v = of.e[key]
    if v then
        of.x = of.x ~ v[5]
    else
        v = {}
        of.e[key] = v
        of.n = of.n + 1
    end
    v[1], v[2], v[3], v[4] = n, slot, value, os.clock()
    v[5] = fnv(key .. "=" .. stateText(v))
    of.x = of.x ~ v[5]
    return v
end

-- The highest number so far. The host's goes out with its round trip table
-- (latency.lua), so a guest that has just come in does not start at 1.
function M.stateTop() return stateTop end
function M.heardTop(n)
    if n and n > stateTop then stateTop = n end
end

-- For a line about to go out, its fields in `f` (1 the kind, 3.. the rest, n
-- of them). To everyone it is a change; to one player (a snapshot) it is the
-- word that counts already, if there is one. keep: said again as it stands
-- (M.stateResend), no new number.
local keepMark = false
local function stateMark(dest, kind, f, n)
    local last = STATE_KEY[kind]
    if not last then return nil end
    local key = last == 4 and (tostring(f[3]) .. "|" .. tostring(f[4])) or tostring(f[3])
    local of = stateOf[kind]
    local v = of and of.e[key]
    local change = (not dest or dest == "*R") and not (keepMark and v)
    local value
    if not change and v and M.me == M.HOST and not keepMark then
        -- The host's snapshot for one player says another value than the
        -- word noted here: the object changed without a line (while the
        -- lines were held back), and the noted word is wrong. Sent under its
        -- old number the right value was put back to the old one by the
        -- next comparison, at that guest only, and nothing mended it. It is
        -- a change, with a new number, and the other games get it by the
        -- comparison (drift.lua).
        value = n > last and table.concat(f, "|", last + 1, n) or ""
        change = value ~= v[3]
    end
    if change then
        stateTop = stateTop + 1
        v = stateSet(kind, key, stateTop, M.me or 0, value or (n > last and table.concat(f, "|", last + 1, n) or ""))
    end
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
    local key = last == 4 and ((fields[3] or "") .. "|" .. (fields[4] or "")) or (fields[3] or "")
    local of = stateOf[fields[1]]
    local v = of and of.e[key]
    if v and (n < v[1] or (n == v[1] and slot > v[2])) then
        M.outdated = M.outdated + 1
        return false
    end
    stateSet(fields[1], key, n, slot, count - 1 > last and table.concat(fields, "|", last + 1, count - 1) or "")
    return true
end

-- The word that counts for one object, its fields as they stand on the wire
-- ("a|b"), or nil: for a module whose object comes into the world later than
-- the line did (sigsync.lua).
function M.stateValue(kind, key)
    local of = stateOf[kind]
    local v = of and of.e[key]
    return v and v[3] or nil
end

-- A kind's entries folded, "count, xor": all of them, or those set here at or
-- after `cutoff` (os.clock; the host's digest for a guest that came later).
function M.stateDigest(kind, cutoff)
    local of = stateOf[kind]
    if not of then return 0, 0 end
    if not cutoff then return of.n, of.x end
    local n, x = 0, 0
    for _, v in pairs(of.e) do
        if v[4] >= cutoff then n, x = n + 1, x ~ v[5] end
    end
    return n, x
end

-- A kind's entries, object -> "fields~number.slot" (a new table; for a repair).
function M.stateEntries(kind, cutoff)
    local out = {}
    local of = stateOf[kind]
    if of then
        for key, v in pairs(of.e) do
            if not cutoff or v[4] >= cutoff then out[key] = stateText(v) end
        end
    end
    return out
end

-- The host's entry for an object this game has no word on, noted with its
-- version and not handed to any module (drift.lua: the store as it stood
-- when this game came, which the save holds). False when there is a word.
function M.statePrime(kind, key, text)
    local value, n, slot = tostring(text):match("^(.*)~(%d+)%.(%d+)$")
    if not (STATE_KEY[kind] and n) then return false end
    local of = stateOf[kind]
    if of and of.e[key] then return false end
    M.heardTop(tonumber(n))
    stateSet(kind, key, tonumber(n), tonumber(slot), value)
    return true
end

local function splitBar(s, into)
    local a = 1
    while true do
        local e = s:find("|", a, true)
        into[#into + 1] = s:sub(a, (e or #s + 1) - 1)
        if not e then return end
        a = e + 1
    end
end

-- A repair: the host's entry for an object, as M.stateEntries gives it. The
-- same rule as for a line that comes. Returns the line's fields to hand to
-- the modules (from the host) when the host's word counts here now; "same"
-- when it stood here already; "newer" when this game's own word is the newer
-- one (it never reached the host: M.stateResend); nil for something else.
function M.stateTake(kind, key, text)
    local last = STATE_KEY[kind]
    local value, n, slot = tostring(text):match("^(.*)~(%d+)%.(%d+)$")
    if not (last and n) then return nil end
    n, slot = tonumber(n), tonumber(slot)
    M.heardTop(n)
    local of = stateOf[kind]
    local v = of and of.e[key]
    if v then
        if n < v[1] or (n == v[1] and slot > v[2]) then return "newer" end
        if n == v[1] and slot == v[2] and value == v[3] then return "same" end
    end
    stateSet(kind, key, n, slot, value)
    local fields = { kind, "1" }
    splitBar(key, fields)
    if #fields ~= last then return nil end
    if value ~= "" then splitBar(value, fields) end
    fields.from = M.HOST
    return fields
end

-- The world was left: its objects are gone. The number goes on.
function M.worldLeft() stateOf = {} end

-- Reused for every line: a table and a closure per line were 1.1 KB of garbage.
local parts = {}
local partsN = 0

-- The line's fields into `parts` (1 the kind, 2 left for the number);
-- returns how many.
local function fill(kind, ...)
    parts[1] = kind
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
    return n
end

local function write(dest, kind, ...)
    if M.alone and not LOCAL_ONLY[kind] and kind ~= "sendfile" then
        -- Nobody to tell, but a state's change is still noted (a host whose
        -- guests have all left plays on): the store is what the next guest's
        -- game is compared with. Left out, the store kept the word from when
        -- a guest was last there; the guest who came back got the real
        -- value with that old number, and the comparison then set the old
        -- value at the guest: a switch off at the host and on at the guest,
        -- with nothing left to mend it (audit 2026-12-15).
        if STATE_KEY[kind] and M.me then
            local n = fill(kind, ...)
            parts[2] = 0
            stateMark(dest, kind, parts, n)
            if n > partsN then partsN = n end
        end
        return true
    end
    if os.clock() < M.quietUntil and not QUIET_ALLOWED[kind] then return true end
    seq = seq + 1
    if not outRing then
        if not outFile then outFile = openOut(OUT, "ab") end
        if not outFile then return false end
    end
    local n = fill(kind, ...)
    parts[2] = seq
    local mark = stateMark(dest, kind, parts, n)
    if mark then
        n = n + 1
        parts[n] = mark
    end
    for i = n + 1, partsN do parts[i] = nil end
    partsN = n
    local line = table.concat(parts, "|", 1, n)
    if dest then line = "@" .. dest .. "|" .. line end
    if outRing then
        ringN = ringN + 1
        ringLines[ringN] = line
        ringBytes = ringBytes + #line + 1
        local now = os.clock()
        if not dirty then
            dirty, dirtyAt = true, now
        elseif now - dirtyAt > FLUSH_AGE then
            M.flush()
        end
        if LOCAL_ONLY[kind] then M.flush() end
        return true
    end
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

-- A repair: this game's word for an object said again to everyone as it
-- stands, with the version it has; false when there is none.
function M.stateResend(kind, key)
    local of = stateOf[kind]
    local v = of and of.e[key]
    if not v then return false end
    local f = {}
    splitBar(key, f)
    if v[3] ~= "" then splitBar(v[3], f) end
    keepMark = true
    local ok, sent = pcall(write, "*R", kind, table.unpack(f))
    keepMark = false
    return ok and sent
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

-- The lines of data from its start: their places in lineA/lineE/lineFrom, how
-- many, and where the rest starts. No line starts past `limit` (a first line
-- longer than that is taken whole); a line without its newline is the rest.
local function walk(data, limit)
    local n, pos = 0, 1
    while true do
        local nl = string.find(data, "\n", pos, true)
        if not nl or (n > 0 and nl > limit) then break end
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
    return n, pos
end

-- The n walked lines of data as messages. Also says where coopnet moved in.log
-- on to (rotate) and whether its lines come from the memory now (the marker).
local function parse(data, n)
    if n >= M.COALESCE_MIN then
        local d = coalesce(data, n)
        M.coalesced = M.coalesced + d
    end
    local msgs = {}
    local rotateTo, marker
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
            elseif fields[1] == "ring" then
                marker = true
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
    return msgs, rotateTo, marker
end

local function receiveRing()
    if #ringIn < M.MAX_READ then
        local okR, more = pcall(CoopNativeRecv)
        if okR and type(more) == "string" then
            ringIn = (ringIn == "") and more or (ringIn .. more)
        end
    end
    if ringIn == "" then return {} end
    local data = ringIn
    local n, pos = walk(data, M.MAX_READ)
    if n == 0 then return {} end
    ringIn = string.sub(data, pos)
    return (parse(data, n))
end

-- Returns a list of messages, each a table {kind, seq, field1, ..., from = slot}.
function M.receive()
    -- Called every frame and tick: what was sent since goes out here at the latest.
    M.flush()
    if inRing then return receiveRing() end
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
    if size == inOffset then
        -- coopnet writes to the memory (flag 2) only after its marker is in
        -- in.log, and nothing to the file after it: read to the end and no
        -- marker means it was missed. That happened when the last run's
        -- in.log was as long as this one's (only the marker, 10 bytes): the
        -- offset taken at init was already past it (2026-12-13).
        if ring then
            local now = os.clock()
            if now >= inCheckAt then
                inCheckAt = now + M.RING_CHECK
                if peerBits() >= 2 then
                    inRing = true
                    pcall(f.close, f)
                    inFile = nil
                    return receiveRing()
                end
            end
        end
        return {}
    end
    f:seek("set", inOffset)
    local left = size - inOffset
    local want = math.min(left, M.MAX_READ)
    local data = f:read(want)
    if not data then return {} end
    -- The lines are walked in place (no copy of the block, of each line, or
    -- of each line with a "|" added: 1.7-2.7 KB of garbage per line, P4).
    local n, pos = walk(data, #data)
    if n == 0 and want < left then
        -- One line longer than the cap: the rest of it is read too, or the
        -- reader would never get past it.
        local more = f:read(left - want)
        if not more then return {} end
        data = data .. more
        n, pos = walk(data, #data)
    end
    if n == 0 then return {} end
    inOffset = inOffset + pos - 1
    local msgs, rotateTo, marker = parse(data, n)
    -- The last line of a full file: what follows is in the next one.
    if rotateTo then switchFile(rotateTo) end
    -- coopnet's last line in in.log: the rest comes from the memory.
    if marker and ring then
        inRing = true
        if inFile then pcall(inFile.close, inFile) end
        inFile = nil
    end
    return msgs
end

-- The session is over (lobby): the slot belonged to it.
function M.reset()
    M.me, M.alone = nil, false
    forget()
    M.worldLeft()
end

return M
