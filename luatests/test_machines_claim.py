"""machines.lua: a claim only the guest knows is said again by its repair (mclaim), and the host settles it."""
import pytest
from test_machines import _machines, _mown, _owner


def _lines(game, kind):
    return [l for l in game.out_lines() if "|%s|" % kind in "|" + l]


def test_host_takes_a_claim_said_again_for_a_machine_nobody_has(game):
    # The guest's fabq never came: its claim alone makes it the owner everywhere.
    m = _machines(game, 1, loaded=True)
    m.handle(game.eval('{ "mclaim", 1, "-301", from = 2 }'))
    assert _mown(game) == [("-301", 2)]
    assert _owner(game) == 2


def test_host_answers_a_claim_for_somebody_elses_machine_with_its_owner(game):
    # No new word to everyone: the asker alone hears who has it.
    m = _machines(game, 1, loaded=True)
    m.handle(game.eval('{ "recin", 1, "-301", from = 3 }'))
    m.handle(game.eval('{ "mclaim", 2, "-301", from = 2 }'))
    assert _mown(game) == [("-301", 3)]
    assert _owner(game) == 3
    to = _lines(game, "mown")
    assert len(to) == 1 and to[0].startswith("@2|mown|") and to[0].endswith("|-301|3")


def test_a_claim_said_again_is_the_hosts_to_answer_only(game):
    m = _machines(game, 2, loaded=True)
    m.handle(game.eval('{ "mclaim", 1, "-301", from = 3 }'))
    assert _mown(game) == [] and _owner(game) is None
    assert _lines(game, "mown") == []


def test_the_repair_says_a_claim_only_this_game_knows_to_the_host(game):
    m = _machines(game, 2, loaded=True)
    m.handle(game.eval('{ "recin", 1, "-301", from = 3 }'))       # a claim with a wire id in the ledger
    m.heal.extra("-301")
    said = _lines(game, "mclaim")
    assert len(said) == 1 and said[0].startswith("@1|mclaim|") and said[0].endswith("|-301")


def test_the_repair_leaves_a_claim_it_cannot_name(game):
    import lupa.lua54 as lupa
    m = _machines(game, 2, loaded=True)
    with pytest.raises(lupa.LuaError):
        m.heal.extra("/Game/P.Fab")
    assert _lines(game, "mclaim") == []
