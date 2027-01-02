"""power.lua: a cable the world unloads and loads again. The game brings it back
under the same path with both ends out and puts them in about a second later;
what it leaves of the one before stays for up to a minute, valid, under a GUID
for a name. One player flew 1.5 km off and back, and 19 cables were unplugged
at the other, turned round, or there twice (two copies on one PC, 2026-12-19).
Mocks from test_power_fields.py and test_power_game_plug.py."""
import pytest

from test_power_fields import WATCH
from test_power_game_plug import LIB
from test_power_kept_real import EXTRA, SETUP

RELOAD = '''
told = { plugs = {}, rest = {}, flow = {} }
madeNow = {}
function native.changed(w, fn)
    local list = told[w] or {}
    told[w] = {}
    for _, c in ipairs(list) do fn(c, w == "plugs" and madeNow[c] == true) madeNow[c] = nil end
end
inSave = {}
fakeProps.savedHere = function(id) return inSave[tonumber(id)] == true end
fakeProps.isOwnNew = function(id) return ownNew ~= nil and ownNew[id] == true end
GUID = "0123456789ABCDEF0123456789ABCDEF"
for _, c in ipairs({ c1, c2, c3 }) do c.CableParticles = { {} } end

-- The player goes away: the game leaves a shell of the cable.
function unload(c)
    for i, x in ipairs(cables) do if x == c then table.remove(cables, i) break end end
    objects[c.path] = nil
    byId[tostring(c.pc.PersistentUniqueId)] = nil
    inSave[c.pc.PersistentUniqueId] = true
    local shell = obj("/Game/L.L:PersistentLevel." .. GUID)
    for _, f in ipairs({ "GetSocket", "GetClass", "GetComponentByClass", "K2_GetActorLocation", "IsConnected" }) do shell[f] = c[f] end
    shell.socks, shell.pc, shell.Cable, shell.SphereA, shell.SphereB = {}, c.pc, c.Cable, c.SphereA, c.SphereB
    cables[#cables + 1] = shell
    return shell
end
-- And comes back: a new object, the old path, both ends out, the save's numbers.
function load(c, n, id, age)
    local new = addCable(n, id)
    new.CableParticles, new.SocketIDA, new.SocketIDB = { {} }, 1, 2
    new.bDisconnectedA, new.bDisconnectedB = true, true
    new.DirectionA, new.DirectionB = c.DirectionA, c.DirectionB
    function new:GetGameTimeSinceCreation() return age or 0.1 end
    function new:IsA(cls) return cls == cableClass end
    new.pc.GetOwner = function() return new end
    byId[tostring(id)] = new.pc
    madeNow[new] = true
    told.plugs[#told.plugs + 1] = new
    return new
end
function plugged(c, a, b)
    c.socks = { A = a, B = b }
    c.bDisconnectedA, c.bDisconnectedB = a == nil, b == nil
    told.plugs[#told.plugs + 1] = c
end
function turns(key)
    local n = 0
    for _, s in ipairs(sent) do if s[2]:find("cdir|" .. key .. "|", 1, true) == 1 then n = n + 1 end end
    return n
end
'''


@pytest.fixture
def world(game):
    game.run(SETUP)
    game.run(EXTRA)
    game.run(LIB)
    game.run('players(1, { 2, 3 })')
    game.run(WATCH)
    game.run(RELOAD)
    game.run('poll() poll() poll()')
    return game


def test_what_is_left_of_an_unloaded_cable_is_no_cable(world):
    world.run('shell = unload(c1)')
    assert world.eval('power.CS.cablePath(shell)') is None
    assert world.eval('power.CS.cablePath(c2)') == world.eval('c2.path')
    world.run('poll() poll()')
    assert world.eval('lines("i101")') == 0


def test_a_cable_that_comes_back_is_not_told_of(world):
    world.run('unload(c1) poll() new = load(c1, "1", 101) power.pollCables() poll()')
    assert world.eval('lines("i101")') == 0
    # The game puts one end in and a moment later the other.
    world.run('plugged(new, s1, nil) power.pollCables() clock = clock + 0.1 plugged(new, s1, s2) power.pollCables() poll() poll()')
    assert world.eval('lines("i101")') == 0
    assert world.eval('turns("i101")') == 0
    assert world.eval('power.NP.back["i101"]') is None


def test_after_that_the_player_is_heard_again(world):
    world.run('unload(c1) poll() new = load(c1, "1", 101) power.pollCables() plugged(new, s1, s2) power.pollCables() poll() poll()')
    world.run('plugged(new, s1, nil) power.pollCables()')
    assert world.eval('lines("i101")') == 1


