-- The in-game (Esc) menu in multiplayer. The game's Save opens its slot list,
-- which writes singleplayer slots, and Load from file loads a singleplayer
-- world; both are hidden. The host gets Save…, a page with the ten multiplayer
-- slots to save into (user 2026-11-30), and Load world…, the slots and the
-- autosaves. A guest saves nothing: the host's world is the one that counts.
-- Everyone gets Players, the list of who is in the session (lobby's roster)
-- with each player's round trip, link state and time in the session.
-- When the worlds have drifted apart (drift.lua, with its hints on) a row
-- above Report says so; clicking it opens the report page. The pause menu is
-- the only place the mod shows text in a world (see overview.lua), so the hint
-- is there and nowhere else.
-- Host settings… (hostset.lua) is a page of rows like the others: on the host
-- a click on a setting steps it to its next value (the label is the value),
-- a guest gets the same rows read only. On the host's Players page a guest's
-- row is the kick: the first click asks, a second within a few seconds kicks.
-- A Steam invite that came while in the world (friends.lua keeps it for the
-- title screen) gets a row on top, the in-game notice for it: who, and how long
-- it is still good. The row does nothing when clicked; joining is only done
-- from the title screen's "Join <name>", never by itself.
local M = {}
local T = require("text")
local notice = require("notice")
local net = require("net")
local bugreport = require("bugreport")
local overview = require("overview")
local drift = require("drift")
local hostset = require("hostset")
local faults = require("faults")
local friends = require("friends")
local dbg = require("dbg")
local dlog = dbg.log

local BTN_CLASS = "/Game/UI/Focusable/BP_FocusableButton.BP_FocusableButton_C"
local BOX_CLASS = "/Game/UI/Focusable/BP_FocusableTextBox.BP_FocusableTextBox_C"
local WBL = "/Script/UMG.Default__WidgetBlueprintLibrary"
local RF_CLASS_DEFAULT = 0x10
local VISIBLE, COLLAPSED = 0, 1

local log, localPC, lobby
local doneFor            -- address of the menu we changed
local ours = {}          -- address -> action
local hoverWas, pending
-- When tick() last saw the menu open, and when the pending click was made.
-- tick() only runs in a settled world, the mouse line always: a click on the
-- title screen or during a load was kept (the button hovered last, Load world
-- for instance) and ran in the next world, which now sends up to seven guests
-- through the title screen once more. Nothing older than STALE seconds counts.
local seenAt, pendingAt = -100, -100
local STALE = 3
local shown = {}         -- address -> the label a button of ours shows
local resultWas, resultAt = nil, 0
local RESULT_SECONDS = 5
-- Load world… opens a page in the same panel listing the multiplayer worlds
-- (user 2026-11-21); picking one loads it and the guest follows.
local page = "main"
local made = {}          -- address -> true for every button the mod put in the panel
local hidden = {}        -- address -> visibility of a game button hidden on the list page
local listSig
local boxAddr, focusBox     -- the report text box, while the report page is open
local focusLog = false
local boxLost, boxLen = 0, 0  -- focus losses and text length on the open report page
-- Keys read by coopnet while the report page is open (report efbd 2026-12-05: the box
-- had the focus at each click but lost it every tick and took no keys). Used only
-- while the game itself puts nothing in the box. coopnet reads keys only for 3 s after
-- the last typing|1 (a lease), so it is sent again every TYPING_RENEW seconds; any way
-- out of the world ends the lease without a typing|0 (audit #11).
local typingSent, keyQueue, gameTyped, typingAt = false, {}, false, -100
local TYPING_RENEW = 1
local KEY_WAIT = 0.15
local MAX_LEN = 200
local SLOTS = 10
-- The drifting domains the drift row was made for, kept for its label once
-- the drift is over while the menu stays open.
local driftText
-- Free a stuck boat (boat.unstuck, user 2026-12-08): the first click asks, a
-- second within CONFIRM seconds moves the boat; the row then says how it went
-- for SHOW seconds.
local UN = { armedAt = -100, result = nil, at = -100, CONFIRM = 4, SHOW = 5 }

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
local MENU_SEARCH_GAP = 0.5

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
        if dbg.on then
            for _, m in ipairs(found) do
                pcall(function()
                    local p = m:GetParent()
                    dlog("pausmeny hittad: %s synlig %s i vy %s förälder %s", m:GetFullName(), tostring(m:IsVisible()),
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

local function slotTime(n)
    for _, w in ipairs(lobby.worlds) do
        if w.name:lower() == ("slot" .. n) and w.time then return os.date("%Y-%m-%d %H:%M", w.time) end
    end
end

-- Save… until a save is asked for, then how it went for a few seconds.
local function saveLabel()
    local r = lobby.saveResult
    if r ~= resultWas then resultWas, resultAt = r, os.time() end
    if r == "saving" then return T("saving", lobby.displayName(lobby.world())) end
    if r and os.time() - resultAt < RESULT_SECONDS then
        return r == "saved" and T("saved", lobby.displayName(lobby.world())) or T("save_failed")
    end
    return T("save_game")
end

-- The invite row counts down (m:ss): one SetText a second at most, as
-- pollHover writes every label once a second anyway.
local function inviteLabel()
    local left = friends.inviteLeft()
    if left <= 0 then return T("invite_over") end
    return T("invite_held", friends.inviteName() or T("invite_someone"), left // 60, left % 60)
end

local function labelOf(action)
    if action == "save" then return saveLabel() end
    if action == "invite" then return inviteLabel() end
    if action == "load" then return T("load_list") end
    if action == "autos" then return T("autosaves") end
    if action == "noautos" then return T("no_autosaves") end
    local into = tonumber(action:match("^s:(%d+)$"))
    if into then return T("slot", into, slotTime(into) or T("empty")) end
    if action == "back" then return T("back") end
    if action == "report" then return T("report_bug") end
    if action == "drift" then
        driftText = drift.hint() or driftText or ""
        return T("drift_hint", driftText)
    end
    if action == "players" then return T("players", lobby.playerCount(), net.max or lobby.MAX_PLAYERS) end
    if action == "hset" then return T("host_settings") end
    if action == "unstuck" then
        local t = os.clock()
        if UN.result and t - UN.at < UN.SHOW then return T("unstuck_" .. UN.result) end
        if t - UN.armedAt <= UN.CONFIRM then return T("unstuck_confirm") end
        return T("unstuck")
    end
    local key = action:match("^hs:(%w+)$")
    if key then return hostset.label(key) end
    if action == "khint" then return T("kick_hint") end
    local slot = tonumber(action:match("^p:(%d+)$"))
    if slot and hostset.armed(slot) then
        local name = lobby.nameOf(slot)
        return T("kick_confirm", (name and name ~= "") and name or T("player_n", slot))
    end
    if slot then
        -- Slot, name, round trip, link state and time in the session
        -- (overview.lua). The row is rebuilt at most once a second and
        -- pollHover writes a label only when its text changed, so this is at
        -- most one SetText per row and second.
        return overview.row(slot)
    end
    if action == "send" then return bugreport.status() ~= "" and bugreport.status() or T("send") end
    local empty = tonumber(action:match("^e:(%d+)$"))
    if empty then return T("slot", empty, T("empty")) end
    local name = action:match("^w:(.*)$") or action
    local n = tonumber(name:match("^[Ss]lot(%d+)$"))
    if not n then return lobby.displayName(name) end
    for _, w in ipairs(lobby.worlds) do
        if w.name == name and w.time then return T("slot", n, os.date("%Y-%m-%d %H:%M", w.time)) end
    end
    return "Slot " .. n
end

-- Buttons the mod made earlier are taken out first, so a menu the game opens
-- again never gets them twice.
local function removeMade(panel)
    for _, w in ipairs(children(panel)) do
        if made[w:GetAddress()] then panel:RemoveChild(w) end
    end
    made, ours, shown, boxAddr, focusBox = {}, {}, {}, nil, false
end

local function restoreHidden(panel)
    for _, w in ipairs(children(panel)) do
        local v = hidden[w:GetAddress()]
        if v ~= nil then pcall(function() w:SetVisibility(v) end) end
    end
    hidden = {}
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

-- Our buttons take the place of Save: the buttons from Save down are taken
-- out and put back after them (UMG has no insert).
local function change(menu)
    local save = menu.SaveBtn
    local panel = save:GetParent()
    removeMade(panel)
    restoreHidden(panel)
    page = "main"
    save:SetVisibility(COLLAPSED)
    pcall(function() menu.LoadFromFileBtn:SetVisibility(COLLAPSED) end)
    local actions = lobby.role() == "host" and { "save", "load", "players", "hset", "unstuck", "report" } or { "players", "hset", "unstuck", "report" }
    -- Checked when the menu opens: a drift is no news that must appear while
    -- the menu is up.
    local okD, hint = pcall(drift.hint)
    if okD and hint then
        driftText = hint
        table.insert(actions, #actions, "drift")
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

-- The ten multiplayer slots as on the Host page (user 2026-11-21): a slot's
-- world is loaded, an empty slot makes a new world there (user 2026-11-23).
-- Other named worlds are not listed.
local function worldList()
    local byNo = {}
    for _, w in ipairs(lobby.worlds) do
        local n = tonumber(w.name:match("^[Ss]lot(%d+)$"))
        if n and n >= 1 and n <= SLOTS then byNo[n] = w.name end
    end
    local out = {}
    for n = 1, SLOTS do out[#out + 1] = byNo[n] and ("w:" .. byNo[n]) or ("e:" .. n) end
    out[#out + 1] = "autos"
    return out
end

-- The newest autosaves of all worlds (coopnet keeps five).
local function autoList()
    local out = {}
    for _, w in ipairs(lobby.autosaves()) do out[#out + 1] = "w:" .. w.name end
    return out
end

-- Save…: the ten slots; the slot's date shows what is written over.
local function saveList()
    local out = {}
    for n = 1, SLOTS do out[#out + 1] = "s:" .. n .. ":" .. (slotTime(n) or "") end
    return out
end

-- Who is in the session, by slot (the host first): a row each, this game's
-- own too. On a guest the rows do nothing when clicked; on the host a guest's
-- row kicks after a second click, which the last line says.
local function playerList()
    local out = {}
    local guests = false
    for slot = 1, lobby.MAX_PLAYERS do
        if lobby.players[slot] then
            out[#out + 1] = "p:" .. slot
            if slot ~= net.HOST then guests = true end
        end
    end
    if guests and lobby.role() == "host" then out[#out + 1] = "khint" end
    return out
end

-- Host settings…: the rows hostset.lua names.
local function settingsList()
    local out = {}
    for i, k in ipairs(hostset.rows(lobby.role() == "host")) do out[i] = "hs:" .. k end
    return out
end

local LISTS = { list = worldList, autos = autoList, save = saveList, players = playerList, hset = settingsList }

local function hideAll(panel)
    for _, w in ipairs(children(panel)) do
        local a = w:GetAddress()
        if hidden[a] == nil then hidden[a] = w:GetVisibility() end
        w:SetVisibility(COLLAPSED)
    end
end

local function showList(menu, which)
    which = which or "list"
    local panel = menu.SaveBtn:GetParent()
    local slot = slotOf(menu.ContinueBtn)
    removeMade(panel)
    hideAll(panel)
    local entries = LISTS[which]()
    if which == "autos" and #entries == 0 then
        addButton(menu, panel, "noautos", slot)
    end
    for _, action in ipairs(entries) do addButton(menu, panel, action:match("^(s:%d+)") or action, slot) end
    addButton(menu, panel, "back", slot)
    listSig = table.concat(entries, "|")
    page = which
end

-- A text box and Send: the report covers this session (which games' logs go
-- into it is bugreport.lua's matter).
local function showReport(menu)
    local panel = menu.SaveBtn:GetParent()
    local slot = slotOf(menu.ContinueBtn)
    removeMade(panel)
    hideAll(panel)
    local box = StaticFindObject(WBL):Create(menu, StaticFindObject(BOX_CLASS), localPC())
    if box and box:IsValid() then
        pcall(function() box.MaxTextLength = 200 end)
        applySlot(panel:AddChild(box), slot)
        pcall(function() box:SetHintText(FText(T("report_hint"))) end)
        box:SetVisibility(VISIBLE)
        made[box:GetAddress()] = true
        boxAddr, focusBox = box:GetAddress(), true
        boxLost, boxLen = 0, 0
        keyQueue, gameTyped = {}, false
    end
    for _, action in ipairs({ "send", "back" }) do addButton(menu, panel, action, slot) end
    page = "report"
end

local function reportBox(menu)
    for _, w in ipairs(children(menu.SaveBtn:GetParent())) do
        if w:GetAddress() == boxAddr then return w end
    end
end

local function typedReport(menu)
    local w = reportBox(menu)
    local ok, text = pcall(function() return w.EditableTextBox:GetText():ToString() end)
    return ok and text or ""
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
            -- Only a label that changed is written (a name, the player count,
            -- Saving…): with a row per player that is up to a dozen buttons.
            local label = labelOf(ours[a])
            if (all or shown[a] ~= label) and pcall(function() w:SetText(FText(label), 0) end) then shown[a] = label end
        end
    end
    hoverWas = hovered
end

-- coopnet's own line (the left mouse button, straight from Windows); net.lua
-- drops one that another player sent, and it is checked here too.
function M.mouse(msg)
    if msg.from or msg[3] ~= "1" or not doneFor then return end
    if os.clock() - seenAt > STALE then return end
    -- What is hovered is asked now: tick() takes turns with the other world
    -- modules, which get slower with more players, and its last look could be
    -- a second old (the mouse moved from a slot to Back meanwhile, and the
    -- slot was saved over or loaded for everyone). This runs on the game thread.
    local okM, menu = pcall(findMenu)
    if not (okM and menu) then return end
    if not pcall(pollHover, menu) then return end
    dlog("pausmeny: klick, över %s", hoverWas and tostring(ours[hoverWas]) or "-")
    if hoverWas and ours[hoverWas] then pending, pendingAt = ours[hoverWas], os.clock() end
    -- Players clicked the report box again and again without it taking text (three
    -- reports 2-4/12, not on the bench): every click off our buttons focuses it again.
    if boxAddr and not (hoverWas and ours[hoverWas]) then focusBox, focusLog = true, true end
end

-- Leaving the world or the session: nothing hovered or clicked carries over
-- (what tick() does when the menu is closed; made and hidden stay, they are
-- needed to put a menu that is still there back in order).
function M.reset()
    doneFor, ours, hoverWas, pending, boxAddr, focusBox = nil, {}, nil, nil, nil, false
    seenAt = -100
end

-- Keys typed into the report box must not also work as the mod's key binds.
function M.typing() return boxAddr ~= nil end

-- For the offline tests (luatests/test_invite.py): a row's label.
M.labelOf = function(action) return labelOf(action) end

-- The test bench opens the report page as the Report button does.
function M.openReport() pending = "report" end
function M.press(action) pending = action end

-- A click on the "Free a stuck boat" row (the label follows in pollHover).
function M.unstuckClick()
    local t = os.clock()
    if t - UN.armedAt <= UN.CONFIRM and t >= UN.armedAt then
        UN.armedAt = -100
        local ok, res = pcall(function() return require("boat").unstuck() end)
        UN.result, UN.at = ok and res or "fail", t
        if not ok then log("pausmeny: lossa båten: %s", tostring(res)) end
    else
        UN.armedAt, UN.result = t, nil
    end
end

-- coopnet's own typed key (key|0|<cp>); one from another player is dropped
-- by net.lua and here, as for mouse.
function M.key(msg)
    if msg.from then return end
    if boxAddr and not gameTyped then keyQueue[#keyQueue + 1] = { cp = tonumber(msg[3]), t = os.clock() } end
end

-- Backspace and P are bound to the pause menu (IA_Action_PauseMenu) and Backspace to
-- IA_Menu_Back. When the report box did not hold the keyboard itself, Backspace and P closed
-- the menu mid-sentence (Zanek31 2026-12-07). They are ignored while the page is open;
-- Escape still closes it.
local BLOCK_CTX = { IMC_Character_Action_Keyboard = true, IMC_Menu_Keyboard = true }
local BLOCK_KEYS = { BackSpace = true, P = true }
local function blockMenuKeys(on)
    local n = 0
    for _, ctx in ipairs(FindAllOf("InputMappingContext") or {}) do
        if ctx:IsValid() and BLOCK_CTX[ctx:GetFName():ToString()] then
            local m = ctx.DefaultKeyMappings.Mappings
            for i = 1, #m do
                if BLOCK_KEYS[m[i].Key.KeyName:ToString()] then m[i].bShouldBeIgnored = on n = n + 1 end
            end
        end
    end
    FindFirstOf("EnhancedInputLocalPlayerSubsystem"):RequestRebuildControlMappings(
        { bIgnoreAllPressedKeysUntilRelease = false, bForceImmediately = true, bNotifyUserSettings = false }, 0)
    log("pausmeny: Backspace och P %s (%d)", on and "stänger inte menyn" or "tillbaka", n)
end

local function setTyping(on)
    if on == typingSent and not (on and os.clock() - typingAt >= TYPING_RENEW) then return end
    local changed = on ~= typingSent
    typingSent = on
    if on then typingAt = os.clock() end
    pcall(net.send, "typing", on and "1" or "0")
    -- Only when it changes, not with each renewal of the lease.
    if changed then
        local ok, err = pcall(blockMenuKeys, on)
        if not ok and log then log("pausmeny: tangentspärr: %s", tostring(err)) end
    end
end

-- For the offline tests (luatests/test_typing_lease.py): the report page needs widgets.
M.setTyping = function(on) return setTyping(on) end

-- The queued keys go into the box once they have waited KEY_WAIT without the game
-- typing them itself.
local function applyKeys(w, text)
    if gameTyped or #keyQueue == 0 or os.clock() - keyQueue[1].t < KEY_WAIT then return end
    for _, k in ipairs(keyQueue) do
        if k.cp == 8 then
            local last = utf8.offset(text, -1)
            if last then text = text:sub(1, last - 1) end
        elseif k.cp and utf8.len(text) < MAX_LEN then
            text = text .. utf8.char(k.cp)
        end
    end
    keyQueue = {}
    local ok, err = pcall(function() w.EditableTextBox:SetText(FText(text)) end)
    if not ok then log("pausmeny: text via coopnet: %s", tostring(err)) end
    return ok
end

function M.init(logFn, localPCFn, lobbyModule)
    log, localPC, lobby = logFn, localPCFn, lobbyModule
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
                if dbg.on then dlog("spellistan med sparplatser dold i multiplayer: %s", w:GetFName():ToString()) end
            end
        end)
    end
end

-- The pause menu was seen open within the last moment (boat.lua carries the
-- character with a moving boat then). tick() runs in turns with the other
-- world modules, so the window is generous.
local OPEN_WINDOW = 1.5
function M.isOpen() return os.clock() - seenAt < OPEN_WINDOW end

-- Runs in the world while a multiplayer role is set.
function M.tick()
    pcall(hideSaveNotices)
    pcall(blockSlotLists)
    local menu = findMenu()
    if not menu then
        doneFor, ours, hoverWas, pending, boxAddr, focusBox = nil, {}, nil, nil, nil, false
        setTyping(false)
        return
    end
    seenAt = os.clock()
    local a = menu:GetAddress()
    if doneFor ~= a then
        doneFor = a
        local ok, err = pcall(change, menu)
        if not ok then log("pausmeny-fel: %s", tostring(err)) end
        dlog("pausmeny: Save/Load dolda (%s)", tostring(lobby.role()))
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
    if act == "save" or act == "load" or act == "autos" then
        lobby.refresh()
        local which = act == "save" and "save" or act == "load" and "list" or "autos"
        local ok, err = pcall(showList, menu, which)
        if not ok then log("pausmeny-lista-fel: %s", tostring(err)) end
    elseif act == "players" or act == "hset" then
        local ok, err = pcall(showList, menu, act)
        if not ok then log("pausmeny-lista-fel: %s", tostring(err)) end
    elseif act and act:sub(1, 3) == "hs:" then
        -- The label shows the new value with the next pollHover below.
        local key = act:sub(4)
        if key == "retry" then
            faults.retry()
        else
            hostset.cycle(key)
        end
    elseif act == "unstuck" then
        M.unstuckClick()
    elseif act and act:sub(1, 2) == "p:" then
        if lobby.role() == "host" then hostset.click(act:sub(3)) end
    elseif act and act:sub(1, 2) == "s:" then
        lobby.saveNow("Slot" .. act:sub(3))
        local ok, err = pcall(change, menu)
        if not ok then log("pausmeny-fel: %s", tostring(err)) end
    elseif act == "back" then
        local ok, err = pcall(change, menu)
        if not ok then log("pausmeny-fel: %s", tostring(err)) end
    elseif act == "report" or act == "drift" then
        bugreport.reset()
        local ok, err = pcall(showReport, menu)
        if not ok then log("pausmeny-rapport-fel: %s", tostring(err)) end
    elseif act == "send" and bugreport.canSend() then
        bugreport.send("now", typedReport(menu))
    elseif act and act:sub(1, 2) == "e:" then
        lobby.newWorldFromGame("Slot" .. act:sub(3))
    elseif act and act:sub(1, 2) == "w:" then
        log("pausmeny: laddar %s", act:sub(3))
        lobby.loadWorld(act:sub(3))
    end
    -- The world list comes from coopnet a moment after it is asked for.
    if LISTS[page] and table.concat(LISTS[page](), "|") ~= listSig then
        local ok, err = pcall(showList, menu, page)
        if not ok then log("pausmeny-lista-fel: %s", tostring(err)) end
    end
    if focusBox then
        local w = reportBox(menu)
        if w and pcall(function() w.EditableTextBox:SetKeyboardFocus() end) then focusBox = false end
        if focusLog and w then
            focusLog = false
            local okF, has = pcall(function() return w.EditableTextBox:HasKeyboardFocus() end)
            dlog("pausmeny: rutan fokus %s, %d tecken", okF and tostring(has) or "?", #typedReport(menu))
        end
    end
    -- Players still could not type (reports 2-5/12, never on the bench): while the page
    -- is open the box takes the focus back whenever something else has it, and each
    -- loss and each change of the text is logged for the next report.
    if boxAddr and page == "report" then
        local w = reportBox(menu)
        local okF, has = pcall(function() return w.EditableTextBox:HasKeyboardFocus() end)
        if okF and not has then
            boxLost = boxLost + 1
            if boxLost == 1 or boxLost % 100 == 0 then log("pausmeny: rutan tappade fokus (%d gånger), tar tillbaka", boxLost) end
            pcall(function() w.EditableTextBox:SetKeyboardFocus() end)
        end
        local text = typedReport(menu)
        if #text ~= boxLen then
            boxLen = #text
            if not gameTyped then
                gameTyped, keyQueue = true, {}
                log("pausmeny: spelet skriver i rutan själv")
            end
            dlog("pausmeny: rutan %d tecken", #text)
        elseif applyKeys(w, text) then
            boxLen = #typedReport(menu)
            dlog("pausmeny: rutan %d tecken via coopnet", boxLen)
        end
    end
    setTyping(boxAddr ~= nil and page == "report")
    pollHover(menu)
end

return M
