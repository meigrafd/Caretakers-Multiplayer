"""A guest that joined was set down at its own place 2.3 km from the host's
quay (2026-12-16, 23:23). Its game unloaded the quay: the moored jet ski's
line came out of its socket there, power.lua took that for the guest letting
go, sent it to everyone and handed the boat to that guest (boat.claim), and
the boat followed the guest's unloading game out to sea. An end that comes
out with no player near is not sent (power.lua, NP.farFromPlayer), and a game
takes a boat only with its player near it (boat.lua, own.claimFar)."""
from test_power_gate import SETUP as GATE_SETUP

FAR = '''
claims = {}
package.loaded.boat.claim = function(why) claims[#claims + 1] = why end
function place(c, x)
    local at = { K2_GetComponentLocation = function() return { X = x, Y = 0, Z = 0 } end }
    c.SphereA, c.SphereB = at, at
end
'''


def _lines(g, key):
    out, i = [], 1
    while g.sent[i] is not None:
        if g.sent[i][2].startswith(f"cable|{key}|"):
            out.append(g.sent[i][2])
        i += 1
    return out


def test_an_end_coming_out_far_from_the_player_is_the_world_unloading(game):
    game.run(GATE_SETUP + FAR)
    g = game.lua.globals()
    game.run('c1.bMooringCable = true place(c1, 230000) poll() poll()')
    game.run('c1.socks.A = nil poll()')
    assert _lines(g, "i101") == []
    assert game.eval('#claims') == 0
    # Not sent later either: the state here is the new one.
    game.run('poll()')
    assert _lines(g, "i101") == []


def test_an_end_let_go_by_the_player_is_sent_and_takes_the_boat(game):
    game.run(GATE_SETUP + FAR)
    g = game.lua.globals()
    # A mooring line reeling in: its ends up to 21 m off, still in reach.
    game.run('c1.bMooringCable = true place(c1, 2100) poll() poll()')
    game.run('c1.socks.A = nil poll()')
    assert len(_lines(g, "i101")) == 1
    assert game.eval('#claims') == 1


def test_a_cable_far_away_coming_out_at_both_ends_is_not_removed_everywhere(game):
    # Unloaded with both sockets, the cable read "-|-": sent, the others took
    # it for removed and handed out its item (host log 23:23:28).
    game.run(GATE_SETUP + FAR)
    g = game.lua.globals()
    game.run('place(c2, 230000) poll() poll()')
    game.run('c2.socks.A, c2.socks.B = nil, nil poll()')
    assert _lines(g, "i102") == []


def test_an_end_the_world_unloaded_is_not_sent_when_the_player_comes_back(game):
    # The module's part of the world went, the cable stayed: looked at anew
    # every second, the end went out as unplugged once the player was near.
    game.run(GATE_SETUP + FAR)
    g = game.lua.globals()
    game.run('place(c2, 230000) poll() poll()')
    game.run('s = c2.socks.B c2.socks.B = nil poll() poll() place(c2, 100) poll() poll()')
    assert _lines(g, "i102") == []
    # The game puts it back, then the player takes it out: that is sent.
    # (The module looks at it some seconds after its sockets are back, NP.outStep.)
    game.run('function c2.pc:GetOwner() return c2 end fakeProps.findById = function(id) return id == "102" and c2.pc or nil end')
    game.run('c2.socks.B = s poll() poll() for _ = 1, 5 do poll() power.NP.outStep() end')
    assert _lines(g, "i102") == []
    game.run('c2.socks.B = nil poll()')
    assert len(_lines(g, "i102")) == 1


def test_without_a_player_the_poll_decides_as_before(game):
    game.run(GATE_SETUP + FAR)
    g = game.lua.globals()
    game.run('place(c1, 230000) poll() poll()')
    game.run('function pawn:IsValid() return false end c1.socks.A = nil poll()')
    assert len(_lines(g, "i101")) == 1


