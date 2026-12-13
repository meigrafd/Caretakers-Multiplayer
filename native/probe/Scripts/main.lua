-- Probe for CoopSyncNative: sends the load of a full eight-player session
-- through the DLL, gets it back from peer.py and checks every line. It reads
-- and changes nothing in the game. Result: native.log next to this folder.
local LINES = 8                  -- per tick, about 500 lines a second
local REPORT_US = 10 * 1000000
local PAD = string.rep("x", 100)
-- The hook CoopSync has had on every frame for long.
local FRAME_HOOK = "/Game/Blueprints/BP_PersistentWorldTime.BP_PersistentWorldTime_C:ReceiveTick"

local dir = debug.getinfo(1, "S").source:gsub("^@", ""):gsub("[/\\][Ss]cripts[/\\][^/\\]*$", "")
local file = io.open(dir .. "/native.log", "w")
local function log(text)
    if file then file:write(os.date("%H:%M:%S "), text, "\n") file:flush() end
    print("[CoopSyncNative] " .. text .. "\n")
end

local send, recv, now = CoopNativeSend, CoopNativeRecv, CoopNativeTime
if not (send and recv and now) then
    log("FAILED: the DLL's functions are missing")
    return
end
log("functions are there")

-- Tells this run's lines from those of an earlier one the peer may still hold.
local RUN = string.format("%.0f", now())
local nextOut, nextIn = 1, 1
local S
local function reset()
    S = { from = now(), sent = 0, full = 0, got = 0, lost = 0, wrong = 0, trips = {}, sendMax = 0, sendSum = 0,
          recvMax = 0, recvSum = 0, ticks = 0 }
end
reset()

local function report()
    local seconds = (now() - S.from) / 1e6
    table.sort(S.trips)
    local n = #S.trips
    local function at(p) return n > 0 and S.trips[math.max(1, math.ceil(n * p))] / 1000 or -1 end
    log(string.format("%s: %.0f s, %d ticks, sent %d, back %d, lost %d, wrong %d, buffer full %d | "
        .. "there and back ms: median %.2f, 99%% %.2f, max %.2f | send us: mean %.1f, max %.0f | recv us: mean %.1f, max %.0f",
        S.wrong > 0 and "FAILED" or S.got == 0 and "no peer" or "ok", seconds, S.ticks, S.sent, S.got, S.lost, S.wrong, S.full,
        at(0.5), at(0.99), at(1), S.sendSum / math.max(1, S.ticks), S.sendMax, S.recvSum / math.max(1, S.ticks), S.recvMax))
    reset()
end

local function tick()
    S.ticks = S.ticks + 1
    local t0 = now()
    local text = recv()
    local took = now() - t0
    S.recvSum, S.recvMax = S.recvSum + took, math.max(S.recvMax, took)
    if text then
        for line in text:gmatch("[^\n]*\n?") do
            local run, number, stamp, pad = line:match("^(%d+)|(%d+)|(%d+)|(x+)\n$")
            number = tonumber(number)
            if line == "" or (run and run ~= RUN) then
                -- the end of the text, or a line of an earlier run
            elseif not run or pad ~= PAD or number < nextIn then
                S.wrong = S.wrong + 1
            else
                -- Lost: what peer.py had read and not sent back when it was stopped.
                S.lost, nextIn = S.lost + number - nextIn, number + 1
                S.got, S.trips[#S.trips + 1] = S.got + 1, t0 - tonumber(stamp)
            end
        end
    end

    local out, stamp = {}, string.format("%.0f", now())
    for i = 1, LINES do out[i] = string.format("%s|%d|%s|%s\n", RUN, nextOut + i - 1, stamp, PAD) end
    out = table.concat(out)
    t0 = now()
    local ok = send(out)
    took = now() - t0
    S.sendSum, S.sendMax = S.sendSum + took, math.max(S.sendMax, took)
    if ok then
        nextOut, S.sent = nextOut + LINES, S.sent + LINES
    else
        S.full = S.full + 1
    end
    if now() - S.from > REPORT_US then report() end
end

-- CoopSync sends from hooks as well as from timers. The hook's target only
-- exists once a world is loaded.
local hooked = false
local function tryHook()
    local ok = pcall(RegisterHook, FRAME_HOOK, function()
        if hooked then return end
        hooked = true
        local okCall, err = pcall(now)
        log(okCall and "call from a hook: ok" or "FAILED: call from a hook: " .. tostring(err))
    end)
    if not ok then ExecuteInGameThreadWithDelay(5000, tryHook) end
end

local failed = false
LoopInGameThreadWithDelay(16, function()
    if failed then return end
    local ok, err = pcall(tick)
    if not ok then
        failed = true
        log("FAILED: " .. tostring(err))
    end
end)
ExecuteInGameThreadWithDelay(5000, tryHook)
