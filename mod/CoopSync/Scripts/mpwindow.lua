-- The Multiplayer window (user 2026-12-09): opened from "Multiplayer…" in the
-- in-game Esc menu, it holds what the menu's pages of rows held before. Tabs
-- on top (Players, Save/Load, Settings, Help), the page on the left, the
-- game's own description panel on the right (what the hovered or selected
-- row is), the page's buttons at the bottom.
--
-- Built from the game's own widgets (the Options dialog's list boxes, check
-- boxes, tabs, buttons and its details panel), but not the Options dialog
-- itself: its Apply, Revert and Back are bound to the game's settings. The
-- root is a plain UserWidget; with VoyageBaseMenuUserWidget the details panel
-- hid itself without the keyboard focus (2026-12-09).
--
-- Input: the list boxes' arrows and the check boxes work by themselves. A
-- click on a tab, a row or a button of ours is coopnet's mouse line
-- (main.lua), the widget under the pointer asked right then (IsHovered). One
-- click selects a row; nothing here needs a second click in a hurry: what
-- cannot be undone (kick, overwrite, load) asks once, with Yes and Cancel in
-- place of the page's buttons. Esc closes the window: while it is open the
-- game's own Esc (pause menu, menu back) is ignored, so the pause menu stays.
-- The pause menu is hidden while the window is up and shown again after.
--
-- A widget is built only when the window opens and is put on the screen in
-- the same call: a window built and not shown could be collected by the
-- engine, and a click on it crashed the game (2026-12-09).
--
-- On the title screen the same window opens from "Multiplayer" in the main
-- menu (mode "title", menu.lua): Join, Host, Friends, Settings and Help
-- (titlewin.lua has Join and Host). It took the place of the title menu's
-- pages of buttons (user 2026-12-09).
local M = {}
local T = require("text")
local hostset = require("hostset")
local marks = require("marks")
local colors = require("colors")
local worldchat = require("worldchat")
local chatview = require("chatview")
local faults = require("faults")
local overview = require("overview")
local latency = require("latency")
local bugreport = require("bugreport")
local net = require("net")
local log = require("log")

local localPC, lobby

local F = "/Game/UI/Focusable/"
local CLS = {
    btn = F .. "BP_FocusableButton.BP_FocusableButton_C",
    tab = F .. "BP_FocusableTab.BP_FocusableTab_C",
    lb = F .. "BP_FocusableListBox.BP_FocusableListBox_C",
    cb = F .. "BP_FocusableCheckBox.BP_FocusableCheckBox_C",
    slider = F .. "BP_FocusableSlider.BP_FocusableSlider_C",
    multi = F .. "BP_FocusableTextBoxMulti.BP_FocusableTextBoxMulti_C",
    text = F .. "BP_FocusableTextBox.BP_FocusableTextBox_C",
    det = "/Game/BP_OptionsDetailsWidget.BP_OptionsDetailsWidget_C",
}
local WBL = "/Script/UMG.Default__WidgetBlueprintLibrary"
local USER_WIDGET = "/Script/UMG.UserWidget"
-- The Options dialog's section headings: their font and colour for ours.
local HEADER_TB = "/Game/UI/Game/Options/BP_Options_Dialog.BP_Options_Dialog_C:WidgetTree.CommonHeaderTB"
-- Parts of the details panel that belong to the game's settings.
local DETAILS_OFF = { "DetailsRTB", "AdditionalInfo", "ValueTB", "ChangedRoot", "GamepadLayoutRTB",
    "MotionComfortPreview", "ButtonInfoContainer_Action" }
local VISIBLE, COLLAPSED, HIDDEN, HIT_TEST_INVISIBLE, SELF_HIT = 0, 1, 2, 3, 4
local WIDTH, HEIGHT = 1240, 700
local ROW_HEIGHT, BUTTON_HEIGHT, BOX_HEIGHT = 48, 46, 320
-- The player's colour on the Players page and the previews on the Settings
-- page: inside the row's box, SWATCH_X from its left edge where a name
-- starts otherwise; the name moves over by SWATCH_INDENT.
local SWATCH, SWATCH_X, SWATCH_INDENT = 16, 11, "      "
local ACCENT = { R = 1, G = 0.25, B = 0.05, A = 1 }
local Z_ORDER = 500
-- The Esc that opened the pause menu reaches the key bind too, on its
-- release: only a press this long after opening closes the window.
local OPEN_GRACE = 0.8
local HOVER_MS = 50
local REFRESH = 1
-- A click that comes this soon after the pointer left a row still counts for
-- that row: coopnet's mouse line arrives a moment after the click itself.
local CLICK_GRACE = 0.3
-- A second click on the same row within this joins a host (user 2026-12-16):
-- Windows' own double click time.
local DOUBLE_CLICK = 0.5
-- The game's Esc while the window is open, and P and Backspace, which open
-- and close the pause menu too (IA_Action_PauseMenu, IA_Menu_Back), and Enter,
-- which pressed the pause menu's focused Back button while a report was
-- being written (upstream 0.2.48).
local BLOCK_CTX = { IMC_Character_Action_Keyboard = true, IMC_Menu_Keyboard = true }
local BLOCK_KEYS = { Escape = true, P = true, BackSpace = true, Enter = true }
local SLOTS = 10
local REPORT_MAX = 500
local INPUT_WIDTH = 560
-- "Copy code" says "Copied" this long.
local COPIED_SECONDS = 4
-- release.lua is written by package.py; a source install has none.
local okRelease, RELEASE = pcall(require, "release")
if not okRelease then RELEASE = "dev" end

local W            -- the open window, nil while closed
local gen = 0      -- counts windows: the hover loop of a closed one stops

local function cls(k)
    local c = StaticFindObject(CLS[k])
    if not (c and c:IsValid()) and LoadAsset then
        pcall(LoadAsset, CLS[k]:match("^(.-)%."))
        c = StaticFindObject(CLS[k])
    end
    return (c and c:IsValid()) and c or nil
end

-- Upper case for the details panel's heading: ASCII, and the two-byte Latin
-- letters (accented vowels, umlauts); the sharp s and other scripts stay as they are.
local function upper(s)
    return (s:upper():gsub("\xC3([\xA0-\xBE])", function(c)
        if c == "\xB7" then return "\xC3" .. c end
        return "\xC3" .. string.char(c:byte() - 0x20)
    end))
end

local function isHost() return lobby and lobby.role and lobby.role() == "host" end
local function mySlot() return isHost() and net.HOST or net.me end

local function playerName(slot)
    local name = lobby.nameOf(slot)
    if not name or name == "" then name = T("player_n", slot) end
    return name
end

-- A row whose value is only shown: one option in a list box.
local function setEntry(w, value)
    pcall(function() w:ClearOptionsK2() end)
    pcall(function() w:AddOptionK2(FText(value), "v") end)
    pcall(function() w:SetSelectedIndexK2(0) end)
end

-- A list box's options and which one is chosen.
local function setOptions(w, texts, idx)
    pcall(function() w:ClearOptionsK2() end)
    for i, v in ipairs(texts) do pcall(function() w:AddOptionK2(FText(v), tostring(i)) end) end
    pcall(function() w:SetSelectedIndexK2(idx) end)
end

local function enable(w, on)
    if w and w:IsValid() then pcall(function() w:SetIsEnabled(on) end) end
end

local function show(S, h, d)
    if S.shown == h .. "\0" .. d then return end
    S.shown = h .. "\0" .. d
    pcall(function() S.det.HeaderTB:SetText(FText(h)) end)
    pcall(function() S.det.DescriptionTB:SetText(FText(d)) end)
end

-- What a setting's value reads as on the page.
-- Who else in the session has colour n (colors.lua), if anyone.
local function colourHolder(n)
    local me = mySlot()
    for slot, p in pairs(lobby.players or {}) do
        if slot ~= me and p.colour == n then return slot end
    end
end

local function valueText(key, v)
    if key == "max" or key == "autokeep" then return T("mp_n", v) end
    if key == "ping" then return v == 0 and T("hs_off") or T("mp_ms", v) end
    if key == "silence" then return v == 0 and T("hs_off") or T("mp_s", v) end
    if key == "autosave" then return v == 0 and T("hs_off") or T("hs_every_min", v) end
    if key == "zone" or key == "respawn" then return T("mp_m", v) end
    if key == "chatsize" or key == "chatback" then return v .. "%" end
    if key == "chattime" then return T("mp_s", v) end
    if key == "markrange" then return v == 0 and T("hs_off") or T("mp_m", v) end
    if key == "markstyle" then return T(v == "dot" and "mp_style_dot" or "mp_style_arrow") end
    if key == "mycolour" then
        if v == 0 then return T("mp_colour_auto") end
        local word = T(colors.LIST[v].key)
        local by = colourHolder(v)
        return by and T("mp_colour_by", word, playerName(by)) or word
    end
    if key == "scamfilter" then return T(v == "off" and "hs_off" or v == "strict" and "mp_filter_strict" or "mp_filter_normal") end
    if key == "skills" then return T(v and "hs_shared" or "mp_per_player") end
    if type(v) == "boolean" then return T(v and "hs_on" or "hs_off") end
    return tostring(v)
end

-- Metres as the page writes them: "120 m", "2.4 km" ("2,4 km" in German).
local function distanceText(m)
    if m < 1000 then return T("mp_m", math.floor(m + 0.5)) end
    local s = string.format("%.1f", m / 1000)
    return T("mp_km", (s:gsub("%.", T("mp_dec"))))
end

