-- The guest notices when the host is gone (quit, lost its network): nothing
-- from it for LOST_SECONDS, or a "hostbye" when it leaves on purpose. Guests
-- that go are not this module's business: the host's coopnet reports them
-- (lobby: peerleft) and the host passes it on in its roster. The
-- game's own yes/no dialog then asks: wait for the host or quit. Waiting goes
-- to the title screen and joins again from there until the host answers:
-- loading the host's world again inside the old one crashed the guest
-- (stale objects of the old world in the boat sync, 2026-11-17).
local M = {}
local T = require("text")
local log = require("log")

local LOST_SECONDS = 10
local CONFIRM_HOOK = "/Script/Voyage.VoyageBaseDialogWidget:ConfirmDialog"
local CLICK_HOOK = "/Script/Voyage.VoyageBaseDialogWidget:OnConfirmButtonClicked"
local TWO_BUTTONS = "/Game/Data/UI/Dialogs/DA_Dialog_Delete_SaveGameSlot.DA_Dialog_Delete_SaveGameSlot"
-- Yes = wait, No = quit; Cancel (Esc) waits too, so a stray Esc never quits.
local YES, NO = 1, 2

local localPC, lobby
local lastHeard = os.time()
-- The host said it leaves (hostbye), or no longer knows this game (coopnet's
-- "dropped"). Kept until the title screen: with several players the host's
-- last position lines, still on their way, arrived after its hostbye, counted
-- as a sign of life and closed the dialog again.
local gone = false
local shownPath                -- the dialog while it is up
local answer                   -- set by the hook, acted on in tick: YES, NO or 0 (Cancel)
-- The dialog comes up in the middle of playing, and the next click or key meant
-- for the game lands on its button: in all seven cases in the players' logs it
-- was answered "Quit", most within 2 s, and they said they were thrown out
-- without any question (user 2026-12-10). An answer sooner than READ_SECONDS
-- after the question first came up is not one: it is asked again.
local READ_SECONDS = 3
local askedAt                  -- os.clock when the question first came up
local hooked = false

function M.init(logFn, localPCFn, lobbyModule)
    log, localPC, lobby = log.of(logFn), localPCFn, lobbyModule
end

-- A message of the host's own game is a sign of life. Only those: the host's
-- coopnet goes on passing the other guests' lines while its game hangs, so
-- main.lua calls this for the host's slot alone (from, when given, is
-- checked here too).
function M.heard(from)
    if from and from ~= 1 then return end
    lastHeard = os.time()
end

-- Seconds since the host was heard (bugreport: is anyone connected). The host
-- itself hears no host; there coopnet tells who is in the session (lobby's
-- roster), so it is 0 with a guest in it and "never" without.
function M.since()
    if lobby and lobby.role() == "host" then
        return (lobby.guestCount and lobby.guestCount() > 0) and 0 or math.huge
    end
    if gone then return math.huge end
    return os.time() - lastHeard
end

-- coopnet says the link to the host broke: counted as the full silence at
-- once. Unlike hostBye it is undone by the host's next line, as the link may
-- come back by itself.
function M.linkLost()
    lastHeard = math.min(lastHeard, os.time() - LOST_SECONDS)
end

-- The host left on purpose, or has dropped this game.
function M.hostBye()
    gone = true
end

function M.reset()
    lastHeard, answer, gone = os.time(), nil, false
    shownPath, askedAt = nil, nil
end

local function dialog()
    local d = shownPath and StaticFindObject(shownPath)
    if d and d:IsValid() then return d end
end

