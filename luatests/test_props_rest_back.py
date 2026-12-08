"""props.lua: a shared piece the game loads again elsewhere goes back to where
it last rested (user 2026-12-08: Robot_38 lay in a cave in both games, the
host went up, the game unloaded the piece and it was gone at the host until
the guest lifted it again)."""

from test_props_index import SETUP

REST = SETUP + '''
Rot = function(p, y, r) return { Pitch = p, Yaw = y, Roll = r } end
props.onBoat = function() return false end
-- A loose piece at x with save id id: owner with a place and a mover.
function piece(id, x)
    local pc, owner = addThing(id)
    owner.at = { X = x, Y = 0, Z = 0 }
    function owner:K2_GetActorLocation() return { X = self.at.X, Y = self.at.Y, Z = self.at.Z } end
    function owner:K2_GetActorRotation() return { Pitch = 0, Yaw = 30, Roll = 0 } end
    function owner:GetAddress() return pc.addr + 1 end
    function owner:GetComponentByClass() return pc end
    function owner:K2_SetActorLocationAndRotation(l) self.moved = (self.moved or 0) + 1 self.at = l end
    return pc, owner
end
function pass() props.restTick() props.noteBegin() clock = clock + 2.1 for i = 1, 5 do step() end end
'''


def test_a_piece_loaded_again_elsewhere_goes_back_to_its_rest(game):
    game.run(REST)
    game.run('pc, o = piece(-5, 1000) step() props.noteRestOf(pc)')
    # Unloaded (its component freed) and loaded again at its spawn point.
    game.run('pc.gone = true pc2, o2 = piece(-5, 9000) pass()')
    assert game.eval('o2.at.X') == 1000
    assert any("flyttas tillbaka" in l for l in game.lua.globals().logs.values())


def test_close_by_held_or_streamed_it_stays(game):
    game.run(REST)
    game.run('pc, o = piece(-6, 1000) step() props.noteRestOf(pc)')
    game.run('pc.gone = true pc2, o2 = piece(-6, 1200) pass()')         # 2 m: the game's own place
    assert game.eval('o2.moved') is None
    game.run('pc2.gone = true pc3, o3 = piece(-6, 9000) props.grabbedOwnerAddr = function() return pc3.addr + 1 end pass()')
    assert game.eval('o3.moved') is None


def test_a_piece_removed_for_good_forgets_its_rest(game):
    game.run(REST)
    game.run('''RegisterHook = function() end
        RegisterEndPlayPreHook = function(fn) endPlay = fn end
        props.arm()
        pc, o = piece(-7, 1000) step() props.noteRestOf(pc)
        endPlay({ get = function() return o end }, { get = function() return 0 end })''')
    game.run('pc.gone = true pc2, o2 = piece(-7, 9000) pass()')
    assert game.eval('o2.moved') is None


def test_far_from_the_place_nothing_is_asked_for(game):
    game.run(REST)
    game.run('pc, o = piece(-9, 1000) step() props.noteRestOf(pc) pc.gone = true pawnAt = { X = 900000, Y = 0, Z = 0 }')
    game.run('props.restTick()')
    assert game.eval('props.missUnsure("-9")') is False


def test_without_a_rest_nothing_moves(game):
    game.run(REST)
    game.run('pc, o = piece(-8, 1000) step() pc.gone = true pc2, o2 = piece(-8, 9000) pass()')
    assert game.eval('o2.moved') is None
