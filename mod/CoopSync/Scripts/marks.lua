-- Where the other players are (user 2026-12-16): the name above the head, in
-- the player's colour (colors.lua), up to NAME_M; farther off a small marker
-- on the screen instead, through walls too.
--
-- The name is written on the screen, through walls like the marker: players
-- are mostly nearer than 100 m, and there nothing said where they are (user
-- 2026-12-16). The text in the world (peers.lua addNameTag) takes the scene's
-- light and only turns sideways, so at night or from far below it was a dark
-- line nobody could read. With "through walls" off, or for a player whose
-- marker is hidden, the text in the world stays up to LABEL_M and whenever the
-- player is out of view: what covers the player covers it.
--
-- The name on the screen and the marker are widgets of the mod, placed every
-- frame where the engine says the head is on the screen. They are drawn under
-- the game's HUD and menus and take no clicks.
--
-- A player out of the picture (beside, behind, above the own view) gets an
-- arrow at the edge of the screen pointing to where they are (user
-- 2026-12-16), near ones too, up to the marker range (100 m with markers off).
-- Looked at, the arrow goes and the name or the marker is there again. The
-- game's own location markers do the same (VoyageIndicatorData
-- bPinToViewportEdge), but inside its C++, which cannot be called; and its
-- locators on the players never showed at all (removed in 0.3.34).
--
-- Near players never have a marker: a look through the scene decided it at
-- first, and the name and the arrow took turns on a player walking right
-- beside the own character (user 2026-12-16).
--
-- This game's own settings, the host has no say (state.json "playerMarks"):
--   markrange  how far, in metres, markers reach; 0 = none.
--   markwalls  names and markers also for players behind a wall.
--   markstyle  "arrow" (a small triangle pointing down) or "dot".
--   markedge   the arrow at the screen's edge for players out of the picture.
--   mycolour   the colour this player asks for (colors.lua), 0 = the host picks.
--   hidden     player name -> true: no marker for this one, no name through walls (Players page).
local store = require("store")
local colors = require("colors")
local alive = require("alive")
local native = require("native")
local log = require("log")
local M = {}

-- None below NAME_M: up to there a player has the name.
M.RANGE_STEPS = { 0, 300, 500, 1000, 2000 }
M.STYLES = { "arrow", "dot" }
M.DEFAULTS = { markrange = 500, markwalls = true, markstyle = "arrow", mycolour = 0, markedge = true }
M.KEYS = { "markrange", "markwalls", "markstyle", "mycolour", "markedge" }
M.FILE_KEYS = { markrange = "rangeMeters", markwalls = "throughWalls", markstyle = "style", mycolour = "colour",
    markedge = "screenEdge" }
local SECTION = "playerMarks"

-- Up to here the name, farther off the marker: at 100 m the figure is about 17
-- pixels high on a 1080p screen. The way back waits for HYSTERESIS_M less, so
-- a player walking at the line does not make it flicker. The same at LABEL_M.
M.NAME_M, M.HYSTERESIS_M = 100, 5
M.LABEL_M, M.LABEL_BACK_M, M.LABEL_SIZE = 10, 8, 14
M.LOOK_EVERY = 0.2
-- Looks in a row that find the view blocked before a far player's marker goes
-- (through walls off): a post or a passing player does not make it flicker.
M.BLOCKED_LOOKS = 2
-- The trace starts this far (cm) in front of the camera, past what the own
-- character holds, and goes to the head, then to the chest. From the
-- character's centre, in cm.
M.TRACE_FROM, M.HEAD_Z, M.CHEST_Z = 60, 70, 20
-- The marker's tip: above the head, where the name's lower edge is.
M.TIP_Z = 113
-- Sizes in slate units: the triangle's half width (and height: a right angle
-- at the tip), the dot's diameter, the dark edge around both.
M.TRI_H, M.DOT_D, M.EDGE = 7, 10, 1.5
-- A ping (pingmark.lua): a square on its tip, from corner to corner
-- 2 * PING_H, with a dark middle of 2 * PING_HOLE: a ring, not to be taken
-- for a player's marker.
M.PING_H, M.PING_HOLE = 9, 4
-- The edge arrow's tip this far (slate units) inside the screen's edge, so the
-- whole triangle shows; and how far inside the edge a player's point still
-- counts as out of the picture (the name above a head at the very edge).
M.EDGE_IN, M.EDGE_VIEW = 14, 10
local KSL = "/Script/Engine.Default__KismetSystemLibrary"
local WBL = "/Script/UMG.Default__WidgetBlueprintLibrary"
local WLL = "/Script/UMG.Default__WidgetLayoutLibrary"
local CANVAS, BORDER, TEXT = "/Script/UMG.CanvasPanel", "/Script/UMG.Border", "/Script/UMG.TextBlock"
local HIT_TEST_INVISIBLE, COLLAPSED = 3, 1
local CLIP_TO_BOUNDS = 1
-- ESlateBrushDrawType RoundedBox, ESlateBrushRoundingType HalfHeightRadius.
local ROUNDED_BOX, HALF_HEIGHT = 4, 1
local VIEWPORT_Z = -1
local EDGE_COLOUR = { R = 0, G = 0, B = 0, A = 0.7 }

