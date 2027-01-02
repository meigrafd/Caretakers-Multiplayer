"""mapmarks.lua: a place found or selected on the map (the yellow mark) is so
for the others too; a guest takes the host's marks when it is in the world.
Flags as read in the running game 2026-12-18: 1 found, 32 selected, by
VoyageLocatorSubsystem:TestLocatorFlag; 4, 8, 16 stay each player's own."""

SETUP = r'''
sent, logs, PLACES, ROLE, hooks, BREAK = {}, {}, {}, "host", {}, false
function place(key, flags)
    local p = { key = key, flags = flags }
    function p:IsValid() return true end
    function p:GetOwner() return nil end
    function p:GetHashKey() return { ToString = function() return self.key end } end
    PLACES[#PLACES + 1] = p
    return p
end
SUB = { IsValid = function() return true end, tests = 0 }
function SUB:TestLocatorFlag(l, b) if BREAK then error("no flags") end self.tests = self.tests + 1 return (l.flags & b) ~= 0 end
function SUB:SetLocatorFlag(l, b) l.flags = l.flags | b end
function SUB:ClearLocatorFlag(l, b) l.flags = l.flags & ~b end
function SUB:GetLocatorComponent(key) for _, p in ipairs(PLACES) do if p.key == key then return p end end return nil end
package.loaded.native = { first = function(c) assert(c == "VoyageLocatorSubsystem") return SUB end, hooks = function() return true end,
    all = function(c, banned) assert(c == "VoyageLocatorComponent" and banned == 0x10) return PLACES end,
    onCall = function(path, fn) hooks[path:match(":(.+)$")] = fn return true end }
StaticFindObject = function() return { IsValid = function() return true end, GetAddress = function() return 1 end } end
local function line(...) local t = { ... } for i = 1, #t do t[i] = tostring(t[i]) end return table.concat(t, "|") end
MM = require("mapmarks")
MM.init({ send = function(...) sent[#sent + 1] = line(...) end, sendHost = function(...) sent[#sent + 1] = "H:" .. line(...) end,
          sendTo = function(to, ...) sent[#sent + 1] = to .. ":" .. line(...) end },
    { role = function() return ROLE end }, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end)
function msg(from, ...) local m = { ... } table.insert(m, 2, "1") m.from = from return MM.handle(m) end
a, b, c = place("5_A_1", 5), place("5_B_2", 29), place("5_C_3", 0)
place("", 0)                 -- the player's own and the boat's have no key
'''


def _sent(game):
    return list(game.eval('sent').values())


def test_a_click_on_a_place_is_seen_at_once_and_sent(game):
    game.run(SETUP)
    game.run('MM.tick(1)')                                   # the first look only notes
    assert _sent(game) == []
    game.run('a.flags = 5 | 32 hooks.OnLocatorLeftClick() MM.tick(1.1)')
    assert _sent(game) == ["mapmark|5_A_1|32|1"]
    game.run('a.flags = 5 hooks.OnLocatorRightClick() MM.tick(1.2)')
    assert _sent(game)[1] == "mapmark|5_A_1|32|0"
    game.run('b.flags = 25 a.flags = 13 hooks.OnLocatorLeftClick() MM.tick(1.3)')   # new, been there: each player's own
    assert len(_sent(game)) == 2


def test_a_place_found_by_sailing_is_seen_by_the_walk_and_never_taken_back(game):
    game.run(SETUP)
    game.run('MM.CFG.WALK = 2 MM.tick(1) c.flags = 5 MM.tick(2)')
    assert _sent(game) == []                                 # the walk is at the first two places
    game.run('MM.tick(3)')
    assert _sent(game) == ["mapmark|5_C_3|1|1"]
    game.run('c.flags = 0 MM.tick(4) MM.tick(5) MM.tick(6) MM.tick(7)')
    assert len(_sent(game)) == 1                             # "found" is not taken back by word
    game.run('MM.CFG.WALK = 16')


def test_another_players_mark_is_set_here_and_not_sent_back(game):
    game.run(SETUP)
    game.run('MM.tick(1)')
    assert game.eval('msg(2, "mapmark", "5_C_3", "1", "1")') is True
    assert game.eval('c.flags') == 1
    game.run('msg(2, "mapmark", "5_C_3", "32", "1")')
    assert game.eval('c.flags') == 33
    game.run('msg(3, "mapmark", "5_C_3", "32", "0") msg(3, "mapmark", "5_C_3", "1", "0")')   # found is not taken back
    assert game.eval('c.flags') == 1
    game.run('msg(2, "mapmark", "5_A_1", "8", "1") msg(2, "mapmark", "5_A_1", "4", "0") msg(2, "mapmark", "no|key", "32", "1") msg(2, "mapmark", "5_NONE", "32", "1")')
    assert game.eval('a.flags') == 5
    game.run('hooks.OnLocatorLeftClick() MM.tick(2) MM.tick(3) MM.tick(4)')
    assert _sent(game) == []
    assert game.eval('MM.handle({ "scan", "1" })') is False


