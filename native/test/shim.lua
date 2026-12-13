-- The few UE4SS functions the probe uses, for the offline run: one thread, real
-- time, 16 ms ticks. Globals set by test.py: PROBE (the script), TICKS.
local loops, later, hooks, clock = {}, {}, {}, 0
function LoopInGameThreadWithDelay(_, fn) loops[#loops + 1] = fn end
function ExecuteInGameThreadWithDelay(ms, fn) later[#later + 1] = { at = clock + ms, fn = fn } end
local tries = 0
function RegisterHook(_, fn)
    tries = tries + 1
    if tries == 1 then error("not loaded yet") end -- the probe must try again
    hooks[#hooks + 1] = fn
end
dofile(PROBE)
for _ = 1, TICKS do
    Sleep(16)
    clock = clock + 16
    for _, fn in ipairs(loops) do fn() end
    for _, fn in ipairs(hooks) do fn() end
    for i = #later, 1, -1 do
        if clock >= later[i].at then table.remove(later, i).fn() end
    end
end
