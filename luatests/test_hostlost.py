"""hostlost.lua: the question after the host went. An answer that comes before
it could be read (a click meant for the game) does not throw the player out."""

SETUP = '''
clock = 100
os.clock = function() return clock end
hooks, shown, went = {}, {}, 0
RegisterHook = function(path, fn) hooks[path:match("[^:]+$")] = fn end
FText = function(s) return s end
StaticFindObject = function(path)
    if path:find("DA_Dialog", 1, true) then return { IsValid = function() return true end } end
    return shown[path]
end
local n = 0
gi = {}
function gi:ShowCommonDialog()
    n = n + 1
    local d = { path = "/T.Dialog_" .. n, buttons = {} }
    function d:IsValid() return true end
    function d:GetFullName() return "Dialog " .. self.path end
    d.TitleTB = { SetText = function() end }
    d.BodyTB = { SetText = function() end }
    d.BodyRTB = { IsValid = function() return false end }
    function d:SetDialogButtonText(t, type) self.buttons[type] = t end
    function d:RemoveFromParent() self.removed = true end
    shown[d.path], last = d, d
    return d
end
function gi:GotoInitialState() went = went + 1 end
package.preload.UEHelpers = function() return { GetGameInstance = function() return gi end } end
lobby = { role = function() return "guest" end, hostName = function() return "H" end, rejoinFromTitle = function() rejoined = true end }
package.loaded.inv = { flush = function() end }
package.loaded.props = { pause = function() end }
package.loaded.drops = { pause = function() end }
package.loaded.mpwindow = { beforeTravel = function() end }
hl = require("hostlost")
hl.init(function() end, function() return {} end, lobby)
hl.reset()
function param(v) return { get = function() return v end } end
function click(type)
    local d = last
    hooks.OnConfirmButtonClicked(param(d), param({ Text = { ToString = function() return d.buttons[type] end } }))
end
'''


def test_a_click_meant_for_the_game_is_no_answer(game):
    game.run(SETUP)
    game.run('hl.hostBye() hl.tick(true) first = last clock = clock + 0.4 click(2) hl.tick(true)')
    assert game.eval('went') == 0 and game.eval('first.removed') is True
    assert game.eval('last ~= first') is True                      # asked again at once
    # The question stands since 3.1 s now: this one is meant.
    game.run('clock = clock + 2.7 click(2) hl.tick(true)')
    assert game.eval('went') == 1 and game.eval('rejoined') is None


def test_waiting_goes_back_in_over_the_title(game):
    game.run(SETUP)
    game.run('hl.hostBye() hl.tick(true) clock = clock + 5 click(1) hl.tick(true)')
    assert game.eval('went') == 1 and game.eval('rejoined') is True


def test_the_host_coming_back_takes_the_question_away(game):
    game.run(SETUP)
    game.run('hl.linkLost() hl.tick(true) hl.heard(1) hl.tick(true)')
    assert game.eval('last.removed') is True and game.eval('went') == 0
    # A later loss is a new question with its own time to read.
    game.run('clock = clock + 60 hl.linkLost() hl.tick(true) clock = clock + 1 click(2) hl.tick(true)')
    assert game.eval('went') == 0
