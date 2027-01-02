-- Text chat between the players (user 2026-12-31). Enter opens a line at the
-- lower left, Enter again sends it to everyone, Esc leaves it unsent. What the
-- players write stands above that place for SECONDS, the name in the player's
-- colour; with the line open the last LINES messages are shown again.
--
-- Typing: the game's own text box types into itself (as the bug report's in
-- mpwindow.lua); the mod reads no keys but Enter and Esc, which UE4SS tells of
-- once per press. While the line is open the game gets no input at all
-- (SetInputMode_UIOnlyEx, held keys let go), so W is a letter and not a step.
-- Every way out goes through close(), which gives the input back: sent, left,
-- another character (death), a menu over it, the session over, an error.
--
-- With the mouse pointer on the screen (a menu, the map, a terminal) Enter
-- belongs to that and opens nothing.
--
-- Two tabs stand over the line: Crew, the players of this session, and World,
-- everyone in the world chat (worldchat.lua). A click or the Tab key changes
-- between them; playing alone there is only World. For the clicks the mouse
-- pointer shows while the line is open (coopnet's mouse line, and the widget
-- under the pointer asked right then, as in mpwindow.lua). So the pointer no
-- longer tells that a menu came over the line: menuOver() looks for those the
-- mod knows. For the first POINTER_AFTER s the line shows no pointer, and one
-- that comes is still any screen of the game's that was on its way. A
-- click on the name of a world message mutes that player, a click on the note
-- that says so takes it back. A world message that looks like a scam is folded
-- up (coopnet/guard.py) until a click on it. A message to the world that the
-- others' games would hide is not sent: the line stays open with its text, and
-- a note says why.
--
-- Nothing here runs while no line is open and no message is on the screen: a
-- look every LOOK_MS starts with either and ends with both.
--
-- What is written is never logged: a bug report brings the log along.
--
-- chat|text: "%" and "|" in the text as %25 and %7C. The sender is the slot
-- the host's coopnet puts in front (msg.from), never a field of the line.
local colors = require("colors")
local marks = require("marks")
local alive = require("alive")
local native = require("native")
local T = require("text")
local world = require("worldchat")
local chatview = require("chatview")
local log = require("log")
local M = {}

M.CFG = {
    LINES = 8,                      -- how long they stay: chatview.lua
    FADE = 1.5,                     -- s: the end of SECONDS, over which a message fades
    MAX = 160,                      -- characters in one message
    BURST = 6, BURST_SECONDS = 10,  -- what a player may send in that time
    -- Taken from one player in that time. More than may be sent: messages that
    -- waited out a hitch or a world load arrive together, and none may be lost.
    BURST_IN = 20,
    NAME = 32,                      -- characters of a name
    TRAVEL_SECONDS = 30,            -- longest wait for the world change that was announced
    LOOK_MS = 50,
    GRACE = 0.15,                   -- s: the press that opened the line does not send it
    ESC_LINE = 0.15, ESC_MOST = 5,  -- s: the keys go back this long after Esc, or once it is up
    LEFT = 24, GAP = 10,            -- slate units: from the left, over the crafting list
    -- The text box's lower edge, as shares of the screen's height: the lowest
    -- place (also without the list), and the highest however long the list is.
    LOW = 0.71, HIGH = 0.40,
    PAD = 12,                       -- between the panel's edge and its text
    -- For a font of 13 and a panel 560 wide; sizes() makes them fit the player's.
    BOX_HEIGHT = 46,
    LIST_HEIGHT = 211,              -- the messages over the tabs while the line is open
    -- The tabs over the text box, and what stands in the box's place while the
    -- world chat is not joined (a text and a button).
    TAB_WIDTH = 130, TAB_HEIGHT = 28, PANEL_HEIGHT = 128, BUTTON_WIDTH = 240, BUTTON_HEIGHT = 34,
    WORLD_KEPT = 30,                -- world messages kept: muted ones among them do not show
    MENU_LOOK = 0.25,               -- s between two searches for a menu over the line
    POINTER_AFTER = 0.3,            -- s after the line opened its pointer shows
    POINTER_TAKES = 0.5,            -- s: see mustClose
    DOUBLE_CLICK = 0.5,             -- s: see again (as in mpwindow.lua)
    SEND_WAIT = 1,                  -- s the line waits for coopnet's word on a world message
}
local CFG = M.CFG
local WBL = "/Script/UMG.Default__WidgetBlueprintLibrary"
local WLL = "/Script/UMG.Default__WidgetLayoutLibrary"
local BOX = "/Game/UI/Focusable/BP_FocusableTextBox.BP_FocusableTextBox_C"
local VISIBLE, COLLAPSED, HIT_TEST_INVISIBLE, SELF_HIT = 0, 1, 3, 4
-- Over the game's windows too (inventory, map, terminal): a message is read
-- there as well (user 2026-12-31), and takes no clicks from what is under it.
-- Only the Esc menu and what it opens stay free of it (look()).
local VIEWPORT_Z = 1000
local WHITE = { R = 1, G = 1, B = 1, A = 1 }
-- The names of world messages: none of the players' colours (colors.lua).
local WORLD_INK = { 140, 235, 240 }
-- The box's own hint is dark grey on black in this game and takes no other
-- colour (tried 2026-12-31): the hint is a text of the mod over the empty box.
local HINT_INK = { R = 0.6, G = 0.6, B = 0.6, A = 1 }
local TAB_ON, TAB_OFF = { R = 1, G = 0.25, B = 0.05, A = 0.9 }, { R = 0.02, G = 0.02, B = 0.02, A = 0.8 }
local CLIP, ANY_LETTER, ELLIPSIS = 1, 1, 1      -- EWidgetClipping, ETextWrappingPolicy, ETextOverflowPolicy
local BOTTOM = 3                                -- EVerticalAlignment
-- The panel's colour, a = how solid (0-1).
local function panel(a) return { R = 0.01, G = 0.01, B = 0.01, A = a } end

