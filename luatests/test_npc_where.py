"""npc.lua M.where: the debug line that says where the creatures near a player
are, in the host's game and in a guest's (a shark a guest did not see while it
attacked that guest, user 2026-12-15)."""
from test_npc_line import SETUP

WHERE = SETUP + '''
out = {}
local log = require("log")
log.debugOn = true
log.debug = function(fmt, ...) out[#out + 1] = string.format(fmt, ...) end
pawn = { IsValid = function() return true end, GetAddress = function() return 1 end,
    K2_GetActorLocation = function() return { X = 0, Y = 0, Z = 0 } end }
function start(host)
    fakeNet.me = host and 1 or 2
    npc.init(fakeNet, function() end, function() return { Pawn = pawn } end, function() return clock end, function() end, host)
    require("log").debug = log.debug
    log.of = log.of
end
function near() npc.whereAt = -100 out = {} npc.where() for _, l in ipairs(out) do if l:find("near the players", 1, true) then return l end end end
'''


def test_the_host_names_place_and_prey(game):
    game.run(WHERE)
    game.run('''start(true)
        doll = { GetAddress = function() return 55 end, K2_GetActorLocation = function() return { X = 50000, Y = 0, Z = 0 } end }
        npc.peers = { each = function(fn) fn(2, doll) end, onLeave = function() end }
        a, b = makeShark(7), makeShark(8)
        a.pos.X, b.pos.X = 50100, 25000
        a.Controller.GetCurrentTarget = function() return doll end
        npc.testSet({ id7 = a, id8 = b })''')
    line = game.eval('near()')
    assert line is not None and "id7 at 50100 0 0 after " in line and "id8" not in line


def test_a_guest_tells_a_copy_that_is_off_hidden_or_missing(game):
    game.run(WHERE)
    game.run('''start(false)
        package.loaded.boat = { moveActor = function() end }
        for _, k in ipairs({ "id7", "id8" }) do
            npc.handle({ "npc", "7", k, "/Game/NPC/BP_NPC_Shark.BP_NPC_Shark_C", "2000", "0", "0", "0.0", "0", "100.000", "100", "0", "", from = 1 })
        end
        npc.handle({ "npcs", "5", "id7,id8", from = 1 })
        a = makeShark(7) a.pos.X = 500 a.bHidden = true
        npc.testSet({ id7 = a })''')
    line = game.eval('near()')
    assert line is not None and "id7 at 2000 0 0, mine 15.0 m off, HIDDEN" in line
    assert "id8 at 2000 0 0, NOT HERE" in line