def test_what_the_others_did_meanwhile_is_done_when_it_is_back(world):
    world.run('unload(c1) poll() cableFrom(2, "i101", "i11#Socket_1", "-")')
    # In this world, only not loaded: no copy of it is made.
    assert world.eval('power.copying()') is False
    assert world.eval('power.NP.plugsSent["i101"]') == "i11#Socket_1|-"
    world.run('c1 = load(c1, "1", 101) power.pollCables() plugged(c1, s1, s2) power.pollCables() poll() poll()')
    assert world.eval('(plugsOf(c1))') == "i11#Socket_1"
    assert world.eval('select(2, plugsOf(c1))') == "-"
    assert world.eval('lines("i101")') == 0


def test_an_end_the_game_keeps_in_is_tried_again_and_not_told(world):
    world.run("""
    unload(c1) poll() cableFrom(2, "i101", "i11#Socket_1", "-")
    good = lib.DisconnectCableFromSocket
    function lib:DisconnectCableFromSocket() end
    c1 = load(c1, "1", 101) power.pollCables() plugged(c1, s1, s2) power.pollCables() poll()
    """)
    assert world.eval('select(2, plugsOf(c1))') != "-"
    for _ in range(3):
        world.run('clock = clock + 4 poll()')      # past the 3 s its changes are not sent
    assert world.eval('lines("i101")') == 0
    world.run('cableFrom(2, "i101", "i11#Socket_1", "-") lib.DisconnectCableFromSocket = good')
    for _ in range(3):
        world.run('clock = clock + 2 power.tick() poll()')
    assert world.eval('select(2, plugsOf(c1))') == "-"
    assert world.eval('lines("i101")') == 0


def test_a_word_kept_too_long_for_a_wish_still_holds(world):
    # A wish goes after a while; what the others have of the cable does not.
    world.run('unload(c1) poll() cableFrom(2, "i101", "i11#Socket_1", "-") power.NP.wish = {}')
    world.run('c1 = load(c1, "1", 101) power.pollCables() plugged(c1, s1, s2) power.pollCables() poll() poll()')
    assert world.eval('select(2, plugsOf(c1))') == "-"
    assert world.eval('lines("i101")') == 0


def test_the_one_that_comes_back_is_owed_its_ends_like_the_first(world):
    # The game was done with the one before at this path: not with this one.
    world.run('power.NP.gameDone[c1.path] = true unload(c1) load(c1, "1", 101) power.pollCables() poll()')
    assert world.eval('power.NP.back["i101"] ~= nil') is True
    assert world.eval('#libCalls') == 0


def test_a_cable_this_world_never_had_is_still_copied(world):
    assert world.eval('power.NP.savedHere("i999")') is False
    world.run('inSave[999] = true')
    assert world.eval('power.NP.savedHere("i999")') is True


FAR = '''
function place(c, x)
    local at = { K2_GetComponentLocation = function() return { X = x, Y = 0, Z = 0 } end,
        IsValid = function() return true end, K2_SetWorldLocation = function() end }
    c.SphereA, c.SphereB = at, at
end
place(c1, 230000)
'''


def test_the_ends_of_a_copy_come_out_far_away_unsent_too(world):
    world.run(FAR)
    world.run('upval(power.NP.isCopy, "copies")["101"] = 2 poll() plugged(c1, s1, nil) power.pollCables() poll()')
    assert world.eval('lines("i101")') == 0


def test_a_direction_read_while_an_end_is_out_by_unloading_is_not_sent(world):
    world.run(FAR)
    world.run('require("cableload").ready = function() return true end')
    world.run('c1.DirectionA, c1.DirectionB = 1, 2 told.rest = { c1 } poll()')
    n = world.eval('turns("i101")')
    assert n == 1                                       # turned by the player: sent
    world.run('plugged(c1, nil, nil) c1.DirectionA, c1.DirectionB = 0, 0 power.pollCables() poll()')
    assert world.eval('turns("i101")') == n


def test_an_end_out_by_unloading_is_put_back_once_its_socket_is_here(world):
    world.run(FAR)
    world.run('poll() plugged(c1, s1, nil) power.pollCables()')
    assert world.eval('power.NP.unloadedOut["i101"] ~= nil') is True
    world.run('for _ = 1, 5 do clock = clock + 2.1 power.NP.outStep() end')
    assert world.eval('select(2, plugsOf(c1))') == "i12#Socket_1"
    assert world.eval('next(power.NP.unloadedOut)') is None
    assert world.eval('lines("i101")') == 0


