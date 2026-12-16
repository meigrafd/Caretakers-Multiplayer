-- A recycler at work is seen in every game (line kind recrun).
--
-- Only the game of the player who fed it runs the job (machines.lua); the
-- other copies stay empty and stood still with their gears and belt at idle
-- (user 2026-12-15). Read live that day: the blueprint keeps its pace in
-- CurrentSpeed. Each piece taken in makes it jump (0.10 -> 0.52), then it runs
-- down to the idle pace by itself (the rest above idle falls to 0.36 in 1 s),
-- and gears (-300 deg/s x pace), pulleys and belt follow it. So the pace
-- alone is sent, when it is higher than the other copies have it by now, and
-- written into CurrentSpeed there; the blueprint does the rest.
--   recrun | machine | pace
local M = {}

local alive = require("alive")
local log = require("log")
local EVERY, IDLE, STEP = 0.2, 0.1, 0.05
local RECYCLER = "/Game/Blueprints/Modules/Utility/BP_Module_MasterRecycler.BP_Module_MasterRecycler_C"
local net, now, props, idOfActor
local sent = {}             -- actor path -> { v, t }: the pace the other copies were last given
local shown = {}            -- actor path -> when the job was last seen starting here (log)
local lastLook = -100

function M.init(netModule, nowFn, propsModule, idFn) net, now, props, idOfActor = netModule, nowFn, propsModule, idFn end

-- What a copy given pace v at time t shows now.
local function run(s, idle, t)
    if not s then return idle end
    return idle + math.max(s.v - idle, 0) * math.exp(-(t - s.t))
end

-- machines: machines.lua's list; runsJob(actorPath): whether that machine's
-- job is this game's.
function M.tick(machines, runsJob)
    local t = now()
    if t - lastLook < EVERY then return end
    lastLook = t
    for _, m in ipairs(machines) do
        if m.recycler then
            local a = StaticFindObject(m.actor)
            if alive.of(a) then
                local v, idle = a.CurrentSpeed, math.max(IDLE, tonumber(a.IdleSpeed) or 0)
                if type(v) == "number" and v > run(sent[m.actor], idle, t) + STEP and runsJob(m.actor) then
                    sent[m.actor] = { v = v, t = t }
                    local id = idOfActor(a)
                    if id then net.send("recrun", props.wire(id), string.format("%.2f", v)) end
                end
            end
        end
    end
end

function M.handle(msg, runsJob)
    if msg[1] ~= "recrun" then return false end
    local v = tonumber(msg[4])
    -- Not a number, or one no machine runs at: 10 would be 8 turns a second.
    if not msg[3] or not v or v ~= v or v < 0 or v > 10 then return true end
    local pc = props.findById(msg[3])
    local a = alive.of(pc) and pc:GetOwner()
    -- Not loaded here (far away): nothing to show.
    if not alive.of(a) then return true end
    local cls = StaticFindObject(RECYCLER)
    if not alive.of(cls) or not a:IsA(cls) then return true end
    local path = a:GetFullName():match("%S+%s+(%S+)")
    if runsJob(path) then return true end
    local t = now()
    -- Its own pace now: not taken for a job of this game if the machine
    -- becomes this game's in the next moment.
    sent[path] = { v = v, t = t }
    if v > (tonumber(a.CurrentSpeed) or 0) then
        a.CurrentSpeed = v
        -- The sound of a piece in the gears, as at the player who feeds it.
        local snd = a.RecycleWorkThrownObject
        if alive.of(snd) then a:PlayRecycleAudio(snd) end
    end
    if log.debugOn and t - (shown[path] or -100) > 10 then
        log.debug("recycler %s runs at player %s, shown here (pace %.2f)", a:GetFName():ToString(), tostring(msg.from), v)
    end
    shown[path] = t
    return true
end

function M.reset() sent, shown, lastLook = {}, {}, -100 end

return M
