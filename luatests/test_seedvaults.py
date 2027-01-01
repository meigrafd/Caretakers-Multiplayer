"""seedvaults.lua: a seed storage opened in one game opens in all. The lid's program as
read in the game's files: a press counts only while no lid moves, IsOpened turns at the end."""
import pytest

SETUP = r'''
SENT, STATE, VAULTS, VER, ROLE = {}, {}, {}, 1, "host"
function vault(name, open)
    local v = { IsOpened = open or false, IsAnimating = false, presses = 0 }
    function v:IsValid() return true end
    function v:GetFullName() return "BP_HumanSeedVaultUnit2_C /Game/M.M:P." .. name end
    function v:GetFName() return { ToString = function() return name end } end
    function v:InteractAction() self.presses = self.presses + 1 self.IsAnimating = true HEARD(self) end
    function v:finish() self.IsOpened, self.IsAnimating = not self.IsOpened, false end
    VAULTS[#VAULTS + 1] = v
    VER = VER + 1
    return v
end
HEARD = function() end
local native = require("native")
native.all = function() return VAULTS, VER end
native.onCall = function(_, fn) HEARD = fn return true end
StaticFindObject = function() return { IsValid = function() return true end, GetAddress = function() return 1 end } end
SV = require("seedvaults")
SV.init({ send = function(k, p, v) SENT[#SENT + 1] = p .. "=" .. v STATE[p] = v end,
          stateValue = function(_, p) return STATE[p] end }, { role = function() return ROLE end }, function() end)
T = 0
function tick() T = T + 1 SV.tick(T) end
function comes(name, v) STATE["/Game/M.M:P." .. name] = v SV.handle({ "svault", "1", "/Game/M.M:P." .. name, v }) tick() end
'''


@pytest.fixture
def g(game):
    game.run(SETUP)
    return game


def test_a_press_here_is_sent_once(g):
    g.run('a = vault("A") tick() a:InteractAction() a:InteractAction() a:finish() tick()')
    assert list(g.eval("SENT").values()) == ["/Game/M.M:P.A=1"]
    g.run('a:InteractAction()')
    assert g.eval("SENT[2]") == "/Game/M.M:P.A=0"


def test_another_players_press_is_done_here_and_not_sent_back(g):
    g.run('a = vault("A") tick() comes("A", "1") tick()')
    assert g.eval("a.presses") == 1 and g.eval("#SENT") == 0
    g.run('a:finish() tick() comes("A", "1")')
    assert g.eval("a.presses") == 1 and g.eval("a.IsOpened") is True


def test_shut_again_while_the_lid_still_opens(g):
    g.run('a = vault("A") tick() comes("A", "1") comes("A", "0")')
    assert g.eval("a.presses") == 1
    g.run('a:finish() tick() a:finish() tick()')
    assert g.eval("a.presses") == 2 and g.eval("a.IsOpened") is False


def test_one_that_loads_later_takes_the_word(g):
    g.run('comes("B", "1") b = vault("B") c = vault("C", true) tick()')
    assert g.eval("b.presses") == 1 and g.eval("c.presses") == 0


def test_alone_nothing_is_sent(g):
    g.run('a = vault("A") tick() ROLE = nil a:InteractAction()')
    assert g.eval("#SENT") == 0
