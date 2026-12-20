-- A ping (user 2026-12-20: "as in many other games"): the middle mouse button
-- marks the place the player aims at, for SECONDS, and the other players see
-- the mark too.
--
-- The key: UE4SS tells of it once per press (RegisterKeyBind; it asks Windows
-- for the key only while the game's window is in front), so nothing is asked
-- every frame. The game binds nothing to the middle mouse button (its input
-- mappings for keyboard and mouse, read 2026-12-20). With the mouse pointer
-- on the screen (a menu, the map, the death screen) nothing is aimed at and
-- no ping is made.
--
-- The place: one trace from the camera along the view, at most as far as the
-- largest marker range reaches (farther off nobody could see the mark). A
-- place on a boat is sent in the boat's own frame with the boat's key and
-- stays on the boat as it sails: sent as a place in the world it stood in
-- the water behind the boat a second later.
--
-- Who sees it: the player who made it, always; another player while it is
-- within that player's marker range (marks.lua markrange, at least the 100 m
-- the names reach: marks.edgeReach), counted from the camera every frame, so
-- walking closer shows it. One ping a player: the next one moves it.
--
-- On the screen it is a ring in the player's colour with its lower corner at
-- the place, the distance under it and, for another player's, the name. Out
-- of the picture it sits at the edge of the screen in the direction of the
-- place. Drawn like the player markers (marks.lua): widgets of the mod under
-- the game's HUD that take no clicks, placed every frame; with no ping there
-- is nothing to do in a frame.
--
-- pmark|x|y|z|boat: x y z in cm, in the world or (boat a key) in the boat's frame.
local marks = require("marks")
local colors = require("colors")
local alive = require("alive")
local native = require("native")
local log = require("log")
local M = {}

M.CFG = {
    SECONDS = 10,                   -- user 2026-12-20: "for e.g. 10 s"
    KEY = "MIDDLE_MOUSE_BUTTON",
    TEXT_SIZE = 12, TEXT_DOWN = 3,  -- slate units; the text's top edge under the place
    EDGE_IN = 34,                   -- the ring this far inside the screen's edge: ring and text show whole
    LIMIT = 1e9,                    -- cm: no place of this world is farther from its middle
}
local CFG = M.CFG
local KSL = "/Script/Engine.Default__KismetSystemLibrary"
local KML = "/Script/Engine.Default__KismetMathLibrary"
local WBL = "/Script/UMG.Default__WidgetBlueprintLibrary"
local WLL = "/Script/UMG.Default__WidgetLayoutLibrary"
local CANVAS, TEXT = "/Script/UMG.CanvasPanel", "/Script/UMG.TextBlock"
local HIT_TEST_INVISIBLE, COLLAPSED = 3, 1
local VIEWPORT_Z = -1
local COL = { R = 0, G = 0, B = 0, A = 0 }

local net, lobby, localPC, now, infoOf
local pings = {}            -- slot -> { x, y, z, boat (key or nil), untilT }
local hud                   -- { k (the held user widget), tree, canvas, shapes = { slot -> shape } }
local made = 0              -- names of the widgets made
local failed = false        -- drawing failed in this world: not tried again every frame
local bound = false