def test_what_the_others_do_to_it_meanwhile_is_kept_and_the_game_is_not_told_of(world):
    # A guest's copy stays while its module is unloaded. The host takes an end
    # out; back there, the game plugs both in again by itself.
    world.run(FAR)
    world.run('poll() gone2, m2.sockets.Socket_1 = s2, nil objects[s2.path] = nil byId["12"] = nil plugged(c1, s1, nil) power.pollCables()')
    world.run('cableFrom(2, "i101", "i11#Socket_1", "-")')
    assert world.eval('power.NP.plugsSent["i101"]') == "i11#Socket_1|-"
    world.run('for _ = 1, 5 do clock = clock + 2.1 power.NP.outStep() end')
    assert world.eval('power.NP.unloadedOut["i101"] ~= nil') is True
    world.run('m2.sockets.Socket_1 = gone2 objects[s2.path] = s2 byId["12"] = m2.pc plugged(c1, s1, s2) power.pollCables() poll()')
    assert world.eval('lines("i101")') == 0
    world.run('for _ = 1, 5 do clock = clock + 2.1 power.NP.outStep() end')
    assert world.eval('select(2, plugsOf(c1))') == "-"
    assert world.eval('lines("i101")') == 0


def test_a_word_for_sockets_that_are_not_loaded_is_kept_at_once(world):
    world.run(FAR)
    world.run("""poll()
    for _, s in ipairs({ s1, s2 }) do objects[s.path] = nil end
    m1.sockets.Socket_1, m2.sockets.Socket_1 = nil, nil
    byId["11"], byId["12"] = nil, nil
    plugged(c1, nil, nil) power.pollCables()""")
    world.run('cableFrom(2, "i101", "-", "i12#Socket_1")')
    assert world.eval('power.NP.plugsSent["i101"]') == "-|i12#Socket_1"
    assert world.eval('lines("i101")') == 0


def test_where_an_end_comes_to_lie_is_told_by_the_game_the_cable_is_of(world):
    world.run('ownNew = { ["101"] = true } power.NP.worldSince = nil')
    world.run('spot = 0 ends = { K2_GetComponentLocation = function() return { X = spot, Y = 0, Z = 0 } end, IsValid = function() return true end, K2_SetWorldLocation = function() end }')
    world.run('c1.SphereA, c1.SphereB = ends, ends')
    # Another player's game has the end out: it falls here.
    world.run("""clock = clock + 0.1 power.handle({ "cable", "2", "i101", "/Game/Cable.BP_ModuleCable_Electric_C",
        "i11#Socket_1", "-", "1000.0", "500.0", "0", "5", "0", "0", "", "", "", from = 2 })""")
    assert world.eval('select(2, plugsOf(c1))') == "-"
    world.run('for _ = 1, 4 do spot = spot - 300 clock = clock + 0.6 power.NP.fallStep() end')
    assert world.eval('lines("i101")') == 0                 # still falling
    world.run('for _ = 1, 4 do clock = clock + 0.6 power.NP.fallStep() end')
    assert world.eval('lines("i101")') == 1                 # said once
    assert "|-1200|0|0|" in world.eval('sent[#sent][2]')


def test_the_end_of_another_players_cable_is_not_told_of(world):
    world.run(FAR.replace("230000", "100"))
    world.run('upval(power.NP.isCopy, "copies")["101"] = 2')
    world.run("""clock = clock + 0.1 power.handle({ "cable", "2", "i101", "/Game/Cable.BP_ModuleCable_Electric_C",
        "i11#Socket_1", "-", "1000.0", "500.0", "0", "5", "0", "0", "", "", "", from = 2 })""")
    assert world.eval('next(power.NP.falling)') is None


LAY = """
local function pt(x) return { position = { X = x, Y = 0, Z = 0 }, OldPosition = { X = x, Y = 0, Z = 0 } } end
local function ball(x) local s = { l = { X = x, Y = 0, Z = 0 }, sets = 0 }
    function s:IsValid() return true end
    function s:K2_GetComponentLocation() return self.l end
    function s:K2_SetWorldLocation(l) self.l, self.sets = l, self.sets + 1 end
    return s end
woken = 0
cab = { SphereA = ball(0), SphereB = ball(400), Cable = { Particles = { pt(0), pt(100), pt(200), pt(300), pt(400) }, WakeUp = function() woken = woken + 1 end } }
function xs() local o = {} for _, q in ipairs(cab.Cable.Particles) do assert(q.position.X == q.OldPosition.X) o[#o + 1] = string.format("%.0f", q.position.X) end return table.concat(o, " ") end
"""


def test_the_points_of_a_cable_go_with_the_end_that_is_laid_down(world):
    # Moved alone, the end was drawn back to them: 2 to 10 m off (2026-12-19).
    world.run(LAY)
    world.run('power.NP.layEnd(cab, "SphereB", { X = 200, Y = 0, Z = 0 })')
    assert world.eval("xs()") == "0 50 100 150 200"
    assert world.eval("cab.SphereB.l.X") == 200 and world.eval("woken") == 1
    world.run('power.NP.layEnd(cab, "SphereA", { X = 100, Y = 0, Z = 0 })')
    assert world.eval("xs()") == "100 125 150 175 200"


