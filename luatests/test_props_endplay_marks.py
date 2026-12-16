"""props.lua's end of play: the marks kept by an actor's address (IX.touched:
held by this player; IX.quiet: removed here for another player's gone by
place) are cleared for every end of play, as the component's entries are. They
were cleared only by a destroy that got far enough: a held piece the game
unloaded left "held" behind for the next loose piece at that address, whose
removal by the game then went out by item and place; a "quiet" left behind
swallowed one real removal."""
from conftest import table
from test_loose_match import PROPS

IRON_GONE = "gone|0|BP_DynamicMeshActor_C|120|0|0|/Game/Items/DA_Iron.DA_Iron"

# A new piece at the addresses of an old one, as the game reuses them.
REUSE = PROPS + '''
function reuse(old, id, x)
    local a, pc = iron(id, x)
    local oldPc = old:GetComponentByClass()
    local aAddr, pcAddr = old:GetAddress(), oldPc:GetAddress()
    function a:GetAddress() return aAddr end
    function pc:GetAddress() return pcAddr end
    return a, pc
end
'''


def test_a_held_piece_destroyed_still_goes_out_by_item_and_place(game):
    game.run(REUSE)
    game.run('a, pc = iron(0, 120) props.touch(a) ends(pc, 0)')
    assert table(game.eval('gones()')) == [IRON_GONE]


def test_an_unloaded_held_piece_leaves_no_mark_for_the_next_at_its_address(game):
    game.run(REUSE)
    # Held, put down, and unloaded by the game as the player walks away
    # (EEndPlayReason 3, RemovedFromWorld).
    game.run('a, pc = iron(0, 120) props.touch(a) ends(pc, 3)')
    assert table(game.eval('gones()')) == []
    # Loose loot at the freed address, never held, removed by the game itself.
    game.run('b, pcb = reuse(a, 0, 120) ends(pcb, 0)')
    assert table(game.eval('gones()')) == []


def test_a_held_piece_removed_while_muted_leaves_no_mark(game):
    game.run(REUSE)
    game.run('T = 1000 os.time = function() return T end')
    game.run('a, pc = iron(0, 120) props.touch(a) props.muteGone(5) ends(pc, 0)')
    assert table(game.eval('gones()')) == []
    game.run('T = 2000 b, pcb = reuse(a, 0, 120) ends(pcb, 0)')
    assert table(game.eval('gones()')) == []


def test_a_quiet_mark_does_not_swallow_the_next_removal_at_its_address(game):
    game.run(REUSE)
    game.run('T = 1000 os.time = function() return T end')
    # Removed here for another player's gone by place, while this game's
    # removals are muted: the end of play returned before the mark was taken.
    game.run('NEAR = iron(0, 130) props.muteGone(5)')
    game.run('props.handle({ "gone", "1", "0", "BP_DynamicMeshActor_C", "120", "0", "0", "/Game/Items/DA_Iron.DA_Iron", from = 2 })')
    assert game.eval('NEAR.destroyed') is True
    assert table(game.eval('gones()')) == []
    # Later a piece at that address, held by this player and then recycled.
    game.run('T = 2000 b, pcb = reuse(NEAR, 0, 120) props.touch(b) ends(pcb, 0)')
    assert table(game.eval('gones()')) == [IRON_GONE]