local cur = {}
for k, v in pairs(M.DEFAULTS) do cur[k] = v end
local hidden = {}
-- hud.k holds the user widget (native.hold): the game clears the screen now
-- and then, and the collector may free the widget and its parts before the
-- next check; every frame asks the hold before any part is touched.
local hud                   -- { k, tree, canvas, arrows = { slot -> shape }, labels = { slot -> name } }
local n = 0                 -- names of the widgets made
local failed = false        -- the markers could not be drawn in this world: names only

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

function M.steps(key)
    if key == "markrange" then return M.RANGE_STEPS end
    if key == "markstyle" then return M.STYLES end
    if key == "mycolour" then
        local s = { 0 }
        for i = 1, #colors.LIST do s[#s + 1] = i end
        return s
    end
    return { true, false }
end

function M.takes(key, v)
    if key == "markwalls" or key == "markedge" then return type(v) == "boolean" end
    if key == "mycolour" then return v == 0 or colors.valid(v) == v end
    if M.DEFAULTS[key] == nil then return false end
    for _, s in ipairs(M.steps(key)) do if s == v then return true end end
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

-- "marker", "label" (the name on the screen) or "name" (the one in the
-- world). dist in metres; was: what the player had; inView: a function, asked
-- only when through walls is off (for a hidden player, too).
function M.choose(dist, was, name, inView)
    if failed then return "name" end
    local line = was == "marker" and M.NAME_M - M.HYSTERESIS_M or M.NAME_M
    if dist <= line then
        if cur.markwalls and not M.isHidden(name) then return "label" end
        local from = was == "label" and M.LABEL_BACK_M or M.LABEL_M
        return dist > from and inView() and "label" or "name"
    end
    if cur.markrange <= 0 or dist > cur.markrange or M.isHidden(name) then return "name" end
    if cur.markwalls or inView() then return "marker" end
    return "name"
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
    local what = M.choose(d, p.markOn and "marker" or p.labelOn and "label" or "name", p.name, function()
        p.blocked = M.inView(pc, cam, l, p.puppet) and 0 or (p.blocked or M.BLOCKED_LOOKS) + 1
        return p.blocked < M.BLOCKED_LOOKS
    end)
    local colour = colors.of(p.id, info)
    dress(p, colour, what == "name")
    p.markOn, p.labelOn, p.markColour = what == "marker", what == "label", colour
    p.edgeOn = M.edgeWanted(d, p.name)
end

-- How far the edge arrow reaches: the marker range, at least the names' 100 m.
function M.edgeReach() return math.max(cur.markrange, M.NAME_M) end
function M.edgeWanted(dist, name)
    return cur.markedge and not failed and not M.isHidden(name) and dist <= M.edgeReach()
end

-- From the middle of a w x h screen along (dx, dy) (y down) to the frame
-- `inset` inside its edge: the point there and the direction in degrees.
-- Straight behind (no direction at all) the arrow sits at the bottom.
function M.edgePoint(dx, dy, w, h, inset)
    if math.abs(dx) < 1e-6 and math.abs(dy) < 1e-6 then dx, dy = 0, 1 end
    local cx, cy = w / 2, h / 2
    local hw, hh = math.max(cx - inset, 0), math.max(cy - inset, 0)
    local kx = math.abs(dx) > 1e-6 and hw / math.abs(dx) or math.huge
    local ky = math.abs(dy) > 1e-6 and hh / math.abs(dy) or math.huge
    local k = math.min(kx, ky)
    return cx + dx * k, cy + dy * k, math.deg(math.atan(dy, dx))
