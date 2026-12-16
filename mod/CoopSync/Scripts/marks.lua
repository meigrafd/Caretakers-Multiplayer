-- Where the other players are (user 2026-12-16): the name above the head, in
-- the player's colour (colors.lua), while the character can be seen; behind a
-- wall or far off a small arrow on the screen instead.
--
-- The name is text in the world (peers.lua addNameTag), which a wall covers.
-- The arrow is a widget of the mod, placed every frame where the engine says
-- the head is on the screen, so walls do not matter. It is drawn under the
-- game's HUD and menus and takes no clicks.
--
-- What is shown is decided LOOK_EVERY s per player (a line of sight from the
-- camera); each frame costs only the arrows on show.
--
-- This game's own settings, the host has no say (state.json "playerMarks"):
--   markrange  how far, in metres, arrows reach; 0 = none.
--   markwalls  arrows also for players behind a wall.
--   hidden     player name -> true: no arrow for this one (Players page).
local store = require("store")
local colors = require("colors")
local alive = require("alive")
local log = require("log")
local M = {}

M.RANGE_STEPS = { 0, 100, 300, 500, 1000, 2000 }
M.DEFAULTS = { markrange = 500, markwalls = true }
M.KEYS = { "markrange", "markwalls" }
M.FILE_KEYS = { markrange = "rangeMeters", markwalls = "throughWalls" }
local SECTION = "playerMarks"

-- Up to here a seen player has the name, farther off the arrow: at 100 m the
-- figure is about 17 pixels high on a 1080p screen. A player without an arrow
-- (out of reach, switched off) keeps the name at any distance while seen.
M.NAME_M = 100
M.LOOK_EVERY = 0.2
-- Looks in a row that find the view blocked before the name goes: a post or
-- another player passing by does not make it flicker.
M.BLOCKED_LOOKS = 2
-- The trace starts this far (cm) in front of the camera, past what the own
-- character holds, and goes to the head, then to the chest. From the
-- character's centre, in cm.
M.TRACE_FROM, M.HEAD_Z, M.CHEST_Z = 60, 70, 20
-- The arrow's tip: above the head, where the name's lower edge is.
M.TIP_Z = 113
local KSL = "/Script/Engine.Default__KismetSystemLibrary"
local WBL = "/Script/UMG.Default__WidgetBlueprintLibrary"
local WLL = "/Script/UMG.Default__WidgetLayoutLibrary"
local HIT_TEST_INVISIBLE, COLLAPSED = 3, 1
local VIEWPORT_Z = -1
-- The arrow's two arms in slate units, and the dark edge behind them.
local ARM, THICK, EDGE = 15, 4, 2

local cur = { markrange = M.DEFAULTS.markrange, markwalls = M.DEFAULTS.markwalls }
local hidden = {}
local hud                   -- { uw, tree, canvas, arrows = { slot -> { w, colour, on } } }
local n = 0                 -- names of the widgets made
local failed = false        -- the arrows could not be drawn in this world: names only

----------------------------------------------------------------------------
-- Settings

function M.init(logFn)
    log = log.of(logFn)
    local t = store.get(SECTION)
    t = type(t) == "table" and t or {}
    for _, k in ipairs(M.KEYS) do
        local v = t[M.FILE_KEYS[k]]
        cur[k] = M.DEFAULTS[k]
        if M.takes(k, v) then cur[k] = v end
    end
    hidden = {}
    for name, on in pairs(type(t.hidden) == "table" and t.hidden or {}) do
        if on == true then hidden[name] = true end
    end
end

function M.steps(key) return key == "markrange" and M.RANGE_STEPS or { true, false } end

function M.takes(key, v)
    if key == "markwalls" then return type(v) == "boolean" end
    for _, s in ipairs(M.RANGE_STEPS) do if key == "markrange" and s == v then return true end end
    return false
end

local function save()
    local t = { hidden = {} }
    for _, k in ipairs(M.KEYS) do t[M.FILE_KEYS[k]] = cur[k] end
    for name in pairs(hidden) do t.hidden[name] = true end
    store.set(SECTION, t)
end

function M.get(key) return cur[key] end

