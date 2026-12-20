"""props.lua: a pawn without a grab component holds nothing.

At the helm the own pawn is the boat, with the camera drone it is the drone;
neither has the character's PhysicsGrabComponent. Two places asked the pawn's
"grab" for its GrabbedComponent without looking whether there was one, and
each wrote an error line (host's log 2026-12-20, the host steering):
  00:17:35 pcall error props.lua:3778: ... the UObject instance is nullptr
  00:21:07 pcall error props.lua:495:  ... the UObject instance is nullptr
main.lua writes the first failed pcall of each place into the log, so the
failed ones are counted here.

The dead component behaves as UE4SS's null object does: IsValid says false,
every field of it is a null object again, and calling one fails."""
from test_props_gone_race import SETUP

NO_GRAB = SETUP + '''
local function null()
    return setmetatable({}, {
        __index = function(_, k)
            if k == "IsValid" then return function() return false end end
            return null()
        end,
        __call = function() error("Tried calling a member function but the UObject instance is nullptr") end,
    })
end
-- Nothing of that class in this test's world (the game's FindFirstOf).
function FindFirstOf() return nil end
-- The boat as the pawn: no grab component.
function pawn:GetComponentByClass(c) return null() end
failed = {}
local raw = pcall
pcall = function(f, ...)
    local r = table.pack(raw(f, ...))
    if not r[1] then failed[#failed + 1] = tostring(r[2]) end
    return table.unpack(r, 1, r.n)
end
'''


def _failed(game):
    return list(game.eval("failed").values())


def test_what_is_in_the_hand_is_nothing_and_no_call_fails(game):
    game.run(NO_GRAB)
    assert game.eval("props.grabbedOwnerAddr()") is None
    assert _failed(game) == []


def test_a_gone_message_takes_the_piece_away_and_no_call_fails(game):
    game.run(NO_GRAB)
    game.run('''
        a, pc, root = piece(-600, 1)
        COMPS = { pc }
        props.indexStep()
        tick() tick()
        failed = {}
        goneFrom(-600, 3)
        tick()
    ''')
    assert game.eval("destroyed[1]") == -600
    assert game.eval("released") == 0
    assert _failed(game) == []


def test_a_pawn_that_is_gone_holds_nothing_either(game):
    game.run(NO_GRAB)
    game.run("function pawn:IsValid() return false end")
    assert game.eval("props.grabbedOwnerAddr()") is None
    assert _failed(game) == []
