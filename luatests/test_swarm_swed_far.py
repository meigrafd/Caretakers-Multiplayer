"""swarms.lua + pending.lua: a sack a far zone leader burst or destroyed that
is not loaded on the host is kept (pending "swed") and done through the
game's DestroyEgg once it is loaded there."""
from test_swarm_burst import _host

FAR = '''
adds = {}
local real = require("pending")
handler = nil
do
    local i = 1
    while true do
        local n, v = debug.getupvalue(real.register, i)
        if not n then break end
        if n == "handlers" then handler = v.swed end
        i = i + 1
    end
end
package.loaded.pending = { add = function(k, key, d) adds[#adds + 1] = k .. " " .. key .. " " .. d end,
    register = function() end, clear = function() end }
package.loaded.zone = { leader = function() return 1 end, leaderOf = function(slot) return slot == 3 and 3 or 1 end }
NETS = { HOST = 1, me = 1, send = function() end, sendHost = function() end, sendTo = function() end }
swarms.init(NETS, function() end,
    function() return { Pawn = { K2_GetActorLocation = function() return { X = 0, Y = 0, Z = 0 } end } } end,
    function() return clock end, true)
loaded = false
local f = StaticFindObject
StaticFindObject = function(path)
    if path == "/Game/W.W:PersistentLevel.BP_EggSack01_C_3" and not loaded then return nil end
    return f(path)
end
'''


def test_a_far_sack_not_here_is_kept_and_done_when_loaded(game):
    _host(game)
    game.run(FAR)
    game.run('swed(3, "1")')
    assert list(game.eval('adds').values()) == ["swed /Game/W.W:PersistentLevel.BP_EggSack01_C_3 1"]
    assert game.eval('handler("/Game/W.W:PersistentLevel.BP_EggSack01_C_3", "1")') is False
    game.run('loaded = true')
    assert game.eval('handler("/Game/W.W:PersistentLevel.BP_EggSack01_C_3", "1")') is True
    assert game.eval('destroyed') == 1 and game.eval('fulls[1]') is True


def test_a_sack_in_the_hosts_zone_is_not_kept(game):
    _host(game)
    game.run(FAR)
    game.run('swed(2, "1")')
    assert game.eval('#adds') == 0
