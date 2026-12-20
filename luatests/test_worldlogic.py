"""worldlogic.lua: the world's logic actions (LogicAction_*) run in every game
for itself. Which run in one game only is written down for the reports;
nothing is set (CFG.APPLY is off)."""

SETUP = r'''
sent, logs, ROLE, heard, LOADED = {}, {}, "host", nil, {}
function action(key, cls)
    local a = { IsValid = function() return true end }
    function a:GetFullName() return cls .. " " .. key end
    function a:GetClass() return { GetFName = function() return { ToString = function() return cls end } end } end
    return a
end
package.loaded.native = { hooks = function() return true end, onCall = function(path, fn)
    assert(path == "/Game/Blueprints/Logic/Actions/LogicActionBase.LogicActionBase_C:Execute") heard = fn return true end }
StaticFindObject = function(p)
    if p:find("LogicActionBase_C:Execute", 1, true) then return { IsValid = function() return true end, GetAddress = function() return 1 end } end
    return LOADED[p] and { IsValid = function() return true end } or nil
end
local function line(...) local t = { ... } for i = 1, #t do t[i] = tostring(t[i]) end return table.concat(t, "|") end
WL = require("worldlogic")
WL.init({ send = function(...) sent[#sent + 1] = line(...) end }, { role = function() return ROLE end },
    function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end)
function msg(from, ...) local m = { ... } table.insert(m, 2, "1") m.from = from return WL.handle(m) end
DOOR = "/Game/Maps/W/_Generated_/A.A:PersistentLevel.LogicAction_Door_C_UAID_1"
'''


def _sent(game):
    return list(game.eval('sent').values())


def _logs(game):
    return list(game.eval('logs').values())


def test_an_action_that_ran_here_is_told_once_a_second(game):
    game.run(SETUP)
    game.run('WL.tick(1) heard(action(DOOR, "LogicAction_Door_C")) heard(action(DOOR, "LogicAction_Door_C"))')
    assert _sent(game) == ["wlogic|" + game.eval('DOOR') + "|LogicAction_Door_C"]
    game.run('WL.tick(1.5) heard(action(DOOR, "LogicAction_Door_C")) WL.tick(2.1) heard(action(DOOR, "LogicAction_Door_C"))')
    assert len(_sent(game)) == 2


def test_nothing_is_told_outside_a_session_or_for_a_key_that_cannot_be_sent(game):
    game.run(SETUP)
    game.run('ROLE = "solo" WL.tick(1)')
    assert game.eval('heard') is None                    # not even hooked
    game.run('ROLE = "guest" WL.tick(2) heard(action("a|b", "LogicAction_Door_C")) heard(action(string.rep("x", 301), "X"))')
    assert _sent(game) == []
    game.run('ROLE = "solo" heard(action(DOOR, "LogicAction_Door_C"))')
    assert _sent(game) == []


def test_an_action_another_player_ran_and_this_game_did_not_is_written_down(game):
    game.run(SETUP)
    game.run('LOADED[DOOR] = true WL.tick(1)')
    assert game.eval('msg(2, "wlogic", DOOR, "LogicAction_Door_C")') is True
    game.run('WL.tick(10.9)')
    assert not any("not here" in l for l in _logs(game))             # still inside the 10 s
    game.run('WL.tick(11.1) WL.tick(30)')
    hits = [l for l in _logs(game) if "ran at player 2 and not here" in l]
    assert len(hits) == 1 and "LogicAction_Door_C LogicAction_Door_C_UAID_1" in hits[0]
    assert _sent(game) == []                                          # nothing is set, nothing sent back


def test_an_action_that_ran_in_both_games_is_not_written_down(game):
    game.run(SETUP)
    game.run('LOADED[DOOR] = true WL.tick(1) heard(action(DOOR, "LogicAction_Door_C")) WL.tick(3)')
    game.run('msg(2, "wlogic", DOOR, "LogicAction_Door_C") WL.tick(20)')              # here first
    game.run('msg(3, "wlogic", DOOR, "LogicAction_Door_C") WL.tick(25) heard(action(DOOR, "LogicAction_Door_C")) WL.tick(40)')   # here after
    assert not any("not here" in l for l in _logs(game))
    game.run('WL.reset()')
    assert any("here and at another player: LogicAction_Door_C 2" in l for l in _logs(game))


def test_an_action_not_loaded_here_is_counted_apart_and_bad_messages_are_dropped(game):
    game.run(SETUP)
    game.run('WL.tick(1) msg(2, "wlogic", DOOR, "LogicAction_Door_C") msg(2, "wlogic", "a\\nb", "X") msg(2, "wlogic", DOOR .. "2", "bad class")')
    game.run('WL.tick(12) WL.reset()')
    logs = _logs(game)
    assert not any("and not here" in l for l in logs)
    assert any(l.endswith("not loaded here: LogicAction_Door_C 1") for l in logs)   # the two bad ones are not in it
    assert game.eval('WL.handle({ "lock", "1" })') is False


def test_the_lines_of_a_world_are_capped_and_the_counts_are_not(game):
    game.run(SETUP)
    game.run('WL.CFG.LINES = 2 WL.tick(1) for i = 1, 5 do local k = DOOR .. i LOADED[k] = true msg(2, "wlogic", k, "LogicAction_Light_C") end WL.tick(12) WL.reset()')
    logs = _logs(game)
    assert len([l for l in logs if "and not here" in l]) == 2
    assert any("loaded here: LogicAction_Light_C 5" in l for l in logs)
