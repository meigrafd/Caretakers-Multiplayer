"""portals.lua: the world's list of portal addresses (VoyagePortalSubsystem.
PortalStates) is the same for everyone. As read in the running game
2026-12-19: address -> locked, favourite, confidence, octets, source, probed,
answered, custom name; set through SetDestinationLocked / -Favorite /
-CustomName and NoteAddressLearned / -Probed."""

SETUP = r'''
sent, logs, MAP, ORDER, ROLE, hear, BREAK, SETS, THROW = {}, {}, {}, {}, "host", {}, false, {}, {}
FText = function(s) return { text = s } end
function put(addr, t)
    if MAP[addr] == nil then ORDER[#ORDER + 1] = addr end
    local e = MAP[addr] or { bLocked = false, bFavorite = false, Confidence = 0, KnownOctets = 0, Source = 0, bProbed = false,
        bAnswered = false, name = "" }
    for k, v in pairs(t or {}) do e[k] = v end
    MAP[addr] = e
end
SUB = { IsValid = function() return true end }
SUB.PortalStates = { ForEach = function(_, fn)
    if BREAK then error("no map") end
    for _, addr in ipairs(ORDER) do
        local e = MAP[addr]
        local st = setmetatable({ CustomName = { ToString = function() return e.name end } }, { __index = e })
        fn({ get = function() return { ToString = function() return addr end } end }, { get = function() return st end })
    end
end }
local function did(name, addr, ...)
    if THROW[name] then error(name .. " refused") end
    SETS[#SETS + 1] = table.concat({ name, addr, ... }, " ")
end
function SUB:SetDestinationLocked(addr, v) did("lock", addr, tostring(v)) put(addr, { bLocked = v }) end
function SUB:SetDestinationFavorite(addr, v) did("fav", addr, tostring(v)) put(addr, { bFavorite = v }) end
function SUB:SetDestinationCustomName(addr, text) did("name", addr, text.text) put(addr, { name = text.text }) end
function SUB:NoteAddressLearned(addr, conf, source, octets)
    did("learn", addr, conf, source, octets) put(addr, { Confidence = conf, Source = source, KnownOctets = octets })
end
function SUB:NoteAddressProbed(addr, answered) did("probe", addr, tostring(answered)) put(addr, { bProbed = true, bAnswered = answered }) end
GATES, GATESET, SCREENS, CANCELLED = {}, {}, {}, {}
function screen(addr, editing)
    local w = { editing = editing, IsValid = function() return true end }
    function w:GetLocalAddress() return { ToString = function() return addr end } end
    function w:IsEditingAddress() return self.editing end
    function w:CancelAddressEdit()
        if THROW.edit then error("edit refused") end
        CANCELLED[#CANCELLED + 1] = addr self.editing = false
    end
    SCREENS[#SCREENS + 1] = w
    return w
end
function gate(addr, dest, state)
    local g = { dest = dest or "", state = state or 1, IsValid = function() return true end }
    function g:GetPortalAddress() return { ToString = function() return addr end } end
    function g:HasDestinationAddress() return self.dest ~= "" end
    function g:GetDestinationAddress() return { ToString = function() return self.dest end } end
    function g:GetPortalState() return self.state end
    function g:GetPendingPortalState() return self.pending or 0 end
    function g:GetRemainingTime() return self.left or 0 end
    function g:CheckOpenRequirements() return self.afford ~= false end
    function g:ClosePortal() GATESET[#GATESET + 1] = addr .. " close" self.state = 5 end
    function g:CancelPortal() GATESET[#GATESET + 1] = addr .. " cancel" self.state = 1 return true end
    function g:ExtendPortal() GATESET[#GATESET + 1] = addr .. " extend" self.left = (self.left or 0) + 180 end
    function g:SetPortalDestination(d, open)
        if THROW.dest then error("dest refused") end
        GATESET[#GATESET + 1] = addr .. " " .. d.Address .. " " .. tostring(open)
        self.dest = d.Address
        if open and self.afford ~= false then self.state = 2 end
    end
    GATES[#GATES + 1] = g
    return g
end
package.loaded.native = { first = function(c) assert(c == "VoyagePortalSubsystem") return SUB end,
    all = function(c) if c == "VoyagePortalConsoleWidget" then return SCREENS end assert(c == "VoyagePortalComponent") return GATES end,
    hooks = function() return true end, onCall = function(path, fn) hear[#hear + 1] = fn return true end }
StaticFindObject = function() return { IsValid = function() return true end, GetAddress = function() return 1 end } end
local function line(...) local t = { ... } for i = 1, #t do t[i] = tostring(t[i]) end return table.concat(t, "|") end
PT = require("portals")
PT.init({ send = function(...) sent[#sent + 1] = line(...) end, sendHost = function(...) sent[#sent + 1] = "H:" .. line(...) end,
          sendTo = function(to, ...) sent[#sent + 1] = to .. ":" .. line(...) end },
    { role = function() return ROLE end }, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end)
function msg(from, ...) local m = { ... } table.insert(m, 2, "1") m.from = from return PT.handle(m) end
function heard() for _, fn in ipairs(hear) do fn() end end
put("30.8.5.94", { bLocked = true }) put("10.15.1.10")
'''