def test_a_guest_takes_the_hosts_marks(game):
    game.run(SETUP)
    game.run('ROLE = "guest" a.flags = 5 | 32 MM.tick(1) MM.tick(3) MM.tick(9)')
    assert _sent(game) == ["H:markask", "H:markask"]
    game.run('msg(2, "marks", "33:5_C_3")')                  # not from the host
    assert game.eval('c.flags') == 0
    game.run('msg(1, "marks", "1:5_A_1,33:5_C_3")')          # b is not in the host's list: stays found here
    assert game.eval('a.flags') == 5 and game.eval('c.flags') == 33 and game.eval('b.flags') == 29
    game.run('MM.tick(20) MM.tick(40) hooks.OnLocatorLeftClick() MM.tick(41)')
    assert len(_sent(game)) == 2


def test_the_host_answers_with_its_marks(game):
    game.run(SETUP)
    game.run('MM.tick(1) b.flags = 29 | 32 msg(3, "markask")')
    assert _sent(game)[-1] == "3:marks|1:5_A_1,33:5_B_2"
    assert not any(l.startswith("mapmark|") and "|32|" not in l for l in _sent(game))
    game.run('sent = {} ROLE = "guest" msg(3, "markask")')
    assert _sent(game) == []


def test_alone_nothing_is_read_and_a_failure_switches_it_off_for_the_world(game):
    game.run(SETUP)
    game.run('ROLE = nil MM.tick(1) MM.tick(30)')
    assert game.eval('SUB.tests') == 0
    game.run('ROLE = "host" BREAK = true MM.tick(40)')
    assert any("not shared in this world any more" in l for l in game.eval('logs').values())
    game.run('BREAK = false MM.tick(60) msg(2, "mapmark", "5_C_3", "32", "1")')
    assert game.eval('c.flags') == 0
    game.run('hooks.OnLocatorUpdated() hooks.OnLocatorLeftClick() MM.reset()')
    assert any("1 clicks on places, 1 updates of places" in l for l in game.eval('logs').values())
    game.run('MM.tick(100) a.flags = 37 hooks.OnLocatorLeftClick() MM.tick(100.5)')   # the next world: on again
    assert _sent(game) == ["mapmark|5_A_1|32|1"]


PLATFORM = r"""
-- A place made in the session: its key has the id this game gave it, its shared name is the same in all.
function platform(id, shared, flags)
    local p = place("3_REWARD_" .. id, flags)
    local pc = { PersistentUniqueId = id, IsValid = function() return true end }
    local owner = { IsValid = function() return true end }
    function owner:GetComponentByClass(c) return c.path:find("Persistent") and pc or p end
    function pc:GetOwner() return owner end
    function p:GetOwner() return owner end
    BYNAME[shared], WIRE[tostring(id)] = pc, shared
    return p
end
BYNAME, WIRE = {}, {}
package.loaded.props = { wire = function(id) return WIRE[id] or id end, findById = function(w) return BYNAME[w] end }
StaticFindObject = function(path) return { path = path, IsValid = function() return true end, GetAddress = function() return 1 end } end
"""


def _platform_game(game):
    game.run('if MM then MM.reset() package.loaded.mapmarks = nil end')
    game.run(SETUP)
    game.run(PLATFORM)


def test_a_mark_on_a_place_made_in_the_session_goes_by_its_shared_name(game):
    """Report 20270102-010517: the host marked the reward platform, the guest's game had
    it under a number of its own: "not here"."""
    _platform_game(game)
    game.run('p = platform(-77, "h1x9_-77", 1) MM.tick(1)')
    game.run('p.flags = 33 hooks.OnLocatorLeftClick() MM.tick(1.1)')
    assert _sent(game) == ["mapmark|w.h1x9_-77|32|1"]
    _platform_game(game)
    game.run('ROLE = "guest" p = platform(-12, "h1x9_-77", 1) MM.tick(1) msg(1, "mapmark", "w.h1x9_-77", "32", "1")')
    assert game.eval('p.flags') == 33
    game.run('msg(1, "mapmark", "w.h1x9_-77", "32", "0") msg(1, "mapmark", "w.gone", "32", "1")')
    assert game.eval('p.flags') == 1


def test_a_place_that_comes_to_be_later_takes_the_marks_it_missed(game):
    _platform_game(game)
    game.run('ROLE = "guest" MM.tick(1) MM.tick(7) msg(1, "marks", "-") sent = {}')
    game.run('p = platform(-12, "h1x9_-77", 0) hooks.OnLocatorLeftClick() MM.tick(20) MM.tick(30)')
    assert _sent(game) == ["H:markask"]
    game.run('msg(1, "marks", "33:w.h1x9_-77") MM.tick(40) MM.tick(50)')
    assert game.eval('p.flags') == 33 and len(_sent(game)) == 1
    # The host marked it before it had its shared name: told once it has.
    _platform_game(game)
    game.run('MM.tick(1) p = platform(-77, "h1x9_-77", 33) hooks.OnLocatorLeftClick() MM.tick(2) MM.tick(3)')
    assert _sent(game) == ["mapmark|w.h1x9_-77|1|1", "mapmark|w.h1x9_-77|32|1"]
