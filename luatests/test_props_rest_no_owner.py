"""props.lua's IX.backToRest: the index pass can find a persistent component
whose actor is gone (the game unloaded the piece; the component lives on until
the game collects it). Calls on the null actor threw "rest error ... nullptr"
(eight times in the guests' logs), and the component then counted as seen. It
is left for the next pass instead, without an error."""
from test_props_rest_back import REST


def test_a_component_without_its_actor_is_no_error_and_is_looked_at_again(game):
    game.run(REST)
    game.run('pc, o = piece(-5, 1000) step() props.noteRestOf(pc)')
    # Found again at a new address, but its actor is a null object so far.
    game.run('''
        pc.gone = true
        pc2, o2 = piece(-5, 9000)
        pc2.owner = { IsValid = function() return false end,
            K2_GetActorLocation = function() error("UObject instance is nullptr") end,
            GetAddress = function() error("UObject instance is nullptr") end }
        pass()
    ''')
    logs = list(game.lua.globals().logs.values())
    assert not any("rest error" in l for l in logs)
    assert game.eval('o2.moved') is None
    # With its actor it is put back by the next pass: it did not count as seen.
    game.run('pc2.owner = o2 pass()')
    assert game.eval('o2.at.X') == 1000
