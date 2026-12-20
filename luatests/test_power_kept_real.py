"""power.lua: a cable stays the cable it is, whoever pulls at it. An end another
player takes out or moves is taken out or moved here through the game, on the
very cable that is here. Before, a cable this player had laid was taken for
handed over then (destroyed in every game and its length given away), and one of
the save was swapped for a copy (audit #4 marked the last real one); with two
copies on one PC both were seen gone for everybody (2026-12-19).
Mocks from test_power_gate.py plus props.isCopy, props.suppressGone, the cable
class and a destroy recorder."""

from test_power_gate import SETUP

EXTRA = '''
reeled, destroyed, released, suppressed = {}, {}, {}, {}
propsCopies = {}
byId = {}
fakeProps.isCopy = function(id) return propsCopies[tostring(id)] == true end
fakeProps.suppressGone = function(id) suppressed[#suppressed + 1] = id end
fakeProps.findById = function(id) return byId[tostring(id)] end
cableClass = obj("/Script/Voyage.ModulesConnectCable")
LoadAsset = function() end

-- Lookups by save id (resolve), sockets by class (findSocket), and what the
-- game does to a cable: reel it in, destroy it, release an end.
local function findable(a, id)
    a.pc.GetOwner = function() return a end
    byId[tostring(id)] = a.pc
end
for _, m in ipairs({ m1, m2 }) do
    findable(m, m.pc.PersistentUniqueId)
    function m:GetClass() return { GetFName = function() return name("BP_Module_Tank_C") end } end
    function m:K2_GetComponentsByClass()
        local t = {}
        for _, s in pairs(self.sockets) do t[#t + 1] = s end
        return t
    end
end
for _, s in pairs(m1.sockets) do function s:ReleaseSocketCable() released[#released + 1] = self.path end end
for _, s in pairs(m2.sockets) do function s:ReleaseSocketCable() released[#released + 1] = self.path end end
s7 = addSocket(m2, "Socket_7")
function s7:ReleaseSocketCable() released[#released + 1] = self.path end
for _, c in ipairs({ c1, c2, c3 }) do
    findable(c, c.pc.PersistentUniqueId)
    function c:IsA(cls) return cls == cableClass end
    function c:StartCableReelIn() reeled[#reeled + 1] = self.path return true end
    function c:K2_DestroyActor() destroyed[#destroyed + 1] = self.path self.gone = true end
end

function unplugs(s)
    for _, c in ipairs({ c1, c2, c3 }) do
        for k, v in pairs(c.socks) do if v == s then c.socks[k] = nil end end
    end
end
gameLib = obj("/Script/Voyage.Default__VoyageMiscBlueprintFunctionLibrary")
function gameLib:DisconnectCableFromSocket(s) unplugs(s) end

controller = {}
-- This game is slot `me`, the others are `others`.
function players(me, others)
    fakeNet.me = me
    guests = {}
    for _, s in ipairs(others) do guests[s] = true end
    power.init(fakeNet, function() end, function() controller.Pawn = pawn return controller end, function() return clock end, fakeProps,
        function() end, me == 1, nil)
end

-- A cable line from another player (from: its slot).
function cableFrom(from, key, a, b)
    clock = clock + 0.1
    power.handle({ "cable", tostring(from), key, "/Game/Cable.BP_ModuleCable_Electric_C", a, b,
        "1000.0", "500.0", "0", "", "", "", "", "", from = from })
end
'''


def _setup(game, me=3, others=(1, 2)):
    game.run(SETUP)
    game.run(EXTRA)
    game.run(f'players({me}, {{ {", ".join(str(s) for s in others)} }})')
    game.run('poll() poll()')                          # the baseline
    return game.lua.globals()


def _n(game, name):
    return int(game.eval(f'#{name}'))


def _plugs(game):
    return game.eval("(c1.socks.A and c1.socks.A.path or '-') .. '|' .. (c1.socks.B and c1.socks.B.path or '-')")


# --- an end taken out by another player -------------------------------------

def test_an_end_pulled_from_a_cable_of_the_save_comes_out_here_too(game):
    _setup(game, me=2, others=(1,))
    a = game.eval("c1.socks.A.path")
    game.run('cableFrom(1, "i101", "i11#Socket_1", "-")')
    assert _plugs(game) == f"{a}|-"
    assert _n(game, 'destroyed') == 0 and _n(game, 'reeled') == 0