local function duration(sec)
    local m = math.floor(sec / 60)
    if m < 60 then return T("in_session_m", m) end
    return T("in_session_h", m // 60, m % 60)
end

-- Esc, P, Backspace and Enter ignored by the game's input while the window is open.
local function blockKeys(on)
    local n = 0
    for _, ctx in ipairs(FindAllOf("InputMappingContext") or {}) do
        if ctx:IsValid() and BLOCK_CTX[ctx:GetFName():ToString()] then
            local m = ctx.DefaultKeyMappings.Mappings
            for i = 1, #m do
                if BLOCK_KEYS[m[i].Key.KeyName:ToString()] then
                    m[i].bShouldBeIgnored = on
                    n = n + 1
                end
            end
        end
    end
    -- Keys held right now count only once released: the Esc that closes the
    -- window does not close the pause menu as well.
    FindFirstOf("EnhancedInputLocalPlayerSubsystem"):RequestRebuildControlMappings(
        { bIgnoreAllPressedKeysUntilRelease = true, bForceImmediately = true, bNotifyUserSettings = false }, 0)
    return n
end

----------------------------------------------------------------------------
-- Building blocks (S: the window being built or open)

-- A row of a page that can be selected: the list box shows a name on the
-- left and a value on the right; an orange bar on its left marks it as
-- selected (a text colour of the game's widget hid the name, 2026-12-09).
local function selectRow(S, w)
    local a = w:GetAddress()
    local r = S.rows[a]
    if not r then return end
    local old = S.sel[r.page]
    if old and S.rows[old] then pcall(function() S.rows[old].bar:SetVisibility(HIDDEN) end) end
    S.sel[r.page] = a
    pcall(function() r.bar:SetVisibility(SELF_HIT) end)
end

-- The data of the selected row of a page, nil when none (or it is gone).
local function selected(S, page)
    local a = S.sel[page]
    local r = a and S.rows[a]
    return r and r.data or nil
end

-- A slider's range, step and value through the widget's own functions
-- (VoyageFocusableSliderWidget, read live 2026-12-09): it keeps them itself
-- and maps them onto its bar. Its default unit shows a share as percent
-- (100 for 1: the user's first try); SetUnit with multiplier 1 and no
-- fraction shows the plain number.
local function setSlider(e, v)
    e.v = v
    local w = e.w
    if not w:IsValid() then return end
    pcall(function() w:SetUnit(FText(""), 1, false) end)
    pcall(function() w:SetStepValue(1) end)
    pcall(function() w:SetValueAndMinMax(v, e.lo, e.hi) end)
    pcall(function() w:SetValue(v, true) end)
end

-- The sliders set up again once the window is on screen; what the bar says
-- then goes to the debug log, to see whether the widget kept it.
local function settleSliders(S, final)
    for _, e in ipairs(S.sliders) do
        setSlider(e, e.v)
        if final then
            local okC, c = pcall(function() return e.w:GetValue() end)
            log.debug("Multiplayer window: slider %s..%s = %s", tostring(e.lo), tostring(e.hi), tostring(okC and c))
        end
    end
end

local function makeUi(S, pc, tree)
    local wbl = StaticFindObject(WBL)
    local n = 0
    local ui = {}
    function ui.new(path)
        n = n + 1
        return StaticConstructObject(StaticFindObject(path), tree, FName("MP" .. n))
    end
    function ui.game(k) return wbl:Create(pc, cls(k) or cls("btn"), pc) end
    function ui.pad(slot, l, t, r, b) pcall(function() slot:SetPadding({ Left = l, Top = t, Right = r, Bottom = b }) end) end
    function ui.fill(slot, v) pcall(function() slot:SetSize({ Value = v, SizeRule = 1 }) end) end
    function ui.boxed(w, wdt, h)
        local sb = ui.new("/Script/UMG.SizeBox")
        if wdt then sb:SetWidthOverride(wdt) end
        if h then sb:SetHeightOverride(h) end
        sb:AddChild(w)
        return sb
    end
    -- Hover help: a fixed { heading, text } or a function giving both.
    function ui.help(w, h, d, set)
        S.help[w:GetAddress()] = type(h) == "function" and h or { upper(h), d }
        local list = S.hover[set or "static"]
        list[#list + 1] = w
    end
    function ui.list()
        local scroll = ui.new("/Script/UMG.ScrollBox")
        local list = ui.new("/Script/Voyage.VoyageFocusableVerticalBox")
        scroll:AddChild(list)
        S.pages:AddChild(scroll)
        return list
    end
    function ui.add(list, w, h)
        local sb = ui.new("/Script/UMG.SizeBox")
        sb:SetMinDesiredHeight(h or ROW_HEIGHT)
        sb:AddChild(w)
        local rs = list:AddChildToVerticalBox(sb)
        ui.pad(rs, 0, 2, 0, 2)
        pcall(function() rs:SetHorizontalAlignment(0) end)
        return w
    end
    local hdr = StaticFindObject(HEADER_TB)
    function ui.section(list, text)
        local tb = ui.new("/Script/UMG.TextBlock")
        tb:SetText(FText(text))
        if hdr and hdr:IsValid() then
            pcall(function() tb:SetFont(hdr.Font) end)
            pcall(function() tb:SetColorAndOpacity(hdr.ColorAndOpacity) end)
        end
        ui.pad(list:AddChildToVerticalBox(tb), 4, 14, 0, 4)
        return tb
    end
    -- A name and a value that is not changed here (a list box with one
    -- option, its arrows hidden).
    function ui.entryWidget(label, value)
        local w = ui.game("lb")
        setEntry(w, value)
        pcall(function() w:SetText(FText(label), 0) end)
        for _, k in ipairs({ "PrevTB", "NextTB", "OptionHighlight", "PrevBtn", "NextBtn" }) do
            pcall(function() w[k]:SetVisibility(HIDDEN) end)
        end
        return w
    end
    function ui.entry(list, label, value)
        return ui.add(list, ui.entryWidget(label, value))
    end
    -- The row w with something small drawn over its left end; clicks go to w.
    function ui.inRow(w, small)
        local ov = ui.new("/Script/UMG.Overlay")
        local s = ov:AddChildToOverlay(w)
        s:SetHorizontalAlignment(0)
        s:SetVerticalAlignment(0)
        small:SetVisibility(HIT_TEST_INVISIBLE)
        s = ov:AddChildToOverlay(small)
        s:SetHorizontalAlignment(1)
        s:SetVerticalAlignment(2)
        ui.pad(s, SWATCH_X, 0, 0, 0)
        return ov
    end
    -- A selectable row (see selectRow); data is what the page's buttons act on.
    -- swatch: a linear colour for a small square in the row before the name
    -- (the player's colour on the Players page, user 2026-12-16).
    function ui.row(list, page, label, value, data, helpFn, swatch)
        local w = ui.entryWidget((swatch and SWATCH_INDENT or "") .. label, value)
        local hb = ui.new("/Script/UMG.HorizontalBox")
        local bar = ui.new("/Script/UMG.Border")
        bar:SetBrushColor(ACCENT)
        bar:SetVisibility(HIDDEN)
        local bs = hb:AddChildToHorizontalBox(ui.boxed(bar, 5, nil))
        pcall(function() bs:SetVerticalAlignment(0) end)
        local box = w
        if swatch then
            local sq = ui.new("/Script/UMG.Border")
            sq:SetBrushColor(swatch)
            box = ui.inRow(w, ui.boxed(sq, SWATCH, SWATCH))
        end
        ui.fill(hb:AddChildToHorizontalBox(box), 1)
        ui.add(list, hb)
        local a = w:GetAddress()
        S.rows[a] = { page = page, data = data, bar = bar, w = w, label = label, value = value }
        ui.help(w, helpFn, nil, page)
        return w
    end
    local function choiceWidget(label, texts, idx)
        local w = ui.game("lb")
        setOptions(w, texts, idx)
        pcall(function() w:SetText(FText(label), 0) end)
        return w
    end
    function ui.choice(list, label, texts, idx)
        return ui.add(list, choiceWidget(label, texts, idx))
    end
    -- The same with a canvas in it before the name, for a preview.
    function ui.choiceWithPreview(list, label, texts, idx)
        local w = choiceWidget(SWATCH_INDENT .. label, texts, idx)
        local cv = ui.new("/Script/UMG.CanvasPanel")
        ui.add(list, ui.inRow(w, ui.boxed(cv, SWATCH, SWATCH)))
        return w, cv
    end
    -- A slider for whole numbers from lo to hi (the game's own, as in its
    -- Options; user 2026-12-09 for the player limit). nil when the game's
    -- slider cannot be made: the caller takes a choice then. setSlider runs
    -- again once the window is on screen (M.open, hoverLoop), in case the
    -- widget sets itself up anew then.
    function ui.slider(list, label, lo, hi, v)
        if not cls("slider") then return nil end
        local okW, w = pcall(ui.game, "slider")
        if not (okW and w and w:IsValid()) then return nil end
        local okS, bar = pcall(function() return w.ValueSlider end)
        if not (okS and bar and bar:IsValid()) then return nil end
        local e = { w = w, bar = bar, lo = lo, hi = hi, v = v }
        S.sliders[#S.sliders + 1] = e
        setSlider(e, v)
        pcall(function() w:SetText(FText(label), 0) end)
        return ui.add(list, w), bar, e
    end
    function ui.toggle(list, label, on)
        local w = ui.game("cb")
        pcall(function() w:SetIsChecked(on, false) end)
        pcall(function() w:SetText(FText(label), 0) end)
        return ui.add(list, w)
    end
    function ui.button(list, label, action)
        local w = ui.game("btn")
        w:SetText(FText(label), 0)
        S.action[w:GetAddress()] = action
        return ui.add(list, w, BUTTON_HEIGHT)
    end
    -- A row of buttons in the footer: { label, d, action, width, keep }.
    function ui.buttons(defs)
        local hb = ui.new("/Script/UMG.HorizontalBox")
        pcall(function() S.foot:AddChild(hb):SetHorizontalAlignment(3) end)
        local made = {}
        for i, b in ipairs(defs) do
            local w = ui.game("btn")
            w:SetText(FText(T(b.label)), 0)
            ui.pad(hb:AddChildToHorizontalBox(ui.boxed(w, b.width or 200, BUTTON_HEIGHT)), 8, 0, 0, 0)
            ui.help(w, T(b.label), b.d and T(b.d) or "")
            S.action[w:GetAddress()] = b.action
            if b.keep then S.btn[b.keep] = w end
            made[i] = w
        end
        return made
    end
    -- The rows of a page made anew (the players or the worlds changed): the
    -- old rows go, with their selection unless its data comes back.
    function ui.clear(list, page)
        local keep = selected(S, page)
        for a, r in pairs(S.rows) do
            if r.page == page then S.rows[a], S.help[a] = nil, nil end
        end
        S.hover[page] = {}
        S.sel[page] = nil
        pcall(function() list:ClearChildren() end)
        return keep
    end
    return ui
end

----------------------------------------------------------------------------
-- Players

local function zoneOf(slot)
    local okZ, leader = pcall(function() return require("zone").leaderOf(slot) end)
    if not okZ or not leader or leader == net.HOST then return "host", nil end
    if leader == slot then return "own", nil end
    return "of", leader
end

local function myLocation()
    local p = localPC().Pawn
    if p and p:IsValid() then return p:K2_GetActorLocation() end
end

-- Metres between this game's own character and the player in slot, nil when
-- not known (no puppet seen, or this game's own row).
local function distanceTo(slot)
    if slot == mySlot() then return nil end
    local okP, peers = pcall(require, "peers")
    if not okP then return nil end
    local okL, there = pcall(peers.location, slot)
    local okM, here = pcall(myLocation)
    if not (okL and there and okM and here) then return nil end
    return math.sqrt((there.X - here.X) ^ 2 + (there.Y - here.Y) ^ 2 + (there.Z - here.Z) ^ 2) / 100
end

local function playerLabel(slot)
    local name = playerName(slot)
    if slot == mySlot() then return T("player_you", name) end
    if slot == net.HOST then return T("player_host", name) end
    return name
end

local function playerValue(slot)
    local parts = {}
    if slot ~= net.HOST then
        local ms = latency.of(slot)
        if ms then parts[#parts + 1] = T("mp_ms", ms) end
    end
    local state = overview.state(slot)
    if state ~= "ok" then parts[#parts + 1] = T("link_" .. state) end
    local d = distanceTo(slot)
    if d then parts[#parts + 1] = distanceText(d) end
    local z, leader = zoneOf(slot)
    parts[#parts + 1] = z == "host" and T("mp_zone_host") or z == "own" and T("mp_zone_own") or T("mp_zone_of", playerName(leader))
    return table.concat(parts, " · ")
end

local function playerHelp(slot)
    local lines = {}
    if slot == mySlot() then lines[#lines + 1] = T("mp_p_you") end
    if slot == net.HOST then
        lines[#lines + 1] = T("mp_p_hostping")
    else
        local ms = latency.of(slot)
        lines[#lines + 1] = ms and T("mp_p_ping", ms) or T("mp_p_noping")
    end
    lines[#lines + 1] = T("mp_p_link", T("link_" .. overview.state(slot)))
    local d = distanceTo(slot)
    if d then lines[#lines + 1] = T("mp_p_dist", distanceText(d)) end
    lines[#lines + 1] = T("mp_p_colour", T(colors.LIST[colors.of(slot, lobby.players[slot])].key))
    if slot ~= mySlot() then lines[#lines + 1] = T(marks.isHidden(lobby.nameOf(slot)) and "mp_p_mark_off" or "mp_p_mark_on") end
    local z, leader = zoneOf(slot)
    lines[#lines + 1] = z == "host" and T("mp_d_zone_host") or z == "own" and T("mp_d_zone_own") or T("mp_d_zone_of", playerName(leader))
    local age = overview.age(slot)
    if age then lines[#lines + 1] = T("mp_p_age", duration(age)) end
    return upper(playerLabel(slot)), table.concat(lines, "\n")
end

local function playerSlots()
    local out = {}
    for slot = 1, lobby.MAX_PLAYERS do
        if lobby.players[slot] then out[#out + 1] = slot end
    end
    return out
end

-- What the rows show that is not refreshed in place: a change makes them anew.
local function playerSig(slot)
    return slot .. "=" .. playerName(slot) .. "/" .. colors.of(slot, lobby.players[slot])
end

local function fillPlayers(S)
    local list = S.lists.players
    local keep = S.ui.clear(list, "players")
    local sig = {}
    for _, slot in ipairs(playerSlots()) do
        local colour = colors.of(slot, lobby.players[slot])
        local w = S.ui.row(list, "players", playerLabel(slot), playerValue(slot), { slot = slot },
            function() return playerHelp(slot) end, marks.linear(colors.LIST[colour]))
        if keep and keep.slot == slot then selectRow(S, w) end
        sig[#sig + 1] = playerSig(slot)
    end
    S.sigs.players = table.concat(sig, ",")
end

local function canKick(S)
    local d = selected(S, "players")
    return isHost() and d ~= nil and d.slot ~= net.HOST and lobby.players[d.slot] ~= nil
end

local function refreshPlayers(S)
    local sig = {}
    for _, slot in ipairs(playerSlots()) do sig[#sig + 1] = playerSig(slot) end
    if table.concat(sig, ",") ~= S.sigs.players then fillPlayers(S) end
    for _, r in pairs(S.rows) do
        if r.page == "players" and r.w:IsValid() then
            local v = playerValue(r.data.slot)
            if v ~= r.value then
                r.value = v
                setEntry(r.w, v)
            end
        end
    end
    enable(S.btn.kick, canKick(S))
    -- The arrow of the selected player, on or off, in this game only.
    local d = selected(S, "players")
    local name = d and d.slot ~= mySlot() and lobby.nameOf(d.slot)
    enable(S.btn.mark, name and true or false)
    local label = name and marks.isHidden(name) and "mp_mark_show" or "mp_mark_hide"
    if S.markLabel ~= label and S.btn.mark then
        S.markLabel = label
        pcall(function() S.btn.mark:SetText(FText(T(label)), 0) end)
    end
end

local MARK_BUTTON = { label = "mp_mark_hide", d = "mp_d_mark", action = "mark", keep = "mark", width = 280 }
local function buildPlayers(S, ui, list)
    S.lists.players = list
    fillPlayers(S)
    if isHost() then
        ui.buttons({ MARK_BUTTON, { label = "mp_kick", d = "mp_d_kick", action = "kick", keep = "kick" } })
    else
        ui.buttons({ MARK_BUTTON })
    end
end

----------------------------------------------------------------------------
-- Save/Load (host)

local function slotWorld(n)
    for _, w in ipairs(lobby.worlds) do
        if w.name:lower() == ("slot" .. n) then return w end
    end
end

local function when(t) return os.date(T("mp_date"), t) end

local function originName(name)
    return name:match("^Auto%-(.+)%-%d%d%d%d%d%d%d%d%-%d%d%d%d%d%d$") or name
end

local function worldsSig()
    local parts = {}
    for _, w in ipairs(lobby.worlds) do parts[#parts + 1] = w.name .. "@" .. tostring(w.time) end
    table.sort(parts)
    return table.concat(parts, ",") .. "|" .. tostring(lobby.home())
end

local function fillSaves(S)
    local list = S.lists.saves
    local keep = S.ui.clear(list, "saves")
    S.ui.section(list, T("mp_sec_slots"))
    local home = lobby.home()
    for n = 1, SLOTS do
        local w = slotWorld(n)
        local playing = home ~= nil and home:lower() == ("slot" .. n)
        local value = w and w.time and when(w.time) or (w and "" or T("empty"))
        if playing then value = T("mp_playing", value) end
        local data = { kind = "slot", n = n, name = w and w.name or nil }
        local row = S.ui.row(list, "saves", T("slot_name", n), value, data, function()
            local d
            if not w then
                d = T("mp_d_slot_empty")
            else
                d = w.time and T("mp_d_slot_used", when(w.time)) or ""
                if playing then d = d .. "\n" .. T("mp_d_slot_playing") end
            end
            return upper(T("slot_name", n)), d
        end)
        if keep and keep.kind == "slot" and keep.n == n then selectRow(S, row) end
    end
    S.ui.section(list, T("mp_sec_autos"))
    local autos = lobby.autosaves()
    if #autos == 0 then S.ui.entry(list, T("no_autosaves"), "") end
    for _, w in ipairs(autos) do
        local label = T("mp_auto_of", lobby.displayName(originName(w.name)))
        local data = { kind = "auto", name = w.name }
        local row = S.ui.row(list, "saves", label, w.time and when(w.time) or "", data, function()
            return upper(label), T("mp_d_auto", w.time and when(w.time) or "?")
        end)
        if keep and keep.kind == "auto" and keep.name == w.name then selectRow(S, row) end
    end
    S.sigs.saves = worldsSig()
end

-- The world this game plays now (its home slot or the world loaded).
local function isPlayed(name)
    local home, cur = lobby.home(), lobby.world()
    name = name:lower()
    return (home ~= nil and home:lower() == name) or (cur ~= nil and cur:lower() == name)
end

local function refreshSaves(S)
    if worldsSig() ~= S.sigs.saves then fillSaves(S) end
    -- The save in the slot is written a moment after it was asked for: the
    -- list then asks coopnet for the slots again.
    local r = lobby.saveResult
    if r ~= S.saveWas then
        S.saveWas = r
        if r == "saved" or r == "failed" then lobby.refresh() end
        if r and S.saveAsked then
            local name = lobby.displayName(lobby.world())
            local text = r == "saving" and T("saving", name) or r == "saved" and T("saved", name) or T("save_failed")
            show(S, upper(T("mp_tab_saves")), text)
            S.pinnedOn = S.btn.save and S.btn.save:GetAddress()
        end
    end
    local d = not lobby.leaving() and selected(S, "saves") or nil
    enable(S.btn.save, d ~= nil and d.kind == "slot")
    enable(S.btn.load, d ~= nil and d.name ~= nil)
    enable(S.btn.new, d ~= nil and d.kind == "slot" and d.name == nil)
    enable(S.btn.delete, d ~= nil and d.name ~= nil and not isPlayed(d.name))
end

local function buildSaves(S, ui, list)
    S.lists.saves = list
    lobby.refresh()
    fillSaves(S)
    ui.buttons({
        { label = "mp_save", d = "mp_d_save", action = "save", keep = "save", width = 280 },
        { label = "mp_load", d = "mp_d_load", action = "load", keep = "load" },
        { label = "mp_new", d = "mp_d_new", action = "new", keep = "new" },
        { label = "mp_delete", d = "mp_d_delete", action = "delete", keep = "delete" },
    })
end

----------------------------------------------------------------------------
-- Settings

-- The Settings page, top to bottom (the settings themselves: hostset.lua; the
-- ones with mine = true are this game's own, marks.lua and worldchat.lua: a guest
-- changes them too, and a button of them is on the title screen as well).
local SETTINGS = {
    { sec = "mp_sec_marks" },
    { key = "mycolour", label = "mp_mycolour", d = "mp_d_mycolour", mine = true, preview = true },
    { key = "markstyle", label = "mp_markstyle", d = "mp_d_markstyle", mine = true, preview = true },
    { key = "markrange", label = "mp_markrange", d = "mp_d_markrange", mine = true },
    { key = "markwalls", label = "mp_markwalls", d = "mp_d_markwalls", toggle = true, indent = true, mine = true },
    { key = "markedge", label = "mp_markedge", d = "mp_d_markedge", toggle = true, indent = true, mine = true },
    { sec = "mp_sec_chat" },
    { key = "chatsize", label = "mp_chatsize", d = "mp_d_chatsize", mine = true },
    { key = "chatback", label = "mp_chatback", d = "mp_d_chatback", mine = true },
    { key = "chattime", label = "mp_chattime", d = "mp_d_chattime", mine = true },
    { key = "chatplain", label = "mp_chatplain", d = "mp_d_chatplain", toggle = true, mine = true },
    { sec = "mp_sec_worldchat" },
    { key = "worldchat", label = "mp_worldchat", d = "mp_d_worldchat", toggle = true, mine = true },
    { key = "scamfilter", label = "mp_scamfilter", d = "mp_d_scamfilter", mine = true },
    { button = "unmute", label = "mp_unmute", d = "mp_d_unmute", mine = true },
    { sec = "mp_sec_conn" },
    { key = "max", label = "mp_max", d = "mp_d_max", slider = true },
    { key = "ping", label = "mp_ping", d = "mp_d_ping" },
    { key = "silence", label = "mp_silence", d = "mp_d_silence" },
    { sec = "mp_sec_world" },
    { key = "skills", label = "mp_skills", d = "mp_d_skills" },
    { key = "zone", label = "mp_zone", d = "mp_d_zone" },
    { key = "respawn", label = "mp_respawn", d = "mp_d_respawn" },
    { key = "friendspawn", label = "mp_friendspawn", d = "mp_d_friendspawn", toggle = true, indent = true },
    { key = "solid", label = "mp_solid", d = "mp_d_solid", toggle = true },
    { key = "boatsafe", label = "mp_boatsafe", d = "mp_d_boatsafe", toggle = true },
    { sec = "mp_sec_save" },
    { key = "autosave", label = "mp_autosave", d = "mp_d_autosave" },
    { key = "savenote", label = "mp_savenote", d = "mp_d_savenote", toggle = true, indent = true },
    { key = "autokeep", label = "mp_autokeep", d = "mp_d_autokeep" },
    { sec = "mp_sec_diag" },
    { key = "debuglog", label = "mp_debug", d = "mp_d_debug", toggle = true },
    { key = "hints", label = "mp_hints", d = "mp_d_hints", toggle = true },
    { info = "drift", label = "mp_drift", d = "mp_d_drift" },
    { info = "parked", label = "mp_parked", d = "mp_d_parked" },
    { button = "retry", label = "mp_retry", d = "mp_d_retry" },
}

local function description(row)
    if row.key == "ping" then return T(row.d, hostset.LAG_SECONDS) end
    return T(row.d)
end

-- Who keeps a setting.
local function keeper(key)
    return marks.DEFAULTS[key] ~= nil and marks or chatview.DEFAULTS[key] ~= nil and chatview or worldchat.DEFAULTS[key] ~= nil and worldchat or hostset
end

local function stepIndex(steps, v)
    for i, s in ipairs(steps) do if s == v then return i end end
    return 1
end

-- What can be chosen for a setting. A colour another player has cannot (user
-- 2026-12-16), except the one already asked for, which waits for it.
local function stepsOf(key)
    local steps = keeper(key).steps(key)
    if key ~= "mycolour" then return steps end
    local free = {}
    for _, c in ipairs(steps) do
        if c == 0 or c == marks.get(key) or not colourHolder(c) then free[#free + 1] = c end
    end
    return free
end

local function stepTexts(key, steps)
    local texts = {}
    for i, s in ipairs(steps) do texts[i] = valueText(key, s) end
    return texts
end

local function infoWord(key) return key == "drift" and hostset.driftWord() or hostset.parkedWord() end

-- The button's words: how many world chat players are muted.
local function unmuteLabel() return T("mp_unmute_n", worldchat.mutedCount()) end

-- On the title screen: this game's own values, used when it hosts next
-- (hostset.setOwnMany); the rows that only mean something in a session
-- (comparison, paused modules) are left out.
local function buildSettings(S, ui, list)
    local host = isHost() or S.title
    for _, row in ipairs(SETTINGS) do
        local w
        local label = row.label and T(row.label)
        if row.indent then label = "    " .. label end
        if S.title and (row.info or row.button) and not row.mine then goto continue end
        if row.sec then
            ui.section(list, T(row.sec))
        elseif row.key and (host or row.mine) then
            local steps = stepsOf(row.key)
            local v = keeper(row.key).get(row.key)
            local bar, e
            if row.slider then
                w, bar, e = ui.slider(list, label, steps[1], steps[#steps], v)
            end
            if bar then
                S.set[row.key] = { w = w, kind = "slider", bar = bar, lo = steps[1], hi = steps[#steps], e = e }
            elseif row.toggle then
                w = ui.toggle(list, label, v)
                S.set[row.key] = { w = w, kind = "toggle" }
            else
                local texts = stepTexts(row.key, steps)
                if row.preview then
                    local cv
                    w, cv = ui.choiceWithPreview(list, label, texts, stepIndex(steps, v) - 1)
                    S.preview[row.key] = { canvas = cv }
                else
                    w = ui.choice(list, label, texts, stepIndex(steps, v) - 1)
                end
                S.set[row.key] = { w = w, kind = "choice", steps = steps, texts = table.concat(texts, "\n") }
            end
        elseif row.key then
            -- A guest sees the host's values, not to be changed.
            w = ui.entry(list, label, valueText(row.key, hostset.get(row.key)))
            S.set[row.key] = { w = w, kind = "shown" }
        elseif row.info then
            local word = infoWord(row.info)
            w = ui.entry(list, label, word)
            S.info[row.info], S.infoText[row.info] = w, word
        elseif row.button then
            w = ui.button(list, row.button == "unmute" and unmuteLabel() or label, row.button)
            S.btn[row.button] = w
        end
        if w then ui.help(w, T(row.label), description(row)) end
        ::continue::
    end
    ui.buttons({
        { label = "mp_reset", d = "mp_d_reset", action = "reset", width = 330 },
        { label = "mp_apply", d = host and "mp_d_apply" or "mp_d_apply_own", action = "apply", keep = "apply" },
    })
end

-- The value a setting's widget shows now (host).
local function widgetValue(r)
    if r.kind == "toggle" then
        local ok, v = pcall(function() return r.w:IsChecked() end)
        if ok then return v and true or false end
    elseif r.kind == "choice" then
        local ok, i = pcall(function() return r.w:GetSelectedIndex() end)
        if ok and i then return r.steps[i + 1] end
    elseif r.kind == "slider" then
        local ok, x = pcall(function() return r.w:GetValue() end)
        if ok and type(x) == "number" then
            return math.max(r.lo, math.min(r.hi, math.floor(x + 0.5)))
        end
    end
end

local function pendingValues(S)
    local values, changed = {}, false
    for key, r in pairs(S.set) do
        local v = widgetValue(r)
        if v ~= nil then
            values[key] = v
            if v ~= keeper(key).get(key) then changed = true end
        end
    end
    return values, changed
end

local function setWidget(r, v)
    if r.kind == "toggle" then
        pcall(function() r.w:SetIsChecked(v, false) end)
    elseif r.kind == "choice" then
        pcall(function() r.w:SetSelectedIndexK2(stepIndex(r.steps, v) - 1) end)
    elseif r.kind == "slider" then
        setSlider(r.e, v)
    end
end

-- The colours on offer follow the players: one may take or free a colour, or
-- come and go, while the page is open. What is chosen stays chosen if it can.
local function refreshColours(S)
    local r = S.set.mycolour
    if not r then return end
    local steps = stepsOf("mycolour")
    local texts = stepTexts("mycolour", steps)
    local sig = table.concat(texts, "\n")
    if sig == r.texts then return end
    local v = widgetValue(r)
    r.steps, r.texts = steps, sig
    setOptions(r.w, texts, stepIndex(steps, v) - 1)
end

-- The previews: the own colour as a square, the marker as it will look. Asked
-- at every look at the pointer (hoverLoop), so they follow a click at once:
-- once a second was felt as a slow menu (user 2026-12-16). A new colour only
-- paints what is there. Returns whether a choice changed.
local function drawPreviews(S)
    local function now(key)
        local r = S.set[key]
        local v = r and widgetValue(r)
        if v == nil then v = marks.get(key) end
        return v
    end
    local want = now("mycolour")
    local me = mySlot() or net.HOST
    local colour = (want and want > 0) and want or colors.of(me, lobby.players[me])
    local style = now("markstyle")
    local sig = colour .. tostring(style) .. tostring(want)
    if S.previewSig == sig then return false end
    S.previewSig = sig
    local lin = marks.linear(colors.LIST[colour])
    for key, pv in pairs(S.preview) do
        local ok, err = pcall(function()
            if not pv.canvas:IsValid() then return end
            local kind = key == "markstyle" and style or "square"
            if pv.shape and pv.shape.style == kind then return marks.paint(pv.shape, lin) end
            pv.canvas:ClearChildren()
            if key == "markstyle" then
                pv.shape = marks.shape(S.ui.new, pv.canvas, SWATCH / 2, SWATCH / 2 + 5, style, lin)
            else
                local sq = S.ui.new("/Script/UMG.Border")
                local s = pv.canvas:AddChildToCanvas(sq)
                s:SetSize({ X = SWATCH, Y = SWATCH })
                s:SetPosition({ X = 0, Y = 0 })
                sq:SetBrushColor(lin)
                pv.shape = { paint = { sq }, style = kind }
            end
        end)
        if not ok then log.error("Multiplayer window: preview %s: %s", key, tostring(err)) end
    end
    return true
end

-- Once a second, and right after a click: the info rows, a guest's values
-- (the host may change them meanwhile), what can be clicked.
local function refreshSettings(S)
    refreshColours(S)
    drawPreviews(S)
    for key, w in pairs(S.info) do
        local word = infoWord(key)
        if w:IsValid() and S.infoText[key] ~= word then
            S.infoText[key] = word
            setEntry(w, word)
        end
    end
    for key, r in pairs(S.set) do
        if r.kind == "shown" then
            local txt = valueText(key, hostset.get(key))
            if r.text ~= txt then
                r.text = txt
                setEntry(r.w, txt)
            end
        end
    end
    if S.set.autosave and S.set.savenote and S.set.autosave.kind == "choice" then
        enable(S.set.savenote.w, widgetValue(S.set.autosave) ~= 0)
    end
    if S.btn.apply then
        local _, changed = pendingValues(S)
        enable(S.btn.apply, changed)
    end
    if S.btn.retry then enable(S.btn.retry, #faults.parkedNames() > 0) end
    if S.btn.unmute then
        local label = unmuteLabel()
        if S.unmuteText ~= label then
            S.unmuteText = label
            pcall(function() S.btn.unmute:SetText(FText(label), 0) end)
        end
        enable(S.btn.unmute, worldchat.mutedCount() > 0)
    end
end

----------------------------------------------------------------------------
-- Help: a stuck boat, a bug report

local function reportText(S)
    local ok, text = pcall(function() return S.box.MultiLineEditableText:GetText():ToString() end)
    return ok and text or ""
end

-- On the title screen: no boat to free; a crash of the last run that is not
-- reported yet is said on top, its own buttons below; the version at the end.
local function buildHelp(S, ui, list)
    if S.title then
        if bugreport.pendingCrash then
            ui.section(list, T("mp_sec_crash"))
            local w = ui.entry(list, T("mp_crash"), T("mp_crash_open"))
            ui.help(w, T("mp_sec_crash"), T("mp_d_crash"))
            S.crashRow = w
        end
    else
        -- Mission steps another player did that the game keeps open in this
        -- player's list (questopen.lua), newest first, to read again.
        ui.section(list, T("mp_sec_qopen"))
        local steps = require("questopen").entries()
        if #steps == 0 then
            ui.help(ui.entry(list, T("mp_q_none_label"), T("mp_q_none")), T("mp_sec_qopen"), T("mp_d_qopen"))
        end
        for _, e in ipairs(steps) do
            local state = e.state == "done" and "mp_q_done" or "mp_q_open"
            -- The step's own text in the row: three steps of one mission were
            -- three rows with the mission's name (user 2026-12-18).
            local w = ui.entry(list, e.task or e.title or e.quest, T(state, e.by))
            ui.help(w, e.title or e.quest, T("mp_q_step", e.task or T("mp_q_unnamed", e.idx + 1)) .. "\n\n" .. T("mp_d_qopen"))
        end
        ui.section(list, T("mp_sec_boat"))
        local unstuck = ui.button(list, T("unstuck"), "unstuck")
        ui.help(unstuck, T("unstuck"), T("mp_d_unstuck"))
        ui.section(list, T("mp_sec_self"))
        local respawn = ui.button(list, T("mp_respawn"), "selfrespawn")
        ui.help(respawn, T("mp_respawn"), T("mp_d_respawn"))
    end
    ui.section(list, T("mp_sec_report"))
    local box = ui.game("multi")
    pcall(function() box:SetText(FText(""), 0) end)
    -- The box's own title area: the heading above says it.
    pcall(function() box.HeaderSB:SetVisibility(COLLAPSED) end)
    ui.add(list, box, BOX_HEIGHT)
    ui.help(box, T("mp_sec_report"), T("mp_d_report"))
    S.box = box
    S.focusLost = 0
    bugreport.reset()
    if S.title then
        ui.section(list, T("mp_sec_version"))
        local v = ui.entry(list, "CoopSync", T("mp_version", RELEASE, lobby.VERSION))
        ui.help(v, T("mp_sec_version"), T("mp_d_version"))
        ui.buttons({
            { label = "dont_send", d = "mp_d_dont_send", action = "dontsend", keep = "dontsend" },
            { label = "send", d = "mp_d_send", action = "send", keep = "send" },
        })
    else
        ui.buttons({ { label = "send", d = "mp_d_send", action = "send", keep = "send" } })
    end
end

-- A button shown or taken out of its row (its size box goes with it).
local function showButton(w, on)
    if not (w and w:IsValid()) then return end
    pcall(function() w:GetParent():SetVisibility(on and VISIBLE or COLLAPSED) end)
end

local function refreshHelp(S)
    if S.reporting then
        local st = bugreport.status()
        if st ~= "" then show(S, upper(T("mp_sec_report")), st) end
        if not (st == T("report_sending")) then S.reporting = false end
    end
    enable(S.btn.send, bugreport.canSend() and not bugreport.disabled())
    if S.title then
        local crash = bugreport.pendingCrash and true or false
        showButton(S.btn.dontsend, crash)
        if S.crashRow and S.crashRow:IsValid() and not crash then
            setEntry(S.crashRow, T("mp_crash_done"))
        end
        if S.btn.send and S.sendCrash ~= crash then
            S.sendCrash = crash
            pcall(function() S.btn.send:SetText(FText(T(crash and "mp_report_crash" or "send")), 0) end)
        end
    end
end

-- Every hover tick while the Help page is on screen: the box keeps the
-- keyboard. What is sent is the box's own text; the game types into it
-- itself, as in its own Feedback dialog (coopnet's key reader went,
-- user 2026-12-09). A box that loses the focus is logged, for a report of
-- typed keys that never arrived.
local function typingTick(S)
    local inner = S.box and S.box:IsValid() and S.box.MultiLineEditableText
    if not inner then return end
    local okF, has = pcall(function() return inner:HasKeyboardFocus() end)
    if okF and not has then
        S.focusLost = S.focusLost + 1
        if S.focusLost == 1 or S.focusLost % 100 == 0 then
            log("Multiplayer window: the box lost the focus (%d times), taking it back", S.focusLost)
        end
        pcall(function() inner:SetKeyboardFocus() end)
    end
end

----------------------------------------------------------------------------
-- Friends (friends.lua): requests, the own list with each friend's state,
-- an invite into this session over Steam (host). Adding someone new is on
-- the title screen's friend page for now.

local function friendsMod() return require("friends") end

-- Same protocol, or not known yet (menu.lua sameVersion).
local function friendVersionOk(e)
    return e.version == nil or e.version == "" or e.version == lobby.VERSION
end

local function friendValue(e)
    local fr = friendsMod()
    local s = fr.statusOf(e)
    local v
    if s == "host" or s == "full" or s == "lan" then v = T("mp_f_" .. s, e.world or "")
    elseif s == "guest" or s == "menu" or s == "offline" or s == "waiting" or s == "declined" or s == "removed" then
        v = T("mp_f_" .. s)
    else v = s end
    -- The release an online friend runs (told by builds from 0.3.35 on);
    -- the protocol version only where it is all that is known, or differs.
    if fr.online(e) then
        local rel = e.release ~= nil and e.release ~= ""
        if rel then v = v .. " · " .. T("mp_f_ver", e.release) end
        if e.version and e.version ~= "" and (not rel or not friendVersionOk(e)) then v = v .. " · " .. T("other_version", e.version) end
    end
    return v
end

local function friendHelp(e, request)
    if request then return upper(e.name), T("mp_d_f_request", e.name) end
    local fr = friendsMod()
    local s = fr.statusOf(e)
    local d = T("mp_d_f_" .. s, e.name, e.world or "")
    if fr.online(e) and e.release and e.release ~= "" then d = d .. "\n" .. T("mp_d_f_ver", e.release, lobby.release()) end
    if fr.online(e) and not friendVersionOk(e) then d = d .. "\n" .. T("mp_d_f_version", e.version, lobby.VERSION) end
    return upper(e.name), d
end

local function friendsSig()
    local fr, parts = friendsMod(), {}
    for _, e in ipairs(fr.requests()) do parts[#parts + 1] = "r" .. e.id .. "=" .. e.name end
    for _, e in ipairs(fr.list()) do parts[#parts + 1] = e.id .. "=" .. e.name end
    for _, e in ipairs(fr.steamWithMod()) do parts[#parts + 1] = "s" .. e.id .. "=" .. e.name .. "=" .. (e.version or "") .. "=" .. (e.release or "") end
    return table.concat(parts, ",")
end

local function fillFriends(S)
    local fr = friendsMod()
    local list = S.lists.friends
    local keep = S.ui.clear(list, "friends")
    local reqs = fr.requests()
    if #reqs > 0 then
        S.ui.section(list, T("mp_sec_requests"))
        for _, e in ipairs(reqs) do
            local id = e.id
            local w = S.ui.row(list, "friends", e.name, T("mp_f_request"), { kind = "req", id = id },
                function() return friendHelp(fr.entries[id] or e, true) end)
            if keep and keep.id == id then selectRow(S, w) end
        end
    end
    S.ui.section(list, T("mp_sec_friends"))
    local all = fr.list()
    if #all == 0 then S.ui.entry(list, T("mp_no_friends"), "") end
    for _, e in ipairs(all) do
        local id = e.id
        local w = S.ui.row(list, "friends", e.name, friendValue(e), { kind = "friend", id = id },
            function() return friendHelp(fr.entries[id] or e) end)
        if keep and keep.id == id then selectRow(S, w) end
    end
    -- Steam friends where the mod runs, not in the list yet (coopnet asks
    -- each online Steam friend; friends.lua).
    local steam = fr.steamWithMod()
    if #steam > 0 then
        S.ui.section(list, T("mp_sec_steam"))
        for _, e in ipairs(steam) do
            local id, name, ver = e.id, e.name, e.version or ""
            local shown = e.release and e.release ~= "" and T("mp_f_steam_ver", e.release) or T("mp_f_steam", ver)
            local w = S.ui.row(list, "friends", name, shown, { kind = "steam", id = id, name = name },
                function()
                    local d = T("mp_d_f_steam", name)
                    if ver ~= "" and ver ~= lobby.VERSION then d = d .. "\n" .. T("mp_d_f_version", ver, lobby.VERSION) end
                    return upper(name), d
                end)
            if keep and keep.id == id then selectRow(S, w) end
        end
    end
    S.sigs.friends = friendsSig()
end

-- Title screen: the selected friend's entry when it hosts a world with room
-- left. Another version is no reason to keep the player out (titlewin.lua
-- canJoin): the host offers its own copy when the join arrives.
local function joinableFriend(S)
    local d = selected(S, "friends")
    local fr = friendsMod()
    local e = d and d.kind == "friend" and fr.entries[d.id]
    if not (e and e.state == "ok" and fr.statusOf(e) == "host") then return nil end
    return e
end

-- The selected friend's entry when it can be invited into this session: a
-- friend with another version too, who is offered this copy on joining.
local function invitable(S)
    local d = selected(S, "friends")
    local fr = friendsMod()
    local e = d and d.kind == "friend" and fr.entries[d.id]
    if not (isHost() and e and e.state == "ok" and fr.online(e)) then return nil end
    return e
end

local function refreshFriends(S)
    if friendsSig() ~= S.sigs.friends then fillFriends(S) end
    local fr = friendsMod()
    for _, r in pairs(S.rows) do
        if r.page == "friends" and r.data.kind == "friend" and r.w:IsValid() then
            local e = fr.entries[r.data.id]
            local v = e and friendValue(e)
            if v and v ~= r.value then
                r.value = v
                setEntry(r.w, v)
            end
        end
    end
    local d = selected(S, "friends")
    enable(S.btn.invite, invitable(S) ~= nil)
    enable(S.btn.accept, d ~= nil and d.kind == "req")
    enable(S.btn.befriend, d ~= nil and d.kind == "steam")
    -- Remove takes a friend out of the list or declines a request.
    enable(S.btn.unfriend, d ~= nil and (d.kind == "friend" or d.kind == "req"))
    enable(S.btn.frefresh, not fr.refreshing())
    if S.refreshAsked and not fr.refreshing() then
        S.refreshAsked = false
        -- Not over the help of a row the player has pointed at since.
        if S.btn.frefresh and S.pinnedOn == S.btn.frefresh:GetAddress() then
            show(S, upper(T("mp_refresh")), T("mp_refreshed", fr.onlineCount()))
        end
    end
    if S.title then
        enable(S.btn.fjoin, joinableFriend(S) ~= nil)
        if S.addAsked and fr.message then
            S.addAsked = false
            show(S, upper(T("mp_add")), fr.message)
        end
        local copied = os.time() < (S.copiedUntil or 0)
        if S.btn.copy and S.copiedShown ~= copied then
            S.copiedShown = copied
            pcall(function() S.btn.copy:SetText(FText(T(copied and "mp_copied" or "mp_copy")), 0) end)
        end
    end
    fr.probeSteam()
    -- coopnet's answer to an invite (friends.lua keeps the last one).
    local inv = fr.invited
    if inv and inv ~= S.invitedSeen then
        S.invitedSeen = inv
        local e = fr.entries[inv.id]
        local name = e and e.name or inv.id
        show(S, upper(name), T(inv.ok and "mp_invited" or "mp_invite_failed", name))
        S.pinnedOn = S.btn.invite and S.btn.invite:GetAddress()
    end
end

local function buildFriends(S, ui, list)
    S.lists.friends = list
    fillFriends(S)
    if S.title then
        ui.buttons({
            { label = "mp_join", d = "mp_d_fjoin", action = "fjoin", keep = "fjoin", width = 150 },
            { label = "mp_add", d = "mp_d_add", action = "add", keep = "add", width = 150 },
            { label = "mp_copy", d = "mp_d_copy", action = "copy", keep = "copy", width = 190 },
            { label = "mp_accept", d = "mp_d_accept", action = "accept", keep = "accept", width = 140 },
            { label = "mp_unfriend", d = "mp_d_remove", action = "unfriend", keep = "unfriend", width = 140 },
            { label = "mp_refresh", d = "mp_d_refresh", action = "frefresh", keep = "frefresh", width = 170 },
        })
        return
    end
    ui.buttons({
        -- These and Close share one row of the 1240 wide window: about 1000
        -- for these (wider ones ran into Close, user 2026-12-09). So Remove
        -- also declines a request, as on the title screen.
        { label = "mp_invite", d = "mp_d_invite", action = "invite", keep = "invite", width = 240 },
        { label = "mp_befriend", d = "mp_d_befriend", action = "befriend", keep = "befriend", width = 220 },
        { label = "mp_accept", d = "mp_d_accept", action = "accept", keep = "accept", width = 150 },
        { label = "mp_unfriend", d = "mp_d_remove", action = "unfriend", keep = "unfriend", width = 150 },
        { label = "mp_refresh", d = "mp_d_refresh", action = "frefresh", keep = "frefresh", width = 170 },
    })
end

----------------------------------------------------------------------------
-- The pages

M.PAGES = {
    { id = "players", tab = function() return T("mp_tab_players", lobby.playerCount(), net.max or lobby.MAX_PLAYERS) end,
        build = buildPlayers, refresh = refreshPlayers, default = function() return T("mp_d_players") end },
    { id = "saves", tab = function() return T("mp_tab_saves") end, only = isHost,
        build = buildSaves, refresh = refreshSaves, default = function() return T("mp_d_saves") end },
    { id = "friends", tab = function() return T("mp_tab_friends") end,
        build = buildFriends, refresh = refreshFriends, default = function() return T("mp_d_friends") end },
    { id = "settings", tab = function() return T("mp_tab_settings") end,
        build = buildSettings, refresh = refreshSettings,
        default = function() return isHost() and T("mp_d_settings_host") or T("mp_d_settings_guest") end },
    { id = "help", tab = function() return T("mp_tab_help") end,
        build = buildHelp, refresh = refreshHelp, default = function() return T("mp_d_help") end },
}

-- The title screen's pages: Join and Host from titlewin.lua, the rest these
-- pages in their title form (S.title).
function M.titlePages()
    local tw = require("titlewin")
    return {
        tw.JOIN, tw.HOST,
        { id = "friends", tab = function() return T("mp_tab_friends") end,
            only = function() return not lobby.noSteam end,
            double = function(_, d) return d.kind == "friend" and "fjoin" or nil end,
            build = buildFriends, refresh = refreshFriends, default = function() return T("mp_d_friends_title") end },
        { id = "settings", tab = function() return T("mp_tab_settings") end,
            build = buildSettings, refresh = refreshSettings, default = function() return T("mp_d_settings_title") end },
        { id = "help", tab = function() return T("mp_tab_help") end,
            build = buildHelp, refresh = refreshHelp, default = function() return T("mp_d_help_title") end },
    }
end

-- The window, the pause menu under it and the row last hovered are holds
-- (native.heldFields): read every HOVER_MS while open, and a world change or
-- the game's collector frees them without a word; IsValid on that memory is
-- a crash, a hold answers nil.
local windowEntry = require("native").heldFields("uw", "menu", "lastOver")

local function build(pc, mode)
    local wbl = StaticFindObject(WBL)
    local uw = wbl:Create(pc, StaticFindObject(USER_WIDGET), pc)
    local S = windowEntry {
        uw = uw, gen = gen, tab = 1, shown = nil, title = mode == "title",
        help = {},       -- widget address -> { heading, text } or a function
        hover = { static = {} }, -- set -> widgets whose hover shows their help
        action = {},     -- widget address -> action of a button of ours
        rows = {},       -- widget address -> selectable row
        sel = {},        -- page id -> address of its selected row
        sigs = {}, lists = {}, btn = {},
        tabs = {}, tabLines = {}, tabText = {},
        set = {},        -- setting key -> { w, kind, steps }
        preview = {},    -- setting key -> { canvas, shape } (drawPreviews)
        sliders = {},    -- { w, bar, lo, hi, v } (ui.slider)
        settle = 3,      -- hover ticks that set the sliders up again
        info = {}, infoText = {},
        lastRefresh = -100, lastOver = nil,
    }
    local ui = makeUi(S, pc, uw.WidgetTree)
    S.ui = ui
    -- The pages this game gets (a guest has no Save/Load).
    local pageDefs = {}
    for _, p in ipairs(S.title and M.titlePages() or M.PAGES) do
        if not p.only or p.only() then pageDefs[#pageDefs + 1] = p end
    end
    S.defs = pageDefs

    -- Frame: the world dimmed, a dark box in the middle.
    local root = ui.new("/Script/UMG.Overlay")
    uw.WidgetTree.RootWidget = root
    local dim = ui.new("/Script/UMG.Border")
    dim:SetBrushColor({ R = 0, G = 0, B = 0, A = 0.5 })
    local s = root:AddChildToOverlay(dim)
    s:SetHorizontalAlignment(0) s:SetVerticalAlignment(0)
    local size = ui.new("/Script/UMG.SizeBox")
    size:SetWidthOverride(WIDTH) size:SetHeightOverride(HEIGHT)
    s = root:AddChildToOverlay(size)
    s:SetHorizontalAlignment(2) s:SetVerticalAlignment(2)
    local frame = ui.new("/Script/UMG.Border")
    frame:SetBrushColor({ R = 0.004, G = 0.004, B = 0.004, A = 1 })
    frame:SetPadding({ Left = 14, Top = 14, Right = 14, Bottom = 14 })
    size:AddChild(frame)
    local col = ui.new("/Script/UMG.VerticalBox")
    frame:AddChild(col)

    -- Tabs, each with a line under it that marks the open one.
    local tabRow = ui.new("/Script/UMG.HorizontalBox")
    ui.pad(col:AddChildToVerticalBox(tabRow), 0, 0, 0, 6)
    for i, p in ipairs(pageDefs) do
        local t = ui.game("tab")
        local label = p.tab()
        t:SetText(FText(label), 0)
        local vb = ui.new("/Script/UMG.VerticalBox")
        vb:AddChildToVerticalBox(ui.boxed(t, 200, 50))
        local line = ui.new("/Script/UMG.Border")
        line:SetBrushColor({ R = 0.8, G = 0.8, B = 0.8, A = 1 })
        vb:AddChildToVerticalBox(ui.boxed(line, 200, 3))
        ui.pad(tabRow:AddChildToHorizontalBox(vb), 0, 0, 4, 0)
        S.tabs[i], S.tabLines[i], S.tabText[i] = t, line, label
    end

    -- Body: the pages on the left, the description on the right.
    local body = ui.new("/Script/UMG.HorizontalBox")
    ui.fill(col:AddChildToVerticalBox(body), 1)
    S.pages = ui.new("/Script/UMG.WidgetSwitcher")
    local ps = body:AddChildToHorizontalBox(S.pages)
    ui.fill(ps, 0.6) ui.pad(ps, 0, 0, 10, 0)
    S.det = ui.game("det")
    ui.fill(body:AddChildToHorizontalBox(S.det), 0.4)
    for _, k in ipairs(DETAILS_OFF) do pcall(function() S.det[k]:SetVisibility(COLLAPSED) end) end

    -- The footer: the open page's buttons (or Yes/Cancel while a question
    -- is asked), Close always.
    local footRow = ui.new("/Script/UMG.HorizontalBox")
    ui.pad(col:AddChildToVerticalBox(footRow), 0, 10, 0, 0)
    S.foot = ui.new("/Script/UMG.WidgetSwitcher")
    ui.fill(footRow:AddChildToHorizontalBox(S.foot), 1)
    for _, p in ipairs(pageDefs) do
        S.hover[p.id] = {}
        p.build(S, ui, ui.list())
    end
    local ask = ui.buttons({
        { label = "mp_cancel", action = "no", width = 200 },
        { label = "mp_cancel", action = "other", width = 280, keep = "other" },
        { label = "mp_cancel", action = "yes", width = 280, keep = "yes" },
    })
    S.btn.no = ask[1]
    -- A line to type (a name, an address, an invite code), with OK and
    -- Cancel, also in place of the page's buttons (askText).
    local inHb = ui.new("/Script/UMG.HorizontalBox")
    pcall(function() S.foot:AddChild(inHb):SetHorizontalAlignment(3) end)
    local input = cls("text") and ui.game("text")
    if input then
        pcall(function() inHb:AddChildToHorizontalBox(ui.boxed(input, INPUT_WIDTH, BUTTON_HEIGHT)) end)
        S.input = input
    end
    for _, b in ipairs({ { "mp_cancel", "no", 200 }, { "mp_ok", "textok", 200, "textok" } }) do
        local w = ui.game("btn")
        w:SetText(FText(T(b[1])), 0)
        ui.pad(inHb:AddChildToHorizontalBox(ui.boxed(w, b[3], BUTTON_HEIGHT)), 8, 0, 0, 0)
        S.action[w:GetAddress()] = b[2]
        if b[4] then S.btn[b[4]] = w end
        ui.help(w, T(b[1]), "")
    end
    local closeBtn = ui.game("btn")
    closeBtn:SetText(FText(T("mp_close")), 0)
    ui.pad(footRow:AddChildToHorizontalBox(ui.boxed(closeBtn, 200, BUTTON_HEIGHT)), 8, 0, 0, 0)
    ui.help(closeBtn, T("mp_close"), T("mp_d_close"))
    S.action[closeBtn:GetAddress()] = "close"
    return S
end

----------------------------------------------------------------------------
-- Behaviour

local function page(S) return S.defs[S.tab] end

local function refresh(S)
    S.lastRefresh = os.clock()
    for i, p in ipairs(S.defs) do
        local label = p.tab()
        if label ~= S.tabText[i] then
            S.tabText[i] = label
            pcall(function() S.tabs[i]:SetText(FText(label), 0) end)
        end
    end
    local p = page(S)
    if p and p.refresh then p.refresh(S) end
end

-- A question before something that cannot be undone: Yes and Cancel take the
-- place of the page's buttons until one is clicked or the tab changes.
-- otherText, otherFn: a second answer between the two (its text as it is shown).
local function ask(S, heading, question, yesLabel, fn, otherText, otherFn)
    S.question, S.textFn, S.otherwise = fn, nil, otherFn
    pcall(function() S.btn.yes:SetText(FText(T(yesLabel)), 0) end)
    if otherFn then
        pcall(function() S.btn.other:SetText(FText(otherText), 0) end)
        S.help[S.btn.other:GetAddress()] = { upper(heading), question }
    end
    showButton(S.btn.other, otherFn ~= nil)
    pcall(function() S.foot:SetActiveWidgetIndex(#S.defs) end)
    S.help[S.btn.yes:GetAddress()] = { upper(heading), question }
    S.help[S.btn.no:GetAddress()] = { upper(heading), question }
    show(S, upper(heading), question)
end

local function endQuestion(S)
    S.question, S.textFn, S.otherwise = nil, nil, nil
    pcall(function() S.foot:SetActiveWidgetIndex(S.tab - 1) end)
end

-- Before a world is loaded: which of the two, when its autosave is newer than its own
-- save (lobby.newerAutosave). load(name) gets the one picked. False: nothing to ask.
local function askNewer(S, label, name, lead, load)
    local auto, own = lobby.newerAutosave(name)
    if not auto then return false end
    local keep = T("mp_open") .. " > " .. T("mp_tab_saves") .. " > " .. T("mp_save")
    ask(S, label, (lead and lead .. "\n\n" or "") .. T("newer_question") .. "\n\n" .. T("newer_auto", when(auto.time)) .. "\n"
        .. T("newer_slot", when(own.time)) .. "\n\n" .. T("help_newer", keep),
        "mp_newer_auto", function() load(auto.name) end, label, function() load(name) end)
    return true
end

-- Leaving the world for another one: saved first (lobby.saveThen), and asked once more
-- when it could not be saved. Meanwhile the text stays, and the page's buttons wait: one
-- of them (Delete) comes up right where Yes was, under the pointer (seen 2026-12-29).
local function saveFirst(S, heading, yesLabel, fn)
    lobby.saveThen(fn, function()
        if W then ask(W, heading, T("leave_failed"), yesLabel, fn) else require("notice").saveFailed() end
    end)
    if lobby.leaving() then show(S, upper(heading), T("leave_saving")) end
end

-- A line to type: the text box with OK and Cancel in place of the page's
-- buttons; fn gets the text on OK.
local function askText(S, heading, text, hint, initial, max, fn)
    if not (S.input and S.input:IsValid()) then return end
    S.textFn = fn
    S.question, S.otherwise = nil, nil
    pcall(function() S.input.MaxTextLength = max or 80 end)
    pcall(function() S.input:SetHintText(FText(T(hint))) end)
    pcall(function() S.input:SetEditTextNoDelegate(FText(initial or "")) end)
    pcall(function() S.foot:SetActiveWidgetIndex(#S.defs + 1) end)
    for _, k in ipairs({ "textok", "no" }) do
        if S.btn[k] then S.help[S.btn[k]:GetAddress()] = { upper(heading), text } end
    end
    show(S, upper(heading), text)
    pcall(function() S.input.EditableTextBox:SetKeyboardFocus() end)
end

local function inputText(S)
    local ok, t = pcall(function() return S.input.EditableTextBox:GetText():ToString() end)
    return ok and t or ""
end

local function setTab(S, i)
    S.tab = i
    endQuestion(S)
    pcall(function() S.pages:SetActiveWidgetIndex(i - 1) end)
    for k, t in ipairs(S.tabs) do
        pcall(function() t:SetRenderOpacity(k == i and 1 or 0.7) end)
        pcall(function() S.tabLines[k]:SetVisibility(k == i and SELF_HIT or HIDDEN) end)
    end
    show(S, upper(S.tabText[i]), page(S).default())
    refresh(S)
end

local function tabIndex(S, id)
    for i, p in ipairs(S.defs) do if p.id == id then return i end end
end

local function hovered(S)
    for i, t in ipairs(S.tabs) do
        if t:IsValid() and t:IsHovered() then return "tab", i end
    end
    local id = page(S).id
    for _, set in ipairs({ "static", id }) do
        for _, w in ipairs(S.hover[set] or {}) do
            if w:IsValid() and w:IsHovered() then return "row", w end
        end
    end
end

local function helpOf(S, a)
    local h = S.help[a]
    if type(h) == "function" then return h() end
    if h then return h[1], h[2] end
end

-- over: the button clicked; a result shown for it stays while it is hovered.
local function act(S, action, over)
    local p = page(S).id
    if action == "close" then
        return M.close("close")
    elseif action == "other" then
        local fn = S.otherwise
        endQuestion(S)
        if fn then fn() end
    elseif action == "no" then
        endQuestion(S)
        show(S, upper(S.tabText[S.tab]), page(S).default())
    elseif action == "yes" then
        local fn = S.question
        endQuestion(S)
        if fn then fn() end
    elseif action == "textok" then
        local fn, text = S.textFn, inputText(S)
        endQuestion(S)
        if fn then fn(text) end
    elseif page(S).act then
        -- titlewin's pages handle their own buttons.
        page(S).act(S, action, over)
    elseif action == "apply" then
        local set = S.title and hostset.setOwnMany or hostset.setMany
        local values = pendingValues(S)
        -- A guest's hostset takes nothing; marks takes its own keys only.
        local own, changed = marks.setMany(values), set(values)
        for _, key in ipairs(worldchat.setMany(values)) do own[#own + 1] = key end
        for _, key in ipairs(chatview.setMany(values)) do own[#own + 1] = key end
        local busy = values.mycolour and values.mycolour > 0 and colourHolder(values.mycolour)
        if busy then
            -- Kept as the wish: lobby.lua asks again until it is free.
            show(S, upper(T("mp_mycolour")), T("mp_colour_busy", playerName(busy)))
        else
            show(S, upper(T("mp_tab_settings")), T(#changed > 0 and "mp_applied" or #own > 0 and "mp_applied_own" or "mp_unchanged"))
        end
        S.pinnedOn = over
    elseif action == "reset" then
        for key, r in pairs(S.set) do setWidget(r, keeper(key).DEFAULTS[key]) end
    elseif action == "retry" then
        faults.retry()
    elseif action == "unmute" then
        show(S, upper(T("mp_unmute")), T("mp_unmuted", worldchat.unmuteAll()))
        S.pinnedOn = over
    elseif action == "mark" and p == "players" then
        local d = selected(S, "players")
        local name = d and d.slot ~= mySlot() and lobby.nameOf(d.slot)
        if not name then return end
        marks.setHidden(name, not marks.isHidden(name))
        show(S, upper(name), T(marks.isHidden(name) and "mp_p_mark_off" or "mp_p_mark_on"))
        S.pinnedOn = over
    elseif action == "kick" and p == "players" and canKick(S) then
        local slot = selected(S, "players").slot
        local name = playerName(slot)
        ask(S, name, T("mp_kick_q", name), "mp_kick_yes", function()
            if hostset.kickNow(slot) then show(S, upper(name), T("mp_kicked", name)) end
        end)
    elseif action == "save" and p == "saves" then
        local d = selected(S, "saves")
        if not (d and d.kind == "slot") then return end
        local function doSave()
            S.saveAsked = true
            lobby.saveNow("Slot" .. d.n)
        end
        -- Always asked once (user 2026-12-09). Into another slot the world
        -- moves there: that slot is the one played from then on (lobby.saveNow).
        local home = lobby.home()
        local head = T("slot_name", d.n)
        if d.name and home and home:lower() == d.name:lower() then
            ask(S, head, T("mp_save_here_q", d.n), "mp_save_ok", doSave)
        elseif d.name then
            ask(S, head, T("mp_save_q", d.n, d.n), "mp_save_yes", doSave)
        else
            ask(S, head, T("mp_save_new_q", d.n, d.n), "mp_save_ok", doSave)
        end
    elseif action == "load" and p == "saves" then
        local d = selected(S, "saves")
        if not (d and d.name) then return end
        local label = d.kind == "slot" and T("slot_name", d.n) or lobby.displayName(d.name)
        local function load(name)
            saveFirst(S, label, "mp_load_yes", function()
                log("Multiplayer window: loading %s", name)
                lobby.loadWorld(name)
            end)
        end
        if askNewer(S, label, d.name, T("mp_load_q", label), load) then return end
        ask(S, label, T("mp_load_q", label), "mp_load_yes", function() load(d.name) end)
    elseif action == "delete" and p == "saves" then
        -- A slot or an autosave, not the world being played (user
        -- 2026-12-09: a new world could only go into an empty slot). coopnet
        -- moves the file to CoopWorlds/.deleted, so it can be fetched back by hand.
        local d = selected(S, "saves")
        if not (d and d.name) or isPlayed(d.name) then return end
        local label = d.kind == "slot" and T("slot_name", d.n) or lobby.displayName(d.name)
        ask(S, label, T("mp_delete_q", label), "mp_delete_yes", function()
            log("Multiplayer window: deleting %s", d.name)
            lobby.deleteWorld(d.name)
            show(S, upper(T("mp_tab_saves")), T("mp_deleted", label))
            S.pinnedOn = S.btn.delete and S.btn.delete:GetAddress()
        end)
    elseif action == "invite" and p == "friends" then
        local e = invitable(S)
        if not e then return end
        log("Multiplayer window: inviting %s", e.id)
        net.send("steam", "invite", e.id)
        show(S, upper(e.name), T("mp_inviting", e.name))
        S.pinnedOn = over
    elseif action == "accept" and p == "friends" then
        local d = selected(S, "friends")
        if not (d and d.kind == "req") then return end
        friendsMod().approve(d.id)
    elseif action == "frefresh" and p == "friends" then
        if not friendsMod().refresh() then return end
        S.refreshAsked = true
        show(S, upper(T("mp_refresh")), T("mp_refreshing"))
        S.pinnedOn = over
    elseif action == "fjoin" and p == "friends" then
        local e = joinableFriend(S)
        if not e then return end
        log("Multiplayer window: joining %s", e.id)
        M.close("start")
        lobby.join(e.id)
    elseif action == "add" and p == "friends" then
        local d = selected(S, "friends")
        if d and d.kind == "steam" then
            friendsMod().addId(d.id, d.name)
            show(S, upper(d.name), T("mp_befriended", d.name))
            S.pinnedOn = over
            return
        end
        askText(S, T("mp_add"), T("mp_add_q"), "id_hint", "", 80, function(text)
            if text:gsub("%s", "") == "" then return end
            -- coopnet reads the code; a wrong one comes back as the
            -- friends' message (refreshFriends), a right one as a new row.
            friendsMod().message = nil
            friendsMod().add(text)
            S.addAsked = true
            show(S, upper(T("mp_add")), T("mp_adding"))
        end)
    elseif action == "copy" and p == "friends" then
        lobby.copyInvite()
        S.copiedUntil = os.time() + COPIED_SECONDS
    elseif action == "befriend" and p == "friends" then
        local d = selected(S, "friends")
        if not (d and d.kind == "steam") then return end
        -- The request goes straight to the Steam id: no invite code.
        friendsMod().addId(d.id, d.name)
        show(S, upper(d.name), T("mp_befriended", d.name))
        S.pinnedOn = over
    elseif action == "unfriend" and p == "friends" then
        local d = selected(S, "friends")
        if d and d.kind == "req" then
            friendsMod().decline(d.id)
            return
        end
        local e = d and d.kind == "friend" and friendsMod().entries[d.id]
        if not e then return end
        local id = e.id
        ask(S, e.name, T("mp_unfriend_q", e.name), "mp_unfriend_yes", function()
            friendsMod().remove(id)
        end)
    elseif action == "new" and p == "saves" then
        local d = selected(S, "saves")
        if not (d and d.kind == "slot" and not d.name) then return end
        ask(S, T("slot_name", d.n), T("mp_new_q", d.n), "mp_new_yes", function()
            saveFirst(S, T("slot_name", d.n), "mp_new_yes", function()
                lobby.newWorldFromGame("Slot" .. d.n)
            end)
        end)
    elseif action == "selfrespawn" then
        ask(S, upper(T("mp_respawn")), T("mp_respawn_q"), "mp_respawn_yes", function()
            local res = require("death").suicide()
            if res == "ok" then
                M.close("respawn")
            else
                show(S, upper(T("mp_respawn")), T(res == "dead" and "mp_respawn_dead" or "mp_respawn_fail"))
                S.pinnedOn = over
            end
        end)
    elseif action == "unstuck" then
        local res = M.unstuck()
        show(S, upper(T("unstuck")), T("unstuck_" .. res))
        S.pinnedOn = over
    elseif action == "send" and p == "help" then
        local text = reportText(S)
        -- A crash of the last run is reported also without a word.
        local crash = S.title and bugreport.pendingCrash
        if text:gsub("%s", "") == "" and not crash then
            show(S, upper(T("mp_sec_report")), T("mp_report_empty"))
        elseif bugreport.canSend() then
            bugreport.send(S.title and bugreport.which() or "now", text:sub(1, REPORT_MAX * 4))
            S.reporting = true
        end
        S.pinnedOn = over
    elseif action == "dontsend" and p == "help" then
        bugreport.dismiss()
        show(S, upper(T("mp_sec_crash")), T("mp_crash_dropped"))
        S.pinnedOn = over
    end
    -- A load or a new world closed the window (beforeTravel).
    if W == S then refresh(S) end
end

-- Free a stuck boat (boat.unstuck): "ok", "nodrive" or "fail".
function M.unstuck()
    local ok, res = pcall(function() return require("boat").unstuck() end)
    if not ok then
        log("Multiplayer window: free the boat: %s", tostring(res))
        return "fail"
    end
    return res
end

-- Whether the window and the pause menu under it are still there.
local function alive(S)
    local uw = S.uw
    if not (uw and uw:IsInViewport()) then return false, "window gone" end
    local m = S.menu
    if not m then return false, "menu gone" end
    local p = m:GetParent()
    if not ((p and p:IsValid()) or m:IsInViewport()) then return false, "menu closed" end
    return true
end

-- While a line is asked for, the text box keeps the keyboard.
local function inputTick(S)
    local inner = S.input and S.input:IsValid() and S.input.EditableTextBox
    if not inner then return end
    local okF, has = pcall(function() return inner:HasKeyboardFocus() end)
    if okF and not has then pcall(function() inner:SetKeyboardFocus() end) end
end

local function hoverLoop(myGen)
    if not W or W.gen ~= myGen then return end
    local ok, err = pcall(function()
        local okA, why = alive(W)
        if not okA then return M.close(why) end
        local kind, w = hovered(W)
        if kind == "row" then
            local a = w:GetAddress()
            W.lastOver, W.lastOverAt = w, os.clock()
            if W.pinnedOn ~= a and not lobby.leaving() then
                W.pinnedOn = nil
                local h, d = helpOf(W, a)
                if h then show(W, h, d) end
            end
        elseif kind == "tab" then
            W.lastOver = nil
        end
        if W.settle > 0 then
            W.settle = W.settle - 1
            settleSliders(W, W.settle == 0)
        end
        -- A choice on the Settings page shows at once, Apply too.
        local picked = page(W).id == "settings" and drawPreviews(W)
        if picked or os.clock() - W.lastRefresh >= REFRESH then refresh(W) end
        if page(W).id == "help" and not W.textFn then typingTick(W) end
        if W.textFn then inputTick(W) end
    end)
    if not ok then
        log.error("Multiplayer window error: %s", tostring(err))
        return M.close("error")
    end
    if W and W.gen == myGen then ExecuteInGameThreadWithDelay(HOVER_MS, function() hoverLoop(myGen) end) end
end

function M.isOpen() return W ~= nil end

-- Whether friends.lua should ask the friends for their state (main.lua):
-- while the Friends page is on screen.
function M.friendsOpen() return W ~= nil and page(W).id == "friends" end

-- From the pause menu (pausemenu.lua, game thread): the window over the open
-- pause menu, on the page tabId ("players" when nil). From the title screen's
-- main menu (menu.lua) with mode "title" ("join" first).
function M.open(menu, tabId, mode)
    if W then return end
    local pc = localPC()
    gen = gen + 1
    local okB, S = pcall(build, pc, mode)
    if not okB then
        log.error("Multiplayer window error: %s", tostring(S))
        return
    end
    -- The title menu may still be hidden from a host start that did not go.
    S.menu, S.menuVis = menu, S.title and VISIBLE or menu:GetVisibility()
    S.uw:AddToViewport(Z_ORDER)
    W = S
    settleSliders(S, false)
    pcall(function() menu:SetVisibility(HIDDEN) end)
    S.openedAt = os.clock()
    local okK, n = pcall(blockKeys, true)
    if not okK then log.error("Multiplayer window: key block: %s", tostring(n)) end
    setTab(S, tabIndex(S, tabId or (S.title and "join" or "players")) or 1)
    log("Multiplayer window opened (%s)", S.title and "title" or tostring(lobby.role()))
    hoverLoop(S.gen)
end

function M.close(why)
    local S = W
    if not S then return end
    W = nil
    M.lastClose = why
    local uw = S.uw
    if uw then pcall(function() uw:RemoveFromParent() end) end
    local okK, err = pcall(blockKeys, false)
    if not okK then log.error("Multiplayer window: key block: %s", tostring(err)) end
    local menu = S.menu
    if menu and why ~= "host" then
        pcall(function() menu:SetVisibility(S.menuVis or VISIBLE) end)
    end
    -- The title menu takes its page from why (menu.lua), at once.
    if S.title and M.onTitleClose then pcall(M.onTitleClose, why) end
    log.debug("Multiplayer window closed (%s)", tostring(why))
end

-- Is this click the second on the row of data d? By what the row stands for,
-- not its widget: the list may be made anew between the two.
function M.secondClick(S, page, d, t)
    local id = table.concat({ page, tostring(d.kind), tostring(d.id or d.addr) }, "|")
    local was = S.clicked
    if was and was.id == id and t - was.at <= DOUBLE_CLICK then
        S.clicked = nil
        return true
    end
    S.clicked = { id = id, at = t }
    return false
end

-- coopnet's mouse line (main.lua): a click on a tab, a row or a button of
-- ours. Another player's line is dropped, as in pausemenu.lua.
function M.mouse(msg)
    if not W or msg.from or msg[3] ~= "1" then return end
    local S = W
    local ok, err = pcall(function()
        local kind, w = hovered(S)
        -- Gone from under the pointer a moment ago: the click was meant for it.
        if not kind and S.lastOver and os.clock() - (S.lastOverAt or 0) <= CLICK_GRACE then
            kind, w = "row", S.lastOver
        end
        if kind == "tab" then
            if w ~= S.tab then setTab(S, w) end
        elseif kind == "row" then
            local a = w:GetAddress()
            if S.rows[a] then
                -- An open question was about the row picked before.
                if S.question or S.textFn then endQuestion(S) end
                selectRow(S, w)
                local h, d = helpOf(S, a)
                if h then show(S, h, d) end
                local def, data = page(S), S.rows[a].data
                refresh(S)
                -- A double click on a host joins it, where the Join button would.
                if def.double and M.secondClick(S, def.id, data, os.clock()) then
                    local action = def.double(S, data)
                    if action then act(S, action, a) end
                end
                return
            end
            local action = S.action[a]
            local okE, enabled = pcall(function() return w:GetIsEnabled() end)
            if action and not (okE and enabled == false) then act(S, action, a) end
        end
    end)
    if not ok then log.error("Multiplayer window error: %s", tostring(err)) end
end

-- Left the world or the session: the window goes with it.
function M.reset()
    if W then M.close("world left") end
end

-- Right before this game leaves its world (lobby, hostlost, resync): the
-- window closed while its widgets, the pause menu and the input mappings
-- are still whole. Left open, its timer reached into the world being torn
-- down and the game crashed (load of the current slot, 2026-12-09).
function M.beforeTravel()
    require("chat").beforeTravel()
    if W then M.close("world change") end
end

M.upper = upper
M.valueText = valueText
M.distanceText = distanceText

-- What titlewin.lua's pages build and act with.
function M.kit()
    return {
        upper = upper, show = show, setEntry = setEntry, enable = enable, showButton = showButton,
        selectRow = selectRow, selected = selected, ask = ask, askNewer = askNewer, askText = askText,
        when = when, SLOTS = SLOTS, slotWorld = slotWorld, originName = originName,
        log = log, lobby = lobby, close = M.close,
    }
end

function M.init(logFn, localPCFn, lobbyModule)
    log, localPC, lobby = log.of(logFn), localPCFn, lobbyModule
    if RegisterKeyBind and Key and Key.ESCAPE then
        local okK, errK = pcall(RegisterKeyBind, Key.ESCAPE, function()
            ExecuteInGameThread(function()
                if W and os.clock() - (W.openedAt or 0) > OPEN_GRACE then M.close("esc") end
            end)
        end)
        if not okK then log.error("Multiplayer window: could not bind Esc: %s", tostring(errK)) end
    end
end

return M
