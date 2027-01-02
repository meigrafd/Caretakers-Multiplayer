"""loading.lua: what a guest sees while it joins. A camera stood at the world's origin over
the placeholder barge there, among what floats in the sea (user 2027-01-02)."""

SETUP = r'''
logs = {}
OVER = { SetRenderOpacity = function(_, o) opacity = o end }
BOX = { SetStretch = function(_, s) stretch = s end, GetParent = function() return OVER end }
IMG = { SetBrushFromTexture = function(_, t) brush = t end, GetParent = function() return BOX end }
SCREEN = { IsValid = function() return not gone end, GetFullName = function() return "Screen screen" end, AddToViewport = function() shown = true end,
    RemoveFromParent = function() gone = true end, BP_VoyageMenuBackground = { BackgroundImg = IMG } }
TEX = { IsValid = function() return true end }
StaticFindObject = function(p)
    if p:find("WidgetBlueprintLibrary") then return { Create = function() made = (made or 0) + 1 return SCREEN end } end
    if p:find("KismetRenderingLibrary") then return { ImportFileAsTexture2D = function(_, _, path) file = path return TEX end } end
    return p == "screen" and SCREEN or {}
end
PC = { IsValid = function() return true end }
for _, f in ipairs({ "SetIgnoreMoveInput", "SetIgnoreLookInput" }) do PC[f] = function() locked = true end end
for _, f in ipairs({ "ResetIgnoreMoveInput", "ResetIgnoreLookInput" }) do PC[f] = function() locked = false end end
loading = require("loading")
loading.init(function(f, ...) logs[#logs + 1] = string.format(f, ...) end, function() return PC end)
'''


def test_the_picture_is_shown_until_the_guest_is_ready(game):
    game.run(SETUP + 'loading.tick(1, false) loading.tick(2, false)')
    assert game.eval('made == 1 and shown and locked and brush == TEX')
    assert game.eval('opacity == 1 and stretch == 5')     # the game's own frame is see-through at first
    assert game.eval('file').endswith("coopnet/loading.jpg")
    game.run('loading.tick(3, true)')
    assert game.eval('gone and not locked')
    game.run('loading.tick(4, false)')
    assert game.eval('made') == 1


def test_without_the_picture_the_games_background_stays(game):
    game.run(SETUP + 'TEX = nil loading.tick(1, false) loading.tick(2, false)')
    assert game.eval('brush == nil and made == 1 and opacity == 1')
    assert any("no picture" in l for l in game.eval('logs').values())