-- How far a player can aim, in cm.
function M.reach()
    return marks.RANGE_STEPS[#marks.RANGE_STEPS] * 100
end

----------------------------------------------------------------------------
-- Making one

-- The place the camera looks at, or nil: { X, Y, Z }.
function M.aim(pc, pawn)
    local cm = pc.PlayerCameraManager
    local cam, dir = cm:GetCameraLocation(), cm:GetActorForwardVector()
    local from = { X = cam.X + dir.X * marks.TRACE_FROM, Y = cam.Y + dir.Y * marks.TRACE_FROM, Z = cam.Z + dir.Z * marks.TRACE_FROM }
    local far = M.reach()
    local to = { X = cam.X + dir.X * far, Y = cam.Y + dir.Y * far, Z = cam.Z + dir.Z * far }
    -- Not the own character, and not what the camera rides on (a vehicle
    -- seen from behind stood in the way).
    local ignore = { pawn }
    local okV, seen = pcall(function() return pc:GetViewTarget() end)
    if okV and alive.of(seen) and seen:GetAddress() ~= pawn:GetAddress() then ignore[2] = seen end
    local out = {}
    local hit = StaticFindObject(KSL):LineTraceSingle(pc, from, to, 0, false, ignore, 0, out, true, COL, COL, 0)
    if hit ~= true then return nil end
    local h = out.OutHit or out
    local l = h.ImpactPoint or h.Location
    if not (l and type(l.X) == "number") then return nil end
    return { X = l.X, Y = l.Y, Z = l.Z }
end

local function ok1(v) return type(v) == "number" and v == v and math.abs(v) <= CFG.LIMIT end
local function ok3(x, y, z) return ok1(x) and ok1(y) and ok1(z) end

-- A player's ping from now on; the one it had is moved.
function M.set(slot, x, y, z, boatKey)
    pings[slot] = { x = x, y = y, z = z, boat = boatKey, untilT = now() + CFG.SECONDS }
end

-- The key was pressed (game thread). True when a ping was made.
function M.press()
    if not (lobby and lobby.role and lobby.role()) then return false end
    local pc = localPC()
    if not alive.of(pc) then return false end
    local pawn = pc.Pawn
    if not alive.of(pawn) or pc.bShowMouseCursor == true then return false end
    local l = M.aim(pc, pawn)
    if not l then
        log.debug("ping: nothing there within %d m", M.reach() / 100)
        return false
    end
    local x, y, z, key = l.X, l.Y, l.Z, nil
    local okB, b, bKey, tf = pcall(require("props").boatAt, l)
    if okB and b and bKey then
        local r = StaticFindObject(KML):InverseTransformLocation(tf, l)
        x, y, z, key = r.X, r.Y, r.Z, bKey
    end
    if not ok3(x, y, z) then return false end
    M.set(net.me, x, y, z, key)
    net.send("pmark", string.format("%.0f", x), string.format("%.0f", y), string.format("%.0f", z), key or "")
    log.debug("ping: mine at %.0f %.0f %.0f%s", l.X, l.Y, l.Z, key and (" on boat " .. key) or "")
    return true
end

function M.handle(msg)
    if msg[1] ~= "pmark" then return false end
    local slot = tonumber(msg.from)
    local x, y, z, key = tonumber(msg[3]), tonumber(msg[4]), tonumber(msg[5]), msg[6]
    if not slot or slot == net.me or not ok3(x, y, z) then return true end
    if key == "" then key = nil end
    if key ~= nil and not (type(key) == "string" and key:find("^id[%w_]+$")) then return true end
    M.set(slot, x, y, z, key)
    log.debug("ping: player %d's at %.0f %.0f %.0f%s", slot, x, y, z, key and (" on boat " .. key) or "")
    return true
end

----------------------------------------------------------------------------
-- On the screen

-- Where a ping is in the world now, or nil while its boat is not here.
local function placeOf(p)
    if not p.boat then return p.x, p.y, p.z end
    local b = require("boat").get(p.boat)
    if not b then return nil end
    local l = StaticFindObject(KML):TransformLocation(b:GetTransform(), { X = p.x, Y = p.y, Z = p.z })
    return l.X, l.Y, l.Z
end

local function new(path)
    made = made + 1
    return StaticConstructObject(StaticFindObject(path), hud.tree, FName("CoopPing" .. made))
end

local function makeHud(pc)
    local uw = StaticFindObject(WBL):Create(pc, StaticFindObject("/Script/UMG.UserWidget"), pc)
    if not alive.of(uw) then error("no widget") end
    hud = { k = native.hold(uw), tree = uw.WidgetTree, shapes = {} }
    hud.canvas = new(CANVAS)
    hud.tree.RootWidget = hud.canvas
    uw:SetVisibility(HIT_TEST_INVISIBLE)
    uw:AddToViewport(VIEWPORT_Z)
end

local function show(e, on)
    if e.on ~= on then
        e.on = on
        e.w:SetVisibility(on and HIT_TEST_INVISIBLE or COLLAPSED)
    end
end

-- The ring with its text under it, both moved as one.
local function shapeFor(slot, colour)
    local e = hud.shapes[slot]
    if e and e.colour ~= colour then
        e.colour = colour
        local c = marks.linear(colors.LIST[colour])
        marks.paint(e, c)
        e.text:SetColorAndOpacity({ SpecifiedColor = c, ColorUseRule = 0 })
    end
    if e then return e end
    local c = marks.linear(colors.LIST[colour])
    e = marks.shape(new, hud.canvas, 0, 0, "ping", c)
    e.colour = colour
    local w = new(TEXT)
    local s = e.w:AddChildToCanvas(w)
    s:SetAutoSize(true)
    s:SetAlignment({ X = 0.5, Y = 0 })
    s:SetPosition({ X = 0, Y = CFG.TEXT_DOWN })
    w:SetFontSize(CFG.TEXT_SIZE)
    w:SetShadowOffset({ X = 1, Y = 1 })
    w:SetShadowColorAndOpacity({ R = 0, G = 0, B = 0, A = 0.8 })
    w:SetColorAndOpacity({ SpecifiedColor = c, ColorUseRule = 0 })
    e.text = w
    e.w:SetVisibility(COLLAPSED)
    e.on = false
    hud.shapes[slot] = e
    return e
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

-- The text of a ping dist metres away: the distance, after the name for another player's.
function M.textOf(slot, dist)
    local d = string.format("%d m", math.floor(dist + 0.5))
    if slot == net.me then return d end
    local info = infoOf and infoOf(slot)
    return (info and info.name or ("Player " .. tostring(slot))) .. "  " .. d
end

-- Does this game show the ping of slot, dist metres from the camera?
function M.shown(slot, dist)
    return slot == net.me or dist <= marks.edgeReach()
end

local function draw(pc, t)
    local uw = hud and native.held(hud.k)
    if hud and not uw then hud = nil end
    -- The game clears the screen now and then: made anew, once a second at most.
    if hud and t - (hud.checkedAt or t - 1) >= 1 then
        hud.checkedAt = t
        if not uw:IsInViewport() then hud = nil end
    end
    if not hud then
        makeHud(pc)
        hud.checkedAt = t
    end
    local cm = pc.PlayerCameraManager
    local cam = cm:GetCameraLocation()
    local size, rot
    for slot, e in pairs(hud.shapes) do
        if not pings[slot] then show(e, false) end
    end
    for slot, p in pairs(pings) do
        local x, y, z = placeOf(p)
        local dist = x and math.sqrt((x - cam.X) ^ 2 + (y - cam.Y) ^ 2 + (z - cam.Z) ^ 2) / 100
        if not (dist and M.shown(slot, dist)) then
            if hud.shapes[slot] then show(hud.shapes[slot], false) end
        else
            local e = shapeFor(slot, colors.of(slot, infoOf and infoOf(slot)))
            local text = M.textOf(slot, dist)
            if e.said ~= text then
                e.said = text
                e.text:SetText(FText(text))
            end
            size = size or screenSize(pc, t)
            local l, out = { X = x, Y = y, Z = z }, {}
            local ahead = StaticFindObject(WLL):ProjectWorldLocationToWidgetPosition(pc, l, out, false) == true
            local at = ahead and ((out.X and out) or out.ScreenPosition)
            local m = CFG.EDGE_IN
            if not (at and at.X >= m and at.X <= size.X - m and at.Y >= m and at.Y <= size.Y - m) then
                -- Out of the picture: at the edge, in its direction.
                local dx, dy
                if at then
                    dx, dy = at.X - size.X / 2, at.Y - size.Y / 2
                else
                    rot = rot or cm:GetCameraRotation()
                    dx, dy = marks.viewDir(cam, rot, l)
                end
                local ex, ey = marks.edgePoint(dx, dy, size.X, size.Y, m)
                at = { X = ex, Y = ey }
            end
            e.w:SetRenderTranslation({ X = at.X, Y = at.Y })
            show(e, true)
        end
    end
end

-- Every rendered frame (peers.lua).
function M.frame(pc, t)
    if next(pings) == nil then
        if hud and hud.any then
            hud.any = false
            for _, e in pairs(hud.shapes) do pcall(show, e, false) end
        end
        return
    end
    for slot, p in pairs(pings) do
        if t >= p.untilT or t < p.untilT - CFG.SECONDS - 1 then pings[slot] = nil end
    end
    if failed or not alive.of(pc) then return end
    local ok, err = pcall(draw, pc, t)
    if ok then
        hud.any = true
    else
        -- Not tried again every frame; the next world starts over.
        failed = true
        log.error("ping: could not be drawn: %s", tostring(err))
        M.drop()
    end
end

function M.count()
    local n = 0
    for _ in pairs(pings) do n = n + 1 end
    return n
end
function M.get(slot) return pings[slot] end

-- For the bench and a report: the pings there are and how many are on the screen.
function M.describe()
    local parts, on = {}, 0
    for slot, p in pairs(pings) do
        parts[#parts + 1] = string.format("%d at %.0f %.0f %.0f%s", slot, p.x, p.y, p.z, p.boat and (" on boat " .. p.boat) or "")
    end
    table.sort(parts)
    for _, e in pairs(hud and hud.shapes or {}) do if e.on then on = on + 1 end end
    return string.format("pings: %s; %d on the screen%s", #parts > 0 and table.concat(parts, ", ") or "none", on,
        failed and "; drawing failed" or "")
end

-- The widget goes (end of the session); with the world it went by itself.
function M.drop()
    local h = hud
    hud = nil
    local uw = h and native.held(h.k)
    if uw then pcall(function() uw:RemoveFromParent() end) end
    if h then native.unhold(h.k) end
end
function M.worldLeft() pings, hud, failed = {}, nil, false end
function M.reset()
    pings = {}
    M.drop()
end

function M.init(netModule, lobbyModule, logFn, localPCFn, nowFn, infoOfFn)
    net, lobby, log, localPC, now, infoOf = netModule, lobbyModule, log.of(logFn), localPCFn, nowFn, infoOfFn
    if bound then return end
    if not (RegisterKeyBind and Key and Key[CFG.KEY]) then
        log.error("ping: this UE4SS has no key %s, no pings from this game", CFG.KEY)
        return
    end
    bound = true
    local okK, errK = pcall(RegisterKeyBind, Key[CFG.KEY], function()
        ExecuteInGameThread(function()
            local okP, errP = pcall(M.press)
            if not okP then log.error("ping: %s", tostring(errP)) end
        end)
    end)
    if not okK then log.error("ping: could not bind %s: %s", CFG.KEY, tostring(errK)) end
end

return M