def _sent(game):
    return list(game.eval('sent').values())


def _sets(game):
    return list(game.eval('SETS').values())


def test_an_unlock_here_is_sent_once_and_a_lock_never(game):
    game.run(SETUP)
    game.run('PT.tick(1)')                                        # what the world has at the start: nothing sent
    assert _sent(game) == []
    game.run('put("30.8.5.94", { bLocked = false }) PT.tick(2)')  # nothing heard, inside the 3 s: not read
    assert _sent(game) == []
    game.run('heard() PT.tick(2.1)')
    assert _sent(game) == ["pta|30.8.5.94,0,0,0,0,0,0,0,"]
    game.run('put("10.15.1.10", { bLocked = true }) heard() PT.tick(3) PT.tick(10)')
    assert len(_sent(game)) == 1                                  # locked here: this game's own business
    game.run('put("10.15.1.10", { bLocked = false }) PT.tick(20)')    # and unlocked again, without the event
    assert _sent(game)[1:] == ["pta|10.15.1.10,0,0,0,0,0,0,0,"]


def test_favourite_name_and_knowledge_go_out_and_less_knowledge_does_not(game):
    game.run(SETUP)
    game.run('PT.tick(1) put("10.15.1.10", { bFavorite = true, name = "Home" }) PT.tick(5)')
    assert _sent(game) == ["pta|10.15.1.10,0,1,0,0,0,0,0,486f6d65"]
    game.run('put("10.15.1.10", { Confidence = 2, KnownOctets = 3, Source = 5, bProbed = true }) PT.tick(9)')
    assert _sent(game)[1:] == ["pta|10.15.1.10,0,1,2,3,5,1,0,486f6d65"]
    game.run('put("10.15.1.10", { Confidence = 1, KnownOctets = 2 }) PT.tick(13)')
    assert len(_sent(game)) == 2
    game.run('put("10.15.1.10", { bFavorite = false }) PT.tick(17)')  # a mark taken off is a change too
    assert len(_sent(game)) == 3
    game.run('put("99.1.1.1") PT.tick(21)')                           # a new address with nothing on it
    assert len(_sent(game)) == 3


def test_another_games_unlock_is_taken_and_not_sent_back(game):
    game.run(SETUP)
    game.run('PT.tick(1)')
    assert game.eval('msg(2, "pta", "30.8.5.94,0,0,0,0,0,0,0,")') is True
    assert _sets(game) == ["lock 30.8.5.94 false"] and game.eval('MAP["30.8.5.94"].bLocked') is False
    game.run('heard() PT.tick(2) PT.tick(10)')
    assert _sent(game) == []
    game.run('msg(3, "pta", "30.8.5.94,0,0,0,0,0,0,0,")')         # the same again: nothing to set
    assert len(_sets(game)) == 1


def test_another_games_lock_is_not_taken(game):
    game.run(SETUP)
    game.run('PT.tick(1) msg(2, "pta", "10.15.1.10,1,0,0,0,0,0,0,")')
    assert _sets(game) == [] and game.eval('MAP["10.15.1.10"].bLocked') is False


def test_marks_and_knowledge_of_another_game_are_taken_upwards_only(game):
    game.run(SETUP)
    game.run('put("10.15.1.10", { Confidence = 2, KnownOctets = 1, Source = 1 }) PT.tick(1)')
    game.run('msg(2, "pta", "10.15.1.10,0,1,1,3,5,1,1,486f6d65")')
    assert _sets(game) == ["fav 10.15.1.10 true", "name 10.15.1.10 Home", "learn 10.15.1.10 2 5 3", "probe 10.15.1.10 true"]
    game.run('msg(2, "pta", "10.15.1.10,0,1,1,1,5,0,0,486f6d65")')    # knows less: nothing is taken back
    assert len(_sets(game)) == 4
    game.run('msg(2, "pta", "10.15.1.10,0,0,1,1,5,0,0,")')            # the mark and the name taken off there
    assert _sets(game)[4:] == ["fav 10.15.1.10 false", "name 10.15.1.10 "]
    game.run('PT.tick(20)')
    assert _sent(game) == []


