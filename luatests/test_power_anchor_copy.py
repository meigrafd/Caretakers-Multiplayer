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
    game.run('C.socks.A = s3 clock = clock + 5 told_.plugs[#told_.plugs + 1] = C power.pollCables() poll()')
    assert game.eval(f'power.NP.keptOut["{KEY}"]') is None


# As in the game: an end's socket is what the end hangs on, so an end hung on
# its socket by the mod reads as plugged in, until the game lets go of it
# (report 20261222-002521).
HANGS = '''
hung = 0
do
    local make = newCable
    function newCable(front, cls)
        local c = make(front, cls)
        for _, side in ipairs({ "A", "B" }) do
            c["Sphere" .. side].K2_AttachToComponent = function(_, sock) hung = hung + 1 c.socks[side] = sock end
        end
        return c
    end
end
function look() clock = clock + 0.5 told_.plugs[#told_.plugs + 1] = C power.pollCables() end
function letGo() C.socks.A = nil end
function hold(c)
    local comp = { IsValid = function() return true end, GetOwner = function() return c end }
    local grab = { IsValid = function() return true end, IsGrabbing = function() return c ~= nil end, GrabbedComponent = { Get = function() return comp end } }
    function pawn:GetComponentByClass(cls) if cls == GRAB then return grab end return self.pc end
end
GRAB = obj("/Script/Voyage.PhysicsGrabComponent")
'''


def _hung(game):
    game.run(SETUP)
    game.run(EXTRA)
    game.run(LIB)
    game.run(ADOPT)
    game.run(ANCHOR)
    game.run(HANGS)
    game.run('asRole(2, { 1 })')
    game.run(WATCH)
    game.run('asRole(2, { 1 })')
    game.run(RELOAD)
    game.run('told_ = told poll() poll() poll()')
    game.run(f'lineFrom(1, "{KEY}", "2", "0:0")')
    game.run('adopt() C = cables[#cables]')
    assert game.eval("C.socks.A == s7") is True


def test_a_hung_copy_the_game_lets_go_of_is_not_told_and_hangs_again(game):
    _hung(game)
    game.run('for i = 1, 4 do look() end')
    game.run('letGo() for i = 1, 10 do look() end')      # past the 3 s after plugging
    assert game.eval("C.socks.A == s7") is True
    game.run('letGo() look() letGo() look() look()')     # and every time after
    assert game.eval("C.socks.A == s7") is True
    assert game.eval(f'toldOf("{KEY}")') == ""


def test_the_word_that_its_end_was_let_go_leaves_a_hung_copy_hung(game):
    _hung(game)
    game.run('look() look()')
    game.run(f'lineFrom(1, "{KEY}", "0", "0:0") look()')
    assert game.eval('count("older than the plugs here")') == 0
    game.run('letGo() for i = 1, 10 do look() end')
    assert game.eval("C.socks.A == s7") is True
    assert game.eval(f'toldOf("{KEY}")') == ""


def test_let_go_before_that_word_it_is_followed_all_the_same(game):
    _hung(game)
    game.run('look() look() letGo()')
    game.run(f'lineFrom(1, "{KEY}", "0", "0:0")')
    assert game.eval('count("older than the plugs here")') == 0
    assert game.eval("C.socks.A == s7") is True


def test_a_hung_copy_taken_off_by_this_players_hand_is_told(game):
    _hung(game)
    game.run('for i = 1, 10 do look() end hold(C) letGo() look()')
    assert "|-|-|" in game.eval(f'toldOf("{KEY}")')
    assert game.eval("C.socks.A") is None


def test_the_mooring_look_hangs_it_again_and_keeps_the_copy(game):
    _hung(game)
    game.run('for i = 1, 20 do clock = clock + 1 letGo() power.NP.keepMooringCopies() end')
    assert game.eval("C.socks.A == s7") is True
    assert game.eval("#destroyed") == 0


def test_the_mooring_look_leaves_one_in_this_players_hand(game):
    _hung(game)
    game.run('power.NP.keepMooringCopies() hold(C) letGo() clock = clock + 1 power.NP.keepMooringCopies()')
    assert game.eval("C.socks.A") is None
    assert game.eval("#destroyed") == 1                 # taken off here: gone, and told


def test_with_its_vehicle_unloaded_the_copy_is_made_again_later(game):
    _hung(game)
    game.run('''
    power.NP.keepMooringCopies() letGo()
    power.NP.pinEnd = function() return false end
    power.NP.absentSocket = function(a) return a end
    for i = 1, 8 do clock = clock + 1 power.NP.keepMooringCopies() end''')
    assert game.eval("#destroyed") == 1
    game.run(f'w = power.NP.wishOf("cable", "{KEY}")')
    assert game.eval("w ~= nil and w.msgs[1][5]") == "i12#Socket_7"
    assert game.eval("w.msgs[1][6]") == "-"


# The owner's side: its line taken away on a guest's word, and a new one laid
# in the same socket within the seconds after.
OWNER = '''
fakeProps.markOwn = function() end
power.NP.pieceOf = function() return PIECE end
function lay(inHand)
    C = newCable(false)
    C.CableParticles = {}       -- made in this session: nothing of a save in it
    C.socks.A = s7
    if inHand then hold(C) end
    clock = clock + 0.3
    power.pollCables()
end
'''


def _owner(game):
    game.run(SETUP)
    game.run(EXTRA)
    game.run(LIB)
    game.run(ADOPT)
    game.run(ANCHOR)
    game.run(HANGS)
    game.run('asRole(1, { 2 })')
    game.run(WATCH)
    game.run('asRole(1, { 2 })')
    game.run(RELOAD)
    game.run(OWNER)
    game.run('told_ = told poll() poll() poll() clock = clock + 100 poll() hold(nil) lay()')
    game.run('first = "i" .. idOf(C) for i = 1, 8 do look() end')
    assert game.eval("toldOf(first)") != ""
    game.run('clock = clock + 0.1 power.handle({ "cable", "2", first, HOOK, "-", "-", "1000.0", "100.0", "0", "", "", "", "", "", "", "1:2", from = 2 })')
    assert game.eval('count("mooring line removed by the other")') == 1
    game.run('clock = clock + 2')


def test_a_line_laid_right_after_one_was_removed_is_told(game):
    _owner(game)
    game.run('lay(true) key = "i" .. idOf(C)')
    assert "i12#Socket_7|-" in game.eval("toldOf(key)")


def test_and_one_only_seen_once_it_hangs_on_its_piece(game):
    _owner(game)
    game.run('lay() key = "i" .. idOf(C) for i = 1, 14 do look() end')
    assert game.eval("toldOf(key)") == ""               # the line back in its socket by itself
    game.run('PIECE = m1 look() look()')
    assert game.eval("toldOf(key)").count("i12#Socket_7|-") == 1


def test_the_boats_own_line_back_in_its_socket_is_not_told_for_being_touched(game):
    _owner(game)
    game.run('package.loaded.vehicles.anchorOf = function() return nil end')
    game.run('lay(true) key = "i" .. idOf(C) look() look()')
    assert game.eval("toldOf(key)") == ""