end

-- The way from the camera to l as seen on the screen (right, down), for a
-- point behind the camera too: rot is the camera's rotation (no roll).
function M.viewDir(cam, rot, l)
    local dx, dy, dz = l.X - cam.X, l.Y - cam.Y, l.Z - cam.Z
    local yaw, pitch = math.rad(rot.Yaw or 0), math.rad(rot.Pitch or 0)
    local sy, cy, sp, cp = math.sin(yaw), math.cos(yaw), math.sin(pitch), math.cos(pitch)
    local right = -sy * dx + cy * dy
    local up = -sp * cy * dx - sp * sy * dy + cp * dz
    return right, -up
end

----------------------------------------------------------------------------
-- The shapes, also for the window's preview (mpwindow.lua)

-- FColor's 0-255 (sRGB) as the linear colour a widget's brush takes.
function M.linear(c, a)
    local function f(v) v = v / 255 return v <= 0.04045 and v / 12.92 or ((v + 0.055) / 1.055) ^ 2.4 end
    return { R = f(c[1]), G = f(c[2]), B = f(c[3]), A = a or 1 }
end

-- A canvas at (x, y, w, h) in parent, clipped to its bounds when clip.
local function box(new, parent, x, y, w, h, clip)
    local c = new(CANVAS)
    local s = parent:AddChildToCanvas(c)
    s:SetPosition({ X = x, Y = y })
    s:SetSize({ X = w, Y = h })
    if clip then c:SetClipping(CLIP_TO_BOUNDS) end
    return c
end

-- A square turned 45 degrees whose centre is (cx, cy) in parent, from corner
-- to corner 2 * half.
local function diamond(new, parent, cx, cy, half, colour)
    local b = new(BORDER)
    local side = half * math.sqrt(2)
    local s = parent:AddChildToCanvas(b)
    s:SetSize({ X = side, Y = side })
    s:SetPosition({ X = cx - side / 2, Y = cy - side / 2 })
    b:SetRenderTransformAngle(45)
    b:SetBrushColor(colour)
    return b
end

-- A round patch of diameter d centred at (cx, cy): the brush's rounded box,
-- radius half its height. If the brush is refused it stays a square.
local function disc(new, parent, cx, cy, d, colour)
    local b = new(BORDER)
    local s = parent:AddChildToCanvas(b)
    s:SetSize({ X = d, Y = d })
    s:SetPosition({ X = cx - d / 2, Y = cy - d / 2 })
    local ok, err = pcall(function()
        b:SetBrush({ DrawAs = ROUNDED_BOX, ImageSize = { X = d, Y = d },
            TintColor = { SpecifiedColor = colour, ColorUseRule = 0 },
            OutlineSettings = { CornerRadii = { X = d / 2, Y = d / 2, Z = d / 2, W = d / 2 },
                Color = { SpecifiedColor = colour, ColorUseRule = 0 }, Width = 0, RoundingType = HALF_HEIGHT } })
    end)
    if not ok then log.debug("marker dot: brush refused: %s", tostring(err)) end
    b:SetBrushColor(colour)
    return b
end