BOAT = '''
package.preload.UEHelpers = function() return {} end
function LoopInGameThreadWithDelay() end
clock, logs, sent = 100, {}, {}
net = { HOST = 1, me = 5 }
function net.send(...) sent[#sent + 1] = table.concat({ "all", ... }, "|") end
function net.sendTo(slot, ...) sent[#sent + 1] = table.concat({ slot, ... }, "|") end
boat = require("boat")
function upval(fn, name)
    local i = 1
    while true do
        local n, v = debug.getupvalue(fn, i)
        if not n then return nil end
        if n == name then return v, i end
        i = i + 1
    end
end
PAWN = { at = { X = 0, Y = 0, Z = 0 } }
function PAWN:IsValid() return true end
function PAWN:K2_GetActorLocation() return self.at end
boat.reset()
boat.init(net, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end,
    function() return { Pawn = PAWN } end, function() return clock end, false)
K = "id77"
ACTOR = { thr = 0, at = { X = 0, Y = 0, Z = 0 } }
function ACTOR:IsValid() return true end
function ACTOR:GetThrottleActual() return self.thr end
function ACTOR:K2_GetActorLocation() return self.at end
upval(boat.claim, "boats")[K] = ACTOR
boat.gameMoors = false
function boat.linesOf() return { "line" } end
upval(upval(boat.claim, "own").takeNow, "hold")[K] = { x = 0 }
local _, i = upval(upval(boat.claim, "own").takeNow, "sendState")
debug.setupvalue(upval(boat.claim, "own").takeNow, i, function() end)
'''


def test_a_boat_far_from_the_player_is_not_taken(game):
    game.run(BOAT)
    game.run('ACTOR.at = { X = 233600, Y = 0, Z = 0 } boat.claim("mooring")')
    assert game.eval('boat.controller(K)') == 1
    assert game.eval('#sent') == 0
    assert "2336 m from me" in game.eval('logs[#logs]')
    # Standing on the quay beside it (the hull reaches 25 m, a line 21 m).
    game.run('ACTOR.at = { X = 4800, Y = 0, Z = 0 } boat.claim("mooring")')
    assert game.eval('boat.controller(K)') == 5


def test_plugs_of_the_other_this_game_could_not_take_are_not_sent(game):
    # The host moved data cables on the whale; a guest's game unplugged them
    # to follow, could not plug them in again, and sent them as unplugged by
    # its own player: the host's game took them for removed (2026-12-17).
    game.run(GATE_SETUP + FAR)
    g = game.lua.globals()
    game.run('place(c1, 2100) poll() poll()')
    game.run('power.NP.wanted.i101 = power.NP.plugsSent.i101')
    game.run('c1.socks.A = nil poll() poll() poll()')
    assert _lines(g, "i101") == []
    assert game.eval('power.NP.wanted.i101') is not None


def test_once_the_plugs_are_the_others_the_player_unplugging_is_sent(game):
    game.run(GATE_SETUP + FAR)
    g = game.lua.globals()
    game.run('place(c1, 2100) poll() poll()')
    game.run('power.NP.wanted.i101 = power.NP.plugsSent.i101 A = c1.socks.A')
    game.run('c1.socks.A = nil poll()')
    assert _lines(g, "i101") == []
    # Plugged in here at last (a later try): the plugs are the other's.
    game.run('c1.socks.A = A poll()')
    assert game.eval('power.NP.wanted.i101') is None
    game.run('c1.socks.A = nil poll()')
    assert len(_lines(g, "i101")) == 1


def test_a_copy_the_game_could_not_plug_is_not_sent_as_unplugged(game):
    # The owner's data cable between two sensors 81 cm apart: the copy here
    # could not be plugged and read "-|-"; that went out as unplugged here,
    # and the owner's game took its cable away (2026-12-17, 21:23).
    game.run(GATE_SETUP + FAR)
    g = game.lua.globals()
    game.run('place(c1, 2100) poll() poll()')
    game.run('power.NP.copies["101"] = 2 power.NP.wanted.i101 = power.NP.plugsSent.i101')
    game.run('c1.socks.A, c1.socks.B = nil, nil poll() poll()')
    assert _lines(g, "i101") == []
