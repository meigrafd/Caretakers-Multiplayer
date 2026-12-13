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
local terms, known = {}, {}       -- { path, id }, id -> style
local lastScan, lastPoll = -100, -100

local function scan()
    terms = {}
    for _, a in ipairs(boxes.modulesNamed(CLASS)) do
        pcall(function()
            local full = a:GetFullName():match("%S+%s+(%S+)")
            local id = boxes.idOfActor(a)
            if id then terms[#terms + 1] = { path = full, id = id } end
        end)
    end
end

function M.init(netModule, logFn, nowFn, boxesModule, propsModule)
    net, log, now, boxes, props = netModule, log.of(logFn), nowFn, boxesModule, propsModule
end

function M.reset() terms, known, lastScan, lastPoll = {}, {}, -100, -100 end

function M.tick()
    if now() - lastPoll < POLL_EVERY then return end
    lastPoll = now()
    if now() - lastScan >= SCAN_EVERY then lastScan = now() scan() end
    for _, t in ipairs(terms) do
        local a = StaticFindObject(t.path)
        if a and a:IsValid() then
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
    a.StyleIndex = style
    local ok, err = pcall(function() a:OnStyleChanged(style) end)
    if ok then
        log.debug("terminal: %s style %d from player %s: %s", localId, style, tostring(msg.from), "ok")
    else
        log("terminal: %s style %d from player %s: %s", localId, style, tostring(msg.from), tostring(err))
    end
    return true
end

return M