-- A marker whose tip (the arrow's point, the dot's lower edge, the lower
-- corner of a ping's square) is at (x, y) in parent: { w = its canvas, paint
-- = the parts in the player's colour }. "ping" is no style of the settings.
-- The triangle is the lower half of a turned square, cut off by a clipping
-- canvas; the dark one behind it is larger by the edge on every side. Two
-- crossed bars met unevenly and were too large (user 2026-12-16).
function M.shape(new, parent, x, y, style, colour)
    local root = box(new, parent, x, y, 1, 1, false)
    local e, paint = M.EDGE, {}
    if style == "dot" then
        local d = M.DOT_D
        disc(new, root, 0, -d / 2, d + 2 * e, EDGE_COLOUR)
        paint[1] = disc(new, root, 0, -d / 2, d, colour)
    elseif style == "ping" then
        local h = M.PING_H
        diamond(new, root, 0, -h, h + e * math.sqrt(2), EDGE_COLOUR)
        paint[1] = diamond(new, root, 0, -h, h, colour)
        diamond(new, root, 0, -h, M.PING_HOLE, EDGE_COLOUR)
    else
        local h = M.TRI_H
        local r2 = math.sqrt(2)
        -- Dark: half diagonal h + e * sqrt 2 (an edge e wide along the
        -- slanted sides), cut e above the colour's top edge.
        local back = box(new, root, -h - 3 * e, -h - e, 2 * h + 6 * e, h + e + e * r2 + 1, true)
        diamond(new, back, h + 3 * e, e, h + e * r2, EDGE_COLOUR)
        local front = box(new, root, -h, -h, 2 * h, h, true)
        paint[1] = diamond(new, front, h, 0, h, colour)
    end
    return { w = root, paint = paint, style = style }
end

function M.paint(sh, colour)
    for _, b in ipairs(sh.paint) do b:SetBrushColor(colour) end
end

----------------------------------------------------------------------------
-- On the screen

local function new(path)
    n = n + 1
    return StaticConstructObject(StaticFindObject(path), hud.tree, FName("CoopMark" .. n))
end

local function makeHud(pc)
    local uw = StaticFindObject(WBL):Create(pc, StaticFindObject("/Script/UMG.UserWidget"), pc)
    if not alive.of(uw) then error("no widget") end
    hud = { k = native.hold(uw), tree = uw.WidgetTree, arrows = {}, labels = {}, edges = {} }
    hud.canvas = new(CANVAS)
    hud.tree.RootWidget = hud.canvas
    uw:SetVisibility(HIT_TEST_INVISIBLE)
    uw:AddToViewport(VIEWPORT_Z)
end

local function showShape(e, on)
    if e.on ~= on then
        e.on = on
        e.w:SetVisibility(on and HIT_TEST_INVISIBLE or COLLAPSED)
    end
end

-- The widget e put where the point up over p's place is on the screen.
local function putAt(e, p, pc, up)
    local l = p.puppet:K2_GetActorLocation()
    local out = {}
    -- False behind the camera.
    local ahead = StaticFindObject(WLL):ProjectWorldLocationToWidgetPosition(pc, { X = l.X, Y = l.Y, Z = l.Z + up }, out, false)
    if ahead == true then
        local at = (out.X and out) or out.ScreenPosition
        e.w:SetRenderTranslation({ X = at.X, Y = at.Y })
    end
    showShape(e, ahead == true)
end

-- The name on the screen: its lower edge's middle at the point, with a shadow.
local function placeLabel(p, pc, up)
    local e = hud.labels[p.id]
    if not e then
        local w = new(TEXT)
        local s = hud.canvas:AddChildToCanvas(w)
        s:SetAutoSize(true)
        s:SetAlignment({ X = 0.5, Y = 1 })
        s:SetPosition({ X = 0, Y = 0 })
        w:SetFontSize(M.LABEL_SIZE)
        w:SetShadowOffset({ X = 1, Y = 1 })
        w:SetShadowColorAndOpacity({ R = 0, G = 0, B = 0, A = 0.8 })
        w:SetVisibility(COLLAPSED)
        e = { w = w }
        hud.labels[p.id] = e
    end
    local name = p.name or ("Player " .. tostring(p.id))
    if e.name ~= name then
        e.name = name
        e.w:SetText(FText(name))
    end
    if e.colour ~= p.markColour then
        e.colour = p.markColour
        e.w:SetColorAndOpacity({ SpecifiedColor = M.linear(colors.LIST[e.colour]), ColorUseRule = 0 })
    end
    putAt(e, p, pc, up)
end

local function place(p, pc, up)
    local e = hud.arrows[p.id]
    if e and e.style ~= cur.markstyle then
        -- The style changed in the window: made anew.
        pcall(function() e.w:RemoveFromParent() end)
        e = nil
    end
    if not e then
        e = M.shape(new, hud.canvas, 0, 0, cur.markstyle, M.linear(colors.LIST[p.markColour]))
        e.colour = p.markColour
        e.w:SetVisibility(COLLAPSED)
        hud.arrows[p.id] = e
    end
    if e.colour ~= p.markColour then
        e.colour = p.markColour
        M.paint(e, M.linear(colors.LIST[e.colour]))
    end
    putAt(e, p, pc, up)
end

-- The screen in slate units, read once a second (a window can change size).
local function screenSize(pc, t)
    if hud.size and t - hud.sizeAt < 1 and t >= hud.sizeAt then return hud.size end
    local wll = StaticFindObject(WLL)
    local px, scale = wll:GetViewportSize(pc), wll:GetViewportScale(pc)
    if not (px and px.X and px.X > 0 and scale and scale > 0) then error("no viewport size") end
    hud.size, hud.sizeAt = { X = px.X / scale, Y = px.Y / scale }, t
    return hud.size
end

-- The arrow at the edge for p while the point over p's place is out of the
-- picture; view = { cam, rot } of this frame.
local function placeEdge(p, pc, up, view, t)
    local e = hud.edges[p.id]
    if not e then
        e = M.shape(new, hud.canvas, 0, 0, "arrow", M.linear(colors.LIST[p.markColour]))
        e.colour = p.markColour
        e.w:SetVisibility(COLLAPSED)
        hud.edges[p.id] = e
    end
    if e.colour ~= p.markColour then
        e.colour = p.markColour
        M.paint(e, M.linear(colors.LIST[e.colour]))
    end
    local size = screenSize(pc, t)
    local l = p.puppet:K2_GetActorLocation()
    l = { X = l.X, Y = l.Y, Z = l.Z + up }
    local out = {}
    local ahead = StaticFindObject(WLL):ProjectWorldLocationToWidgetPosition(pc, l, out, false) == true
    local dx, dy
    if ahead then
        local at = (out.X and out) or out.ScreenPosition
        local m = M.EDGE_VIEW
        if at.X >= m and at.X <= size.X - m and at.Y >= m and at.Y <= size.Y - m then
            showShape(e, false)
            return
        end
        dx, dy = at.X - size.X / 2, at.Y - size.Y / 2
    else
        dx, dy = M.viewDir(view.cam, view.rot, l)
    end
    local x, y, deg = M.edgePoint(dx, dy, size.X, size.Y, M.EDGE_IN)
    e.w:SetRenderTranslation({ X = x, Y = y })
    -- The triangle points down (90 degrees); turned about its tip.
    local angle = deg - 90
    if e.angle ~= angle then
        e.angle = angle
        e.w:SetRenderTransformAngle(angle)
    end
    showShape(e, true)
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
                    p.markOn, p.labelOn, p.edgeOn = false, false, false
                    log.error("marker of player %d: %s", p.id, tostring(err))
                end
            end
        end
    end
    local any, edges = false, false
    for _, p in pairs(list) do
        if p.markOn or p.labelOn or p.edgeOn then any = true end
        if p.edgeOn then edges = true end
    end
    if not any and not hud then return end
    if failed then return end
    local ok, err = pcall(function()
        -- The game clears the screen now and then: made anew, once a second at most.
        local uw = hud and native.held(hud.k)
        if hud and not uw then hud = nil end
        if hud and t - (hud.checkedAt or t - 1) >= 1 then
            hud.checkedAt = t
            if not uw:IsInViewport() then hud = nil end
        end
        if not hud then
            if not any then return end
            makeHud(pc)
            hud.checkedAt = t
        end
        for id, e in pairs(hud.arrows) do
            if not (list[id] and list[id].markOn and list[id].puppet) then showShape(e, false) end
        end
        for id, e in pairs(hud.labels) do
            if not (list[id] and list[id].labelOn and list[id].puppet) then showShape(e, false) end
        end
        for id, e in pairs(hud.edges) do
            if not (list[id] and list[id].edgeOn and list[id].puppet) then showShape(e, false) end
        end
        -- The camera once a frame, only with an edge arrow to place.
        local view
        if edges then
            local cm = pc.PlayerCameraManager
            view = { cam = cm:GetCameraLocation(), rot = cm:GetCameraRotation() }
        end
        for _, p in pairs(list) do
            if alive.of(p.puppet) then
                if p.markOn or p.labelOn then (p.markOn and place or placeLabel)(p, pc, centre + M.TIP_Z) end
                if p.edgeOn then placeEdge(p, pc, centre + M.TIP_Z, view, t) end
            end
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
    local uw = h and native.held(h.k)
    if uw then pcall(function() uw:RemoveFromParent() end) end
    if h then native.unhold(h.k) end
end
function M.worldLeft() hud, failed = nil, false end

return M
