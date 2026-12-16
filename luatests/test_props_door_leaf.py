"""props.lua and cdoors.lua: a container's door leaf in the hand is no prop. It
went out as a pose of the whole container, which stands still (host log
2026-12-15), and the door stayed shut for the others."""
from test_props_gone_race import SETUP

HAND = SETUP + '''
heldLeaf, leaves = "unset", {}
package.loaded.cdoors = { isLeaf = function(c) return leaves[c] == true end, hold = function(c) heldLeaf = c end }
box, _, root = piece(77, 1)
COMPS = {}
function poses() local n = 0 for _, l in ipairs(sent) do if l:find("77", 1, true) then n = n + 1 end end return n end
'''


def test_a_leaf_in_the_hand_is_handed_to_the_doors(game):
    game.run(HAND)
    game.run('leaves[root] = true holding = root for i = 1, 20 do tick() end')
    assert game.eval('heldLeaf == root') is True and game.eval('poses()') == 0
    game.run('holding = nil tick()')
    assert game.eval('heldLeaf') is None


def test_anything_else_in_the_hand_is_a_prop_as_before(game):
    game.run(HAND)
    game.run('holding = root for i = 1, 20 do tick() end')
    assert game.eval('heldLeaf') is None
    assert game.eval('props.grabbedOwnerAddr()') == 3000 - 77
