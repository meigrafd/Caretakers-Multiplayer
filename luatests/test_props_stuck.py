"""props.lua: the stuck-piece pass (ST) belongs to one world. A pass still
running when the world is left went on in the next world over the old
world's actors (audit #38); props.reset() ends it."""

SETUP = '''
clock = 100
logs = {}
FName = function(s) return s end
RotP = function(r) return r.Pitch end
FindObjects = function() return {} end
local boatActor = { K2_GetActorLocation = function() return { X = 0, Y = 0, Z = 0 } end }
package.loaded.boat = { list = function() return { boatActor } end, find = function() return nil end }
oldChecks, newChecks, finds = 0, 0, 0
local function actors(n, counter)
    local list = {}
    for i = 1, n do
        list[i] = {
            IsValid = function() _G[counter] = _G[counter] + 1 return true end,
            -- Far from the boat: the check ends at once.
            K2_GetActorLocation = function() return { X = 1e6, Y = 1e6, Z = 0 } end,
            GetAddress = function() return i end,
        }
    end
    return list
end
WORLD = actors(350, "oldChecks")
FindAllOf = function(cls)
    if cls == "BP_DynamicMeshActor_C" then finds = finds + 1 return WORLD end
    return {}
end
StaticFindObject = function() return nil end
local pawn = { IsValid = function() return true end, GetComponentByClass = function() return nil end,
    GetAddress = function() return 1 end }
props = require("props")
props.init({ send = function() end, sendSure = function() end }, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end,
    function() return { Pawn = pawn } end, function() return clock end)
function newWorld() WORLD = actors(350, "newChecks") end
'''


def _tick(game, n=1):
    for _ in range(n):
        game.run("clock = clock + 0.05 pcall(props.tick)")


def test_a_pass_of_the_world_left_does_not_go_on_in_the_next(game):
    game.run(SETUP)
    _tick(game, 2)                       # the pass starts, then checks its first slice
    assert game.eval("finds") == 1 and 0 < game.eval("oldChecks") < 350
    game.run("props.reset() newWorld()")
    old = game.eval("oldChecks")
    _tick(game, 8)
    assert game.eval("oldChecks") == old          # nothing of the old world is called
    assert game.eval("finds") == 2                # the new world is searched afresh
    assert game.eval("newChecks") > 0


def test_a_pass_runs_to_its_end_within_one_world(game):
    game.run(SETUP)
    _tick(game, 6)
    assert game.eval("oldChecks") == 350 and game.eval("finds") == 1
