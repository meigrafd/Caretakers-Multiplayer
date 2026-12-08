"""swarms.lua with several guests (audit #68): the host takes one creature
two guests saw at the same place once and gives the second guest the key it
made, one sack hit seen in two games counts once, a joiner gets what the
others already have, a player who leaves is forgotten, and a guest takes
the host's word only from the host."""
from test_swarm_guest import GUEST

MULTI = '''
toSlot = {}
fakeNet = { HOST = 1 }
function fakeNet.send(kind, ...) sent[#sent + 1] = table.concat({ kind, ... }, "|") end
function fakeNet.sendHost(kind, ...) sent[#sent + 1] = table.concat({ kind, ... }, "|") end
function fakeNet.sendTo(slot, kind, ...) toSlot[#toSlot + 1] = slot .. ">" .. table.concat({ kind, ... }, "|") end
leaveFns = {}
swarms.peers = { onLeave = function(fn) leaveFns[#leaveFns + 1] = fn end, each = function() end }
function leave(slot) for _, fn in ipairs(leaveFns) do fn(slot) end end
-- A creature a guest made in its game, at x.
function swg(from, ownKey, x)
    swarms.handle({ "swg", "1", tostring(ownKey), "/Game/T.T", tostring(x), "0", "0", "0", "0", "0", "0", "0", "0", "1", "0", from = from })
end
-- An egg sack: hits taken here.
sackHits = 0
SACK = { IsValid = function() return true end }
function SACK:ReceiveAnyDamage() sackHits = sackHits + 1 end
local find = StaticFindObject
StaticFindObject = function(path) if path == "/Game/W.W:Sack1" then return SACK end return find(path) end
function swe(from, own) swarms.handle({ "swe", "1", "/Game/W.W:Sack1", "5", own and "1" or "0", from = from }) end
function answers(slot)
    local t = {}
    for _, l in ipairs(toSlot) do if l:sub(1, #tostring(slot) + 1) == slot .. ">" then t[#t + 1] = l:sub(#tostring(slot) + 2) end end
    return t
end
'''


def _host(game):
    game.run(GUEST.replace("function() return clock end, false)", "function() return clock end, true)"))
    game.run(MULTI)
    game.run('swarms.init(fakeNet, function() end, function() return { Pawn = { K2_GetActorLocation = function() return { X = 0, Y = 0, Z = 0 } end } } end,'
             ' function() return clock end, true)')
    game.run('scan()')
    return game.lua.globals()


def _guest(game):
    game.run(GUEST)
    game.run(MULTI)
    game.run('swarms.init(fakeNet, function() end, function() return { Pawn = { K2_GetActorLocation = function() return { X = 0, Y = 0, Z = 0 } end } } end,'
             ' function() return clock end, false)')
    game.run('scan()')
    return game.lua.globals()


def test_one_creature_two_guests_saw_is_made_once(game):
    _host(game)
    game.run('swg(2, 55, 100)')
    a2 = game.eval('answers(2)')
    assert len(a2) == 1 and a2[1].startswith("swa|55|")
    key = a2[1].split("|")[2]
    game.run('swg(3, 66, 200)')                              # the same thing, 1 m off
    assert list(game.eval('answers(3)').values()) == ["swa|66|" + key]
    assert game.eval('(function() local n = 0 for _ in pairs(parts) do n = n + 1 end return n end)()') == 1
    game.run('swg(2, 56, 250)')                              # the same guest again: a second one
    a2 = list(game.eval('answers(2)').values())
    assert len(a2) == 2 and a2[1].split("|")[2] != key


def test_a_leaver_is_no_longer_the_maker_of_a_creature(game):
    _host(game)
    game.run('swg(2, 55, 100) leave(2)')
    # The next player in slot 2 seeing the same is answered with the key made.
    game.run('swg(2, 77, 150)')
    a = list(game.eval('answers(2)').values())
    assert len(a) == 2 and a[1].split("|")[2] == a[0].split("|")[2]


def test_one_sack_hit_seen_by_two_guests_counts_once(game):
    _host(game)
    game.run('swe(2, false) swe(3, false)')
    assert game.eval('sackHits') == 1
    game.run('clock = clock + 2 swe(2, true) swe(3, true)')  # two players hitting it
    assert game.eval('sackHits') == 3
    game.run('clock = clock + 2 swe(2, false) swe(2, false)')
    assert game.eval('sackHits') == 5


def test_a_joiner_gets_what_the_others_have_and_only_it(game):
    _host(game)
    game.run('parts[7] = { X = 10, Y = 0, Z = 0 } scan()')
    assert any(l.startswith("swn|7|") for l in game.eval('sent').values())
    game.run('swarms.handle({ "ready", "1", from = 3 }) scan()')
    assert any(l.startswith("swn|7|") for l in game.eval('answers(3)').values())
    assert list(game.eval('answers(2)').values()) == []
    game.run('toSlot = {} scan()')                           # sent once
    assert list(game.eval('answers(3)').values()) == []


def test_a_joiner_that_leaves_gets_nothing_more(game):
    _host(game)
    game.run('parts[7] = { X = 10, Y = 0, Z = 0 } scan()')
    game.run('swarms.handle({ "ready", "1", from = 3 }) leave(3) scan()')
    assert list(game.eval('answers(3)').values()) == []


def test_a_guest_takes_creatures_only_from_the_host(game):
    _guest(game)
    game.run('swarms.handle({ "swn", "1", "9", "/Game/T.T", "10", "0", "0", "0", "0", "0", "0", "0", "0", "1", "0", from = 3 })')
    game.run('scan()')
    assert game.eval('next(parts)') is None
    game.run('swn("9", 10) scan()')
    assert game.eval('next(parts)') is not None


FAIL_ONCE = '''
failOnce = {}
local get = h.GetParticle
function h:GetParticle(k)
    if failOnce[k] then failOnce[k] = nil error("not readable yet") end
    return get(self, k)
end
'''


def test_a_creature_whose_fields_failed_is_sent_on_the_next_scan(game):
    _host(game)
    game.run(FAIL_ONCE)
    game.run('failOnce[7] = true parts[7] = { X = 10, Y = 0, Z = 0 } scan()')
    assert not any(l.startswith("swn|7|") for l in game.eval('sent').values())
    game.run('scan()')
    assert any(l.startswith("swn|7|") for l in game.eval('sent').values())


def test_a_joiner_gets_a_creature_whose_fields_failed_on_the_next_scan(game):
    _host(game)
    game.run(FAIL_ONCE)
    game.run('parts[7] = { X = 10, Y = 0, Z = 0 } scan()')
    game.run('failOnce[7] = true swarms.handle({ "ready", "1", from = 3 }) scan()')
    assert not any(l.startswith("swn|7|") for l in game.eval('answers(3)').values())
    game.run('scan()')
    assert any(l.startswith("swn|7|") for l in game.eval('answers(3)').values())