def test_a_change_here_is_not_lost_when_a_word_comes_in_first(game):
    game.run(SETUP)
    game.run('PT.tick(1) put("10.15.1.10", { bFavorite = true }) msg(2, "pta", "30.8.5.94,0,0,0,0,0,0,0,")')
    assert _sent(game) == ["pta|10.15.1.10,0,1,0,0,0,0,0,"]


def test_words_that_are_no_entry_do_nothing(game):
    game.run(SETUP)
    game.run('PT.tick(1)')
    for bad in ("", "30.8.5.94,0,0", "bad|addr,0,1,0,0,0,0,0,", "30.8.5.94,0,0,x,0,0,0,0,", "30.8.5.94,0,0,0,0,0,0,0,zz",
                "30.8.5.94,0,0,999,0,0,0,0,", "30.8.5.94,0,0,0,0,0,0,0,4"):
        game.run('msg(2, "pta", %r)' % bad)
    assert _sets(game) == []
    assert game.eval('PT.handle({ "scan", "1" })') is False


def test_a_guest_takes_the_hosts_list(game):
    game.run(SETUP)
    game.run('ROLE = "guest" PT.tick(1) PT.tick(3) PT.tick(5) PT.tick(9)')
    assert _sent(game) == ["H:ptask", "H:ptask"]
    game.run('msg(2, "ptas", "30.8.5.94,0,0,0,0,0,0,0,")')        # not from the host
    assert _sets(game) == []
    game.run('msg(1, "ptas", "30.8.5.94,0,0,0,0,0,0,0,;10.15.1.10,0,1,3,4,2,1,1,")')
    assert _sets(game) == ["lock 30.8.5.94 false", "fav 10.15.1.10 true", "learn 10.15.1.10 3 2 4", "probe 10.15.1.10 true"]
    game.run('heard() PT.tick(10) PT.tick(30)')
    assert len(_sent(game)) == 2                                  # answered: not asked again, nothing sent back


def test_the_host_answers_with_its_list(game):
    game.run(SETUP)
    game.run('PT.tick(1) put("10.15.1.10", { bFavorite = true }) msg(3, "ptask")')
    assert _sent(game)[-1] == "3:ptas|10.15.1.10,0,1,0,0,0,0,0,;30.8.5.94,1,0,0,0,0,0,0,"
    game.run('sent = {} ROLE = "guest" msg(3, "ptask")')
    assert _sent(game) == []
    game.run('PT.reset() ROLE = "host" MAP, ORDER = {}, {} PT.tick(50) msg(3, "ptask")')
    assert _sent(game) == ["3:ptas|-"]


def test_a_setter_that_throws_is_said_once_and_the_rest_is_still_set(game):
    game.run(SETUP)
    game.run('PT.tick(1) THROW.fav = true msg(2, "pta", "30.8.5.94,0,1,0,0,0,0,0,") msg(2, "pta", "10.15.1.10,0,1,0,0,0,0,0,")')
    assert _sets(game) == ["lock 30.8.5.94 false"]
    assert sum("SetDestinationFavorite failed" in l for l in game.eval('logs').values()) == 1


def test_alone_nothing_is_read_and_a_failed_read_switches_it_off_for_the_world(game):
    game.run(SETUP)
    game.run('ROLE = nil BREAK = true PT.tick(1) PT.tick(30)')
    assert game.eval('#logs') == 0
    game.run('ROLE = "host" PT.tick(40)')
    assert any("not shared in this world any more" in l for l in game.eval('logs').values())
    game.run('BREAK = false PT.tick(60) msg(2, "pta", "30.8.5.94,0,0,0,0,0,0,0,")')
    assert _sets(game) == []
    game.run('PT.reset() PT.tick(100) put("30.8.5.94", { bLocked = false }) heard() PT.tick(101)')
    assert _sent(game) == ["pta|30.8.5.94,0,0,0,0,0,0,0,"]


def _gates(game):
    return list(game.eval('GATESET').values())


