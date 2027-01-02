-- Guest arrival: the world is visible well before the character has spawned
-- and the sync is running. Until then the guest sees the game's own loading
-- screen with a picture on it, the growth chambers of the Lazarus complex, with
-- movement and look locked. Until 2027-01-02 it looked at the boat through a
-- camera, or at what that took for the boat: the empty placeholder barge at the
-- world's origin, where lost things float (user, 2027-01-02). A picture and not
-- the place itself: that would have to be loaded at every join.
local M = {}

local SCREEN_CLASS = "/Game/UI/BP_LoadingScreen.BP_LoadingScreen_C"
local WBL = "/Script/UMG.Default__WidgetBlueprintLibrary"
local KRL = "/Script/Engine.Default__KismetRenderingLibrary"
local PICTURE = "ue4ss/Mods/CoopSync/coopnet/loading.jpg"
local SCALE_TO_FILL = 5         -- EStretch
local VIEWPORT_Z = 900          -- over the game's HUD, under our notices and the chat (1000)
local log = require("log")
local localPC
local active, done = false, false
local screenPath

local function pathOf(o) return o:GetFullName():match("%S+%s+(%S+)") end

local function lookup(path)
    if not path then return nil end
    local o = StaticFindObject(path)
    if o and o:IsValid() then return o end
end

local function showScreen(pc)
    if lookup(screenPath) then return end
    local w = StaticFindObject(WBL):Create(pc, StaticFindObject(SCREEN_CLASS), pc)
    if not (w and w:IsValid()) then return end
    w:AddToViewport(VIEWPORT_Z)
    screenPath = pathOf(w)
    local img = w.BP_VoyageMenuBackground.BackgroundImg
    local box = img:GetParent()
    box:SetStretch(SCALE_TO_FILL)           -- cut on a wider or narrower screen, not stretched
    box:GetParent():SetRenderOpacity(1)     -- 0 until the game fades it in
    -- Without the picture the game's own background stays.
    local tex = StaticFindObject(KRL):ImportFileAsTexture2D(pc, PICTURE)
    if not (tex and tex:IsValid()) then log.error("loading view: no picture from %s", PICTURE) return end
    img:SetBrushFromTexture(tex, true)
    log.debug("loading view: picture shown")
end

local function hold()
    local pc = localPC()
    if not (pc and pc:IsValid()) then return end
    if not active then
        active = true
        pc:SetIgnoreMoveInput(true)
        pc:SetIgnoreLookInput(true)
        log.debug("loading view: on")
    end
    local ok, err = pcall(showScreen, pc)
    if not ok then log.error("loading view: %s", tostring(err)) end
end

local function dropScreen()
    local w = lookup(screenPath)
    if w then pcall(function() w:RemoveFromParent() end) end
    screenPath = nil
end

local function release()
    if not active then return end
    active = false
    local pc = localPC()
    if pc and pc:IsValid() then
        pc:ResetIgnoreMoveInput()
        pc:ResetIgnoreLookInput()
    end
    dropScreen()
    log.debug("loading view: off")
end

function M.init(logFn, localPCFn) log, localPC = log.of(logFn), localPCFn end

-- Called every tick while the guest is in the world; once ready it lets go
-- and stays out until the next world.
function M.tick(_, ready)
    if done then return end
    if ready then release() done = true return end
    hold()
end

function M.reset()
    dropScreen()
    active, done = false, false
end

return M
