-- The in-game (Esc) menu in multiplayer. The game's Save opens its slot list,
-- which writes singleplayer slots, and Load from file loads a singleplayer
-- world; both are hidden. In their place one row, Multiplayer…, opens the
-- Multiplayer window (mpwindow.lua) over the menu, which is hidden meanwhile:
-- players, saving and loading (host), the settings, a stuck boat and the bug
-- report are pages there (user 2026-12-09; before, each was a page of rows in
-- this menu).
-- When the worlds have drifted apart (drift.lua, with its hints on) a row
-- above it says so; clicking it opens the window's Help page with the report.
-- The pause menu is the only place the mod shows text in a world (see
-- overview.lua), so the hint is there and nowhere else.
-- A Steam invite that came while in the world (friends.lua keeps it for the
-- title screen) gets a row on top, the in-game notice for it: who, and how long
-- it is still good. The row does nothing when clicked; joining is only done
-- from the title screen's "Join <name>", never by itself.
-- The game's Options dialog opened from this menu covered it only partly in a
-- multiplayer world (user 2026-12-09): the menu is hidden while it is open.
local M = {}
local T = require("text")
local notice = require("notice")
local drift = require("drift")
local mpwindow = require("mpwindow")
local friends = require("friends")
local log = require("log")

local BTN_CLASS = "/Game/UI/Focusable/BP_FocusableButton.BP_FocusableButton_C"
local WBL = "/Script/UMG.Default__WidgetBlueprintLibrary"
local RF_CLASS_DEFAULT = 0x10
local VISIBLE, COLLAPSED = 0, 1

local UEHelpers = require("UEHelpers")
local localPC, lobby
local doneFor            -- address of the menu we changed
local ours = {}          -- address -> action
local hoverWas, pending
-- When tick() last saw the menu open, and when the pending click was made.
-- The mouse line comes also on the title screen and during a load: a click
-- kept from there (the row hovered last) must not act in the next world.
-- Nothing older than STALE seconds counts.
local seenAt, pendingAt = -100, -100
local STALE = 3
local shown = {}         -- address -> the label a button of ours shows
local made = {}          -- address -> true for every button the mod put in the panel
-- The drifting domains the drift row was made for, kept for its label once
-- the drift is over while the menu stays open.
local driftText

-- The menu sits inside the game's overlay widget, so it is never "in the
-- viewport" itself; an open menu is the one that has a parent.
local function isOpen(m)
    if not (m:IsValid() and m:IsVisible()) then return false end
    if m:IsInViewport() then return true end
    local p = m:GetParent()
    return p ~= nil and p:IsValid()
end

-- Searching every object for the menu each tick cost 0.3-0.6 ms (2026-11-21).
-- The widget stays when closed, so once found its path is checked instead,
-- and a new search is made at most every MENU_SEARCH_GAP seconds.
local menuPath, lastMenuSearch = nil, -100
local MENU_SEARCH_GAP = 0.25

local function findMenu()
    if menuPath then
        local m = StaticFindObject(menuPath)
        if m and m:IsValid() then
            local okO, open = pcall(isOpen, m)
            if okO and open then return m end
        else
            menuPath = nil
        end
    end
    if os.clock() - lastMenuSearch < MENU_SEARCH_GAP then return nil end
    lastMenuSearch = os.clock()
    local ok, found = pcall(FindObjects, 0, "BP_VoyageInGameMenu_C", "", 0, RF_CLASS_DEFAULT, true)
    if ok and found and #found > 0 and not M.reported then
        M.reported = true
        if log.debugOn then
            for _, m in ipairs(found) do
                pcall(function()
                    local p = m:GetParent()
                    log.debug("pause menu found: %s visible %s in view %s parent %s", m:GetFullName(), tostring(m:IsVisible()),
                        tostring(m:IsInViewport()), (p and p:IsValid()) and p:GetFullName() or "-")
                end)
            end
        end
    end
    for _, m in ipairs((ok and found) or {}) do
        local okV, v = pcall(isOpen, m)
        if okV and v then
            menuPath = m:GetFullName():match("%S+%s+(%S+)")
            return m
        end
    end
end

