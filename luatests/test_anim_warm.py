"""anim.lua: the other players' montages seen before are loaded ahead, one
per mod tick (2026-12-11: the first rifle shot of a guest cost the host 57 ms
for loading its montage)."""


def test_seen_montages_are_remembered_and_loaded_ahead_one_per_tick(game):
    game.run('''
        LOADED = {}
        StaticFindObject = function() return nil end
        LoadAsset = function(path)
            LOADED[#LOADED + 1] = path
            return { IsValid = function() return true end }
        end
        STORE = { puppetMontages = { "/Game/A.A", "/Game/B.B" } }
        package.loaded.store = { get = function(k) return STORE[k] end, set = function(k, v) STORE[k] = v end }
        anim = require("anim")
        anim.load()
    ''')
    assert game.eval("#LOADED") == 1
    game.run("anim.load() anim.load()")
    assert game.eval("#LOADED") == 2
    # A new one played by a puppet is remembered for the next session.
    game.run('''
        local st = {}
        anim.stateOf = function() return st end
        anim.handle({ "amon", "1", "/Game/C.C", "1.0", from = 2 })
    ''')
    assert game.eval("STORE.puppetMontages[3]") == "/Game/C.C"


def test_montages_loaded_ahead_come_in_the_background(game):
    """The montages are asked for in the background (assets.lua), one per
    tick: LoadAsset would hold the game until the asset is in."""
    game.run('''
        LOADED = 0
        StaticFindObject = function() return nil end
        LoadAsset = function(path)
            LOADED = LOADED + 1
            return { IsValid = function() return true end }
        end
        STORE = { puppetMontages = { "/Game/A.A", "/Game/B.B" } }
        package.loaded.store = { get = function(k) return STORE[k] end, set = function(k, v) STORE[k] = v end }
        anim = require("anim")
        WANTED = {}
        local assets = require("assets")
        assets.want = function(p) WANTED[#WANTED + 1] = p return nil end
        assets.pending = function(p) return true end
        assets.failed = function(p) return false end
        anim.load() anim.load() anim.load()
    ''')
    # One ahead per tick, taken from the end of the list: B.B first, then A.A,
    # and nothing left on the third tick.
    assert game.eval('table.concat(WANTED, ",")') == "/Game/B.B,/Game/A.A"
    assert game.eval('LOADED') == 0
