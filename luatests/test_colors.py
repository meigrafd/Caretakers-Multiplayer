"""colors.lua: the host gives every player a colour and keeps who had which,
so a player who comes back has the old colour (user 2026-12-16)."""

SETUP = 'store = require("store") store.init("main", nil) colors = require("colors")'


def test_assign_gives_each_player_a_colour(game):
    game.run(SETUP)
    game.run('''
        players = { [1] = { name = "H" },
                    [2] = { link = "76561190000000001" },
                    [3] = { link = "76561190000000002" } }
        colors.assign(players)
    ''')
    colours = [game.eval(f"players[{i}].colour") for i in (1, 2, 3)]
    assert len(set(colours)) == 3
    # Remembered by the host's slot and by the Steam ids.
    assert set(game.state()["playerColors"]) == {"host", "76561190000000001", "76561190000000002"}


def test_a_returning_player_gets_the_old_colour(game):
    game.run(SETUP)
    game.run('''
        players = { [1] = { name = "H" }, [2] = { link = "76561190000000001" } }
        colors.assign(players)
    ''')
    old = game.eval("players[2].colour")
    # They leave; in the meantime another player joins.
    game.run('''
        players[2] = nil
        colors.assign(players)
        players[2] = { link = "76561190000000002" }
        colors.assign(players)
    ''')
    assert game.eval("players[2].colour") != old
    # Back again, in another slot with the same link: the old colour.
    game.run('''
        players[2] = nil
        players[3] = { link = "76561190000000001" }
        colors.assign(players)
    ''')
    assert game.eval("players[3].colour") == old


def test_a_lan_player_waits_for_a_name(game):
    game.run(SETUP)
    game.run('''
        players = { [1] = { name = "H" }, [2] = { link = "lan:1.2.3.4:5" } }
        colors.assign(players)
    ''')
    assert game.eval("players[2].colour") is None      # no name yet, no colour
    # A name: the colour comes, remembered by the name.
    game.run('''
        players[2].name = "Bo"
        colors.assign(players)
    ''')
    bo = game.eval("players[2].colour")
    assert bo is not None and game.state()["playerColors"]["name:Bo"] == bo
    # The name changes: the colour stays, the new name is remembered too.
    game.run('''
        players[2].name = "Bob"
        colors.assign(players)
    ''')
    assert game.eval("players[2].colour") == bo
    pc = game.state()["playerColors"]
    assert pc["name:Bo"] == bo and pc["name:Bob"] == bo


def test_a_taken_remembered_colour_is_given_to_no_one_and_stays(game):
    game.run(SETUP)
    # Two LAN players with the same name: the first remembers the colour, the
    # second meets it taken and gets another; the memory keeps the first's.
    game.run('''
        players = { [1] = { name = "H" },
                    [2] = { link = "lan:1.2.3.4:5", name = "Bo" },
                    [3] = { link = "lan:1.2.3.5:6", name = "Bo" } }
        colors.assign(players)
    ''')
    first, second = game.eval("players[2].colour"), game.eval("players[3].colour")
    assert first != second
    assert game.state()["playerColors"]["name:Bo"] == first


def test_eight_players_get_eight_different_colours(game):
    game.run(SETUP)
    game.run('''
        players = {}
        for i = 1, 8 do players[i] = { link = "7656119000000000" .. i } end
        colors.assign(players)
    ''')
    colours = [game.eval(f"players[{i}].colour") for i in range(1, 9)]
    assert len(set(colours)) == 8


def test_of_and_valid(game):
    game.run(SETUP)
    # A slot without a player yet falls back to its own number.
    assert game.eval("colors.of(3, nil)") == 3
    assert game.eval("colors.of(2, { colour = 7 })") == 7
    assert game.eval("colors.valid('9')") is None
    assert game.eval("colors.valid('3')") == 3

def test_a_free_colour_can_be_chosen_and_is_remembered(game):
    game.run(SETUP)
    game.run('''
        players = { [1] = { name = "H" }, [2] = { link = "76561190000000001" } }
        colors.assign(players)
        ok = colors.choose(players, 2, 6)
    ''')
    assert game.eval("ok") is True and game.eval("players[2].colour") == 6
    assert game.state()["playerColors"]["76561190000000001"] == 6


def test_a_colour_another_player_has_is_refused(game):
    game.run(SETUP)
    game.run('''
        players = { [1] = { name = "H" }, [2] = { link = "76561190000000001" } }
        colors.assign(players)
        mine = players[2].colour
        ok, by = colors.choose(players, 2, players[1].colour)
        bad = colors.choose(players, 2, 9)
    ''')
    assert game.eval("ok") is False and game.eval("by") == 1 and game.eval("bad") is False
    assert game.eval("players[2].colour") == game.eval("mine")
