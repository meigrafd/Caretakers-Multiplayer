"""pausemenu.lua: the game's own word that a save began or ended
(VoyageSaveIndicatorWidget, heard through the DLL) collapses the save notice
in that tick where the mod hides it; the searches stay."""

SETUP = r'''
logs, hooked, ROLE, QUIET = {}, {}, "guest", 0
package.loaded.native = { hooks = function() return DLL end,
    onCall = function(path, fn) hooked[path:match(":(.+)$")] = fn return OK ~= false end }
for _, m in ipairs({ "mpwindow", "drift", "friends" }) do package.loaded[m] = { reset = function() end } end
package.loaded.UEHelpers = package.loaded.UEHelpers or {}
package.loaded.notice = { isOwn = function(w) return w.own == true end }
package.loaded.pausemenu = nil
PM = require("pausemenu")
LOBBY = { role = function() return ROLE end, lastSaveAt = function() return 0 end }
PM.init(function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end, function() end, LOBBY)
function widget(path, v)
    local w = { v = v or 0, path = path }
    function w:IsValid() return true end
    function w:GetVisibility() return self.v end
    function w:SetVisibility(x) self.v = x end
    function w:GetFullName() return "BP_SaveGameIndicator_C " .. self.path end
    function w:GetClass() return { GetFName = function() return { ToString = function() return "BP_SaveGameIndicator_C" end } end } end
    return w
end
'''


def _setup(game, dll=True):
    game.run('DLL = %s' % ('true' if dll else 'false'))
    game.run(SETUP)


def test_both_functions_are_hooked_once(game):
    _setup(game)
    game.run('PM.SV.hook() first = hooked.OnSaveGameBegin PM.SV.tryAt = -100 PM.SV.hook()')
    assert game.eval('hooked.OnSaveGameBegin == first and hooked.OnSaveGameCompleted ~= nil')
    assert game.eval('PM.SV.done') is True


def test_without_the_dll_nothing_is_hooked(game):
    _setup(game, dll=False)
    game.run('PM.SV.hook()')
    assert game.eval('next(hooked) == nil') and game.eval('PM.SV.done') is True


def test_a_guests_save_notice_is_collapsed_when_the_save_begins(game):
    _setup(game)
    game.run('PM.SV.hook() w = widget("/Engine/T.HUD.Save") hooked.OnSaveGameBegin(w)')
    assert game.eval('w.v') == 1
    assert game.eval('PM.SV.heard.OnSaveGameBegin') == 1


def test_the_hosts_own_save_keeps_its_notice_and_a_quiet_one_does_not(game):
    _setup(game)
    game.run('ROLE = "host" PM.SV.hook() w = widget("/Engine/T.HUD.Save") hooked.OnSaveGameBegin(w)')
    assert game.eval('w.v') == 0                # saved from the menu: the notice shows
    game.run('LOBBY.quietUntil = os.time() + 30 hooked.OnSaveGameBegin(w)')
    assert game.eval('w.v') == 1                # the mod's silent autosave


def test_alone_nothing_is_hidden(game):
    _setup(game)
    game.run('ROLE = nil PM.SV.hook() w = widget("/Engine/T.HUD.Save") hooked.OnSaveGameCompleted(w)')
    assert game.eval('w.v') == 0


def test_the_mods_own_notice_is_left_alone_and_the_hosts_is_given_back(game):
    _setup(game)
    game.run('PM.SV.hook() own = widget("/Engine/T.HUD.Own") own.own = true hooked.OnSaveGameBegin(own)')
    assert game.eval('own.v') == 0
    # The host's notice had "hit test invisible" (3): that is what it gets back.
    game.run('ROLE = "host" LOBBY.quietUntil = os.time() + 30 w = widget("/Engine/T.HUD.Save", 3)')
    game.run('StaticFindObject = function(p) if p == w.path then return w end end FindObjects = function() return {} end')
    game.run('hooked.OnSaveGameBegin(w) assert(w.v == 1) LOBBY.quietUntil = 0 pcall(PM.tick)  -- the notices come first in a tick; the menu itself is not set up here')
    assert game.eval('w.v') == 3