def test_a_copy_just_made_comes_whole_to_its_place(world):
    world.run(LAY)
    world.run('cab.SphereA.l.X = 1000 power.NP.layEnd(cab, "SphereB", { X = 1200, Y = 0, Z = 0 })')
    assert world.eval("xs()") == "1000 1050 1100 1150 1200"


def test_an_end_that_lies_there_already_is_left_asleep(world):
    world.run(LAY)
    world.run('power.NP.layEnd(cab, "SphereB", { X = 403, Y = 0, Z = 0 })')
    assert world.eval("woken") == 0 and world.eval("cab.SphereB.sets") == 0


INDEX = '''
-- The mod's list finds a thing only once it was told of it (props.indexNow).
function unlisted(id)
    local pc = byId[tostring(id)]
    byId[tostring(id)] = nil
    fakeProps.indexNow = function(p) if p == pc then byId[tostring(id)] = pc return true end end
end
'''


def test_a_cable_not_listed_yet_is_made_what_the_others_have(world):
    # Found by its name only after the next pass: nothing was done, and the
    # end went out as plugged in by the one who came back.
    world.run(INDEX)
    world.run('unload(c1) poll() cableFrom(2, "i101", "i11#Socket_1", "-")')
    world.run('c1 = load(c1, "1", 101) unlisted(101) power.pollCables() plugged(c1, s1, s2) power.pollCables() poll() poll()')
    assert world.eval('select(2, plugsOf(c1))') == "-"
    world.run('for _ = 1, 4 do clock = clock + 2 power.tick() poll() end')
    assert world.eval('lines("i101")') == 0


def test_nothing_is_told_of_a_cable_while_a_message_about_it_waits(world):
    # A module the other plugged it into is not here yet: held for a moment.
    world.run('cableFrom(2, "i101", "i11#Socket_1", "i77#Socket_1")')
    world.run('power.NP.plugsSent["i101"] = "i11#Socket_1|-" told.plugs[1] = c1 poll()')
    assert world.eval('lines("i101")') == 0


COURSE = '''
function pts(...)
    local t = { ... }
    return { GetCableParticleLocations = function(_, o) for i, x in ipairs(t) do o[i] = { X = x, Y = 0, Z = 0 } end end }
end
'''


def test_the_course_of_a_fallen_cable_goes_with_its_end(world):
    world.run(COURSE)
    world.run("""ownNew = { ["101"] = true } spot = 500
    c1.SphereA = { K2_GetComponentLocation = function() return { X = spot, Y = 0, Z = 0 } end, IsValid = function() return true end, K2_SetWorldLocation = function() end }
    c1.SphereB = c1.SphereA
    plugged(c1, s1, nil) power.pollCables() sent = {}
    c1.Cable.GetCableParticleLocations = pts(0, 200, 500).GetCableParticleLocations
    power.NP.falls("i101")
    for _ = 1, 3 do clock = clock + 0.6 power.NP.fallStep() end""")
    assert world.eval('lines("i101")') == 1
    assert world.eval('sent[#sent][2]') == "cshape|i101|0,0,0;200,0,0;500,0,0|l"
    # It slides on and lies still again: told once more.
    world.run('spot = 585 for _ = 1, 4 do clock = clock + 0.6 power.NP.fallStep() end')
    assert world.eval('lines("i101")') == 2
    world.run('for _ = 1, 30 do clock = clock + 0.6 power.NP.fallStep() end')
    assert world.eval('lines("i101")') == 2 and world.eval('next(power.NP.falling)') is None


COPYLAY = LAY.replace("cab = {", "course = {") + '''
c1.SphereA, c1.SphereB, c1.Cable.Particles = course.SphereA, course.SphereB, course.Cable.Particles
c1.Cable.WakeUp, c1.Cable.IsVisible = function() end, function() return false end
function c1:AddSegments() end        -- LONG below: one that does it
function xs() local o = {} for _, q in ipairs(c1.Cable.Particles) do o[#o + 1] = string.format("%.0f", q.position.X) end return table.concat(o, " ") end
plugged(c1, s1, nil) power.pollCables()
function course_(text, how) power.handle({ "cshape", "9", "i101", text, how, from = 2 }) power.NP.looseStep() end
'''