def test_a_destination_given_here_is_sent_once(game):
    game.run(SETUP)
    game.run('laz = gate("10.15.1.10") far = gate("10.15.8.19", "30.4.0.4") PT.tick(1)')
    assert _sent(game) == []                                      # what the portals have at the start
    game.run('laz.dest = "10.15.8.19" PT.tick(5)')                # nothing heard, inside the 10 s: not read
    assert _sent(game) == []
    game.run('heard() PT.tick(5.1)')
    assert _sent(game) == ["ptd|10.15.1.10|10.15.8.19"]
    game.run('PT.tick(20) PT.tick(40)')
    assert len(_sent(game)) == 1
    game.run('laz.dest = "30.4.0.4" PT.tick(60)')                 # without the event: seen by the slow read
    assert _sent(game)[1:] == ["ptd|10.15.1.10|30.4.0.4"]
    game.run('laz.dest = "" PT.tick(80)')                         # taken away: not shared
    assert len(_sent(game)) == 2
    game.run('gate("39.5.1.5", "30.4.0.4") PT.tick(100)')         # a portal first seen now, as it is
    assert len(_sent(game)) == 2


def test_another_games_destination_is_set_here_and_not_sent_back(game):
    game.run(SETUP)
    game.run('laz = gate("10.15.1.10") PT.tick(1)')
    assert game.eval('msg(3, "ptd", "10.15.1.10", "10.15.8.19")') is True
    assert _gates(game) == ["10.15.1.10 10.15.8.19 false"]        # set, not opened
    game.run('heard() PT.tick(2) PT.tick(30)')
    assert _sent(game) == []
    game.run('msg(2, "ptd", "10.15.1.10", "10.15.8.19")')         # the same again
    assert len(_gates(game)) == 1


def test_a_busy_portal_an_unknown_one_and_a_broken_word_are_left(game):
    game.run(SETUP)
    game.run('laz = gate("10.15.1.10", "", 4) PT.tick(1)')
    game.run('msg(3, "ptd", "10.15.1.10", "10.15.8.19")')         # open here: not redirected
    game.run('msg(3, "ptd", "77.7.7.7", "10.15.8.19")')           # a portal this game does not have
    game.run('laz.state = 1 msg(3, "ptd", "10.15.1.10", "bad|dest") msg(3, "ptd", "10.15.1.10")')
    assert _gates(game) == []
    game.run('THROW.dest = true msg(3, "ptd", "10.15.1.10", "10.15.8.19") msg(3, "ptd", "10.15.1.10", "10.15.8.19")')
    assert sum("SetPortalDestination failed" in l for l in game.eval('logs').values()) == 1


def test_a_joiner_is_told_the_destinations_too(game):
    game.run(SETUP)
    game.run('gate("10.15.1.10", "10.15.8.19") gate("10.15.8.19") PT.tick(1) sent = {} msg(3, "ptask")')
    assert _sent(game)[1:] == ["3:ptd|10.15.1.10|10.15.8.19"]


def test_an_address_edit_left_open_at_that_console_is_ended(game):
    game.run(SETUP)
    game.run('gate("10.15.1.10") gate("10.15.8.19") screen("10.15.1.10", true) screen("10.15.8.19", true) screen("10.15.1.10", false)')
    game.run('PT.tick(1) msg(1, "ptd", "10.15.1.10", "10.15.8.19")')
    assert list(game.eval('CANCELLED').values()) == ["10.15.1.10"]   # that portal's screen, and only one in its edit
    assert _gates(game) == ["10.15.1.10 10.15.8.19 false"]
    game.run('THROW.edit = true SCREENS[1].editing = true msg(1, "ptd", "10.15.1.10", "30.4.0.4") SCREENS[1].editing = true msg(1, "ptd", "10.15.1.10", "30.4.0.5")')
    assert len(_gates(game)) == 3                                    # the destination is set all the same
    assert sum("ending the address edit failed" in l for l in game.eval('logs').values()) == 1


# 2026-12-19, 01:48: the host activated the Lazarus portal; it opened in the
# host's game alone. States as the game has them: 1 inactive, 2 dialling,
# 3 opening, 4 active, 5 closing.
def test_a_portal_activated_here_is_sent_once_and_its_far_end_is_not(game):
    game.run(SETUP)
    game.run('laz = gate("10.15.1.10", "10.15.8.19") far = gate("10.15.8.19") PT.tick(1)')
    game.run('laz.state = 2 heard() PT.tick(2)')
    assert _sent(game) == ["pto|10.15.1.10|10.15.8.19"]
    game.run('laz.state = 3 heard() PT.tick(12)')
    game.run('laz.state = 4 laz.left = 180 far.state = 4 far.dest = "10.15.1.10" far.left = 180 heard() PT.tick(22)')
    assert len(_sent(game)) == 1                                  # dialling on, and the far end: each game's own
    game.run('laz.left = 100 far.left = 100 PT.tick(102)')
    assert len(_sent(game)) == 1                                  # the time running down is no news


