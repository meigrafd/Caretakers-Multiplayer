"""A vehicle someone sits in stays when another game says it is gone: a
guest's copy of the gyrocopter went into the deck recycler as the guest got
in, its gone message removed the real one under the seated player here, and
this game crashed (user 2026-12-13). An empty vehicle and other pieces are
removed as before."""
from test_props_gone_race import SETUP

VEH = '''
vehCls = { IsValid = function() return true end }
local rawFind = StaticFindObject
StaticFindObject = function(path)
    if path == "/Script/Voyage.VoyageVehiclePawn" then return vehCls end
    return rawFind(path)
end
function vehicle(id, possessed)
    local a, pc = piece(id, 1)
    a.IsPossessed = possessed
    local rawIsA = a.IsA
    function a:IsA(c) if c == vehCls then return true end return rawIsA and rawIsA(self, c) or false end
    COMPS[#COMPS + 1] = pc
    return a, pc
end
'''


def _destroyed(game):
    return [game.eval("destroyed[%d]" % i) for i in range(1, game.eval("#destroyed") + 1)]


def test_an_occupied_vehicle_stays(game):
    game.run(SETUP + VEH)
    game.run("vehicle(-700, true) tick() goneFrom(-700, 2)")
    assert -700 not in _destroyed(game)


BOAT = '''
boatCls = { IsValid = function() return true end }
local vehFind = StaticFindObject
StaticFindObject = function(path) if path == "/Script/Voyage.VoyageBoatPawn" then return boatCls end return vehFind(path) end
function named(id, class, boat)
    local a, pc = piece(id, 1)
    function a:GetClass() return { GetFName = function() return { ToString = function() return class end } end } end
    function a:IsA(c) return c == boatCls and boat == true end
    COMPS[#COMPS + 1] = pc
end
'''


def test_a_boat_stays(game):
    game.run(SETUP + VEH + BOAT)
    game.run('named(-710, "BP_Boat_Barge_C", true) tick() goneFrom(-710, 2)')
    assert -710 not in _destroyed(game)


def test_what_is_built_for_a_boat_goes(game):
    """A boat stabilizer taken away stayed in every other game: its name has
    "Boat" in it too (build test over all items, 2026-12-19)."""
    game.run(SETUP + VEH + BOAT)
    game.run('named(-711, "BP_Module_Boat_Stabilizer_C") tick() goneFrom(-711, 2)')
    assert -711 in _destroyed(game)


def test_an_empty_vehicle_is_removed(game):
    game.run(SETUP + VEH)
    game.run("vehicle(-701, false) tick() goneFrom(-701, 2)")
    assert -701 in _destroyed(game)


def test_other_pieces_are_removed_as_before(game):
    game.run(SETUP + VEH)
    game.run("local a, pc = piece(-702, 1) COMPS[#COMPS + 1] = pc tick() goneFrom(-702, 2)")
    assert -702 in _destroyed(game)