def test_a_fallen_cable_is_laid_as_it_lies_at_the_other(world):
    world.run(COPYLAY)
    world.run('course_("0,0,0;800,0,0;600,0,0", "l")')
    assert world.eval("xs()") == "0 400 800 700 600"
    assert world.eval("c1.SphereB.l.X") == 600 and world.eval("c1.SphereA.sets") == 0


HAND = COURSE + """
grip = nil
pawn.GetComponentByClass = function() return { IsValid = function() return true end, IsGrabbing = function() return grip ~= nil end,
    GrabbedComponent = { Get = function() return grip and { IsValid = function() return true end, GetOwner = function() return grip end } end } } end
spot = 500
c1.SphereA = { K2_GetComponentLocation = function() return { X = spot, Y = 0, Z = 0 } end, IsValid = function() return true end, K2_SetWorldLocation = function() end }
c1.SphereB = c1.SphereA
c1.Cable.GetCableParticleLocations = pts(0, 200, 500).GetCableParticleLocations
function last(kind) for i = #sent, 1, -1 do if sent[i][2]:sub(1, #kind + 1) == kind .. "|" then return sent[i][2] end end return "" end
function held_() local n, f = 0, last("cable") for w in (f .. "|"):gmatch("(.-)|") do n = n + 1 if n == 8 then return w end end end
"""


def test_an_end_of_anothers_cable_let_go_is_told_by_whose_hand_it_was(world):
    world.run(HAND)
    world.run('upval(power.NP.isCopy, "copies")["101"] = 2 power.pollCables()')
    world.run('grip = c1 plugged(c1, s1, nil) clock = clock + 5 power.pollCables() poll()')
    assert world.eval('held_()') == "1"
    world.run('grip, sent = nil, {} clock = clock + 5 power.pollCables() poll()')
    assert world.eval('held_()') == "0"
    # And where it comes to lie, with its whole course.
    world.run('sent = {} for _ = 1, 3 do clock = clock + 0.6 power.NP.fallStep() end')
    assert world.eval('last("cshape")') == "cshape|i101|0,0,0;200,0,0;500,0,0|l"
    world.run('grip, sent = c1, {} clock = clock + 5 power.pollCables() poll()')
    assert world.eval('held_()') == "1"


def test_a_cable_with_both_ends_out_lies_where_it_was_let_go(world):
    world.run(HAND)
    world.run('power.pollCables() grip = c1 plugged(c1, nil, nil) clock = clock + 5 power.pollCables() poll()')
    assert world.eval('held_()') == "1"
    world.run('sent = {} for _ = 1, 3 do clock = clock + 0.6 power.NP.fallStep() end')
    assert world.eval('last("cshape")') == ""
    world.run('grip = nil clock = clock + 5 power.pollCables() poll() for _ = 1, 3 do clock = clock + 0.6 power.NP.fallStep() end')
    assert world.eval('last("cshape")') == "cshape|i101|0,0,0;200,0,0;500,0,0|l"


@pytest.mark.parametrize("owed", [True, False])
def test_one_whose_machines_are_not_here_yet_lies_nowhere(world, owed):
    # Both ends out, but the save has them in sockets: left to the game, not told of.
    world.run(HAND)
    world.run('plugged(c1, nil, nil) c1.SocketIDA, c1.bDisconnectedA = %d, true power.NP.gameDone = {} power.pollCables() sent = {}' % owed)
    world.run('power.NP.falls("i101") for _ = 1, 3 do clock = clock + 0.6 power.NP.fallStep() end')
    assert (world.eval('last("cshape")') == "") is owed


def test_a_cable_with_both_ends_out_is_laid_as_it_lies_at_the_other(world):
    world.run(COPYLAY)
    world.run('plugged(c1, nil, nil) power.pollCables() course_("100,0,0;800,0,0;600,0,0", "l")')
    assert world.eval("c1.SphereA.l.X") == 100 and world.eval("c1.SphereB.l.X") == 600


LONG = COPYLAY + """
added = 0
function c1:AddSegments(_, n)
    added = added + n
    local ps = self.Cable.Particles
    for _ = 1, n do ps[#ps + 1] = pt(0) end
    for _ = n, -1 do ps[#ps] = nil end
end
"""


def test_it_is_as_long_as_at_the_other_before_it_is_laid(world):
    # 80 cm shorter here, its end sprang back from where it lay there.
    world.run(LONG)
    world.run('course_("0,0,0;100,0,0;200,0,0;300,0,0;400,0,0;500,0,0;600,0,0", "l")')
    assert world.eval("added") == 2 and world.eval("xs()") == "0 100 200 300 400 500 600"
    world.run('course_("0,0,0;100,0,0;200,0,0", "l")')
    assert world.eval("added") == -2 and world.eval("xs()") == "0 100 200"


