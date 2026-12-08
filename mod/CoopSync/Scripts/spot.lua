-- The guest's last place (user 2026-12-08). A guest loads the host's save,
-- made just before it was sent, so it always started where the host stood.
-- Now the guest keeps where it last stood on its own feet in a file per host
-- and world on its own computer (as its inventory, inv.lua), and is put back
-- there once its world has settled, while the loading view still covers it.
-- On a boat no place is kept: the boat has moved since, and the guest starts
-- beside the host as before. The same for a place nearer than NEAR.
-- The ground at the place may stream in after the move: a guest that falls
-- more than FALL cm below it within WATCH s is put back (TRIES times).
local M = {}
local dlog = require("dbg").log

local SAVE_SECONDS = 5
local NEAR = 1000
local LIFT = 50
local WATCH, FALL, TRIES = 15, 600, 3
local MOVE_WALKING, MOVE_NAVWALKING = 1, 2

local log, localPC, lobby, ioName, props
local S = { done = false, lastSave = -100, watch = nil, last = nil }

local function dir() return "ue4ss/Mods/CoopSync/io/" .. ioName .. "/" end
local function paths()
    local out = {}
    local k = lobby.guestKey()
    if k then out[#out + 1] = dir() .. "plats_" .. k .. ".txt" end
    local n = lobby.guestNameKey and lobby.guestNameKey()
    if n then out[#out + 1] = dir() .. "plats_" .. n .. ".txt" end
    return out
end

-- "x y z yaw" or "boat"; nil when there is no file.
local function read()
    for _, p in ipairs(paths()) do
        local f = io.open(p, "r")
        if f then
            local line = f:read("*l")
            f:close()
            if line == "boat" then return "boat" end
            local x, y, z, yaw = (line or ""):match("^(%S+) (%S+) (%S+) (%S+)$")
            x, y, z, yaw = tonumber(x), tonumber(y), tonumber(z), tonumber(yaw)
            if x and y and z and yaw then return { X = x, Y = y, Z = z, yaw = yaw } end
        end
    end
    return nil
end

local function write(line)
    if line == S.last then return end
    for _, p in ipairs(paths()) do
        local f = io.open(p, "w")
        if f then f:write(line, "\n") f:close() end
    end
    S.last = line
end

local function pawnOf()
    local p = localPC().Pawn
    if not (p and p:IsValid()) then return nil end
    -- In a vehicle the pawn is the vehicle (inv.lua).
    if not p:IsA(StaticFindObject("/Script/Engine.Character")) then return nil end
    return p
end

local function guest() return lobby.role() == "guest" and lobby.guestKey() ~= nil end

local function moveTo(p, at)
    p:K2_TeleportTo({ X = at.X, Y = at.Y, Z = at.Z + LIFT }, Rot(0, at.yaw, 0))
end

local function restore(p, now)
    local at = read()
    if at == nil then dlog("plats: inget sparat, börjar hos värden") return end
    if at == "boat" then dlog("plats: senast på en båt, börjar hos värden") return end
    local l = p:K2_GetActorLocation()
    local d = math.sqrt((l.X - at.X) ^ 2 + (l.Y - at.Y) ^ 2 + (l.Z - at.Z) ^ 2)
    if d < NEAR then dlog("plats: sparad plats %.0f cm bort, stannar", d) return end
    moveTo(p, at)
    S.watch = { at = at, ["until"] = now + WATCH, tries = 0 }
    log("plats: tillbaka till %.0f %.0f %.0f (%.0f m från värdens plats)", at.X, at.Y, at.Z, d / 100)
end

local function watchTick(p, now)
    local w = S.watch
    if now > w["until"] then S.watch = nil return end
    local l = p:K2_GetActorLocation()
    if l.Z >= w.at.Z - FALL then return end
    if w.tries >= TRIES then
        log("plats: föll igenom %d gånger, ger upp", w.tries)
        S.watch = nil
        return
    end
    w.tries = w.tries + 1
    w["until"] = now + WATCH
    moveTo(p, w.at)
    log("plats: föll till %.0f under platsen, flyttas tillbaka (%d)", l.Z, w.tries)
end

-- The place now: the line to keep, or nil when nothing should be written.
local function current(p)
    local okD, dead = pcall(function()
        return p:GetComponentByClass(StaticFindObject("/Script/Voyage.VoyageSurvivalComponent")):IsDead()
    end)
    if okD and dead then return nil end
    local mode = p.CharacterMovement.MovementMode
    if mode ~= MOVE_WALKING and mode ~= MOVE_NAVWALKING then return nil end
    local l = p:K2_GetActorLocation()
    if props.onBoat(l) then return "boat" end
    return string.format("%.0f %.0f %.0f %.0f", l.X, l.Y, l.Z, p:K2_GetActorRotation().Yaw)
end

local function save()
    local p = pawnOf()
    if not p then return false end
    local line = current(p)
    if not line then return false end
    write(line)
    return true
end

function M.init(logFn, localPCFn, lobbyModule, io, propsModule)
    log, localPC, lobby, ioName, props = logFn, localPCFn, lobbyModule, io, propsModule
end

-- On the mod tick once the world has settled.
function M.tick(now)
    if not guest() then return end
    local p = pawnOf()
    if not p then return end
    if not S.done then
        S.done, S.lastSave = true, now
        local ok, err = pcall(restore, p, now)
        if not ok then log("plats-fel: %s", tostring(err)) end
        return
    end
    if S.watch then
        local ok, err = pcall(watchTick, p, now)
        if not ok then S.watch = nil log("plats-fel: %s", tostring(err)) end
        return
    end
    if now - S.lastSave < SAVE_SECONDS then return end
    S.lastSave = now
    local ok, err = pcall(save)
    if not ok then log("plats-fel vid sparning: %s", tostring(err)) end
end

-- Written at once when the guest is about to leave (inv.flush's moments).
function M.flush(why)
    if not (lobby and localPC and guest() and S.done) or S.watch then return false end
    local ok, r = pcall(save)
    if not ok then log("plats-fel före %s: %s", tostring(why), tostring(r)) return false end
    return r
end

function M.reset()
    S.done, S.lastSave, S.watch, S.last = false, -100, nil, nil
end

return M