def test_closing_and_extending_here_are_sent(game):
    game.run(SETUP)
    game.run('laz = gate("10.15.1.10", "10.15.8.19") PT.tick(1) laz.state = 4 laz.left = 60 heard() PT.tick(2)')
    game.run('laz.left = 230 heard() PT.tick(12)')
    assert _sent(game)[1:] == ["ptx|10.15.1.10"]
    game.run('laz.left = 228 heard() PT.tick(14)')
    assert len(_sent(game)) == 2
    game.run('laz.state = 5 laz.left = 0 heard() PT.tick(20)')
    assert _sent(game)[2:] == ["ptc|10.15.1.10"]
    game.run('laz.state = 1 heard() PT.tick(25) PT.tick(60)')
    assert len(_sent(game)) == 3


def test_a_portal_open_when_the_world_is_first_read_is_not_sent_but_its_closing_is(game):
    game.run(SETUP)
    game.run('laz = gate("10.15.1.10", "10.15.8.19", 4) PT.tick(1) PT.tick(20)')
    assert _sent(game) == []
    game.run('laz.state = 1 heard() PT.tick(21)')
    assert _sent(game) == ["ptc|10.15.1.10"]


def test_another_games_activation_opens_it_here_and_is_not_sent_back(game):
    game.run(SETUP)
    game.run('laz = gate("10.15.1.10") screen("10.15.1.10", true) PT.tick(1)')
    assert game.eval('msg(1, "pto", "10.15.1.10", "10.15.8.19")') is True
    assert _gates(game) == ["10.15.1.10 10.15.8.19 true"]         # the game's own activation
    assert list(game.eval('CANCELLED').values()) == ["10.15.1.10"]
    game.run('heard() PT.tick(2) laz.state = 4 laz.left = 180 heard() PT.tick(22)')
    assert _sent(game) == []                                      # neither the opening nor the destination
    game.run('msg(1, "pto", "10.15.1.10", "10.15.8.19")')         # open already: nothing done
    assert len(_gates(game)) == 1


def test_another_games_closing_and_extension_are_taken_and_not_sent_back(game):
    game.run(SETUP)
    game.run('laz = gate("10.15.1.10") PT.tick(1) msg(1, "pto", "10.15.1.10", "10.15.8.19")')
    game.run('msg(1, "ptc", "10.15.1.10")')                       # still dialling: cancelled
    assert _gates(game)[1:] == ["10.15.1.10 cancel"]
    game.run('heard() PT.tick(2) msg(1, "pto", "10.15.1.10", "10.15.8.19") laz.state = 4 laz.left = 50 heard() PT.tick(3)')
    game.run('msg(1, "ptx", "10.15.1.10") heard() PT.tick(4)')
    assert _gates(game)[3:] == ["10.15.1.10 extend"]
    game.run('msg(1, "ptc", "10.15.1.10") heard() PT.tick(5) laz.state = 1 heard() PT.tick(6)')
    assert _gates(game)[4:] == ["10.15.1.10 close"]
    assert _sent(game) == []
    game.run('msg(1, "ptc", "10.15.1.10") msg(1, "ptx", "10.15.1.10")')    # closed already: nothing to do
    assert len(_gates(game)) == 5


def test_a_game_that_cannot_open_it_says_so_and_stays_ready(game):
    game.run(SETUP)
    game.run('laz = gate("10.15.1.10") laz.afford = false PT.tick(1) msg(1, "pto", "10.15.1.10", "10.15.8.19")')
    assert any("this game did not open it" in l and "requirements met: false" in l for l in game.eval('logs').values())
    game.run('heard() PT.tick(2) laz.afford = true laz.state = 2 heard() PT.tick(3)')   # activated here later: this game's news
    assert _sent(game) == ["pto|10.15.1.10|10.15.8.19"]


def test_gate_words_for_an_unknown_portal_or_broken_are_left(game):
    game.run(SETUP)
    game.run('laz = gate("10.15.1.10") PT.tick(1)')
    game.run('msg(1, "pto", "77.7.7.7", "10.15.8.19") msg(1, "pto", "10.15.1.10") msg(1, "pto", "10.15.1.10", "a|b") msg(1, "ptc") msg(1, "ptx", "x;y")')
    assert _gates(game) == []


def test_two_games_activating_at_once_do_not_answer_each_other(game):
    game.run(SETUP)
    game.run('laz = gate("10.15.1.10", "10.15.8.19") PT.tick(1)')
    game.run('laz.state = 2 msg(3, "pto", "10.15.1.10", "10.15.8.19") heard() PT.tick(2)')   # dialling here too, not yet read
    assert _gates(game) == [] and _sent(game) == []
