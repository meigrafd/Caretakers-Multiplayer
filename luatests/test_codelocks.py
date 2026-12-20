"""codelocks.lua: a door's code lock opened in one game (by a mission's logic)
is opened in all; a guest takes the host's open locks when it is in the world.
The store as read in the running game 2026-12-18: LockStates, terminal id ->
open, with ids like "ID:Beacon 49"; SetLockState(Key, State)."""

SETUP = r'''
sent, logs, LOCKS, ORDER, ROLE, setFn, BREAK, SETS = {}, {}, {}, {}, "host", nil, false, {}
FName = function(s) return s end
function put(key, v) if LOCKS[key] == nil then ORDER[#ORDER + 1] = key end LOCKS[key] = v end
STORE = { IsValid = function() return true end }
STORE.LockStates = { ForEach = function(_, fn)
    if BREAK then error("no map") end
    for _, key in ipairs(ORDER) do
        local v = LOCKS[key]
        fn({ get = function() return { ToString = function() return key end } end }, { get = function() return v end })
    end
end }
function STORE:SetLockState(key, state) SETS[#SETS + 1] = key put(key, state) end
package.loaded.native = { first = function(c) assert(c == "BP_GlobalActor_PecoLockStates_C") return STORE end,
    hooks = function() return true end, onCall = function(path, fn) setFn = fn return true end }
StaticFindObject = function() return { IsValid = function() return true end, GetAddress = function() return 1 end } end
local function line(...) local t = { ... } for i = 1, #t do t[i] = tostring(t[i]) end return table.concat(t, "|") end
CL = require("codelocks")
CL.init({ send = function(...) sent[#sent + 1] = line(...) end, sendHost = function(...) sent[#sent + 1] = "H:" .. line(...) end,
          sendTo = function(to, ...) sent[#sent + 1] = to .. ":" .. line(...) end },
    { role = function() return ROLE end }, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end)
function msg(from, ...) local m = { ... } table.insert(m, 2, "1") m.from = from return CL.handle(m) end
put("ID:Norfolk", true) put("ID:Beacon 49", false)
'''


def _sent(game):
    return list(game.eval('sent').values())


def test_a_lock_opened_here_is_sent_once_and_a_shut_one_never(game):
    game.run(SETUP)
    game.run('CL.tick(1)')                                    # what is open at the start: nothing sent
    assert _sent(game) == []
    game.run('put("ID:Beacon 49", true) CL.tick(2)')          # nothing heard, inside the 10 s: not read
    assert _sent(game) == []
    game.run('setFn() CL.tick(2.1)')
    assert _sent(game) == ["lock|ID:Beacon 49"]
    game.run('put("ID:Norfolk", false) setFn() CL.tick(3) setFn() CL.tick(4)')
    assert len(_sent(game)) == 1
    game.run('put("ID:Hall", true) CL.tick(15)')              # without the event: the slow look
    assert _sent(game)[1:] == ["lock|ID:Hall"]


def test_another_players_lock_is_opened_here_and_not_sent_back(game):
    game.run(SETUP)
    game.run('CL.tick(1)')
    assert game.eval('msg(2, "lock", "ID:Beacon 49")') is True
    assert game.eval('LOCKS["ID:Beacon 49"]') is True
    game.run('msg(3, "lock", "ID:Beacon 49") msg(3, "lock", "ID:Norfolk")')
    assert list(game.eval('SETS').values()) == ["ID:Beacon 49"]         # set once; an open one is left alone
    game.run('msg(2, "lock", "bad;key") msg(2, "lock", "") setFn() CL.tick(2) CL.tick(20)')
    assert len(game.eval('SETS')) == 1 and _sent(game) == []
    assert game.eval('CL.handle({ "scan", "1" })') is False


def test_a_guest_takes_the_hosts_open_locks(game):
    game.run(SETUP)
    game.run('ROLE = "guest" CL.tick(1) CL.tick(3) CL.tick(7)')
    assert _sent(game) == ["H:lockask", "H:lockask"]
    game.run('msg(2, "locks", "ID:Beacon 49")')               # not from the host
    assert game.eval('LOCKS["ID:Beacon 49"]') is False
    game.run('msg(1, "locks", "ID:Beacon 49;ID:Hall of Humanity;ID:Norfolk")')
    assert game.eval('LOCKS["ID:Beacon 49"]') is True and game.eval('LOCKS["ID:Hall of Humanity"]') is True
    assert len(game.eval('SETS')) == 2
    game.run('setFn() CL.tick(8) CL.tick(30)')
    assert len(_sent(game)) == 2                              # answered: not asked again, nothing sent back


def test_the_host_answers_with_its_open_locks(game):
    game.run(SETUP)
    game.run('CL.tick(1) put("ID:Beacon 49", true) msg(3, "lockask")')
    assert _sent(game)[-1] == "3:locks|ID:Beacon 49;ID:Norfolk"
    game.run('sent = {} ROLE = "guest" msg(3, "lockask")')
    assert _sent(game) == []
    game.run('CL.reset() ROLE = "host" LOCKS, ORDER = {}, {} CL.tick(50) msg(3, "lockask")')
    assert _sent(game) == ["3:locks|-"]


def test_alone_nothing_is_read_and_a_failure_switches_it_off_for_the_world(game):
    game.run(SETUP)
    game.run('ROLE = nil BREAK = true CL.tick(1) CL.tick(30)')
    assert game.eval('#logs') == 0
    game.run('ROLE = "host" CL.tick(40)')
    assert any("not shared in this world any more" in l for l in game.eval('logs').values())
    game.run('BREAK = false CL.tick(60) msg(2, "lock", "ID:Beacon 49")')
    assert game.eval('LOCKS["ID:Beacon 49"]') is False
    game.run('CL.reset() CL.tick(100) put("ID:Beacon 49", true) setFn() CL.tick(101)')
    assert _sent(game) == ["lock|ID:Beacon 49"]
