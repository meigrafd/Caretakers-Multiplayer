"""power.lua: the copy of a cable that has one end in, which the game cannot
plug (no TryEstablishConnection since Update 8; the end is hung on its socket).
The host laid the gyro's anchor line four times, and each time it was removed
3-4 s later: "mooring line removed by the other" (user 2026-12-20, report
20261220-210140). At the guest the copy read "-|-"; what this game was still to
follow of it had been forgotten, because the copy, just made, was taken for a
cable the world had loaded again; so the word that the end had been let go on
its anchor piece was dropped as older than the plugs there, and once the 3 s
after plugging were over the copy went out as taken out by the guest.
Mocks from test_power_adopt.py and test_power_reload.py (the DLL's word of
cables made)."""
from test_power_gate import SETUP
from test_power_kept_real import EXTRA
from test_power_adopt import ADOPT
from test_power_fields import WATCH
from test_power_game_plug import LIB
from test_power_reload import RELOAD

ANCHOR = '''
package.loaded.vehicles = { anchorOf = function(a, b)
    if (a == "-") == (b == "-") then return nil end
    return "v1"
end }
HOOK = "/Game/Blueprints/Cables/BP_ModuleCable_Hook.BP_ModuleCable_Hook_C"
obj(HOOK)
local plain = newCable
function newCable(front, cls)
    local c = plain(front, cls or HOOK)
    c.bMooringCable = true
    -- Each end a part of its own that can be put somewhere.
    for _, side in ipairs({ "SphereA", "SphereB" }) do
        local s = { at = { X = 0, Y = 0, Z = 0 } }
        function s:IsValid() return true end
        function s:K2_GetComponentLocation() return self.at end
        function s:K2_SetWorldLocation(l) self.at = l end
        function s:GetAttachParent() return nil end
        c[side] = s
    end
    -- As the game makes one: with its points, and heard of by the DLL as just made.
    c.CableParticles = { {} }
    function c:GetGameTimeSinceCreation() return 0.1 end
    if told_ then madeNow[c] = true told_.plugs[#told_.plugs + 1] = c end
    c.pc.GetOwner = function() return c end
    byId[tostring(c.pc.PersistentUniqueId)] = c.pc
    return c
end
function consoleFn(cmd) if cmd:find("^summon") then newCable(false) end end
function s7:IsSocketConnected() return false end
function s7:IsSocketConnectedOrHasCable() return false end
-- The owner's line: one end in the vehicle's socket, the other let go (held "0") at a place.
function lineFrom(from, key, held, ver)
    clock = clock + 0.1
    power.handle({ "cable", tostring(from), key, HOOK, "i12#Socket_7", "-", "1000.0", "100.0", held, "10", "20", "30", "", "", "",
        ver, from = from })
end
-- The copy goes by the owner's name here (props.alias), as in the game.
local wireOf, localOf = {}, {}
fakeProps.alias = function(peerId, localId) wireOf[tostring(localId)] = peerId localOf[peerId] = tostring(localId) end
fakeProps.wire = function(id) return wireOf[tostring(id)] or id end
local find = fakeProps.findById
fakeProps.findById = function(id) return find(localOf[tostring(id)] or id) end
local LOG = require("log")
LOG.debugOn = true
LOG.sink = function(_, fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end
function adopt()
    clock = clock + 0.6
    local ok, err = pcall(power.adoptPending)
    if not ok then logs[#logs + 1] = "ADOPT ERROR " .. tostring(err) end
end
function count(pat)
    local n = 0
    for _, l in ipairs(logs) do if l:find(pat, 1, true) then n = n + 1 end end
    return n
end
function toldOf(key)
    local t = {}
    for _, s in ipairs(sent) do if tostring(s[2]):find("cable|" .. key .. "|", 1, true) == 1 then t[#t + 1] = s[2] end end
    return table.concat(t, " ; ")
end
'''


KEY = "ih-555"
PLUGS = "i12#Socket_7|-"


def _copy(game):
    game.run(SETUP)
    game.run(EXTRA)
    game.run(LIB)
    game.run(ADOPT)
    game.run(ANCHOR)
    game.run('asRole(2, { 1 })')
    game.run(WATCH)
    game.run(RELOAD)
    game.run('told_ = told')
    game.run('poll() poll() poll()')
    game.run(f'lineFrom(1, "{KEY}", "2", "0:0")')       # in the owner's hand
    game.run('adopt() C = cables[#cables]')
    assert game.eval('count("the game cannot plug a single end, kept at the socket")') == 1


def test_a_copy_just_made_is_no_cable_the_world_loaded_again(game):
    _copy(game)
    game.run('power.pollCables() poll()')
    assert game.eval(f'power.NP.back["{KEY}"]') is None
    assert game.eval(f'power.NP.wanted["{KEY}"]') == PLUGS
    assert game.eval('count("here as -|-, the others have")') == 0
    assert game.eval('count("should be ")') == 1         # plugged once, not again and again


def test_but_one_the_world_loads_again_later_is(game):
    _copy(game)
    game.run('power.pollCables() poll()')
    # The same path heard of as made once more: that is the world's doing.
    game.run('madeNow[C] = true told_.plugs[#told_.plugs + 1] = C power.pollCables()')
    assert game.eval('count("here as -|-, the others have")') == 1


def test_a_copy_the_game_cannot_plug_is_not_told_as_taken_out(game):
    _copy(game)
    game.run('power.pollCables() poll()')
    # However it came to be forgotten what this game was still to follow.
    game.run(f'power.NP.wanted["{KEY}"] = nil')
    game.run('for i = 1, 10 do clock = clock + 0.5 power.pollCables() poll() end')     # past the 3 s after plugging
    assert game.eval(f'toldOf("{KEY}")') == ""


def test_the_word_that_its_end_was_let_go_is_followed(game):
    _copy(game)
    game.run('power.pollCables() poll()')
    game.run(f'power.NP.wanted["{KEY}"] = nil n = count("should be ")')
    game.run(f'lineFrom(1, "{KEY}", "0", "0:0")')        # let go, with where it lies
    assert game.eval('count("older than the plugs here")') == 0
    assert game.eval('count("should be ") - n') == 1


def test_once_the_copy_reads_otherwise_that_is_over(game):
    _copy(game)
    assert game.eval(f'power.NP.keptOut["{KEY}"] ~= nil')
    game.run('C.socks.A = s7 clock = clock + 5 told_.plugs[#told_.plugs + 1] = C power.pollCables() poll()')
    assert game.eval(f'power.NP.keptOut["{KEY}"]') is None