local net, lobby, localPC, now, infoOf
local lines = {}            -- { n, name, colour, text, at (nil: not on the screen yet) }, oldest first
-- The world chat's, apart so they never push the crew's out: { n, world = true,
-- name, text, at, id (whose; a click on it mutes, on a note takes it back),
-- note, about (a note's player), nonce (an own one's), folded (a likely scam),
-- spam (a note: muted by coopnet), refused (a note: why an own one was not sent) }.
local worldLines = {}
local count = 0             -- n of the newest of both
local choice                -- the tab the player picked, "crew" or "world", for this run of the game
local heard = {}            -- slot -> times of its last messages
local hud                   -- { k (the held user widget), tree, canvas, rows, list, box, inner, tabs, ... }
-- While the line is open: { pawn (its address), at, tab, session (there is one),
-- shownAt (its pointer shows since), noPointer (the game takes the pointer away
-- at once), pressed (again), nonce and sentAt (a world message on its way) }.
local open
local view = chatview.look()        -- how this player wants it; read anew in ready()
local size                          -- and the measures for it: sizes()
local pointer               -- the held controller whose pointer the line shows
local menus = { base = {}, at = -100, new = false }     -- menuOver()
local made = 0
local failed = false        -- drawing failed in this world: not tried again
local looking = false
local escAt, escDown            -- when Esc closed the line; is the key down (coopnet's mouse line)
local owed = false          -- the game's input is off and has to be given back
local away = true           -- not in the world: nothing is drawn, messages wait
local travelling            -- now() of beforeTravel, until the world is left
local bound = false

----------------------------------------------------------------------------
-- The text

-- Characters nobody sees and that turn a line around or break it: zero width
-- (200B-200F), line ends (2028, 2029), direction (061C, 202A-202E, 2066-2069),
-- fillers drawn as nothing (115F, 1160, 3164, FFA0), tags (E0000-E007F).
local UNSEEN = { { 0xAD, 0xAD }, { 0x61C, 0x61C }, { 0x115F, 0x1160 }, { 0x180E, 0x180E }, { 0x200B, 0x200F },
    { 0x2028, 0x202E }, { 0x2060, 0x206F }, { 0x3164, 0x3164 }, { 0xFEFF, 0xFEFF }, { 0xFFA0, 0xFFA0 }, { 0xE0000, 0xE007F } }

-- The text as it is sent and shown: one line, trimmed, at most max (MAX)
-- characters. nil when nothing is left or it is no text (broken UTF-8).
function M.clean(s, max)
    max = max or CFG.MAX
    if type(s) ~= "string" or #s > CFG.MAX * 16 or not utf8.len(s) then return nil end
    local out, n, blank = {}, 0, true
    for _, c in utf8.codes(s) do
        if c < 32 or (c >= 127 and c < 160) or c == 0xA0 or c == 0x2800 then c = 32 end
        local skip = c == 32 and blank
        for _, r in ipairs(UNSEEN) do if c >= r[1] and c <= r[2] then skip = true end end
        if not skip then
            if n >= max then break end
            n = n + 1
            out[n] = utf8.char(c)
            blank = c == 32
        end
    end
    if out[n] == " " then out[n] = nil end
    if #out == 0 then return nil end
    return table.concat(out)
end

function M.pack(s) return (s:gsub("[%%|]", { ["%"] = "%25", ["|"] = "%7C" })) end
function M.unpack(s) return (s:gsub("%%(%x%x)", function(h) return string.char(tonumber(h, 16)) end)) end

-- May this player say one more now? Noted when it may.
local function mayTalk(slot, most)
    local t, h = now(), heard[slot] or {}
    for i = #h, 1, -1 do
        if t - h[i] >= CFG.BURST_SECONDS or t < h[i] then table.remove(h, i) end
    end
    heard[slot] = h
    if #h >= most then return false end
    h[#h + 1] = t
    return true
end

local function keep(list, most, l)
    count = count + 1
    l.n = count
    list[#list + 1] = l
    while #list > most do table.remove(list, 1) end
end

local function add(slot, text)
    local info = infoOf and infoOf(slot)
    -- Another player's game sends the name too.
    local name = info and M.clean(info.name, CFG.NAME) or T("player_n", slot)
    keep(lines, CFG.LINES, { name = name, colour = colors.of(slot, info), text = text })
end

local function addWorld(l)
    l.world = true
    keep(worldLines, CFG.WORLD_KEPT, l)
end

local function dropWorld(which)
    for i = #worldLines, 1, -1 do if which(worldLines[i]) then table.remove(worldLines, i) end end
end

local function hiddenLine(l) return l.id ~= nil and not l.note and world.isMuted(l.id) end

----------------------------------------------------------------------------
-- On the screen

local function new(path)
    made = made + 1
    return StaticConstructObject(StaticFindObject(path), hud.tree, FName("CoopChat" .. made))
end

local function inkOf(c) return { SpecifiedColor = c, ColorUseRule = 0 } end

-- The measures for this player's text. The panel on the World tab holds a text
-- of several lines: a larger font needs more of them too.
local function sizes()
    local by = view.font / 13
    local function n(v) return math.floor(v * by + 0.5) end
    size = { list = n(CFG.LIST_HEIGHT), box = n(CFG.BOX_HEIGHT), tabW = n(CFG.TAB_WIDTH), tabH = n(CFG.TAB_HEIGHT), buttonW = n(CFG.BUTTON_WIDTH), buttonH = n(CFG.BUTTON_HEIGHT),
        panel = math.floor(CFG.PANEL_HEIGHT * by * math.max(1, by * 560 / view.width) + 0.5) }
end

-- Everything written stays inside the panel: a text wraps in what its row has
-- left, a word too long for a line between any two letters.
local function label(parent)
    local w = new("/Script/UMG.TextBlock")
    w.WrappingPolicy = ANY_LETTER
    local s = parent:AddChildToHorizontalBox(w)
    w:SetFontSize(view.font)
    w:SetShadowOffset({ X = 1, Y = 1 })
    w:SetShadowColorAndOpacity({ R = 0, G = 0, B = 0, A = 0.8 })
    return w, s
end

local function boxClass()
    local c = StaticFindObject(BOX)
    if not (c and c:IsValid()) and LoadAsset then
        pcall(LoadAsset, BOX:match("^(.-)%."))
        c = StaticFindObject(BOX)
    end
    if not (c and c:IsValid()) then error("no text box") end
    return c
end

local function makeHud(pc)
    local wbl = StaticFindObject(WBL)
    local uw = wbl:Create(pc, StaticFindObject("/Script/UMG.UserWidget"), pc)
    if not alive.of(uw) then error("no widget") end
    hud = { k = native.hold(uw), tree = uw.WidgetTree, rows = {} }
    hud.canvas = new("/Script/UMG.CanvasPanel")
    hud.tree.RootWidget = hud.canvas
    -- The panel: as wide as the text box, as high as the messages in it.
    hud.frame = new("/Script/UMG.SizeBox")
    hud.frame:SetWidthOverride(view.width)
    hud.frame:SetClipping(CLIP)
    hud.panel = new("/Script/UMG.Border")
    hud.panel:SetPadding({ Left = CFG.PAD, Top = 8, Right = CFG.PAD, Bottom = 8 })
    hud.panel:SetVerticalAlignment(BOTTOM)      -- the newest message next to the tabs
    hud.frame:SetContent(hud.panel)
    hud.list = new("/Script/UMG.VerticalBox")
    hud.panel:SetContent(hud.list)
    hud.frame:SetVisibility(COLLAPSED)
    local s = hud.canvas:AddChildToCanvas(hud.frame)
    s:SetAutoSize(true)
    s:SetAlignment({ X = 0, Y = 1 })
    hud.listSlot = s
    for i = 1, CFG.LINES do
        local row = new("/Script/UMG.HorizontalBox")
        hud.list:AddChildToVerticalBox(row)
        local name = label(row)
        name.WrapTextAt = math.floor(view.width / 2)
        local text, slot = label(row)
        text:SetAutoWrapText(true)
        slot:SetSize({ Value = 1, SizeRule = 1 })       -- all that is left of the row
        text:SetColorAndOpacity(inkOf(WHITE))
        row:SetVisibility(COLLAPSED)
        hud.rows[i] = { w = row, name = name, text = text }
    end
    uw:SetVisibility(HIT_TEST_INVISIBLE)
    uw:AddToViewport(VIEWPORT_Z)
end

-- A coloured box to click with a word on it.
local function chip(width, height, colour)
    local c = { w = new("/Script/UMG.Border"), width = width, height = height }
    c.w:SetBrushColor(colour)
    c.slot = hud.canvas:AddChildToCanvas(c.w)
    c.slot:SetSize({ X = width, Y = height })
    c.label = new("/Script/UMG.TextBlock")
    c.label:SetFontSize(view.font)
    c.label:SetColorAndOpacity(inkOf(WHITE))
    c.labelSlot = hud.canvas:AddChildToCanvas(c.label)
    c.labelSlot:SetAutoSize(true)
    c.labelSlot:SetAlignment({ X = 0.5, Y = 0.5 })
    c.w:SetVisibility(COLLAPSED)
    c.label:SetVisibility(COLLAPSED)
    return c
end

local function putChip(c, x, y)
    c.slot:SetPosition({ X = x, Y = y })
    c.labelSlot:SetPosition({ X = x + c.width / 2, Y = y + c.height / 2 })
end

-- on: takes clicks; else not there.
local function showChip(c, on, text)
    if text then c.label:SetText(FText(text)) end
    c.w:SetVisibility(on and VISIBLE or COLLAPSED)
    c.label:SetVisibility(on and HIT_TEST_INVISIBLE or COLLAPSED)
end

local function plain(wrap)
    local w = new("/Script/UMG.TextBlock")
    w:SetFontSize(view.font)
    w:SetColorAndOpacity(inkOf(WHITE))
    if wrap then w.WrapTextAt, w.WrappingPolicy = wrap, ANY_LETTER end
    local s = hud.canvas:AddChildToCanvas(w)
    s:SetAutoSize(true)
    w:SetVisibility(COLLAPSED)
    return w, s
end

-- What stands over and in place of the text box, drawn by dress() and place().
local function makeTabs()
    -- Behind the tabs, so that messages, tabs and box are one panel.
    hud.strip = new("/Script/UMG.Border")
    hud.strip:SetBrushColor(panel(view.back))
    hud.strip:SetVisibility(COLLAPSED)
    hud.stripSlot = hud.canvas:AddChildToCanvas(hud.strip)
    hud.stripSlot:SetSize({ X = view.width, Y = size.tabH + 10 })     -- a little under the box: no gap shows
    hud.back = new("/Script/UMG.Border")
    hud.back:SetBrushColor(panel(view.back))
    hud.back:SetVisibility(COLLAPSED)
    hud.backSlot = hud.canvas:AddChildToCanvas(hud.back)
    hud.backSlot:SetSize({ X = view.width, Y = size.panel })
    hud.say, hud.saySlot = plain(view.width - 2 * CFG.PAD)
    hud.room, hud.roomSlot = plain()
    hud.tip, hud.tipSlot = plain()
    hud.tip:SetColorAndOpacity(inkOf(HINT_INK))
    hud.tip:SetTextOverflowPolicy(ELLIPSIS)
    hud.button = chip(size.buttonW, size.buttonH, TAB_ON)
    hud.tabs = { crew = chip(size.tabW, size.tabH, TAB_OFF), world = chip(size.tabW, size.tabH, TAB_OFF) }
end

-- Made only for the first line this player writes.
local function makeBox(pc)
    local box = StaticFindObject(WBL):Create(pc, boxClass(), pc)
    if not alive.of(box) then error("no text box") end
    -- Before it is on the screen: it takes its font only then.
    pcall(function() box.EditableTextBox.WidgetStyle.TextStyle.Font.Size = view.font end)
    makeTabs()
    local s = hud.canvas:AddChildToCanvas(box)
    s:SetSize({ X = view.width, Y = size.box })
    -- Over the box, and cut short with "..." where it is too narrow.
    hud.tipSlot = hud.canvas:AddChildToCanvas(hud.tip)
    hud.tipSlot:SetSize({ X = view.width - 34, Y = size.box })
    pcall(function() box.MaxTextLength = CFG.MAX end)
    hud.box, hud.boxSlot, hud.inner = box, s, box.EditableTextBox
    hud.sig, hud.hint, hud.tipOn = nil, nil, nil
end

-- The widget as it is now, made anew when the game cleared the screen.
local function ready(pc)
    local uw = hud and native.held(hud.k)
    -- Another look asked for on the Settings page: all of it made anew.
    local want = not open and chatview.look() or view
    for key, v in pairs(want) do
        if view[key] ~= v then
            view = want
            M.drop()
            uw = nil
            break
        end
    end
    if uw and not uw:IsInViewport() then
        native.unhold(hud.k)
        native.unhold(hud.stack)
        uw = nil
    end
    if not uw then
        hud = nil
        sizes()
        makeHud(pc)
        uw = native.held(hud.k)
    end
    return uw
end

-- The game's own list at the lower left (tasks and what is being crafted:
-- WBP_HudCraftQueue's LeftStack) stands on the screen's lower edge and grows
-- upwards (read 2026-12-31). Looked for once for each hud.
local function findStack()
    hud.stackLooked = true
    for _, w in ipairs(FindAllOf("WBP_HudCraftQueue_C") or {}) do
        if w:IsValid() and w:IsVisible() then
            for _ = 1, 6 do
                w = w:GetParent()
                if not (w and w:IsValid()) then break end
                if w:GetFName():ToString() == "LeftStack" then
                    hud.stack = native.hold(w)
                    return
                end
            end
        end
    end
end

-- Where the text box ends on a screen of this height.
local function lowerEdge(height)
    if not hud.stackLooked then pcall(findStack) end
    local low, w = height * CFG.LOW, hud.stack and native.held(hud.stack)
    if w then
        local ok, top = pcall(function() return height + w.Slot:GetPosition().Y - w:GetDesiredSize().Y end)
        if ok and top == top then low = math.min(low, top - CFG.GAP) end
    end
    return math.floor(math.max(low, height * CFG.HIGH))
end

-- What the open line shows under the tabs: the text box, or on the World tab
-- while not joined the panel with the Join button. nil: no line open.
local function lineKind()
    if not open then return nil end
    return open.tab == "world" and world.state() ~= "on" and "panel" or "box"
end

local SAYS = { off = "wc_ask", joining = "wc_wait", failed = "wc_failed", nosteam = "wc_nosteam" }

-- The tabs, the box or the panel as they are to be now; only on a change.
local function dress(kind)
    local session, state, members = open ~= nil and open.session, world.state(), world.members()
    local sig = kind and table.concat({ kind, open.tab, state, members, tostring(session) }, "|") or "closed"
    if hud.sig == sig then return end
    hud.sig = sig
    if not hud.box then return end
    hud.box:SetVisibility(kind == "box" and VISIBLE or COLLAPSED)
    local tabs = hud.tabs
    for name, c in pairs(tabs) do
        showChip(c, kind ~= nil and (name == "world" or session), T(name == "world" and "wc_tab_world" or "wc_tab_crew"))
        c.w:SetBrushColor(open and open.tab == name and TAB_ON or TAB_OFF)
    end
    hud.strip:SetVisibility(kind and HIT_TEST_INVISIBLE or COLLAPSED)
    local asks = kind == "panel"
    hud.back:SetVisibility(asks and HIT_TEST_INVISIBLE or COLLAPSED)
    hud.say:SetVisibility(asks and HIT_TEST_INVISIBLE or COLLAPSED)
    if asks then hud.say:SetText(FText(T(SAYS[state]))) end
    showChip(hud.button, asks, T(state == "off" and "wc_join" or "cancel"))
    local room = kind == "box" and open.tab == "world"
    hud.room:SetVisibility(room and HIT_TEST_INVISIBLE or COLLAPSED)
    if room then hud.room:SetText(FText(T("wc_room", members))) end
    if kind == "box" and hud.hint ~= open.tab then
        hud.hint = open.tab
        hud.tip:SetText(FText(T(open.tab == "world" and "wc_hint" or "chat_hint")))
    end
end

-- The hint stands there until something is typed.
local function showTip(kind)
    if not (hud.box and hud.tip) then return end
    local on = kind == "box" and hud.inner:GetText():ToString() == ""
    if hud.tipOn == on then return end
    hud.tipOn = on
    hud.tip:SetVisibility(on and HIT_TEST_INVISIBLE or COLLAPSED)
end

local function place(pc)
    local wll = StaticFindObject(WLL)
    local px, scale = wll:GetViewportSize(pc), wll:GetViewportScale(pc)
    if not (px and px.Y and px.Y > 0 and scale and scale > 0) then error("no viewport size") end
    local kind = lineKind()
    local y = lowerEdge(px.Y / scale) - (kind == "panel" and size.panel or size.box)
    if hud.y == y and hud.placedSig == hud.sig and hud.placedBox == hud.box then return end
    hud.y, hud.placedSig, hud.placedBox = y, hud.sig, hud.box
    local tabsY = y - size.tabH - 4
    hud.listSlot:SetPosition({ X = CFG.LEFT, Y = kind and tabsY - 4 or y })
    -- Open, the whole chat has one size on both tabs and with any number of
    -- messages (user 2026-12-31): the messages get what tabs, box or the Join
    -- panel leave of it. Closed, only as much as the messages need.
    if kind then
        local edge = y + (kind == "panel" and size.panel or size.box)
        local top = math.max(8, edge - size.box - size.tabH - 8 - size.list)
        hud.high = math.max(2 * view.font + 16, tabsY - 4 - top)
        hud.frame:SetHeightOverride(hud.high)
    else
        hud.high = y - 8
        hud.frame:ClearHeightOverride()
    end
    if not hud.box then return end
    if kind ~= "panel" then hud.boxSlot:SetPosition({ X = CFG.LEFT, Y = y }) end
    local x = CFG.LEFT
    if open and open.session then
        putChip(hud.tabs.crew, x, tabsY)
        x = x + size.tabW + 4
    end
    putChip(hud.tabs.world, x, tabsY)
    hud.roomSlot:SetPosition({ X = x + size.tabW + 14, Y = tabsY + 4 })
    hud.tipSlot:SetPosition({ X = CFG.LEFT + 23, Y = y + math.floor(size.box * 0.26) })
    hud.stripSlot:SetPosition({ X = CFG.LEFT, Y = tabsY - 4 })
    hud.backSlot:SetPosition({ X = CFG.LEFT, Y = y })
    hud.saySlot:SetPosition({ X = CFG.LEFT + 12, Y = y + 8 })
    putChip(hud.button, CFG.LEFT + 12, y + size.panel - size.buttonH - 8)
end

-- Is a message within its time? Shown for the first time now, that starts.
local function fresh(l, t)
    l.at = l.at or t
    return t >= l.at and t - l.at < view.seconds
end

-- The messages on the screen at t, oldest first, LINES at most. The crew's go
-- first while their time runs (all of them on the Crew tab): however much comes
-- from the world, it takes only the rows that are left.
local function chosen(t)
    local out, rest = {}, {}
    for i = #lines, 1, -1 do
        local l = lines[i]
        local new = fresh(l, t)
        if new or (open and open.tab == "crew") then out[#out + 1] = l elseif open then rest[#rest + 1] = l end
    end
    for i = #worldLines, 1, -1 do
        local l = worldLines[i]
        if (fresh(l, t) or open) and not hiddenLine(l) then rest[#rest + 1] = l end
    end
    table.sort(rest, function(a, b) return a.n > b.n end)
    for _, l in ipairs(rest) do
        if #out >= CFG.LINES then break end
        out[#out + 1] = l
    end
    table.sort(out, function(a, b) return a.n < b.n end)
    return out
end

-- The words of a row, for a new line in it.
local function write(r, l)
    r.line = l
    local tag = l.world and "[" .. T("wc_tab_world") .. "] " or ""
    r.name:SetText(FText(tag .. (l.note and "" or l.name .. ":  ")))
    r.name:SetColorAndOpacity(inkOf(view.plain and WHITE or marks.linear(l.world and WORLD_INK or colors.LIST[l.colour])))
    r.folded = l.folded
    r.text:SetText(FText(l.folded and T("wc_folded") or l.text))
    if l.world or r.world then
        r.world = l.world
        r.name:SetVisibility(l.id and VISIBLE or HIT_TEST_INVISIBLE)
        r.text:SetVisibility(l.id and (l.note or l.folded) and VISIBLE or HIT_TEST_INVISIBLE)
    end
end

-- How solid it is: whole with the line open, fading over its last FADE seconds.
local function opacity(l, t)
    if open then return 1 end
    return math.max(0, math.min(1, (view.seconds - (t - l.at)) / CFG.FADE))
end

-- How many rows there is room for in the panel: long messages
-- in a large font take several lines each. One less at a time while the panel,
-- measured as it was last drawn, is too high; all again for other messages.
local function fit(all)
    local newest = all[#all]
    if hud.newest ~= newest or hud.of ~= #all or hud.fitFor ~= hud.high then
        hud.newest, hud.of, hud.fitFor, hud.most = newest, #all, hud.high, CFG.LINES
        return
    end
    local high = hud.list:GetDesiredSize()
    if high and high.Y and high.Y + 16 > hud.high and hud.most > 1 then
        hud.most = math.min(hud.most, #all) - 1
        if hud.most < 1 then hud.most = 1 end
    end
end

-- Returns how many messages are on the screen.
local function draw(pc, t)
    local uw = ready(pc)
    dress(lineKind())
    showTip(lineKind())
    place(pc)
    local n, solid, all = 0, 0, chosen(t)
    fit(all)
    for i = math.max(1, #all - hud.most + 1), #all do
        local l = all[i]
        n = n + 1
        local r = hud.rows[n]
        if r.line ~= l or r.folded ~= l.folded then write(r, l) end
        local o = opacity(l, t)
        solid = math.max(solid, o)
        if r.solid ~= o then
            r.solid = o
            r.w:SetRenderOpacity(o)
        end
        -- Only a line with someone to mute takes the mouse, and only here.
        local on = open and l.id and SELF_HIT or HIT_TEST_INVISIBLE
        if r.on ~= on then
            r.on = on
            r.w:SetVisibility(on)
        end
    end
    for i = n + 1, CFG.LINES do
        local r = hud.rows[i]
        if r.on then
            r.on = false
            r.w:SetVisibility(COLLAPSED)
        end
    end
    -- The panel goes with the last of its messages.
    solid = math.floor(solid * view.back * 100 + 0.5) / 100
    if open then solid = view.back end
    if hud.solid ~= solid then
        hud.solid = solid
        hud.panel:SetBrushColor(panel(solid))
        hud.frame:SetVisibility((open or n > 0) and SELF_HIT or COLLAPSED)
    end
    local vis = open and SELF_HIT or HIT_TEST_INVISIBLE
    if hud.vis ~= vis then
        hud.vis = vis
        uw:SetVisibility(vis)
    end
    return n
end

----------------------------------------------------------------------------
-- The line to type

-- One of the mod's other modules, asked with fn; false when that fails.
-- main.lua has them all loaded.
local function ask(name, fn)
    local m = package.loaded[name]
    if type(m) ~= "table" then return false end
    local ok, v = pcall(fn, m)
    return ok and v
end

-- The game's menus and dialogs on the screen now: address (or name) -> true.
local function menusUp()
    local up = {}
    for a in pairs(ask("pausemenu", function(m) return m.screens() end) or {}) do up[a] = true end
    if ask("death", function(m) return m.screenOpen() end) then up.death = true end
    return up
end

-- Did a menu come over the line since it opened? The pointer does not tell: the
-- line shows it itself. What was up already then (the pause menu counts for a
-- moment after it closed) is none that came. The search walks the game's
-- objects: at most every MENU_LOOK s, or sure.
local function menuOver(sure)
    if ask("mpwindow", function(m) return m.isOpen() end) then return true end
    local t = now()
    if sure or t - menus.at >= CFG.MENU_LOOK or t < menus.at then
        menus.at, menus.new = t, false
        local up = menusUp()
        for a in pairs(up) do if not menus.base[a] then menus.new = true end end
        for a in pairs(menus.base) do if not up[a] then menus.base[a] = nil end end
    end
    return menus.new
end

-- The line's own pointer, over a game that has just lost its input.
local function showPointer(pc)
    pointer = native.hold(pc)
    pc.bShowMouseCursor = true
end

local function dropPointer()
    native.unhold(pointer)
    pointer = nil
end

-- The game's input again, and the line's pointer away. A menu that came over
-- the line has set its own and keeps both. Without a controller just now it
-- stays owed: the look tries again until it is done. A pointer of a controller
-- that went with its world is nobody's any more.
local function giveBack()
    if not owed then return end
    -- Esc still down: its repeats would open the game's pause menu (seen
    -- 2026-12-31 with Esc held for a second). coopnet's line about the key can
    -- come a moment after the press.
    if escAt then
        local held = now() - escAt
        if held >= 0 and (held < CFG.ESC_LINE or escDown and held < CFG.ESC_MOST) then return end
        escAt = nil
    end
    local pc = localPC()
    if not alive.of(pc) then return end
    local mine = native.held(pointer) ~= nil
    local theirs = not mine and pc.bShowMouseCursor == true or menuOver(true)
    if not theirs then
        if mine then pc.bShowMouseCursor = false end
        StaticFindObject(WBL):SetInputMode_GameOnly(pc, false)
    end
    dropPointer()
    owed = false
    -- Keys the game still takes for held count only once released.
    pcall(function()
        FindFirstOf("EnhancedInputLocalPlayerSubsystem"):RequestRebuildControlMappings(
            { bIgnoreAllPressedKeysUntilRelease = true, bForceImmediately = true, bNotifyUserSettings = false }, 0)
    end)
end

local lookLoop
local function startLooking()
    if looking then return end
    looking = true
    lookLoop()
end

local function close(why)
    if not open then return end
    open = nil
    local ok, err = pcall(giveBack)
    if not ok then log.error("chat: the input could not be given back yet: %s", tostring(err)) end
    log.debug("chat: line closed (%s)", why)
end

local function fail(err)
    failed = true
    log.error("chat: could not be drawn: %s", tostring(err))
    close("error")
    M.drop()
end

-- Why the open line cannot stay, nil when it can.
local function mustClose(pc)
    -- One that began with the line open has its Crew tab from now on.
    if lobby.role() and net.me then open.session = true elseif open.session then return "session over" end
    if hud and not native.held(hud.k) then return "the screen was cleared" end
    local pawn = pc.Pawn
    if not alive.of(pawn) or pawn:GetAddress() ~= open.pawn then return "another character" end
    if menuOver() then return "a menu" end
    if not open.shownAt or open.noPointer then return pc.bShowMouseCursor == true and "a menu" or nil end
    if pc.bShowMouseCursor ~= true then
        -- Gone at once: the game does not let it stand here. The line works
        -- without it, with the Tab key. Later: something came and went over
        -- the line and gave the game its input.
        local t = now()
        if t - open.shownAt >= CFG.POINTER_TAKES or t < open.shownAt then return "the pointer was taken away" end
        open.noPointer = true
        dropPointer()
    end
end

-- A message still to be shown: none could be yet, or its time is not over.
local function waiting()
    if not lobby then return false end
    local t = now()
    local function due(l) return not l.at or (t >= l.at and t - l.at < view.seconds) end
    if lobby.role() then for _, l in ipairs(lines) do if due(l) then return true end end end
    for _, l in ipairs(worldLines) do if due(l) and not hiddenLine(l) then return true end end
    return false
end

-- Off the screen until the next draw.
local function hide()
    if not (hud and native.held(hud.k)) then return end
    for _, r in ipairs(hud.rows) do
        if r.on then
            r.on = false
            r.w:SetVisibility(COLLAPSED)
        end
    end
    dress(nil)
    hud.frame:SetVisibility(COLLAPSED)
    hud.vis, hud.solid = nil, nil
end

-- The keyboard to the text box. A click beside it takes it away, and so does
-- the panel, which has none.
local function focus()
    if open and hud and hud.inner and lineKind() == "box" and not hud.inner:HasKeyboardFocus() then hud.inner:SetKeyboardFocus() end
end

local function onTheWay() return travelling ~= nil and now() - travelling < CFG.TRAVEL_SECONDS end

-- Every LOOK_MS while something is on the screen. Returns whether to go on.
local function look()
    if owed and not open then giveBack() end
    if failed or away or onTheWay() then return owed end
    local pc = localPC()
    if not alive.of(pc) then
        close("no player")
        return owed or waiting()
    end
    if open then
        local why = mustClose(pc)
        if why then close(why) end
        local t = now()
        if open and open.nonce and (t - open.sentAt >= CFG.SEND_WAIT or t < open.sentAt) then close("sent") end
        if open and not open.shownAt and (t - open.at >= CFG.POINTER_AFTER or t < open.at) then
            open.shownAt = t
            showPointer(pc)
        end
    end
    -- No character yet (still loading): the messages wait for one.
    if not alive.of(pc.Pawn) then
        hide()
        return owed or waiting()
    end
    -- Not over the Esc menu (user 2026-12-31): what comes meanwhile has its
    -- time once that is closed.
    if not open and ask("pausemenu", function(m) return m.escUp() end) then
        hide()
        return owed or waiting()
    end
    local n = draw(pc, now())
    -- The game cleared the screen and the line went with it.
    if open and not hud.inner then close("box gone") end
    focus()
    return owed or open ~= nil or n > 0
end

function lookLoop()
    local ok, more = pcall(look)
    if not ok then
        if not failed then fail(more) end
        more = owed
    end
    looking = more
    if more then ExecuteInGameThreadWithDelay(CFG.LOOK_MS, lookLoop) end
end

local function openLine()
    -- Alone there is only the world chat; a guest still without a slot waits.
    local session = lobby.role() ~= nil
    if session and not net.me or not session and not world.ready() then return false end
    if failed or away or onTheWay() or require("mpwindow").isOpen() then return false end
    local pc = localPC()
    if not alive.of(pc) then return false end
    local pawn = pc.Pawn
    if not alive.of(pawn) or pc.bShowMouseCursor == true then return false end
    local ok, err = pcall(function()
        ready(pc)
        if not (hud.box and hud.box:IsValid()) then makeBox(pc) end
        hud.box:SetEditTextNoDelegate(FText(""))
        menus.base, menus.at, menus.new = menusUp(), now(), false
        escAt = nil
        open = { pawn = pawn:GetAddress(), at = now(), session = session, tab = session and (choice or "crew") or "world" }
        draw(pc, now())
        owed = true
        StaticFindObject(WBL):SetInputMode_UIOnlyEx(pc, hud.inner, 0, true)
        focus()
    end)
    if not ok then
        -- Also when it stopped halfway: the input goes back in close().
        open = open or { at = now() }
        fail(err)
        if owed then startLooking() end
        return false
    end
    log.debug("chat: line open")
    startLooking()
    return true
end

-- To everyone in the world chat. The line stays with its text until coopnet
-- has said that it went out (onWorldSent); how fast is coopnet's to judge.
local function sayToWorld(text)
    if world.state() ~= "on" or open.nonce then return false end
    dropWorld(function(l) return l.refused end)
    local l = { name = M.clean(lobby.playerName, CFG.NAME) or T("player_n", "?"), text = text }
    addWorld(l)
    l.nonce = world.say(text)
    open.nonce, open.sentAt = l.nonce, now()
    return true
end

local function sendLine()
    -- The press can come first after a world change, before the look: the text
    -- box is asked nothing then (native.lua: a freed object ends the game).
    local pc = localPC()
    local why = not alive.of(pc) and "no player" or mustClose(pc) or (not hud or not hud.inner) and "box gone" or nil
    if why then
        close(why)
        startLooking()
        return false
    end
    local ok, typed = pcall(function() return hud.inner:GetText():ToString() end)
    local text = ok and M.clean(typed) or nil
    if text and open.tab == "world" then
        local said = sayToWorld(text)
        startLooking()
        return said
    elseif text then
        -- Too fast: the line stays with its text.
        if not mayTalk(net.me, CFG.BURST) then return false end
        net.send("chat", M.pack(text))
        add(net.me, text)
    end
    close(text and "sent" or "empty")
    startLooking()
    return text ~= nil
end

-- Enter (game thread).
function M.enter()
    if not (lobby and lobby.role) then return false end
    if not open then return openLine() end
    if now() - open.at < CFG.GRACE and now() >= open.at then return false end
    return sendLine()
end
function M.escape()
    if not open then return end
    escAt = now()
    close("left")
    startLooking()
end
function M.isOpen() return open ~= nil end

-- The other tab, or a click on something: drawn at once, the box keeps the
-- keyboard.
local function redraw()
    local pc = localPC()
    if not (open and alive.of(pc)) then return end
    local ok, err = pcall(function()
        draw(pc, now())
        focus()
    end)
    if not ok then fail(err) end
end

local function setTab(tab)
    if open.tab == tab or (tab == "crew" and not open.session) then return end
    open.tab, choice = tab, tab
end

-- The Tab key (game thread).
function M.switch()
    if not open then return end
    setTab(open.tab == "crew" and "world" or "crew")
    redraw()
end

-- A world player muted, or heard again; the note says how to undo it.
local function toggleMute(l)
    local id, name = l.id, l.name
    local off = not l.spam and not world.isMuted(id)
    if l.spam then world.forgive(id) else world.setMuted(id, name, off) end
    dropWorld(function(o) return o.note and o.about == id end)
    addWorld({ note = true, about = id, id = off and id or nil, name = name, text = T(off and "wc_muted" or "wc_unmuted", name) })
end

-- A second press right after one that did something. What it hits is not what
-- the player aimed at: Join has become Cancel, another name has moved up.
local function again()
    local t, was = now(), open.pressed
    open.pressed = t
    return was ~= nil and t >= was and t - was < CFG.DOUBLE_CLICK
end

local function over(w)
    local ok, v = pcall(function() return w:IsHovered() end)
    return ok and v == true
end

-- coopnet's mouse line (main.lua): what is under the pointer was clicked.
-- mouse|0|esc|1 and |0: the Esc key down and up (giveBack).
function M.mouse(msg)
    if not msg.from and msg[3] == "esc" then escDown = msg[4] == "1" return end
    if not open or msg.from or msg[3] ~= "1" then return end
    if not (hud and hud.tabs and native.held(hud.k)) then return end
    for name, c in pairs(hud.tabs) do
        if over(c.w) then
            setTab(name)
            return redraw()
        end
    end
    if lineKind() == "panel" and over(hud.button.w) then
        if not again() then world.set(world.state() == "off") end
        return redraw()
    end
    for _, r in ipairs(hud.rows) do
        local l = r.on and r.line
        if l and l.id and (over(r.name) or (l.note and over(r.text))) then
            if not again() then toggleMute(l) end
            return redraw()
        elseif l and l.folded and over(r.text) then
            if not again() then l.folded = nil end
            return redraw()
        end
    end
    redraw()
end

function M.handle(msg)
    if msg[1] ~= "chat" then return false end
    local slot = tonumber(msg.from)
    if not slot or slot == net.me then return true end
    if not mayTalk(slot, CFG.BURST_IN) then
        log.debug("chat: player %d writes too fast, one left out", slot)
        return true
    end
    local text = type(msg[3]) == "string" and M.clean(M.unpack(msg[3])) or nil
    if not text then return true end
    add(slot, text)
    startLooking()
    return true
end

-- From worldchat.lua: another player's message, an own one that went out or
-- did not, someone muted for spam, the player has left.
local function onWorldMessage(id, name, text, folded)
    text = M.clean(text)
    if not text then return end
    addWorld({ id = id, name = M.clean(name, CFG.NAME) or T("player_n", "?"), text = text, folded = folded or nil })
    startLooking()
end

local function onWorldSent(nonce)
    if open and open.nonce == nonce then close("sent") end
end

local REFUSED = { link = "wc_link", ["repeat"] = "wc_repeat", rate = "wc_rate" }
local function onWorldFailed(nonce, text, known, why)
    dropWorld(function(l) return l.nonce == nonce end)
    local here = open and open.nonce == nonce
    if here then open.nonce = nil end       -- the text is still in the line
    local word = here and REFUSED[why]
    addWorld({ note = true, refused = here or nil, text = word and T(word) or T(known and "wc_notsent" or "wc_unsure", text) })
    startLooking()
end

local function onSpam(id, name, toTheEnd)
    name = M.clean(name, CFG.NAME) or T("player_n", "?")
    dropWorld(function(l) return l.note and l.about == id end)
    addWorld({ note = true, spam = true, about = id, id = id, name = name, text = T(toTheEnd and "wc_spamend" or "wc_spam", name) })
    startLooking()
end

local function onWorldLeft() worldLines = {} end

-- Everyone unmuted on the Settings page: no note offers to undo a mute any more.
local function onUnmuted() dropWorld(function(l) return l.note and l.id ~= nil end) end

-- For the bench and a report: how many, never what.
function M.describe()
    return string.format("chat: %d messages kept, line %s%s", #lines, open and "open" or "closed", failed and "; drawing failed" or "")
end

function M.drop()
    local h = hud
    hud = nil
    local uw = h and native.held(h.k)
    if uw then pcall(function() uw:RemoveFromParent() end) end
    if h then
        native.unhold(h.k)
        native.unhold(h.stack)
    end
end
-- The mod is about to leave the world (mpwindow.beforeTravel): the line closes
-- while there is a player to give the input back to, and no look reaches into
-- a world being torn down.
function M.beforeTravel()
    close("leaving the world")
    if owed and escAt then
        escAt = nil
        pcall(giveBack)
    end
    M.drop()
    travelling = now and now() or nil
end
-- Playing alone (main.lua, every tick without a role): only the world chat runs.
function M.alone(inWorld)
    if inWorld and away then M.here() elseif not inWorld and not away then M.worldLeft() end
end
-- In the world (main.lua's tick, once for each): what came on the way is shown.
function M.here()
    away, travelling = false, nil
    if owed or waiting() then startLooking() end
end
-- Another world: what was said stays to be read with the line open. Called
-- every tick on the title screen.
function M.worldLeft()
    close("world left")
    away, travelling = true, nil
    if owed then startLooking() end
    if hud then
        native.unhold(hud.k)
        native.unhold(hud.stack)
    end
    hud, failed = nil, false
end
function M.reset()
    close("session over")
    lines, heard = {}, {}
    M.drop()
end

function M.init(netModule, lobbyModule, logFn, localPCFn, nowFn, infoOfFn)
    net, lobby, log, localPC, now, infoOf = netModule, lobbyModule, log.of(logFn), localPCFn, nowFn, infoOfFn
    world.onMessage, world.onSent, world.onFailed, world.onSpam = onWorldMessage, onWorldSent, onWorldFailed, onSpam
    world.onLeft, world.onUnmuted = onWorldLeft, onUnmuted
    if bound then return end
    if not (RegisterKeyBind and Key and Key.RETURN and Key.ESCAPE) then
        log.error("chat: this UE4SS has no key binds, messages can only be read")
        return
    end
    bound = true
    -- UE4SS calls a bind only with exactly its modifiers held: a "?" typed just
    -- before Enter, or running, has Shift down. Alt+Enter is left to Windows.
    local with = { false }
    if ModifierKey then
        with = { false, { ModifierKey.SHIFT }, { ModifierKey.CONTROL }, { ModifierKey.SHIFT, ModifierKey.CONTROL } }
    end
    local binds = { RETURN = "enter", ESCAPE = "escape", TAB = Key.TAB and "switch" or nil }
    for name, fn in pairs(binds) do
        local function pressed()
            ExecuteInGameThread(function()
                local ok, err = pcall(M[fn])
                if not ok then log.error("chat: %s", tostring(err)) end
            end)
        end
        for _, m in ipairs(with) do
            local okK, errK
            if m then okK, errK = pcall(RegisterKeyBind, Key[name], m, pressed)
            else okK, errK = pcall(RegisterKeyBind, Key[name], pressed) end
            if not okK then log.error("chat: could not bind %s: %s", name, tostring(errK)) end
        end
    end
end

return M
