"""A cable end on a creature is named by the host's key in every game: a
guest's copy is a summoned actor with a save id of its own, and a mooring line
a guest tied to a dead shark went out on that id; no other game had the
socket and the line was removed there (user 2026-12-17, 22:16:53)."""
from test_power_p17 import SETUP

COPY = '''
shark = obj("/Game/W.W:PersistentLevel.BP_NPC_Shark_C-1", {})
function shark:GetAddress() return 77 end
function shark:GetComponentByClass()
    return { IsValid = function() return true end, PersistentUniqueId = 553157013259322763 }
end
package.loaded.npc = {
    hostKeyOf = function(a) if a:GetAddress() == 77 then return "id-9223372029864490703" end end,
    shownFor = function(k) if k == "id-9223372029864490703" then return shark end end,
}
'''


def test_a_creature_copy_is_named_by_the_hosts_key(game):
    game.run(SETUP + COPY)
    assert game.eval('power.keyOf(shark)') == "i-9223372029864490703"


def test_the_hosts_key_finds_the_copy_shown_here(game):
    game.run(SETUP + COPY)
    assert game.eval('power.resolveKey("i-9223372029864490703") == shark') is True


def test_without_a_copy_the_save_id_is_the_key(game):
    game.run(SETUP + COPY)
    game.run('package.loaded.npc.hostKeyOf = function() return nil end')
    assert game.eval('power.keyOf(shark)') == "i553157013259322763"
