"""power.lua: a cable the level makes (levelmade.lua) is every game's own, like
one of the save. Report 20261220-011746: two players went through a portal into
a room with 16 cables ready wired. Each game made its 16 when the room loaded,
took them for cables its player had just laid (nothing of a save on them) and
sent them; each made copies of the other's, the copies took the sockets, and
the game's own lay loose in that game alone ("cables lie around here that the
other does not see"). Mocks from test_power_reload.py."""
import pytest

from test_power_fields import WATCH
from test_power_game_plug import LIB
from test_power_kept_real import EXTRA, SETUP
from test_power_reload import RELOAD

NAME = "L/Game/Maps/W/_Generated_/CELL.W:PersistentLevel.BP_CableBuilder_C_UAID_AA_1"
KEY = "i" + NAME

LEVEL = f'''
NAME, KEY = "{NAME}", "{KEY}"
levelOf, rawOf = {{}}, {{}}
fakeProps.wire = function(id) return levelOf[id] or id end
fakeProps.findById = function(id) return byId[tostring(rawOf[id] or id)] end
fakeProps.levelName = function(raw, name)
    levelOf[raw], rawOf[name] = name, raw
    fakeProps.version = (fakeProps.version or 0) + 1
end
fakeProps.savedHere = function() return false end
-- The level's builder and the cable it makes: nothing of a save on it, both
-- ends out; the builder plugs it in a moment later (BuildFromSpline).
builders = {{}}
local findObjects = FindObjects
FindObjects = function(x, cls, ...)
    if cls == "VoyagePersistentRuntimeActorComponent" then return builders end
    return findObjects(x, cls, ...)
end
function builderOf(id)
    local owner = {{ IsValid = function() return true end, GetFullName = function() return "BP_CableBuilder_C " .. NAME:sub(2) end }}
    local comp = {{ SpawnedId = id, IsValid = function() return true end, GetOwner = function() return owner end }}
    builders[#builders + 1] = comp
    told.builders = told.builders or {{}}
    table.insert(told.builders, comp)
end
function made(n, id)
    local c = addCable(n, id)
    c.CableParticles, c.SocketIDA, c.SocketIDB = {{}}, 0, 0
    c.bDisconnectedA, c.bDisconnectedB = true, true
    local born = clock
    function c:GetGameTimeSinceCreation() return clock - born end
    function c:IsA(cls) return cls == cableClass end
    c.pc.GetOwner = function() return c end
    byId[tostring(id)] = c.pc
    madeNow[c] = true
    told.plugs[#told.plugs + 1] = c
    return c
end
-- The game takes an end out of whichever cable is in the socket.
function lib:DisconnectCableFromSocket(s, destroy)
    libCalls[#libCalls + 1] = "disconnect " .. tostring(destroy)
    for _, c in ipairs(cables) do
        for k, v in pairs(c.socks) do if v == s then c.socks[k] = nil end end
    end
end
function anyLines()
    local n = 0
    for _, s in ipairs(sent) do if s[2]:find("^cable|") and (s[2]:find("|" .. KEY .. "|", 1, true) or s[2]:find("|i901|", 1, true)) then n = n + 1 end end
    return n
end
'''


@pytest.fixture
def room(game):
    game.run(SETUP)
    game.run(EXTRA)
    game.run(LIB)
    game.run('players(1, { 2, 3 })')
    game.run(WATCH)
    game.run(RELOAD)
    game.run(LEVEL)
    game.run('poll() poll() poll()')
    return game


def test_a_cable_the_level_makes_is_not_sent_as_laid_here(room):
    room.run('builderOf(901) new = made("9", 901) power.pollCables() poll()')
    # The builder plugs it in: one end, then the other.
    room.run('plugged(new, s1, nil) power.pollCables() clock = clock + 0.1 plugged(new, s1, s2) power.pollCables() poll() poll()')
    assert room.eval('anyLines()') == 0
    assert room.eval('fakeProps.wire("901")') == NAME
    assert room.eval('power.copying()') is False
    # Nor is it this player's: nobody hands it over when another takes theirs away.
    assert room.eval('ownNew == nil or ownNew["901"] == nil') is True


def test_after_the_builder_is_done_the_player_is_heard_under_the_builders_name(room):
    room.run('builderOf(901) new = made("9", 901) power.pollCables() plugged(new, s1, s2) power.pollCables() poll() poll()')
    room.run('clock = clock + 5 plugged(new, s1, nil) power.pollCables()')
    assert room.eval('lines(KEY)') == 1
    assert room.eval('lines("i901")') == 0


def test_an_end_the_builder_leaves_out_is_not_told_of_either(room):
    room.run('builderOf(901) new = made("9", 901) power.pollCables() plugged(new, s1, nil) power.pollCables() poll()')
    room.run('for _ = 1, 6 do clock = clock + 1 power.pollCables() poll() end')
    assert room.eval('anyLines()') == 0
    assert room.eval('power.NP.back[KEY]') is None


def test_anothers_word_for_one_not_made_here_makes_no_copy(room):
    # The other player is in the room already; this game has never loaded it.
    room.run('cableFrom(2, KEY, "i11#Socket_1", "-")')
    assert room.eval('power.copying()') is False
    assert room.eval('power.NP.plugsSent[KEY]') == "i11#Socket_1|-"
    assert room.eval('power.NP.wishOf("cable", KEY) ~= nil') is True


def test_and_it_is_done_to_this_games_own_once_the_level_has_made_it(room):
    room.run('cableFrom(2, KEY, "i11#Socket_1", "-")')
    room.run('builderOf(901) new = made("9", 901) power.pollCables() plugged(new, s1, s2) power.pollCables() poll() poll()')
    assert room.eval('(plugsOf(new))') == "i11#Socket_1"
    assert room.eval('select(2, plugsOf(new))') == "-"
    assert room.eval('anyLines()') == 0
    assert room.eval('power.copying()') is False


def test_anothers_word_waits_while_the_builder_is_plugging_it_in(room):
    room.run('builderOf(901) new = made("9", 901) power.pollCables()')
    room.run('n = #libCalls cableFrom(2, KEY, "i11#Socket_1", "i12#Socket_2")')
    assert room.eval('#libCalls == n') is True


def test_a_cable_a_player_lays_is_still_sent_as_theirs(room):
    # No builder knows it: laid here.
    room.run('new = made("9", 902) power.pollCables() plugged(new, s1, nil) power.pollCables() poll()')
    assert room.eval('lines("i902")') >= 1