local function children(panel)
    local out = {}
    local ok, arr = pcall(function() return panel:GetAllChildren() end)
    for _, c in ipairs((ok and arr) or {}) do
        local okW, w = pcall(function() return c:get() end)
        w = okW and w or c
        if w and w:IsValid() then out[#out + 1] = w end
    end
    return out
end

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

-- The invite row counts down (m:ss): one SetText a second at most, as
-- pollHover writes every label once a second anyway.
local function inviteLabel()
    local left = friends.inviteLeft()
    if left <= 0 then return T("invite_over") end
    return T("invite_held", friends.inviteName() or T("invite_someone"), left // 60, left % 60)
end

local function labelOf(action)
    if action == "invite" then return inviteLabel() end
    if action == "mp" then return T("mp_open") end
    if action == "drift" then
        driftText = drift.hint() or driftText or ""
        return T("drift_hint", driftText)
    end
    return action
end

-- Buttons the mod made earlier are taken out first, so a menu the game opens
-- again never gets them twice.
local function removeMade(panel)
    for _, w in ipairs(children(panel)) do
        if made[w:GetAddress()] then panel:RemoveChild(w) end
    end
    made, ours, shown = {}, {}, {}
end

local function addButton(menu, panel, action, slot)
    local btn = StaticFindObject(WBL):Create(menu, StaticFindObject(BTN_CLASS), localPC())
    if not (btn and btn:IsValid()) then return end
    require("menu").copyLook(menu.SaveBtn, btn)
    applySlot(panel:AddChild(btn), slot)
    local label = labelOf(action)
    btn:SetText(FText(label), 0)
    btn:SetVisibility(VISIBLE)
    made[btn:GetAddress()] = true
    ours[btn:GetAddress()] = action
    shown[btn:GetAddress()] = label
end

-- Our rows take the place of Save: the buttons from Save down are taken out
-- and put back after them (UMG has no insert).
local function change(menu)
    local save = menu.SaveBtn
    local panel = save:GetParent()
    removeMade(panel)
    save:SetVisibility(COLLAPSED)
    pcall(function() menu.LoadFromFileBtn:SetVisibility(COLLAPSED) end)
    local actions = { "mp" }
    -- Checked when the menu opens: a drift is no news that must appear while
    -- the menu is up.
    local okD, hint = pcall(drift.hint)
    if okD and hint then
        driftText = hint
        table.insert(actions, 1, "drift")
    end
    -- Checked when the menu opens, like the drift row.
    local okI, inv = pcall(friends.invite)
    if okI and inv then table.insert(actions, 1, "invite") end
    local tail, moving = {}, false
    for _, w in ipairs(children(panel)) do
        if w:GetAddress() == save:GetAddress() then moving = true end
        if moving then tail[#tail + 1] = { w = w, slot = slotOf(w) } end
    end
    for _, t in ipairs(tail) do panel:RemoveChild(t.w) end
    for _, action in ipairs(actions) do addButton(menu, panel, action, slotOf(menu.ContinueBtn)) end
    for _, t in ipairs(tail) do applySlot(panel:AddChild(t.w), t.slot) end
end

local lastAllLabels = 0
local function pollHover(menu)
    local hovered
    -- Once a second every label is written anyway: the game may put a
    -- button's own text back when the menu reopens without tick() having
    -- seen it closed, and nothing here would notice.
    local all = os.clock() - lastAllLabels > 1
    if all then lastAllLabels = os.clock() end
    for _, w in ipairs(children(menu.SaveBtn:GetParent())) do
        local a = w:GetAddress()
        if ours[a] then
            if w:IsHovered() then hovered = a end
            local label = labelOf(ours[a])
            if (all or shown[a] ~= label) and pcall(function() w:SetText(FText(label), 0) end) then shown[a] = label end
        end
    end
    hoverWas = hovered
end

-- coopnet's own line (the left mouse button, straight from Windows); net.lua
-- drops one that another player sent, and it is checked here too.
function M.mouse(msg)
    if msg.from or msg[3] ~= "1" or not doneFor or mpwindow.isOpen() then return end
    if os.clock() - seenAt > STALE then return end
    -- What is hovered is asked now: tick() may have looked a moment ago.
    -- This runs on the game thread.
    local okM, menu = pcall(findMenu)
    if not (okM and menu) then return end
    if not pcall(pollHover, menu) then return end
    log.debug("pause menu: click, over %s", hoverWas and tostring(ours[hoverWas]) or "-")
    if hoverWas and ours[hoverWas] then pending, pendingAt = ours[hoverWas], os.clock() end
end

-- Leaving the world or the session: nothing hovered or clicked carries over
-- (what tick() does when the menu is closed; made stays, it is needed to put
-- a menu that is still there back in order).
function M.reset()
    doneFor, ours, hoverWas, pending = nil, {}, nil, nil
    seenAt = -100
    mpwindow.reset()
    M.optionsGone()
end

-- For the offline tests (luatests/test_invite.py): a row's label.
M.labelOf = function(action) return labelOf(action) end
function M.press(action) pending, pendingAt = action, os.clock() end

function M.init(logFn, localPCFn, lobbyModule)
    log, localPC, lobby = log.of(logFn), localPCFn, lobbyModule
end

-- The guest saves its local copy every few minutes only to keep the game's
-- autosave off the singleplayer slots; the game's save notices are hidden there.
local SAVE_NOTICES = { "BP_SaveGameIndicator_C", "BP_AutoSaveGameIndicator_C", "BP_CloudSaveGameNotificationWidget_C" }
local lastNoticeCheck = 0
-- The host's periodic save is silent (hostset "autosave"): for a while after
-- it (lobby.quietUntil) the notices are collapsed, then given back what they
-- had, so the host's own Save in the menu still shows its notice.
local quietHidden = {}      -- widget path -> visibility before
local function quietHost()
    if os.time() < (lobby.quietUntil or 0) then
        if os.clock() - lastNoticeCheck < 0.1 then return end
        lastNoticeCheck = os.clock()
        for _, cls in ipairs(SAVE_NOTICES) do
            local ok, found = pcall(FindObjects, 0, cls, "", 0, RF_CLASS_DEFAULT, true)
            for _, w in ipairs((ok and found) or {}) do
                pcall(function()
                    if not w:IsValid() or notice.isOwn(w) then return end
                    local v = w:GetVisibility()
                    if v == COLLAPSED then return end
                    local path = w:GetFullName():match("%S+%s+(%S+)")
                    if path and quietHidden[path] == nil then quietHidden[path] = v end
                    w:SetVisibility(COLLAPSED)
                end)
            end
        end
    elseif next(quietHidden) then
        for path, v in pairs(quietHidden) do
            pcall(function()
                local w = StaticFindObject(path)
                if w and w:IsValid() and w:GetVisibility() == COLLAPSED then w:SetVisibility(v) end
            end)
        end
        quietHidden = {}
    end
end

local function hideSaveNotices()
    if lobby.role() == "host" then return quietHost() end
    if lobby.role() ~= "guest" then return end
    -- Closely right after the mod's own save, otherwise now and then: three
    -- searches of every object four times a second cost 0.3 ms a tick.
    local gap = os.time() - lobby.lastSaveAt() < 20 and 0.25 or 2
    if os.clock() - lastNoticeCheck < gap then return end
    lastNoticeCheck = os.clock()
    for _, cls in ipairs(SAVE_NOTICES) do
        local ok, found = pcall(FindObjects, 0, cls, "", 0, RF_CLASS_DEFAULT, true)
        for _, w in ipairs((ok and found) or {}) do
            pcall(function()
                -- The mod's own player notice is a copy of the save notice (notice.lua).
                if w:IsValid() and not notice.isOwn(w) and w:GetVisibility() ~= COLLAPSED then w:SetVisibility(COLLAPSED) end
            end)
        end
    end
end

-- The game's own word that a save began or ended, heard through the DLL
-- (native.onCall): VoyageSaveIndicatorWidget's OnSaveGameBegin and
-- OnSaveGameCompleted, the two functions the game's save notice is told with
-- (both in the installed game's class list, 2026-12-18). The widget handed
-- out is the notice itself: where the searches above would collapse it at
-- their next pass, it is collapsed now, before it has been drawn for up to
-- a quarter of a second. Their binding is in the game's C++ and nothing
-- shows that it goes through a call the DLL hears, so the searches stay and
-- every call heard is logged with the notice's class: from that it is
-- decided whether they can go.
local SV = {
    PATH = "/Script/Voyage.VoyageSaveIndicatorWidget:",
    FNS = { "OnSaveGameBegin", "OnSaveGameCompleted" },
    HOOK_EVERY = 10,
    tryAt = -100, done = false, heard = {},
}
M.SV = SV

function SV.on(name)
    return function(w)
        SV.heard[name] = (SV.heard[name] or 0) + 1
        local v = w:GetVisibility()
        local role = lobby.role()
        local quiet = role == "host" and os.time() < (lobby.quietUntil or 0)
        local hide = (role == "guest" or quiet) and v ~= COLLAPSED and not notice.isOwn(w)
        log.debug("save notice: %s heard on %s, shown %s%s", name, w:GetClass():GetFName():ToString(), tostring(v),
            hide and ", collapsed" or "")
        if not hide then return end
        if quiet then
            -- Given back what it had when the quiet time is over (quietHost).
            local path = w:GetFullName():match("%S+%s+(%S+)")
            if path and quietHidden[path] == nil then quietHidden[path] = v end
        end
        w:SetVisibility(COLLAPSED)
    end
end

-- The functions are the game's own code, there from the start: hooked at the
-- first try with the DLL's hooks on, once for the whole game run.
function SV.hook()
    if SV.done or os.clock() - SV.tryAt < SV.HOOK_EVERY then return end
    SV.tryAt = os.clock()
    local native = package.loaded.native or require("native")
    if not native.hooks() then SV.done = true return end
    local all = true
    for _, name in ipairs(SV.FNS) do
        if not SV.heard[name] then
            if native.onCall(SV.PATH .. name, SV.on(name)) then
                SV.heard[name] = 0
                log.debug("save notice: %s heard through the DLL", name)
            else
                all = false
            end
        end
    end
    SV.done = all
end

-- The save terminal on the boat's wall shows the game's slot list, which saves
-- to and loads from the singleplayer slots (user 2026-11-19). In multiplayer every
-- open slot list has its slots hidden and says where the world is saved instead.
local lastSlotCheck = 0
local blockedLists = {}
local function blockSlotLists()
    if os.clock() - lastSlotCheck < 0.5 then return end
    lastSlotCheck = os.clock()
    local ok, found = pcall(FindObjects, 0, "VoyageSaveGameSlotsWidget", "", 0, RF_CLASS_DEFAULT, false)
    for _, w in ipairs((ok and found) or {}) do
        pcall(function()
            if not (w:IsValid() and w:IsVisible()) then return end
            w:SetAllSlotVisibility(COLLAPSED)
            w:SetAllSlotsState(false)
            pcall(function() w.EmptyTB:SetText(FText(T(lobby.role() == "host" and "slots_host" or "slots_guest"))) end)
            pcall(function() w.EmptyOverlay:SetVisibility(VISIBLE) end)
            local a = w:GetAddress()
            if not blockedLists[a] then
                blockedLists[a] = true
                if log.debugOn then log.debug("spell list with save slots hidden in multiplayer: %s", w:GetFName():ToString()) end
            end
        end)
    end
end

-- The pause menu was seen open within the last moment (boat.lua carries the
-- character with a moving boat then). tick() runs in turns with the other
-- world modules, so the window is generous.
local OPEN_WINDOW = 1.5
function M.isOpen() return os.clock() - seenAt < OPEN_WINDOW end

-- The game's Options dialog, opened from this menu: the menu is hidden while
-- it is up and given its visibility back once it is gone. Looked for at most
-- every OPTIONS_GAP s while the menu is open.
local OPTIONS_CLASS = "BP_Options_Dialog_C"
local OPTIONS_GAP = 0.25
-- The hidden menu is a hold (native.heldFields): reset() runs after a world
-- change has freed it, and IsValid on freed memory is a crash.
local opt = require("native").heldFields("menu")({ vis = nil, at = -100 })

local function optionsOpen()
    local ok, found = pcall(FindObjects, 0, OPTIONS_CLASS, "", 0, RF_CLASS_DEFAULT, true)
    for _, d in ipairs((ok and found) or {}) do
        local okV, v = pcall(isOpen, d)
        if okV and v then return true end
    end
    return false
end

-- The menu back as it was (the dialog closed, the world left).
function M.optionsGone()
    local m = opt.menu
    opt.menu = nil
    if m then pcall(function() m:SetVisibility(opt.vis or VISIBLE) end) end
end

-- True while the menu is hidden behind the dialog.
local function hideBehindOptions(menu)
    if opt.menu then
        if os.clock() - opt.at < OPTIONS_GAP then return true end
        opt.at = os.clock()
        if optionsOpen() then return true end
        M.optionsGone()
        return false
    end
    if not menu or os.clock() - opt.at < OPTIONS_GAP then return false end
    opt.at = os.clock()
    if not optionsOpen() then return false end
    opt.menu, opt.vis = menu, menu:GetVisibility()
    pcall(function() menu:SetVisibility(2) end)
    log.debug("pause menu: hidden behind Options")
    return true
end

-- In multiplayer the menu must not stop the world (user 2026-12-12: ESC
-- still counted as a pause): the others go on playing, and a paused world
-- stops this game's boats, puppets and frame hook meanwhile. The menu's own
-- switch (UVoyageInGameMenuWidget.PauseGameWorldWhenVisible) is turned off,
-- and a world it paused before that is let go on.
local unpausedFor
local function keepWorldRunning(menu)
    pcall(function()
        if menu.PauseGameWorldWhenVisible then
            menu.PauseGameWorldWhenVisible = false
            log.debug("pause menu: no longer pauses the world")
        end
    end)
    local a = menu:GetAddress()
    local gs = UEHelpers.GetGameplayStatics()
    local okP, paused = pcall(function() return gs:IsGamePaused(menu) end)
    if okP and paused then
        local okS, errS = pcall(function() gs:SetGamePaused(menu, false) end)
        if unpausedFor ~= a then
            unpausedFor = a
            log("pause menu: the world was paused, going on: %s", okS and "ok" or tostring(errS))
        end
    end
end

M.keepWorldRunning = keepWorldRunning   -- tests

-- Runs in the world while a multiplayer role is set, every tick (main.lua):
-- in the round of world modules the menu's rows came seconds after it opened.
function M.tick()
    pcall(hideSaveNotices)
    local okS, errS = pcall(SV.hook)
    if not okS then log.error("save notice: %s", tostring(errS)) end
    pcall(blockSlotLists)
    -- The Multiplayer window or the Options dialog over the menu: the menu
    -- counts as open (boat.lua carries the character then), its rows wait.
    if mpwindow.isOpen() or hideBehindOptions(nil) then
        seenAt = os.clock()
        return
    end
    local menu = findMenu()
    if menu and hideBehindOptions(menu) then
        seenAt = os.clock()
        return
    end
    if not menu then
        doneFor, ours, hoverWas, pending = nil, {}, nil, nil
        return
    end
    seenAt = os.clock()
    pcall(keepWorldRunning, menu)
    local a = menu:GetAddress()
    if doneFor ~= a then
        doneFor = a
        local ok, err = pcall(change, menu)
        if not ok then log.error("pause menu error: %s", tostring(err)) end
        log.debug("pause menu: Save/Load hidden (%s)", tostring(lobby.role()))
        -- A guest about to leave goes through this menu: its inventory file
        -- is written now, not up to 20 s later (audit #18).
        pcall(function() require("inv").flush("pausemenu") end)
    end
    -- The game may show its buttons again when the menu reopens.
    pcall(function()
        if menu.SaveBtn:GetVisibility() ~= COLLAPSED then menu.SaveBtn:SetVisibility(COLLAPSED) end
        if menu.LoadFromFileBtn:GetVisibility() ~= COLLAPSED then menu.LoadFromFileBtn:SetVisibility(COLLAPSED) end
    end)
    local act = pending
    pending = nil
    if act and os.clock() - pendingAt > STALE then act = nil end
    if act == "mp" then
        mpwindow.open(menu)
        return
    elseif act == "drift" then
        mpwindow.open(menu, "help")
        return
    end
    pollHover(menu)
end

return M
