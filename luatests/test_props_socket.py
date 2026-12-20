"""props.lua: a copy one of the game's snap sockets took in here is the game's.

2026-12-18, 23:23: a guest set a human pod into a Lazarus rack. The rack
fastens a pod its socket took and moves it for one second to its place, a
place relative to the rack. In the host's game the copy was taken in while
its poses still came; the rest message, in the same second, switched its
physics on, which takes a part off its parent, and the rack's move went on
with the same numbers as a place in the world: pod and seed ended at the
world's origin and were unloaded there. The host's rack stayed empty."""
from test_props_multi import _setup

RACK = '''
CLASSES["/Script/Voyage.VoyagePhysicalSnapSocketComponent"] = "snap"
sims, moves = {}, 0
rack = { IsValid = function() return true end, GetAddress = function() return 9000 end,
    GetFName = function() return { ToString = function() return "Rack" end } end }
hasSocket = true
function rack:GetComponentByClass(c)
    if hasSocket and c and c.name == "snap" then return { IsValid = function() return true end } end
end
rackRoot = { IsValid = function() return true end, GetOwner = function() return rack end,
    GetAddress = function() return 9001 end }
-- A pod's copy: what is done to it is counted. inRack: hangs on the rack.
function pod(id, inRack)
    local a, pc, root = crate(id)
    function root:GetAttachParent() if inRack then return rackRoot end end
    function root:SetSimulatePhysics(on) sims[#sims + 1] = on end
    function root:K2_SetWorldLocationAndRotation() moves = moves + 1 end
    function root:K2_SetWorldLocation() moves = moves + 1 end
    return a, pc, root
end
'''


def _rack(game):
    _setup(game, me=4, others=(1, 3))
    game.run(RACK)


def test_a_copy_in_a_snap_socket_is_left_alone_when_the_owner_rests(game):
    _rack(game)
    game.run('pod(-700, true) pose(-700, 1, false) sims, moves = {}, 0')
    game.run('word("rest", -700, 1)')
    assert game.eval('rem(-700)') is None                   # no longer streamed
    assert game.eval('#sims') == 0                          # physics not switched on
    assert game.eval('moves') == 0                          # and not placed


def test_a_loose_copy_gets_its_physics_when_the_owner_rests(game):
    _rack(game)
    game.run('pod(-701, false) pose(-701, 1, false) sims, moves = {}, 0')
    game.run('word("rest", -701, 1)')
    assert game.eval('sims[#sims]') is True


def test_a_copy_on_a_part_without_a_snap_socket_gets_its_physics(game):
    _rack(game)
    game.run('hasSocket = false pod(-702, true) pose(-702, 1, false) sims, moves = {}, 0')
    game.run('word("rest", -702, 1)')
    assert game.eval('sims[#sims]') is True


# With one other player in the session a let-go is taken over at once
# (test_props_multi).
def test_a_copy_in_a_snap_socket_is_left_alone_when_the_carrier_lets_go(game):
    _setup(game, me=2, others=(1,))
    game.run(RACK)
    game.run('pod(-703, true) pose(-703, 1, true) sims, moves = {}, 0')
    game.run('word("letgo", -703, 1, "0", "0", "0", "")')
    assert game.eval('rem(-703)') is None
    assert game.eval('#sims') == 0 and game.eval('moves') == 0


def test_a_loose_copy_gets_its_physics_when_the_carrier_lets_go(game):
    _setup(game, me=2, others=(1,))
    game.run(RACK)
    game.run('pod(-704, false) pose(-704, 1, true) sims, moves = {}, 0')
    game.run('word("letgo", -704, 1, "0", "0", "0", "")')
    assert game.eval('sims[#sims]') is True


# 2026-12-19, 01:18: a continuity token set on its pedestal. It hangs on
# nothing: its own snap socket is the plug in the pedestal's, it locks itself
# and lowers itself by a timeline. The rest message switched its physics on in
# the guests' games and it came up out of the pedestal again.
PLUG = '''
-- A token's copy: its own socket is the plug. plugged: it sits in the pedestal's.
function token(id, plugged, isPlug)
    local a, pc, root = pod(id, false)
    local sock = { IsValid = function() return true end, IsPlugged = function() return plugged end,
        IsPlugSocket = function() return isPlug ~= false end }
    local snap = { IsValid = function() return true end,
        Sockets = { ForEach = function(_, fn) fn(1, { get = function() return sock end }) end } }
    local was = a.GetComponentByClass
    function a:GetComponentByClass(c)
        if c and c.name == "snap" then return snap end
        return was and was(self, c)
    end
    return a, pc, root
end
'''


def _plug(game):
    _rack(game)
    game.run(PLUG)


def test_a_plug_in_a_snap_socket_is_left_alone_when_the_owner_rests(game):
    _plug(game)
    game.run('token(-710, true) pose(-710, 1, false) sims, moves = {}, 0')
    game.run('word("rest", -710, 1)')
    assert game.eval('rem(-710)') is None
    assert game.eval('#sims') == 0 and game.eval('moves') == 0


def test_a_plug_that_sits_in_nothing_gets_its_physics(game):
    _plug(game)
    game.run('token(-711, false) pose(-711, 1, false) sims, moves = {}, 0')
    game.run('word("rest", -711, 1)')
    assert game.eval('sims[#sims]') is True


def test_a_piece_that_holds_another_in_its_socket_gets_its_physics(game):
    """A pod with a seed in it: its socket is plugged, but it is the holder."""
    _plug(game)
    game.run('token(-712, true, false) pose(-712, 1, false) sims, moves = {}, 0')
    game.run('word("rest", -712, 1)')
    assert game.eval('sims[#sims]') is True


def test_a_plug_in_a_snap_socket_is_left_alone_when_the_carrier_lets_go(game):
    _setup(game, me=2, others=(1,))
    game.run(RACK + PLUG)
    game.run('token(-713, true) pose(-713, 1, true) sims, moves = {}, 0')
    game.run('word("letgo", -713, 1, "0", "0", "0", "")')
    assert game.eval('rem(-713)') is None
    assert game.eval('#sims') == 0 and game.eval('moves') == 0
