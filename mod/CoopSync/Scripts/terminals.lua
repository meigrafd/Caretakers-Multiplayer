-- Terminals: the screen style (StyleIndex, changed with InteractAction) is
-- read every second and sent when it changes; the others set the same style
-- and runs OnStyleChanged as the game does. Focus and camera stay local.
--
-- Up to eight players: term goes to everyone and is applied whoever sent it.
-- Two players switching the same terminal within the same second can end
-- with each other's style, as two always could.
local M = {}

local CLASS = "^BP_Module_Terminal_C$"
local SCAN_EVERY, POLL_EVERY = 5, 1

local log = require("log")
local net, now, boxes, props
local terms, known = {}, {}       -- { path, id, a }, id -> style
-- The terminal is a hold (native.heldFields): kept 5 s between scans and read
-- every second, while the game frees one dismantled or streamed out.
local termEntry = require("native").heldFields("a")
local lastScan, lastPoll = -100, -100

local function scan()
    terms = {}
    for _, a in ipairs(boxes.modulesNamed(CLASS)) do
        pcall(function()
            local full = a:GetFullName():match("%S+%s+(%S+)")
            local id = boxes.idOfActor(a)
            if id then terms[#terms + 1] = termEntry({ path = full, id = id, a = a }) end
        end)
    end
end

function M.init(netModule, logFn, nowFn, boxesModule, propsModule)
    net, log, now, boxes, props = netModule, log.of(logFn), nowFn, boxesModule, propsModule
end

-- gameev.lua: the game's own call for what this module looks at was heard.
function M.soon() lastPoll = -100 end

function M.reset() terms, known, lastScan, lastPoll = {}, {}, -100, -100 end

function M.tick()
    if now() - lastPoll < POLL_EVERY then return end
    lastPoll = now()
    if now() - lastScan >= SCAN_EVERY then lastScan = now() scan() end
    -- The actor the scan found, not a lookup by its path: for some terminals
    -- the path is never found (1-3 lookups that found nothing in every poll,
    -- 15-30 ms each while the DLL's answers are still checked, 2026-12-15),
    -- and their style was never sent.
    for _, t in ipairs(terms) do
        local a = t.a
        if a then
            local okS, style = pcall(function() return a.StyleIndex end)
            if okS and type(style) == "number" then
                if known[t.id] ~= nil and known[t.id] ~= style then
                    net.send("term", props.wire(t.id), style)
                    log.debug("terminal: %s style %d", t.id, style)
                end
                known[t.id] = style
            end
        end
    end
end

function M.handle(msg)
    if msg[1] ~= "term" then return false end
    local style = tonumber(msg[4])
    local pc = props.findById(msg[3])
    -- Here but not indexed yet: done once props' next index pass is (P18).
    if not pc and props.parkIfUnsure("term", msg[3], function() M.handle(msg) end) then return true end
    local a = pc and pc:IsValid() and pc:GetOwner()
    if not (a and a:IsValid() and style) then log.warn("terminal: %s does not exist here", tostring(msg[3])) return true end
    local localId = boxes.idOfActor(a) or msg[3]
    known[localId] = style
    -- The game's own setter (AVoyageModuleTerminalActor::ApplyStyle), as a
    -- player's press does (stock-take 2026-12-14); the field and the event
    -- where it is missing.
    local ok, err = pcall(function() a:ApplyStyle(style) end)
    if not ok or a.StyleIndex ~= style then
        a.StyleIndex = style
        ok, err = pcall(function() a:OnStyleChanged(style) end)
    end
    if ok then
        log.debug("terminal: %s style %d from player %s: %s", localId, style, tostring(msg.from), "ok")
    else
        log("terminal: %s style %d from player %s: %s", localId, style, tostring(msg.from), tostring(err))
    end
    return true
end

return M
