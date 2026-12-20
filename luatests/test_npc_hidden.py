"""npc.lua's marks of hidden creatures are kept by address, and the game gives
a freed actor's address to a later one: the mark of a hidden creature that is
gone must not hide the next one from the scan (report 20261220-225754: a
guest's own ram shark never hidden, seen and fought by that guest alone)."""
from test_npc_line import SETUP

HOLDS = '''
alive, dropped, nextH, heldAddr = {}, {}, 0, {}
CoopNativeHold = function(addr) nextH = nextH + 1 heldAddr[nextH] = addr alive[nextH] = true return nextH end
CoopNativeAlive = function(h) return alive[h] == true end
CoopNativeDrop = function(h) dropped[#dropped + 1] = h alive[h] = nil end
'''

GUEST = '''
fakeNet.me = 2
lines = {}
npc.init(fakeNet, function() end, function() return { Pawn = nil } end, function() return clock end, function() end, false)
local log = require("log")
log.debugOn = true
local debug0 = log.debug
log.debug = function(f, ...) lines[#lines + 1] = string.format(f, ...) return debug0(f, ...) end
function said(text) local n = 0 for _, l in ipairs(lines) do if l:find(text, 1, true) then n = n + 1 end end return n end
function step(n) for _ = 1, n or 1 do clock = clock + 1.1 npc.tick() end end
-- A shark of this game's own that the host does not have, at an address.
function own(id, addr)
    local a = makeShark(id)
    function a:GetAddress() return addr end
    function a:SetActorTickEnabled(v) self.ticks = v end
    return a
end
npc.handle({ "npcs", "5", "id7", from = 1 })
'''


def _guest(game, holds=False):
    game.run((HOLDS if holds else '') + SETUP + GUEST)


def test_a_new_creature_at_a_gone_hidden_ones_address_is_hidden_as_well(game):
    _guest(game)
    game.run('first = own(5, 9000) found = { first } step(2)')
    assert game.eval('first.hiddenInGame') is True
    game.run('second = own(6, 9000) found = { second } step(3)')
    assert game.eval('second.hiddenInGame') is True
    assert game.eval('said("id6 does not exist on host, hidden")') == 1
    assert game.eval('said("is gone, is Shark6\'s now")') == 1


def test_a_hidden_creature_that_lives_stays_out_and_is_hidden_once(game):
    _guest(game)
    game.run('first = own(5, 9000) found = { first } step(6)')
    assert game.eval('first.hiddenInGame') is True
    assert game.eval('said("id5 does not exist on host, hidden")') == 1
    assert game.eval('said("is gone")') == 0
    assert game.eval('npc.actors().id5') is None


def test_with_the_dll_a_freed_actors_mark_is_let_go_at_the_next_scan(game):
    _guest(game, holds=True)
    game.run('first = own(5, 9000) found = { first } step(2)')
    assert game.eval('first.hiddenInGame') is True and game.eval('#dropped') == 0
    game.run('for h, a in pairs(heldAddr) do if a == 9000 then alive[h] = nil end end found = {} step(3)')
    assert game.eval('npc.hiddenHere(9000, first:GetFullName())') is False
    assert game.eval('said("is gone")') == 0                 # let go by the scan, nobody was taken for it


def test_with_the_dll_the_same_name_at_the_address_is_another_once_the_hold_is_gone(game):
    """A placed creature streamed out and in again has its name again, and may
    get its address again: the DLL's weak pointer tells them apart."""
    _guest(game, holds=True)
    game.run('first = own(5, 9000) found = { first } step(2)')
    game.run('for h, a in pairs(heldAddr) do if a == 9000 then alive[h] = nil end end')
    game.run('again = own(5, 9000) found = { again } step(3)')
    assert game.eval('again.hiddenInGame') is True
    assert game.eval('said("id5 does not exist on host, hidden")') == 2


def test_with_the_dll_a_living_hidden_one_keeps_its_mark(game):
    _guest(game, holds=True)
    game.run('first = own(5, 9000) found = { first } step(6)')
    assert game.eval('said("id5 does not exist on host, hidden")') == 1
    assert game.eval('npc.hiddenHere(9000, first:GetFullName())') is True
    assert game.eval('#dropped') == 0