def test_this_players_own_cable_is_not_shortened(world):
    world.run(LONG)
    world.run('ownNew = { ["101"] = true } course_("0,0,0;100,0,0;200,0,0", "l")')
    assert world.eval("added") == 0 and world.eval("c1.SphereB.l.X") == 200
    world.run('course_("0,0,0;100,0,0;200,0,0;300,0,0;400,0,0;500,0,0", "l")')
    assert world.eval("added") == 1


def test_not_when_the_end_is_in_again_or_in_a_hand(world):
    world.run(COPYLAY)
    world.run('plugged(c1, s1, s2) power.pollCables() course_("0,0,0;800,0,0;600,0,0", "l")')
    assert world.eval("xs()") == "0 100 200 300 400"
    assert world.eval("next(power.NP.loose)") is None


def test_the_points_are_taken_from_end_to_end_as_sent(world):
    # A coiled cable: its loose end lies nearer to the socket than its first point.
    world.run(COPYLAY)
    world.run('course_("10,0,0;800,0,0;5,0,0", "l")')
    assert world.eval("xs()") == "10 405 800 402 5"


def test_the_tick_lays_it_and_not_while_somebody_holds_the_end(world):
    world.run(COPYLAY)
    world.run('power.handle({ "cshape", "9", "i101", "0,0,0;800,0,0;600,0,0", "l", from = 2 }) power.tick() clock = clock + 4 power.tick()')
    assert world.eval("xs()") == "0 400 800 700 600"
    world.run("""clock = clock + 0.1 power.handle({ "cable", "10", "i101", "/Game/Cable.BP_ModuleCable_Electric_C",
        "i11#Socket_1", "-", "1000.0", "500.0", "1", "5", "0", "0", "", "", "", from = 2 })
        upval(power.NP.layLoose, "follow")["i101"] = nil""")
    world.run('before = xs() course_("0,0,0;100,0,0;50,0,0", "l")')
    assert world.eval("xs() == before")


def test_an_end_that_slid_on_is_laid_anew_and_then_left(world):
    world.run(COPYLAY)
    world.run('course_("0,0,0;800,0,0;600,0,0", "l") laid = c1.SphereB.sets')
    # 40 cm is the cable settling, 247 cm an end that fell on.
    world.run('c1.SphereB.l = { X = 640, Y = 0, Z = 0 } clock = clock + 1.1 power.NP.looseStep()')
    assert world.eval("c1.SphereB.sets - laid") == 0
    world.run('c1.SphereB.l = { X = 847, Y = 0, Z = 0 } clock = clock + 2.1 power.NP.looseStep()')
    assert world.eval("c1.SphereB.sets - laid") == 1 and world.eval("c1.SphereB.l.X") == 600
    world.run('clock = clock + 4.1 power.NP.looseStep()')
    assert world.eval("next(power.NP.loose)") is None


def test_an_end_in_this_players_hand_is_left_there(world):
    world.run(COPYLAY)
    world.run('''course_("0,0,0;800,0,0;600,0,0", "l") laid = c1.SphereB.sets
    local owner = { IsValid = function() return true end, GetAddress = function() return c1:GetAddress() end }
    local comp = { IsValid = function() return true end, GetOwner = function() return owner end }
    local grab = { IsValid = function() return true end, IsGrabbing = function() return true end, GrabbedComponent = { Get = function() return comp end } }
    function pawn:GetComponentByClass() return grab end
    c1.SphereB.l = { X = 900, Y = 0, Z = 0 } clock = clock + 1.1 power.NP.looseStep()''')
    assert world.eval("c1.SphereB.sets - laid") == 0 and world.eval("next(power.NP.loose)") is None


def test_a_numbered_change_kept_while_away_is_done_when_it_is_back(world):
    # Its number was taken when it came: looked at again, the message read as
    # older than the plugs the save had brought back, and the end stayed in.
    world.run('''unload(c1) poll() clock = clock + 0.1
    power.handle({ "cable", "2", "i101", "/Game/Cable.BP_ModuleCable_Electric_C",
        "i11#Socket_1", "-", "1000.0", "500.0", "0", "5", "0", "0", "", "", "", "5:2", from = 2 }) poll()''')
    assert world.eval('power.NP.ver["i101"].n') == 5
    world.run('c1 = load(c1, "1", 101) poll() plugged(c1, s1, s2) for _ = 1, 4 do clock = clock + 1 power.tick() poll() end')
    assert world.eval('select(2, plugsOf(c1))') == "-"
    assert world.eval('lines("i101")') == 0


