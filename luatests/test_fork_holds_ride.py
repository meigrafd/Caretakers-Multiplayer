"""Objects kept across frames by peers, ridden, vehicles and drops are held
through the DLL (native.heldFields): one the game freed meanwhile (a world
left, a cell streamed out) reads nil and is never touched."""
from test_native_hold import STUB


def test_a_world_left_does_not_touch_a_freed_copy(game):
    game.run(STUB)
    game.run('''
        package.loaded.ridden = nil
        ridden = require("ridden")
        kind = { tickOff = true, show = function() end }
        a = obj(500)
        function a:SetActorTickEnabled() touched = true end
        function a:IsValid() if not byAddr[500] then touched = true error("read a freed object") end return true end
        ridden.show(kind, "v1", a, { light = false }, 0, 10)
        touched = nil
        byAddr[500] = nil          -- freed: IsValid would raise
        ridden.reset()
    ''')
    assert game.eval('touched') is None


def test_a_live_copy_is_given_back(game):
    game.run(STUB)
    game.run('''
        package.loaded.ridden = nil
        ridden = require("ridden")
        kind = { tickOff = true, show = function() end }
        a = obj(500)
        function a:SetActorTickEnabled(on) tickOn = on end
        ridden.show(kind, "v1", a, { light = false }, 0, 10)
        ridden.reset()
    ''')
    assert game.eval('tickOn') is True


def test_a_freed_puppet_is_no_puppet(game):
    game.run(STUB)
    game.run('''
        package.preload.UEHelpers = function() return {} end
        package.loaded.peers = nil
        peers = require("peers")
        p = peers.ensure(2)
        p.puppet = obj(600)
        live = peers.puppet(2) ~= nil
        byAddr[600] = nil
    ''')
    assert game.eval('live') is True
    assert game.eval('peers.puppet(2)') is None
