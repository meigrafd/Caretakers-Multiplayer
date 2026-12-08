"""props.lua's F-move poll of player boxes (audit #65): every 0.5 s each box
was checked against every crate followed from others and watched here
(boxBusy) before the cheap "not moved" test, so after an inventory was thrown
out 40 still boxes and 50 piles cost 2000 game calls in one tick. The cheap
test comes first now; only a box that moved is checked further."""
from test_props_watch import SETUP

POLL = '''
sent = {}
local function keep(kind, ...) sent[#sent + 1] = kind .. "|" .. table.concat({ ... }, "|") end
NET = { send = keep, sendSure = keep }
props.init(NET, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end,
    function() return { Pawn = nil } end, function() return clock end)
addrCalls = 0
function placed(a, x)
    a.RootComponent.x = x or 0
    function a.RootComponent:K2_GetComponentLocation() return { X = self.x, Y = 0, Z = 0 } end
    function a.RootComponent:GetAttachParent() return nil end
end
for i = 1, 40 do local a = makeBox(i, 3) placed(a) boxes[#boxes + 1] = a end
-- Piles thrown out by another player, followed here (props' remote list).
local function up(name)
    local i = 1
    while true do
        local n, v = debug.getupvalue(props.reset, i)
        if not n then return nil end
        if n == name then return v end
        i = i + 1
    end
end
for i = 1, 50 do
    local comp = { addr = 5000 + i }
    function comp:GetAddress() addrCalls = addrCalls + 1 return self.addr end
    up("remote")["pile" .. i] = { comp = comp, lastUpdate = clock + 1000 }
end
function poll() clock = clock + 0.6 pcall(props.tick) end
'''


def _setup(game):
    game.run(SETUP)
    game.run(POLL)
    game.run('poll()')                  # the box list and the first places
    game.run('addrCalls, calls = 0, 0')


def test_still_boxes_are_not_checked_against_the_followed_piles(game):
    _setup(game)
    game.run('poll()')
    assert game.eval('addrCalls') == 0
    assert list(game.eval('sent').values()) == []


def test_a_moved_box_that_is_followed_is_checked_and_not_sent(game):
    _setup(game)
    # Moved, and one of the piles is this box (its root's address).
    game.run('''
        boxes[7].RootComponent.x = 500
        local i = 1
        while true do
            local n, v = debug.getupvalue(props.reset, i)
            if n == "remote" then v["pile50"].comp.addr = 7 break end
            i = i + 1
        end
        addrCalls = 0
        poll()
    ''')
    assert 0 < game.eval('addrCalls') <= 50
    assert list(game.eval('sent').values()) == []


def test_a_moved_box_nobody_holds_is_looked_at_further(game):
    _setup(game)
    game.run('boxes[3].RootComponent.sim = true boxes[3].RootComponent.x = 500 poll()')
    # Fell (physics): looked at, and not an F move.
    assert game.eval('calls') >= 1
    assert list(game.eval('sent').values()) == []
