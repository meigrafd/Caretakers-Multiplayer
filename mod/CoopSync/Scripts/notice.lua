-- A short note in the world when a player joins or leaves ("Bot2 joined the
-- game"), shown for SHOW_SECONDS at the top of the screen. It is a copy of the
-- game's save notice (BP_SaveGameIndicator_C: a blurred box with one text,
-- StatusTB), made by the mod and taken away again, so the game's own save
-- notices stay as they are. Only notes from after this game settled in its
-- world: a guest arriving hears of everyone already there and says nothing.
-- Should the widget fail, the notes stop with one log line.
local M = {}

local T = require("text")
local dlog = require("dbg").log

local WBL = "/Script/UMG.Default__WidgetBlueprintLibrary"
local WLL = "/Script/UMG.Default__WidgetLayoutLibrary"
local NOTICE_CLASS = "BP_SaveGameIndicator_C"
local SHOW_SECONDS = 4
local MAX_QUEUED = 6        -- a burst (a whole session leaving) is cut short
local SIZE_X, SIZE_Y, TOP = 560, 90, 0.12
local HIT_TEST_INVISIBLE = 3
local VIEWPORT_Z = 1000     -- above the game's HUD

local log, localPC
local queue = {}
local current, shownAt = nil, 0
local ready = false
local broken = false
local widgetPath
-- For tests: replaces the widget calls.
M.ui = nil

function M.init(logFn, localPCFn)
    log, localPC = logFn, localPCFn
end

local function pathOf(o) return o:GetFullName():match("%S+%s+(%S+)") end

local function lookup(path)
    if not path then return nil end
    local o = StaticFindObject(path)
    if o and o:IsValid() then return o end
end

-- The game's notice in its HUD, for its class (the asset path is not known).
local function noticeClass()
    local w = FindFirstOf(NOTICE_CLASS)
    if not (w and w:IsValid()) then return nil end
    return w:GetClass()
end

-- The game's notice starts hidden and is faded in by the game: the copy is
-- made visible by hand, every part of it, at full opacity.
local panelClass
local function reveal(w, depth, seen)
    if depth > 8 or not (w and w:IsValid()) then return end
    pcall(function() w:SetRenderOpacity(1) end)
    pcall(function()
        local v = w:GetVisibility()
        if v == 1 or v == 2 then w:SetVisibility(HIT_TEST_INVISIBLE) end
    end)
    pcall(function()
        seen[#seen + 1] = string.format("%s v%s o%s", w:GetFName():ToString(), tostring(w:GetVisibility()), tostring(w:GetRenderOpacity()))
    end)
    -- Only a panel has children (a text asked for them is an error).
    panelClass = panelClass or StaticFindObject("/Script/UMG.PanelWidget")
    if not (panelClass and panelClass:IsValid() and w:IsA(panelClass)) then return end
    local ok, arr = pcall(function() return w:GetAllChildren() end)
    for _, c in ipairs((ok and arr) or {}) do
        local okW, cw = pcall(function() return c:get() end)
        reveal(okW and cw or c, depth + 1, seen)
    end
end

local function gameShow(text)
    local w = lookup(widgetPath)
    if not w then
        local cls = noticeClass()
        if not cls then return false end
        local pc = localPC()
        w = StaticFindObject(WBL):Create(pc, cls, pc)
        if not (w and w:IsValid()) then return false end
        w:AddToViewport(VIEWPORT_Z)
        widgetPath = pathOf(w)
    end
    -- A size of its own: added to the viewport it would stretch over the
    -- whole screen, blur and all.
    local vp = StaticFindObject(WLL):GetViewportSize(localPC())
    w:SetDesiredSizeInViewport({ X = SIZE_X, Y = SIZE_Y })
    w:SetAlignmentInViewport({ X = 0.5, Y = 0 })
    w:SetPositionInViewport({ X = (vp.X or 1920) / 2, Y = (vp.Y or 1080) * TOP }, true)
    w.StatusTB:SetText(FText(text))
    w:SetVisibility(HIT_TEST_INVISIBLE)
    local seen = {}
    reveal(w.WidgetTree.RootWidget, 0, seen)
    pcall(function() w:SetRenderOpacity(1) end)
    dlog("notis: ruta %s i vyn %s, vy %.0f x %.0f, delar: %s", widgetPath, tostring(w:IsInViewport()),
        vp.X or -1, vp.Y or -1, table.concat(seen, ", "))
    return true
end

local function gameHide()
    local w = lookup(widgetPath)
    if w then w:RemoveFromParent() end
    widgetPath = nil
end

local function show(text)
    if M.ui then return M.ui.show(text) end
    return gameShow(text)
end

local function hide()
    if M.ui then return M.ui.hide() end
    return gameHide()
end

-- pausemenu.lua hides the game's save notices on a guest: not this one.
function M.isOwn(w)
    return widgetPath ~= nil and w ~= nil and pathOf(w) == widgetPath
end

local function add(key, name)
    if not ready or broken then return end
    if #queue >= MAX_QUEUED then return end
    queue[#queue + 1] = T(key, name)
end

-- lobby.lua: a player new in the session, and one gone from it.
function M.joined(name) add("ntc_joined", name) end
function M.left(name) add("ntc_left", name) end

-- Every tick. inWorld: settled in the world (main.lua); notes only then.
function M.tick(now, inWorld)
    ready = inWorld and true or false
    if broken then return end
    if current and (now - shownAt >= SHOW_SECONDS or not ready) then
        current = nil
        local ok, err = pcall(hide)
        if not ok then dlog("notis: dölja: %s", tostring(err)) end
    end
    if not ready then queue = {} return end
    if current or #queue == 0 then return end
    current = table.remove(queue, 1)
    shownAt = now
    local ok, res = pcall(show, current)
    if not ok or res == false then
        broken = true
        queue, current = {}, nil
        pcall(hide)
        log("notis: kan inte visas (%s), spelarnotiser av", ok and "ingen ruta att kopiera" or tostring(res))
    else
        dlog("notis: %s", current)
    end
end

function M.reset()
    queue, current, ready = {}, nil, false
    pcall(hide)
end

return M