-- Several at once (the window's Apply); the keys that changed.
function M.setMany(values)
    local changed = {}
    for _, k in ipairs(M.KEYS) do
        local v = values[k]
        if v ~= nil and v ~= cur[k] and M.takes(k, v) then
            cur[k] = v
            changed[#changed + 1] = k
            log("own setting %s = %s", k, tostring(v))
        end
    end
    if #changed > 0 then save() end
    return changed
end

function M.isHidden(name) return name ~= nil and hidden[name] == true end
function M.setHidden(name, on)
    if not name or name == "" then return end
    hidden[name] = on and true or nil
    save()
end

----------------------------------------------------------------------------
-- What a player gets

-- "name", "arrow" or nil. dist in metres; seen: the character is in view.
function M.choose(dist, seen, name)
    local reach = cur.markrange > 0 and dist <= cur.markrange and not M.isHidden(name) and not failed
    if seen then return (reach and dist > M.NAME_M) and "arrow" or "name" end
    return (reach and cur.markwalls) and "arrow" or nil
end

local COL = { R = 0, G = 0, B = 0, A = 0 }
local function clear(ctx, from, to, ignore)
    local hit = StaticFindObject(KSL):LineTraceSingle(ctx, from, to, 0, false, ignore, 0, {}, true, COL, COL, 0)
    return hit ~= true
end

-- Is the head or the chest of the character at l in view of the camera?
function M.inView(pc, cam, l, puppet)
    local dx, dy, dz = l.X - cam.X, l.Y - cam.Y, l.Z - cam.Z
    local d = math.sqrt(dx * dx + dy * dy + dz * dz)
    if d <= M.TRACE_FROM * 2 then return true end
    local k = M.TRACE_FROM / d
    local from = { X = cam.X + dx * k, Y = cam.Y + dy * k, Z = cam.Z + dz * k }
    local ignore = { puppet }
    local me = pc.Pawn
    if alive.of(me) then ignore[2] = me end
    return clear(pc, from, { X = l.X, Y = l.Y, Z = l.Z + M.HEAD_Z }, ignore)
        or clear(pc, from, { X = l.X, Y = l.Y, Z = l.Z + M.CHEST_Z }, ignore)
end

-- The name's colour and whether it shows; only on a change.
local function dress(p, colour, show)
    local tag = p.tag
    if not alive.of(tag) then return end
    if p.tagColour ~= colour then
        p.tagColour = colour
        local c = colors.LIST[colour]
        tag:SetTextRenderColor({ R = c[1], G = c[2], B = c[3], A = 255 })
    end
    if p.tagShown ~= show then
        p.tagShown = show
        tag:SetVisibility(show, false)
    end
end

-- One player looked at: p as in peers.lua, centre the height of the
-- character's centre over its actor's place.
local function look(p, pc, cam, centre, info)
    local l = p.puppet:K2_GetActorLocation()
    l = { X = l.X, Y = l.Y, Z = l.Z + centre }
    local d = math.sqrt((l.X - cam.X) ^ 2 + (l.Y - cam.Y) ^ 2 + (l.Z - cam.Z) ^ 2) / 100
    local seen = M.inView(pc, cam, l, p.puppet)
    p.blocked = seen and 0 or (p.blocked or M.BLOCKED_LOOKS) + 1
    local what = M.choose(d, p.blocked < M.BLOCKED_LOOKS, p.name)
    local colour = colors.of(p.id, info)
    dress(p, colour, what == "name")
    p.markOn, p.markColour = what == "arrow", colour
end

----------------------------------------------------------------------------
-- The arrows

-- FColor's 0-255 (sRGB) as the linear colour a widget's brush takes.
function M.linear(c, a)
    local function f(v) v = v / 255 return v <= 0.04045 and v / 12.92 or ((v + 0.055) / 1.055) ^ 2.4 end
    return { R = f(c[1]), G = f(c[2]), B = f(c[3]), A = a or 1 }
end

local function new(path)
    n = n + 1
    return StaticConstructObject(StaticFindObject(path), hud.tree, FName("CoopMark" .. n))
end

local function makeHud(pc)
    local uw = StaticFindObject(WBL):Create(pc, StaticFindObject("/Script/UMG.UserWidget"), pc)
    if not alive.of(uw) then error("no widget") end
    hud = { uw = uw, tree = uw.WidgetTree, arrows = {} }
    hud.canvas = new("/Script/UMG.CanvasPanel")
    hud.tree.RootWidget = hud.canvas
    uw:SetVisibility(HIT_TEST_INVISIBLE)
    uw:AddToViewport(VIEWPORT_Z)
end

-- A "V" whose tip is its canvas' origin: each arm a bar turned 45 degrees,
-- twice, the dark one behind.
local function makeArrow()
    local holder = new("/Script/UMG.CanvasPanel")
    local slot = hud.canvas:AddChildToCanvas(holder)
    slot:SetPosition({ X = 0, Y = 0 })
    slot:SetSize({ X = 1, Y = 1 })
    local e = { w = holder, arms = {} }
    local c = ARM * math.sqrt(0.5) / 2
    for _, edge in ipairs({ true, false }) do
        for _, side in ipairs({ -1, 1 }) do
            local bar = new("/Script/UMG.Border")
            local w, h = ARM, THICK
            if edge then w, h = w + 2 * EDGE, h + 2 * EDGE end
            local s = holder:AddChildToCanvas(bar)
            s:SetSize({ X = w, Y = h })
            s:SetPosition({ X = side * c - w / 2, Y = -c - h / 2 })
            bar:SetRenderTransformAngle(side * -45)
            if edge then bar:SetBrushColor({ R = 0, G = 0, B = 0, A = 0.6 }) else e.arms[#e.arms + 1] = bar end
        end
    end
    holder:SetVisibility(COLLAPSED)
    return e
end

local function showArrow(e, on)
    if e.on ~= on then
        e.on = on
        e.w:SetVisibility(on and HIT_TEST_INVISIBLE or COLLAPSED)
    end
end

local function place(p, pc, up)
    local e = hud.arrows[p.id]
    if not e then
        e = makeArrow()
        hud.arrows[p.id] = e
    end
    if e.colour ~= p.markColour then
        e.colour = p.markColour
        local c = M.linear(colors.LIST[e.colour])
        for _, bar in ipairs(e.arms) do bar:SetBrushColor(c) end
    end
    local l = p.puppet:K2_GetActorLocation()
    local out = {}
    -- False behind the camera.
    local ahead = StaticFindObject(WLL):ProjectWorldLocationToWidgetPosition(pc, { X = l.X, Y = l.Y, Z = l.Z + up }, out, false)
    if ahead == true then
        local at = (out.X and out) or out.ScreenPosition
        e.w:SetRenderTranslation({ X = at.X, Y = at.Y })
    end
    showArrow(e, ahead == true)
end

----------------------------------------------------------------------------
-- Every frame (peers.lua): list slot -> player, centre the height of the
-- character's centre over the puppet's place, infoOf(slot) lobby's record.
function M.frame(list, pc, t, centre, infoOf)
    if not alive.of(pc) then return end
    local cam
    for _, p in pairs(list) do
        if p.puppet and p.target and (not p.lookedAt or t - p.lookedAt >= M.LOOK_EVERY or t < p.lookedAt) then
            if cam == nil then
                local ok, l = pcall(function() return pc.PlayerCameraManager:GetCameraLocation() end)
                cam = ok and l or false
            end
            p.lookedAt = t
            if cam and alive.of(p.puppet) then
                local ok, err = pcall(look, p, pc, cam, centre, infoOf(p.id))
                if not ok then
                    p.markOn = false
                    log.error("marker of player %d: %s", p.id, tostring(err))
                end
            end
        end
    end
    local any = false
    for _, p in pairs(list) do if p.markOn then any = true break end end
    if not any and not hud then return end
    if failed then return end
    local ok, err = pcall(function()
        -- The game clears the screen now and then: made anew, once a second at most.
        if hud and t - (hud.checkedAt or t - 1) >= 1 then
            hud.checkedAt = t
            if not (alive.of(hud.uw) and hud.uw:IsInViewport()) then hud = nil end
        end
        if not hud then
            if not any then return end
            makeHud(pc)
            hud.checkedAt = t
        end
        for id, e in pairs(hud.arrows) do
            if not (list[id] and list[id].markOn and list[id].puppet) then showArrow(e, false) end
        end
        for _, p in pairs(list) do
            if p.markOn and alive.of(p.puppet) then place(p, pc, centre + M.TIP_Z) end
        end
    end)
    if not ok then
        -- Not tried again every frame; the names stay. The next world starts over.
        failed = true
        log.error("markers: %s", tostring(err))
        M.drop()
    end
end

-- The widget goes (end of the session); with the world it went by itself.
function M.drop()
    local h = hud
    hud = nil
    if h then pcall(function() if h.uw:IsValid() then h.uw:RemoveFromParent() end end) end
end
function M.worldLeft() hud, failed = nil, false end

return M