# The cable flies off and back with its player; the save puts its end at `x`.
AWAY = COPYLAY + '''
function back(x, plugB)
    local parts = c1.Cable.Particles
    power.NP.loose = {}
    unload(c1) poll() clock = clock + 5
    local new = load(c1, "1", 101, 5)
    if not plugB then new.SocketIDB = 0 end
    new.SphereA, new.SphereB, new.Cable = course.SphereA, course.SphereB, c1.Cable
    c1 = new
    plugged(c1, s1, plugB)
    c1.SphereB.l = { X = x, Y = 0, Z = 0 }
    laid = c1.SphereB.sets
    for _ = 1, 4 do clock = clock + 0.6 poll() power.NP.looseStep() end
end
'''


def test_a_loose_end_the_save_put_elsewhere_is_laid_where_it_was(world):
    world.run(AWAY)
    world.run('course_("0,0,0;800,0,0;600,0,0", "l") back(3900)')
    assert world.eval("c1.SphereB.l.X") == 600 and world.eval("xs()") == "0 400 800 700 600"


def test_one_that_is_back_at_its_place_is_not_touched(world):
    world.run(AWAY)
    world.run('course_("0,0,0;800,0,0;600,0,0", "l") back(640)')
    assert world.eval("c1.SphereB.sets - laid") == 0


def test_the_course_told_here_counts_as_well(world):
    world.run(AWAY)
    world.run('''c1.Cable.GetCableParticleLocations = function(_, o) for i, x in ipairs({ 0, 300, 600 }) do o[i] = { X = x, Y = 0, Z = 0 } end end
    power.NP.sendLoose("i101", c1) back(3900)''')
    assert world.eval("c1.SphereB.l.X") == 600


def test_an_end_told_of_elsewhere_since_is_not_laid_at_the_old_place(world):
    # Taken up by the other and dropped 9 m on, where it has not come to lie yet.
    world.run(AWAY)
    world.run('course_("0,0,0;800,0,0;600,0,0", "l")')
    for held, x, kept in (("0", 610, True), ("0", 1500, False)):
        world.run(f'''power.handle({{ "cable", "10", "i101", "/Game/Cable.BP_ModuleCable_Electric_C",
            "i11#Socket_1", "-", "1000.0", "500.0", "{held}", "{x}", "0", "0", "", "", "", from = 2 }})''')
        assert (world.eval('power.NP.lies["i101"]') is not None) == kept
    world.run('course_("0,0,0;800,0,0;600,0,0", "l")')
    world.run('''power.handle({ "cable", "11", "i101", "/Game/Cable.BP_ModuleCable_Electric_C",
        "i11#Socket_1", "-", "1000.0", "500.0", "1", "600", "0", "0", "", "", "", from = 2 })''')
    assert world.eval('power.NP.lies["i101"]') is None


SLID = """
power.NP.onBoat = function() return BOAT == true end
function at(x) c1.SphereB.l = { X = x, Y = 0, Z = 0 } end
function later(s) for _ = 1, s do clock = clock + 1 power.NP.looseStep() power.NP.fallStep() end end
"""


def test_an_end_that_slides_off_much_later_is_laid_back(world):
    world.run(COPYLAY + SLID)
    world.run('course_("0,0,0;800,0,0;600,0,0", "l") later(40) laid = c1.SphereB.sets at(900) later(6)')
    assert world.eval("c1.SphereB.l.X") == 600 and world.eval("c1.SphereB.sets - laid") == 1
    # It does not stay: less and less often, not for ever every few seconds.
    world.run('for _ = 1, 300 do at(900) later(1) end')
    assert 3 <= world.eval("c1.SphereB.sets - laid") <= 9
    world.run('at(640) laid = c1.SphereB.sets later(90)')
    assert world.eval("c1.SphereB.sets - laid") == 0


def test_the_one_who_told_of_it_tells_when_it_slides_off(world):
    world.run(COPYLAY + SLID)
    world.run("""c1.Cable.GetCableParticleLocations = function(_, o) for i, x in ipairs({ 0, 300, c1.SphereB.l.X }) do o[i] = { X = x, Y = 0, Z = 0 } end end
    power.NP.falling = {} at(600) power.NP.sendLoose("i101", c1) sent = {} later(40)""")
    assert world.eval('lines("i101")') == 0
    world.run('at(1050) laid = c1.SphereB.sets later(8)')
    assert world.eval('sent[#sent][2]') == "cshape|i101|0,0,0;300,0,0;1050,0,0|l"
    assert world.eval("c1.SphereB.sets - laid") == 0
    world.run('sent = {} later(60)')
    assert world.eval('lines("i101")') == 0


