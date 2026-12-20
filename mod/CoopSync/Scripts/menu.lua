-- Multiplayer entry in the game's main menu. The menu's own buttons live in
-- BP_VoyageMainMenu_C.ButtonRoot; this adds a "Multiplayer" button there. It
-- opens the Multiplayer window (mpwindow.lua, mode "title"; user 2026-12-09:
-- it took the place of this menu's pages of buttons). While a join runs, or
-- the host's mods are asked about, the menu's own panel shows that instead
-- (same button class as the game's, so it looks like the game's menu).
-- No widget references are kept between ticks: buttons are recognised by
-- address and the menu is looked up again each time.
local M = {}
local T = require("text")
local net = require("net")
local latency = require("latency")
local modsync = require("modsync")
local hostupdate = require("hostupdate")
local UEHelpers = require("UEHelpers")
local log = require("log")

local BTN_CLASS = "/Game/UI/Focusable/BP_FocusableButton.BP_FocusableButton_C"
local WBL = "/Script/UMG.Default__WidgetBlueprintLibrary"
local RF_CLASS_DEFAULT = 0x10
local VISIBLE, COLLAPSED = 0, 1

local lobby, localPC, friends
local page = "main"
-- The window was open at the last tick; it failed to open on this visit to
-- the "mp" page (not tried again until the page changes).
local windowFailed = false
-- The window was closed to host or join: not opened again while that runs
-- (a session left a moment ago still has its role: no wait then, user
-- 2026-12-09).
local windowStarted = false
local ours = {}          -- address -> action (false for the status line)
local origVis = {}       -- address of a game button -> its visibility
local renderedFor, renderedSig = nil, nil
-- Rows whose text changes without the page changing (a player's round trip):
-- list index -> button address, and address -> the text it shows.
local liveAt, liveText = {}, {}
local clicked = {}
local hooked = false
local mouseWas = false
local hoverWas = nil
local pressedWas = {}    -- address -> SubBtn was pressed last tick
local lastClickAt = {}   -- address -> os.clock() of its last click, so two click paths don't fire twice
-- Slate marks a widget hovered only when the mouse moves, so a button drawn under a still cursor
-- (Play where the world name was) ignored the first click. Our entries are equal height until a
-- text box, so the same list position is the same place on screen; the cached geometry reads
-- back as zeros through UE4SS (testbank/motor/menygeometri.lua).
-- What is only to be read stands in a panel of its own, as plain text; only what
-- can be pressed is a button. Every line was drawn as one of the game's buttons:
-- of the six on the update page four did nothing (user 2026-12-19).
local notes = {}         -- panel's address -> { first list position, number of lines }
local noteCount = 0      -- names of the panels' parts: one used twice replaces the object that has it
local noteFailed = false
local NOTE = { WIDTH = 620, SIZE = 17, HEAD = 20, GAP = 14,
    BACK = { R = 0.004, G = 0.004, B = 0.004, A = 0.92 },
    TEXT = { R = 0.85, G = 0.85, B = 0.85, A = 1 }, WARN = { R = 1, G = 0.42, B = 0.05, A = 1 } }
local placeAddr = {}     -- list position -> our button's address (only above any text box)
local addrPlace = {}     -- our button's address -> list position
local stillPlace, stillAt = nil, nil   -- position hovered at the redraw, and the cursor then
local WLL = "/Script/UMG.Default__WidgetLayoutLibrary"

local function mousePos()
    local ok, p = pcall(function()
        local v = StaticFindObject(WLL):GetMousePositionOnPlatform()
        return { X = v.X, Y = v.Y }
    end)
    return ok and p or nil
end

-- When the title menu was last seen by tick(). The click paths (the hooks and
-- coopnet's mouse line) also run inside a world, where tick() does not: a
-- click there on whatever was hovered last (Cancel, Play, Delete) was queued
-- and ran by itself on the next visit to the title screen. A host loading
-- another world now takes up to seven guests along, so such a click is dropped.
local menuSeenAt = -100
local MENU_STALE = 2

local function addClick(a, how)
    local t = os.clock()
    if t - menuSeenAt > MENU_STALE then return end
    if lastClickAt[a] and t - lastClickAt[a] < 0.6 then log.debug("menu click via %s (already taken)", how) return end
    lastClickAt[a] = t
    clicked[#clicked + 1] = a
    log.debug("menu click via %s", how)
end
local lastCheck = 0

local function children(panel)
    local out = {}
    local ok, arr = pcall(function() return panel:GetAllChildren() end)
    if not ok or not arr then return out end
    for _, c in ipairs(arr) do
        local okW, w = pcall(function() return c:get() end)
        w = okW and w or c
        if w and w:IsValid() then out[#out + 1] = w end
    end
    return out
end

-- The game's own buttons (Continue, New Game...) share one panel; ButtonRoot
-- is the row of social links at the bottom.
local function buttonPanel(menu)
    local ok, p = pcall(function() return menu.NewBtn:GetParent() end)
    if ok and p and p:IsValid() then return p end
    return menu.ButtonRoot
end

-- The search walks every object, each tick on the title screen: once found
-- the menu is looked up by its path (as pausemenu.lua does), and searched for
-- again only when that one is gone or no longer shown.
local menuPath
local function findMenu()
    if menuPath then
        local okC, m = pcall(function()
            local c = StaticFindObject(menuPath)
            return c and c:IsValid() and c:IsInViewport() and c or nil
        end)
        if okC and m then return m end
        menuPath = nil
    end
    local ok, found = pcall(FindObjects, 0, "BP_VoyageMainMenu_C", "", 0, RF_CLASS_DEFAULT, true)
    for _, m in ipairs((ok and found) or {}) do
        local okV, inView = pcall(function() return m:IsValid() and m:IsInViewport() end)
        if okV and inView then
            pcall(function() menuPath = m:GetFullName():match("%S+%s+(%S+)") end)
            return m
        end
    end
end

local function go(p) return function() page = p friends.message = nil end end

-- One row of the list of players in the session (lobby's roster), with the
-- player's round trip to the host once the host's table has it (latency.lua).
-- The second value is the row without the round trip: the page's signature
-- is built from it, since the value moves with nearly every table (every
-- 2 s) and a redraw creates every button again (drops hover, focus and a
-- click on Cancel queued by the old button's address).
local function playerRow(slot)
    local name = lobby.nameOf(slot)
    if not name or name == "" then name = T("player_n", slot) end
    if slot == net.me then
        local row = T("player_you", name)
        return latency.label(row, slot), row
    end
    if slot == net.HOST then
        local row = T("player_host", name)
        return row, row
    end
    return latency.label(name, slot), name
end

-- After a mod install the game has to start again: UE4SS loads the mods
-- while the game starts.
local function restartGame()
    log("mods: restarting the game")
    UEHelpers.GetKismetSystemLibrary():QuitGame(localPC(), localPC(), 0, false)
end

-- coopnet found a newer release on GitHub (update|0|available|x.y.z). The
-- download is verified there; quitting lets coopnet run the installer, which
-- starts the game again through Steam.
local upd = { version = nil, pct = nil, ready = false, failed = false }

-- The Multiplayer window's Join page shows it and starts these.
function M.updateState() return upd end
function M.getUpdate()
    if not upd.version or upd.pct or upd.ready then return end
    upd.pct, upd.failed = 0, false
    net.send("update", "get")
end
function M.installUpdate()
    if not upd.ready then return end
    log("update: exiting for installation of %s", upd.version)
    -- net.lua buffers its lines: out before the game goes.
    pcall(net.flush)
    UEHelpers.GetKismetSystemLibrary():QuitGame(localPC(), localPC(), 0, false)
end
M.restartGame = function() restartGame() end
-- The host's mods asked about (modsync), on the menu's own page.
function M.showMods() page = "modsync" end

-- An invite that came while in a world (friends.lua keeps it two minutes):
-- "Join <name>" on the title screen until it runs out. Only a click joins;
-- the button goes with the next redraw once friends.invite() says it is over
-- (the label is part of the page signature).
local function inviteEntry(add)
    local inv = friends.invite()
    if not inv then return end
    local name = friends.inviteName(inv)
    add(name and T("join_name", name) or T("join_invite"), function()
        if friends.joinInvite() then page = "mp" end
    end)
end


-- The warnings among the lines of a question, shown in a colour of their own.
local function isWarning(text) return text == T("mods_warn1") or text == T("mods_warn2") end

local function entries()
    local e = {}
    local function add(text, fn, sig) e[#e + 1] = { text = text, fn = fn, sig = sig } end
    -- The mods of the host are a question, so it is answerable while the join
    -- still runs: that is exactly when the host asks.
    if page == "modsync" and hostupdate.active() then
        -- The host's CoopSync (hostupdate.lua): the same page, asked before
        -- anything else can be. Its first line counts up while the package
        -- comes: a fixed sig, or the redraw would take Cancel from under a click.
        for i, line in ipairs(hostupdate.lines()) do add(line, false, "upd" .. i .. hostupdate.state()) end
        if hostupdate.pending() then
            add(T("mods_install"), hostupdate.accept)
            add(T("mods_decline"), function() hostupdate.decline() page = "mp" end)
        elseif hostupdate.state() ~= "restart" then
            add(T("cancel"), function() lobby.cancelJoin() page = "mp" end)
        end
        return e
    end
    if page == "modsync" and not (modsync.pending() or modsync.busy() or modsync.toRestart()) then page = "mp" end
    if page == "modsync" then
        for _, line in ipairs(modsync.lines()) do add(line, false) end
        if modsync.pending() then
            add(T("mods_install"), function() modsync.accept() page = "mp" end)
            add(T("mods_decline"), function()
                modsync.decline()
                if lobby.canCancel() then lobby.cancelJoin() end
                page = "mp"
            end)
        elseif modsync.toRestart() then
            add(T("mods_restart"), restartGame)
        end
        add(T("back"), go("mp"))
        return e
    end
    -- Joining waits until the host answers (a join the player started gives
    -- up after 30 s and says so, lobby's join_timeout; a rejoin after a lost
    -- host or following it out of a world waits however long); only a way
    -- out is offered meanwhile.
    if lobby.isConnecting() then
        -- A Steam invite or "Join game" starts on the title menu's main page,
        -- which has no status line: on the multiplayer page instead, the
        -- join's end (join_timeout, full, ip_unknown) is said there.
        if page == "main" then page = "mp" end
        add(lobby.statusText() ~= "" and lobby.statusText() or T("joining"), false)
        if modsync.pending() or modsync.busy() then
            add(modsync.summary(), modsync.pending() and function() page = "modsync" end or false)
        end
        if modsync.toRestart() then add(T("mods_restart"), restartGame) end
        if lobby.canCancel() then add(T("cancel"), function() lobby.cancelJoin() page = "mp" end) end
        -- Who is in the session being joined, once the host's roster has come
        -- (it names this game too). Below Cancel, so that stays in its place.
        if net.me and lobby.players[net.me] then
            add(T("players", lobby.playerCount(), net.max or lobby.MAX_PLAYERS), false)
            for slot = 1, lobby.MAX_PLAYERS do
                if lobby.players[slot] then
                    local text, sig = playerRow(slot)
                    add(text, false, sig)
                end
            end
        end
        return e
    end
    if page == "main" then
        add(T("multiplayer"), function() page = "mp" lobby.refresh() end)
        inviteEntry(add)
        return e
    end
    -- "mp": the Multiplayer window is open over the hidden menu (tick opens
    -- it). Only when it could not be built: the invite, the status line, the
    -- way back. Otherwise nothing, also while it is closed for a moment.
    if not windowFailed then return e end
    inviteEntry(add)
    local status = lobby.statusText()
    if friends.message then status = friends.message end
    if status ~= "" then add(status, false) end
    if lobby.modWarning then add(T("mods_differ", lobby.modWarning), false) end
    add(T("back"), go("main"))
    return e
end

-- What redraws the page when it changes. An entry's sig stands in for its
-- text where the text changes on its own (a round trip); tick writes those
-- labels in place instead.
local function signature(list)
    local t = { page }
    for _, x in ipairs(list) do t[#t + 1] = x.sig or x.text end
    return table.concat(t, "\n")
end

-- Created buttons start with class defaults; the menu's buttons were set up in
-- the designer. The widget applies these settings when its Slate widget is
-- built (PreConstruct), so they are copied before the button is added.
local LOOK = {
    "bShowBackground", "bOverrideAlignment", "MainTextHorizontalAlingment", "MainTextVerticalAlingment",
    "RootPanelHorizontalAlingment", "RootPanelVerticalAlingment",
    "bOverrideHeaderSizeRule", "bOverrideHeaderSizeRuleFill", "bOverrideHeaderSize", "HeaderSizeBoxMinWidth",
    "HeaderSizeBoxHorizontalAlingment", "bOverrideValueSizeRule", "bOverrideValueSizeRuleFill",
    "bOverrideValueSize", "ValueSizeBoxMinWidth", "ValueSizeBoxHorizontalAlingment",
    "bOverrideRootSize", "WidthOverride", "HeightOverride", "MinDesiredWidth", "MinDesiredHeight",
    "MaxDesiredWidth", "MaxDesiredHeight", "MinAspectRatio", "MaxAspectRatio",
    "bOverrideMainFont", "MainFontOverrideSize", "bOverrideMainFontPadding", "MainFontOverridePadding",
    "bOverrideMainFontTransformPolicy", "MainFontTextTransformPolicy",
    "bCanFocus", "bCanHover", "bFocusOnHover", "bCanSelect", "bFocusOnSelect", "bFocusOnActivation",
    "FocusableSoundData", "ActivateAnimData", "FocusAnimData", "HoverAnimData", "SelectAnimData",
    "LeftMouseActivation", "PrimaryActionActivation",
}

-- ETextTransformPolicy::None (ToLower 1, ToUpper 2).
local TRANSFORM_NONE = 0

local function copyLook(from, to)
    for _, k in ipairs(LOOK) do
        local ok, err = pcall(function() to[k] = from[k] end)
        if not ok then log.warn("menu: cannot copy %s: %s", k, tostring(err)) end
    end
end

M.copyLook = function(from, to) copyLook(from, to) end

local function slotOf(w)
    local s = w.Slot
    return { Padding = s.Padding, H = s.HorizontalAlignment, V = s.VerticalAlignment, Size = s.Size }
end

local function applySlot(slot, src)
    if not (slot and slot:IsValid() and src) then return end
    pcall(function() slot:SetPadding(src.Padding) end)
    pcall(function() slot:SetHorizontalAlignment(src.H) end)
    pcall(function() slot:SetVerticalAlignment(src.V) end)
    pcall(function() slot:SetSize(src.Size) end)
end

-- The rows of list from i on that are only read, as one panel.
local function notePanel(menu, list, first, last)
    local tree = menu.WidgetTree
    local function new(class)
        noteCount = noteCount + 1
        local w = StaticConstructObject(StaticFindObject("/Script/UMG." .. class), tree, FName("CoopNote" .. noteCount))
        if not (w and w:IsValid()) then error("no " .. class) end
        return w
    end
    local back, size, col = new("Border"), new("SizeBox"), new("VerticalBox")
    back:SetBrushColor(NOTE.BACK)
    back:SetPadding({ Left = 24, Top = 18, Right = 24, Bottom = 18 })
    size:SetWidthOverride(NOTE.WIDTH)
    size:AddChild(col)
    back:AddChild(size)
    local warned
    for i = first, last do
        local text = list[i].text
        local warn = isWarning(text)
        local tb = new("TextBlock")
        pcall(function() tb:SetFont(menu.NewBtn.MainTB.Font) end)
        tb:SetFontSize(i == first and NOTE.HEAD or NOTE.SIZE)
        tb:SetColorAndOpacity({ SpecifiedColor = warn and NOTE.WARN or NOTE.TEXT, ColorUseRule = 0 })
        tb:SetAutoWrapText(true)
        tb:SetText(FText(text))
        -- The first line apart from the rest, and the warnings as one block.
        local gap = (i == first + 1 or warn ~= warned) and i > first and NOTE.GAP or (i > first and 4 or 0)
        col:AddChildToVerticalBox(tb):SetPadding({ Left = 0, Top = gap, Right = 0, Bottom = 0 })
        warned = warn
    end
    return back
end

local function noteLines(back)
    local size = children(back)[1]
    local col = size and children(size)[1]
    return col and children(col) or {}
end

-- UMG has no insert, so the game's buttons from Options down are taken out
-- and put back after ours, which puts ours just above Options.
local function render(menu, list)
    stillPlace = hoverWas and addrPlace[hoverWas]
    stillAt = stillPlace and mousePos()
    placeAddr, addrPlace = {}, {}
    liveAt, liveText, notes = {}, {}, {}
    local root = buttonPanel(menu)
    for _, w in ipairs(children(root)) do
        local a = w:GetAddress()
        if ours[a] ~= nil then
            w:RemoveFromParent()
        else
            if origVis[a] == nil then origVis[a] = w:GetVisibility() end
            w:SetVisibility((page == "main" and not lobby.isConnecting()) and origVis[a] or COLLAPSED)
        end
    end
    ours = {}
    local tail = {}
    local okO, options = pcall(function() return menu.OptionsBtn end)
    local optAddr = okO and options and options:IsValid() and options:GetAddress()
    local moving = false
    for _, w in ipairs(children(root)) do
        if w:GetAddress() == optAddr then moving = true end
        if moving then tail[#tail + 1] = { w = w, slot = slotOf(w) } end
    end
    for _, t in ipairs(tail) do root:RemoveChild(t.w) end
    local look = slotOf(menu.NewBtn)
    local cls = StaticFindObject(BTN_CLASS)
    local wbl = StaticFindObject(WBL)
    local shown = 0         -- the last position a panel shows
    for i, x in ipairs(list) do
        if not x.fn and i > shown and not noteFailed then
            local last = i
            while list[last + 1] and not list[last + 1].fn do last = last + 1 end
            local ok, panel = pcall(notePanel, menu, list, i, last)
            if ok then
                applySlot(root:AddChild(panel), look)
                local a = panel:GetAddress()
                ours[a], notes[a], shown = false, { i, last }, last
                for k = i, last do
                    if list[k].sig then liveAt[k], liveText[a .. ":" .. k] = a .. ":" .. k, list[k].text end
                end
            else
                -- As buttons then, as before: the question must be readable.
                noteFailed = true
                log.error("menu: text panel: %s", tostring(panel))
            end
        end
        local btn = i > shown and wbl:Create(menu, cls, localPC())
        if btn and btn:IsValid() then
            copyLook(menu.NewBtn, btn)
            -- The title menu writes its buttons in capitals, the pause menu
            -- does not; the mod's own pages follow the pause menu, so they
            -- read the same in and out of the world (and long rows stay
            -- narrower). The entry on the main page keeps the look of the
            -- game's buttons around it.
            if page ~= "main" then
                pcall(function()
                    btn.bOverrideMainFontTransformPolicy = true
                    btn.MainFontTextTransformPolicy = TRANSFORM_NONE
                end)
            end
            applySlot(root:AddChild(btn), look)
            btn:SetText(FText(x.text), 0)
            btn:SetVisibility(VISIBLE)
            local a = btn:GetAddress()
            ours[a] = x.fn or false
            placeAddr[i], addrPlace[a] = a, i
            if x.sig then liveAt[i], liveText[a] = a, x.text end
        end
    end
    for _, t in ipairs(tail) do applySlot(root:AddChild(t.w), t.slot) end
end

-- Same page: only rows whose text moves on its own (liveAt) may differ.
-- Reflection only when one did (about every 2 s while a guest joins), then a
-- SetText on just those buttons, as pausemenu's pollHover does.
local function updateLive(menu, list)
    local stale = false
    for i, a in pairs(liveAt) do
        if list[i] and list[i].text ~= liveText[a] then stale = true break end
    end
    if not stale then return end
    local want = {}
    for i, a in pairs(liveAt) do
        if list[i] then want[a] = list[i].text end
    end
    local ok, err = pcall(function()
        for _, w in ipairs(children(buttonPanel(menu))) do
            local a = w:GetAddress()
            local note = notes[a]
            if note then
                local lines = noteLines(w)
                for k = note[1], note[2] do
                    local id = a .. ":" .. k
                    local tb = lines[k - note[1] + 1]
                    if tb and want[id] and want[id] ~= liveText[id] then
                        tb:SetText(FText(want[id]))
                        liveText[id] = want[id]
                    end
                end
            end
            local text = want[a]
            if text and text ~= liveText[a] then
                w:SetText(FText(text), 0)
                liveText[a] = text
            end
        end
    end)
    if not ok then log.error("menu draw error: %s", tostring(err)) end
end

local function onActivated(widget)
    local ok, a = pcall(function()
        local w = widget:get()
        return w and w:IsValid() and w:GetAddress()
    end)
    if ok and a and ours[a] ~= nil then addClick(a, "event") end
end

local function hook()
    if hooked then return end
    hooked = true
    local okL, l = pcall(function()
        return StaticFindObject("/Script/Engine.Default__KismetInternationalizationLibrary"):GetCurrentLanguage():ToString()
    end)
    log("game language: %s", okL and l or ("unknown: " .. tostring(l)))
    local paths = {
        "/Script/Voyage.VoyageBaseMenuUserWidget:OnMenuButtonActivation",
        "/Script/Voyage.VoyageFocusableButtonWidget:Click",
        -- Bound to the inner button's OnClicked: fires on the click event itself. Under ProtoInput (split
        -- screen) press and release can land in the same frame, so polling the button state misses them.
        "/Script/Voyage.VoyageFocusableButtonWidget:SubBtnClicked",
    }
    for _, path in ipairs(paths) do
        local ok, err = pcall(RegisterHook, path,
            function(ctx, widget) if widget then pcall(onActivated, widget) else pcall(onActivated, ctx) end end,
            function(ctx, widget) if widget then pcall(onActivated, widget) else pcall(onActivated, ctx) end end)
        if ok then log.debug("menu hook %s: %s", path, "ok") else log.error("menu hook %s: %s", path, tostring(err)) end
    end
end

-- Fallback when the game never reports a click on an added button: a left
-- mouse press while one of ours is hovered.
local function pollMouse(menu)
    local pc = localPC()
    local okD, down = pcall(function() return pc:IsInputKeyDown({ KeyName = FName("LeftMouseButton") }) end)
    down = okD and down
    local hovered
    for _, w in ipairs(children(buttonPanel(menu))) do
        local a = w:GetAddress()
        if ours[a] ~= nil and w:IsHovered() then hovered = a end
        -- The button's own pressed state is read inside the game, so it also works when the mouse
        -- reaches the game through ProtoInput (split screen), where coopnet sees no Windows click.
        if ours[a] then
            local okP, pressed = pcall(function()
                local b = w.SubBtn
                return b and b:IsValid() and b:IsPressed()
            end)
            pressed = okP and pressed or false
            if pressed and not pressedWas[a] then addClick(a, "knapp") end
            pressedWas[a] = pressed
        end
    end
    if stillPlace then
        local p = mousePos()
        if hovered or not (p and stillAt and math.abs(p.X - stillAt.X) < 1 and math.abs(p.Y - stillAt.Y) < 1) then
            stillPlace = nil
        else
            hovered = placeAddr[stillPlace]
        end
    end
    if hovered ~= hoverWas then
        log.debug("menu: hover %s, mouse %s", tostring(hovered), tostring(down))
        hoverWas = hovered
    end
    if down ~= mouseWas then log.debug("menu: mouse button %s", tostring(down)) end
    if down and not mouseWas then
        for _, w in ipairs(children(buttonPanel(menu))) do
            local a = w:GetAddress()
            if ours[a] and w:IsHovered() then addClick(a, "mouse") end
        end
    end
    mouseWas = down
end

-- coopnet reports the left mouse button straight from Windows.
function M.handle(msg)
    -- Both kinds are the own coopnet's lines. net.lua drops them when they come
    -- from another player; with seven others able to send, checked here too.
    if msg.from then return false end
    if msg[1] == "update" then
        local what = msg[3]
        -- Download progress comes many times a minute; the rest is rare.
        if what == "progress" then
            log.debug("update: %s %s", tostring(what), tostring(msg[4]))
        else
            log("update: %s %s", tostring(what), tostring(msg[4]))
        end
        if what == "available" then upd.version = msg[4]
        elseif what == "progress" then upd.pct = tonumber(msg[4]) or upd.pct
        elseif what == "ready" then upd.ready, upd.pct = true, nil
        elseif what == "error" and upd.version then upd.failed, upd.pct = true, nil
        end
        return true
    end
    if msg[1] ~= "mouse" then return false end
    -- Clicks only: every press and release over a hovered button filled reports mid-game.
    -- And only while the title menu is up: tick() does not run in a world, so
    -- hoverWas and renderedFor keep their last values there and every left
    -- click of a whole session wrote a line, in each of up to eight games.
    if msg[3] ~= "1" or os.clock() - menuSeenAt > MENU_STALE then return true end
    if msg[3] == "1" and (hoverWas or renderedFor) then log.debug("menu: mouse %s, hover %s", tostring(msg[3]), tostring(hoverWas)) end
    if msg[3] == "1" and hoverWas and ours[hoverWas] then addClick(hoverWas, "coopnet") end
    return true
end

-- For the offline tests (luatests/test_latency.py): the page's entries and
-- the signature that decides a redraw.
M.entries = function() return entries() end
M.signature = function(list) return signature(list) end
M.render = function(menu, list) return render(menu, list) end
M.updateLive = function(menu, list) return updateLive(menu, list) end

function M.init(lobbyModule, logFn, localPCFn, friendsModule)
    lobby, log, localPC, friends = lobbyModule, log.of(logFn), localPCFn, friendsModule
    -- The window closed: by the player (Close, Esc) back to the main page;
    -- to join, host or load the page stays, so a join that ends (timeout,
    -- full) opens it again, its status on the Join page. Drawn on the next
    -- tick, not after the next check (the fallback row showed for a moment
    -- before the main page, user 2026-12-09).
    require("mpwindow").onTitleClose = function(why)
        if why == "close" or why == "esc" then page = "main" end
        windowStarted = why == "start" or why == "host"
        renderedSig, lastCheck = nil, 0
    end
end

-- For the offline tests: the "mp" page as when the window cannot be built.
function M.noWindow() windowFailed = true end

local waitLogged = false

-- The window on the "mp" page, over the hidden menu. Not while a join runs
-- or a world of this game loads.
local function windowTick(menu)
    local mpwindow = require("mpwindow")
    if mpwindow.isOpen() then return end
    if page ~= "mp" then
        windowFailed, windowStarted = false, false
        return
    end
    if windowFailed or lobby.isConnecting() then return end
    -- A role on the title screen: a host start (windowStarted), or the world
    -- just left while multiplayer ends (a few seconds). main.lua resets the
    -- world's parts on each tick of that, the window with them: it opened
    -- and closed 15 times and never showed (user 2026-12-14). It opens once
    -- the role has ended; the "mp" page waits for it.
    if lobby.role() then
        if not windowStarted and not waitLogged then
            waitLogged = true
            log("Multiplayer window: waits until the world left has ended")
        end
        return
    end
    waitLogged = false
    mpwindow.open(menu, nil, "title")
    windowFailed = not mpwindow.isOpen()
end

-- Runs on the title screen only.
function M.tick()
    local menu = findMenu()
    friends.setActive(menu ~= nil and page == "mp")
    if not menu then
        renderedFor = nil
        clicked, hoverWas, pressedWas, stillPlace = {}, nil, {}, nil
        return
    end
    -- Back on the title screen after a world: nothing hovered or clicked before
    -- it counts (ours stays, so that render can take our old buttons out).
    if os.clock() - menuSeenAt > MENU_STALE then
        clicked, hoverWas, pressedWas, stillPlace = {}, nil, {}, nil
        -- Back from a world (or a host start): the main page, the menu shown
        -- (a host start hid it). The "mp" page waited for the host role to
        -- end and showed its fallback row meanwhile (user 2026-12-09).
        page = "main"
        if not require("mpwindow").isOpen() then pcall(function() menu:SetVisibility(VISIBLE) end) end
    end
    menuSeenAt = os.clock()
    hook()
    local q = clicked
    clicked = {}
    local seen = {}
    for _, a in ipairs(q) do
        if not seen[a] and ours[a] then
            seen[a] = true
            local ok, err = pcall(ours[a])
            if not ok then log.error("menu error: %s", tostring(err)) end
        end
    end
    pollMouse(menu)
    if os.clock() - lastCheck < 0.25 and #q == 0 then return end
    lastCheck = os.clock()
    local list = entries()
    local sig = signature(list)
    local addr = menu:GetAddress()
    if addr ~= renderedFor or sig ~= renderedSig then
        local ok, err = pcall(render, menu, list)
        if not ok then log.error("menu draw error: %s", tostring(err)) end
        renderedFor, renderedSig = addr, sig
    else
        updateLive(menu, list)
    end
    windowTick(menu)
end

return M