def test_an_end_pulled_from_a_cable_we_laid_does_not_take_it_away(game):
    # The fault: both games lost the cable the moment the other touched it.
    _setup(game, me=2, others=(1,))
    game.run('fakeProps.wire = function(id) return id == "101" and "g2_101" or id end')
    game.run('fakeProps.findById = function(id) return byId[(tostring(id):gsub("^g2_", ""))] end')
    assert game.eval('power.NP.laidHere("ig2_101", "101")') is True
    game.run('cableFrom(1, "ig2_101", "i11#Socket_1", "-")')
    assert game.eval('c1.socks.B') is None and game.eval('c1.socks.A ~= nil')
    assert _n(game, 'destroyed') == 0 and _n(game, 'reeled') == 0 and _n(game, 'released') == 0


def test_an_end_pulled_from_our_copy_keeps_the_copy(game):
    _setup(game, me=2, others=(1,))
    game.run('power.NP.copies["101"] = 1')
    game.run('cableFrom(1, "i101", "-", "i12#Socket_1")')
    assert game.eval('c1.socks.A') is None and game.eval('c1.socks.B ~= nil')
    assert _n(game, 'destroyed') == 0


def test_the_end_pulled_there_is_not_sent_back_as_a_change_here(game):
    _setup(game, me=2, others=(1,))
    game.run('cableFrom(1, "i101", "i11#Socket_1", "-") n = #sent clock = clock + 5 poll() clock = clock + 5 poll()')
    assert not any(game.eval(f'sent[{i}][2]').startswith("cable|i101|")
                   for i in range(int(game.eval('n')) + 1, _n(game, 'sent') + 1))


# --- who hands a removed cable over -----------------------------------------

def test_a_cable_of_the_save_is_handed_over_by_the_lowest_slot_only(game):
    # Real everywhere, also after an end was moved here: slot 1 hands it over.
    _setup(game, me=3, others=(1, 2))
    game.run('c1.socks.B = s7 poll()')
    assert game.eval('fakeProps.goneHook(c1, "101", 2)') is False
    assert _n(game, 'reeled') == 0


def test_the_lowest_slot_hands_it_over(game):
    _setup(game, me=1, others=(2, 3))
    assert game.eval('fakeProps.goneHook(c1, "101", 2)') is True
    assert _n(game, 'destroyed') == 1 and _n(game, 'reeled') == 0


# --- a vehicle's anchor line (user 2026-12-18, report 024525) ---------------------

ANCHOR = '''
claims = {}
package.loaded.boat.claim = function(why) claims[#claims + 1] = why end
c1.bMooringCable = true
package.loaded.vehicles = { anchorOf = function(a, b)
    if (a == "-") == (b == "-") then return nil end
    return "v1"
end }
'''


def test_an_anchor_line_the_game_lets_go_of_is_not_sent_and_takes_no_boat(game):
    # At a guest's join both gyro lines came out in its game: sent, they were
    # removed in every game, and the boat went to that guest.
    _setup(game)
    game.run(ANCHOR + 'c1.socks.B = nil poll() n = #sent claims = {}')
    game.run('c1.socks.A = nil poll()')
    assert game.eval('#sent') == game.eval('n')
    assert game.eval('#claims') == 0


def test_an_anchor_line_taken_out_by_hand_is_sent_but_takes_no_boat(game):
    _setup(game)
    game.run(ANCHOR + 'c1.socks.B = nil poll() n = #sent claims = {}')
    game.run('''
        local grab = { IsValid = function() return true end, IsGrabbing = function() return true end,
            GrabbedComponent = { Get = function() return { IsValid = function() return true end, GetOwner = function() return c1 end } end } }
        pawn = pawn or {}
        pawn.GetComponentByClass = function() return grab end
        objects["/Script/Voyage.PhysicsGrabComponent"] = obj("/Script/Voyage.PhysicsGrabComponent")
        c1.socks.A = nil poll()
    ''')
    assert game.eval('#sent') > game.eval('n')
    assert game.eval('#claims') == 0