def test_one_that_still_creeps_at_the_last_look_is_told_all_the_same(world):
    world.run(COPYLAY + SLID)
    world.run("""c1.Cable.GetCableParticleLocations = function(_, o) for i, x in ipairs({ 0, 300, c1.SphereB.l.X }) do o[i] = { X = x, Y = 0, Z = 0 } end end
    ownNew = { ["101"] = true } sent = {} power.NP.falls("i101")
    for i = 1, 18 do at(600 + 8 * i) later(1) end""")
    assert world.eval('lines("i101")') == 0
    world.run('for i = 19, 22 do at(600 + 8 * i) later(1) end')
    assert world.eval('lines("i101")') == 1 and world.eval('next(power.NP.falling)') is None
    # On a boat it never lies still, and is left.
    world.run('BOAT, sent = true, {} power.NP.falls("i101") power.NP.lies = {} for i = 1, 22 do at(600 + 8 * i) later(1) end')
    assert world.eval('lines("i101")') == 0


def test_a_newcomer_is_told_the_course_and_anothers_word_stays_anothers(world):
    world.run(COPYLAY)
    world.run('c1.Cable.GetCableParticleLocations = function(_, o) for i, x in ipairs({ 0, 300, 600 }) do o[i] = { X = x, Y = 0, Z = 0 } end end sent = {}')
    world.run('power.NP.sendLoose("i101", c1, { 3 })')
    assert world.eval('power.NP.lies["i101"].mine') is True
    world.run('course_("0,0,0;800,0,0;600,0,0", "l") power.NP.sendLoose("i101", c1, { 3 })')
    assert world.eval('power.NP.lies["i101"].mine') is None


def test_an_end_taken_up_while_it_waits_to_be_laid_again(world):
    world.run(AWAY)
    world.run('''course_("0,0,0;800,0,0;600,0,0", "l") power.NP.layBack("i101") power.NP.lies["i101"] = nil
    c1.SphereB.l = { X = 3900, Y = 0, Z = 0 } laid = c1.SphereB.sets power.NP.looseStep()''')
    assert world.eval("c1.SphereB.sets - laid") == 0 and world.eval("next(power.NP.loose)") is None


def test_the_saves_plug_still_in_is_waited_for(world):
    world.run(AWAY)
    world.run('''course_("0,0,0;800,0,0;600,0,0", "l") plugged(c1, s1, s2) power.NP.layBack("i101") power.NP.looseStep()
    plugged(c1, s1, nil) c1.SphereB.l = { X = 3900, Y = 0, Z = 0 } clock = clock + 0.6 power.NP.looseStep()''')
    assert world.eval("c1.SphereB.l.X") == 600


def test_an_end_let_go_of_is_told_again_once_it_lies(world):
    world.run(COURSE)
    world.run("""ownNew = { ["101"] = true }
    c1.SphereA = { K2_GetComponentLocation = function() return { X = 500, Y = 0, Z = 0 } end, IsValid = function() return true end, K2_SetWorldLocation = function() end }
    c1.SphereB = c1.SphereA
    c1.Cable.GetCableParticleLocations = pts(0, 200, 500).GetCableParticleLocations
    plugged(c1, s1, nil) power.pollCables()
    owner = { IsValid = function() return true end, GetAddress = function() return c1:GetAddress() end }
    comp = { IsValid = function() return true end, GetOwner = function() return owner end }
    grab = { IsValid = function() return true end, IsGrabbing = function() return inHand end, GrabbedComponent = { Get = function() return comp end } }
    function pawn:GetComponentByClass() return grab end
    inHand = true clock = clock + 3 told.rest[1] = c1 power.pollCables() power.NP.falling = {}
    inHand = false clock = clock + 3 told.rest[1] = c1 power.pollCables()""")
    assert world.eval('power.NP.falling["i101"]') is not None


def test_an_end_dropped_on_a_boat_under_way_lies_still_in_her_frame(world):
    world.run(COURSE)
    world.run("""ownNew = { ["101"] = true } ship = 0
    c1.SphereA = { K2_GetComponentLocation = function() return { X = 500 + ship, Y = 0, Z = 0 } end, IsValid = function() return true end, K2_SetWorldLocation = function() end }
    c1.SphereB = c1.SphereA
    power.NP.toBoat = function(_, ps) local o = { onBoat = true } for i, p in ipairs(ps) do o[i] = { X = p.X - ship, Y = p.Y, Z = p.Z } end return o end
    plugged(c1, s1, nil) power.pollCables() sent = {}
    c1.Cable.GetCableParticleLocations = function(_, o) for i, x in ipairs({ 0, 200, 500 }) do o[i] = { X = x + ship, Y = 0, Z = 0 } end end
    power.NP.falls("i101")
    for _ = 1, 3 do ship = ship + 200 clock = clock + 0.6 power.NP.fallStep() end""")
    assert world.eval('sent[#sent][2]') == "cshape|i101|0,0,0;200,0,0;500,0,0|bl"
