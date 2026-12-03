"""swarms.lua (P17): players close together share one sphere, and every
area's particles get their share of the position reads."""


def _swarms(game):
    game.run('swarms = require("swarms")')
    return game.lua.globals()


def test_close_players_share_one_larger_sphere(game):
    _swarms(game)
    n, r1, r2 = game.eval('''(function()
        local a = swarms.areas({ { X = 0, Y = 0, Z = 0 }, { X = 1500, Y = 0, Z = 0 }, { X = 50000, Y = 0, Z = 0 } }, 8000)
        return #a, a[1].r, a[2].r
    end)()''')
    assert n == 2 and r1 == 9500 and r2 == 8000


def test_every_area_is_read_within_two_scans(game):
    _swarms(game)
    ok = game.eval('''(function()
        -- One crowded area (300 particles) and one small (20): with one global turn
        -- the small one waited as long as the large.
        local areas = { { v = { X = 0, Y = 0, Z = 0 } }, { v = { X = 90000, Y = 0, Z = 0 } } }
        local big, small = {}, {}
        for k = 1, 300 do big[#big + 1] = k end
        for k = 1001, 1020 do small[#small + 1] = k end
        local seen = {}
        for scan = 1, 6 do
            for _, k in ipairs(swarms.posTurns(areas, { big, small }, 100, scan)) do seen[k] = seen[k] or scan end
        end
        for k = 1001, 1020 do if not seen[k] or seen[k] > 1 then return "small " .. k end end
        for k = 1, 300 do if not seen[k] or seen[k] > 6 then return "big " .. k end end
        -- Never more than the cap per scan.
        if #swarms.posTurns(areas, { big, small }, 100, 7) > 100 then return "cap" end
        return true
    end)()''')
    assert ok is True


class _GameVector:
    """A game vector as UE4SS hands it over: userdata whose unknown fields raise."""
    def __init__(self, x):
        self.X, self.Y, self.Z = x, 0.0, 0.0

    def __getattr__(self, name):
        raise AttributeError(name)


def test_guest_centres_as_game_vectors_are_asked_for(game):
    g = _swarms(game)
    v = _GameVector(5.0)
    asked = game.eval('''function(v)
        local asked = {}
        local h = {}
        function h:GetParticlesInSphere(c, r, out) asked[#asked + 1] = { c, r } out[1] = 7 end
        local set = swarms.keysAround(h, { v, { v = { X = 1 }, r = 300 } }, 8000)
        return asked[1] and asked[1][2], asked[2] and asked[2][2], set[7]
    end''')(v)
    assert tuple(asked) == (8000, 300, True)


def test_one_area_reads_like_before(game):
    _swarms(game)
    counts = game.eval('''(function()
        local areas = { { v = { X = 0, Y = 0, Z = 0 } } }
        local list = {}
        for k = 1, 150 do list[#list + 1] = k end
        local c = {}
        for scan = 1, 2 do c[scan] = #swarms.posTurns(areas, { list }, 100, scan) end
        return c
    end)()''')
    assert counts[1] == 100 and counts[2] == 100
