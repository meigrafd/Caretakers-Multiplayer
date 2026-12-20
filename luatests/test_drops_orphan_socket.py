"""drops.lua: a drop from another player whose rest message never came is put
down here after a while. 2026-12-19, 01:18:56: the host did so with a
continuity token that had locked itself on its pedestal meanwhile (no physics,
fastened to nothing, on purpose). What a snap socket of the game holds is the
game's (props.heldBySocket)."""
from test_drops_queue import SETUP

ROOT = '''
held = false
fakeProps.heldBySocket = function() return held and "Pedestal" or nil end
function root(phys, parent)
    local r = { IsValid = function() return true end, GetAddress = function() return 77 end }
    function r:IsSimulatingPhysics() return phys end
    function r:GetAttachParent() return parent end
    return r
end
'''


def test_a_frozen_unfastened_piece_is_put_down_but_not_one_in_a_snap_socket(game):
    game.run(SETUP + ROOT)
    assert game.eval('drops.orphanLoose(root(false, nil))') is True
    assert game.eval('drops.orphanLoose(root(true, nil))') is False
    assert game.eval('drops.orphanLoose(root(false, root(false, nil)))') is False
    game.run('held = true')
    assert game.eval('drops.orphanLoose(root(false, nil))') is False


def test_a_piece_a_player_still_carries_is_not_put_down(game):
    """Report 20261220-003813: a guest lifted a house plant of the level and
    carried it for 27 s. After 25 the host "put down" its copy (physics on)
    while it went on placing it at the guest's hand; the copy fell on the spot
    for 11 s and broke on the pedestal when the guest's came to rest there."""
    game.run(SETUP + ROOT)
    game.run('streamed = { ["g2-5"] = true } fakeProps.remoteOf = function(id) return streamed[id] == true end')
    assert game.eval('drops.orphanLoose(root(false, nil), "g2-5")') is False
    # Its stream over (rest or taken over), or another piece: as before.
    game.run('streamed["g2-5"] = nil')
    assert game.eval('drops.orphanLoose(root(false, nil), "g2-5")') is True
    game.run('streamed["g2-5"] = true')
    assert game.eval('drops.orphanLoose(root(false, nil), "g2-6")') is True
    assert game.eval('drops.orphanLoose(root(false, nil))') is True
