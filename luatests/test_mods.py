"""mods.lua, the bridge for other mods (audit #68): lines a mod appends to
mods_out.txt go out with object ids in the wire form, lines from other games
land in mods_in.txt with ids turned back to local ones ("#?" when not here).
The sender is not looked at: every player's line is passed on."""

SETUP = '''
sent = {}
NET = { send = function(...) sent[#sent + 1] = table.concat({ ... }, "|") end }
-- props: our id -1 goes as h-1 on the wire; the wire id h-9 is our -9 here.
PC9 = { IsValid = function() return true end, PersistentUniqueId = -9 }
PROPS = {
    wire = function(id) if id == "-1" then return "h-1" end return id end,
    findById = function(id) if id == "h-9" then return PC9 end end,
}
t = 0
os.clock = function() return t end
mods = require("mods")
mods.init(NET, function() end, PROPS, "main")
DIR = "ue4ss/Mods/CoopSync/io/main/"
function append(text) local f = io.open(DIR .. "mods_out.txt", "ab") f:write(text) f:close() end
function readIn() local f = io.open(DIR .. "mods_in.txt", "rb") local s = f:read("a") f:close() return s end
function tick() t = t + 1 mods.tick() end
'''


def _setup(game):
    game.run(SETUP)
    return game.lua.globals()


def test_out_lines_go_with_wire_ids(game):
    _setup(game)
    game.run('append("RemoteSwitch|on|#-1|#?|x\\n") tick()')
    assert list(game.eval('sent').values()) == ["mod|RemoteSwitch|on|#h-1|#?|x"]


def test_a_half_written_line_waits_for_its_end(game):
    _setup(game)
    game.run('append("RemoteSwitch|o") tick()')
    assert list(game.eval('sent').values()) == []
    game.run('append("n\\r\\n") tick()')
    assert list(game.eval('sent').values()) == ["mod|RemoteSwitch|on"]


def test_lines_written_without_a_session_are_not_sent(game):
    _setup(game)
    game.run('append("RemoteSwitch|old\\n") mods.setRole("guest") append("RemoteSwitch|new\\n") tick()')
    assert list(game.eval('sent').values()) == ["mod|RemoteSwitch|new"]
    assert game.eval('(function() local f = io.open(DIR .. "mods_role.txt") local s = f:read("a") f:close() return s end)()') == "guest"


def test_lines_from_several_players_arrive_with_local_ids(game):
    _setup(game)
    game.run('mods.handle({ "mod", "4", "RemoteSwitch", "on", "#h-9", from = 2 })')
    game.run('mods.handle({ "mod", "7", "RemoteSwitch", "off", "#h-404", from = 5 })')
    assert game.eval('readIn()') == "RemoteSwitch|on|#-9\nRemoteSwitch|off|#?\n"


def test_other_kinds_are_not_taken(game):
    _setup(game)
    assert game.eval('mods.handle({ "door", "1", "x", from = 2 })') is False