local function hook()
    if hooked then return end
    hooked = true
    local ok, err = pcall(RegisterHook, CONFIRM_HOOK, function(ctx, result)
        pcall(function()
            local d = ctx:get()
            if not (shownPath and d:GetFullName():find(shownPath, 1, true)) then return end
            answer = result:get().Type
        end)
    end)
    if ok then log.debug("host lost: dialog hook %s", "ok") else log.error("host lost: dialog hook %s", tostring(err)) end
    -- Since Update 7.0 a click no longer goes through ConfirmDialog: only
    -- OnConfirmButtonClicked runs, with the button and no result (tested in
    -- the game 2026-12-04; the guest's "Quit" did nothing and it played on).
    -- The button is told by its label, which show() set.
    local okC, errC = pcall(RegisterHook, CLICK_HOOK, function(ctx, button)
        pcall(function()
            local d = ctx:get()
            if not (shownPath and d:GetFullName():find(shownPath, 1, true)) then return end
            local label = button:get().Text:ToString()
            if label == T("host_lost_quit") then answer = NO
            elseif label == T("host_lost_wait") then answer = YES end
        end)
    end)
    if not okC then log.error("host lost: click hook %s", tostring(errC)) end
end

local function show()
    hook()
    local pc = localPC()
    local gi = require("UEHelpers").GetGameInstance()
    -- ShowDialogK2 gives a single button; the game's yes/no dialog (delete a
    -- save slot) is borrowed and its texts replaced.
    local data = StaticFindObject(TWO_BUTTONS)
    if not (data and data:IsValid()) then data = LoadAsset(TWO_BUTTONS) end
    local d = gi:ShowCommonDialog(pc, data)
    if not (d and d:IsValid()) then log("host lost: no dialog") return end
    pcall(function() d.TitleTB:SetText(FText(T("host_lost_title"))) end)
    -- The host by name: "the other player" may be any of seven now.
    local body = FText(T("host_lost_body", lobby.hostName() or lobby.peerName or "?"))
    pcall(function() d.BodyTB:SetText(body) end)
    pcall(function() if d.BodyRTB:IsValid() then d.BodyRTB:SetText(body) end end)
    pcall(function() d:SetDialogButtonText(FText(T("host_lost_wait")), YES) end)
    pcall(function() d:SetDialogButtonText(FText(T("host_lost_quit")), NO) end)
    shownPath = d:GetFullName():match("%S+%s+(%S+)")
    askedAt = askedAt or os.clock()
    log("host lost: dialog shown (%s)", tostring(shownPath))
end

local function close()
    local d = dialog()
    if d then pcall(function() d:RemoveFromParent() end) end
    shownPath = nil
end

-- settled: the guest's world has been running long enough for the sync.
function M.tick(settled)
    if lobby.role() ~= "guest" or not settled then return end
    -- Kicked by the host (lobby.lua): the host's silence that follows is
    -- expected, and lobby takes the game to the title without a rejoin.
    if lobby.kicked then
        if shownPath then close() end
        answer, askedAt = nil, nil
        return
    end
    local silent = gone or os.time() - lastHeard >= LOST_SECONDS
    if answer and askedAt and os.clock() - askedAt < READ_SECONDS then
        log("host gone: answer %s after %.1f s does not count, asking again", tostring(answer), os.clock() - askedAt)
        answer = nil
        close()
    end
    if answer then
        local a = answer
        log("host gone: answer %s after %.1f s", tostring(a), askedAt and os.clock() - askedAt or 0)
        askedAt = nil
        answer, shownPath = nil, nil
        if a == NO then
            log("host lost: guest quits")
            -- What the teardown removes is not news for the others.
            -- The guest's inventory file now, not up to 20 s old (audit #18).
            pcall(function() require("inv").flush("hostlost") end)
            pcall(function() require("props").pause() require("drops").pause() end)
            -- The Multiplayer window goes first: its widgets must not outlive the
            -- world they belong to (a load from the window crashed, 2026-12-09).
            pcall(function() require("mpwindow").beforeTravel() end)
            pcall(function() require("UEHelpers").GetGameInstance():GotoInitialState() end)
            return
        end
        log("host lost: guest waits, to title screen and connects from there")
        lobby.rejoinFromTitle()
        pcall(function() require("inv").flush("hostlost") end)
        pcall(function() require("props").pause() require("drops").pause() end)
        -- The Multiplayer window goes first: its widgets must not outlive the
        -- world they belong to (a load from the window crashed, 2026-12-09).
        pcall(function() require("mpwindow").beforeTravel() end)
        pcall(function() require("UEHelpers").GetGameInstance():GotoInitialState() end)
        return
    end
    if not silent then
        if shownPath then
            log("host is back")
            close()
        end
        askedAt = nil
        return
    end
    if not shownPath then
        local ok, err = pcall(show)
        if not ok then log.error("host lost: dialog error %s", tostring(err)) end
    end
end

return M
