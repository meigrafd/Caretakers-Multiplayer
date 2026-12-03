"""P19: things other players move are not placed again when nothing new
came. The drone's parts are placed only with a new dron line, and their
components are kept, not looked up by path every frame."""

DRONE = '''
clock = 100
finds, moves = 0, 0
comps = {}
local function obj(path) return { IsValid = function() return true end, path = path } end
StaticFindObject = function(path)
    finds = finds + 1
    if comps[path] then return comps[path] end
    return obj(path)
end
LoadAsset = StaticFindObject
local kml = {}
function kml:MakeTransform(l, r, s) return { l = l } end
function kml:TransformLocation(tr, l) return l end
function kml:TransformRotation(tr, r) return r end
comps["/Script/Engine.Default__KismetMathLibrary"] = setmetatable(kml, { __index = { IsValid = function() return true end } })
puppet = { GetAddress = function() return 77 end, IsValid = function() return true end }
made = 0
function puppet:AddComponentByClass()
    made = made + 1
    local c = { path = "/P.P:Part" .. made }
    function c:IsValid() return true end
    function c:GetFullName() return "StaticMeshComponent " .. self.path end
    for _, fn in ipairs({ "SetStaticMesh", "SetSkeletalMeshAsset", "SetCollisionEnabled", "SetAbsolute", "SetWorldScale3D" }) do
        c[fn] = function() end
    end
    function c:K2_SetWorldLocationAndRotation() moves = moves + 1 end
    comps[c.path] = c
    return c
end
player = { puppet = puppet }
drone = require("drone")
drone.peers = { find = function(id) return player end, puppet = function(id) return puppet end,
    onLeave = function() end }
drone.init({ send = function() end }, function() end, function() return {} end, function() return clock end)
function dron(x)
    drone.handle({ "dron", "1", tostring(x), "0", "0", "0", "0", "0", from = 2 })
end
drone.handle({ "dronm", "1", "S,/Game/M.M,0,0,0,0,0,0,1,1,1;S,/Game/N.N,0,0,10,0,0,0,1,1,1", from = 2 })
'''


def test_drone_parts_move_only_with_a_new_place(game):
    game.run(DRONE)
    game.run('dron(1) drone.frame()')
    assert game.eval('made') == 2 and game.eval('moves') == 2
    game.run('finds = 0')
    for i in range(10):
        game.run(f'clock = {100 + (i + 1) / 60} drone.frame()')
    # Ten frames with the same place: no move, no lookup.
    assert game.eval('moves') == 2 and game.eval('finds') == 0
    game.run('dron(2) drone.frame()')
    assert game.eval('moves') == 4
    # The parts are the kept components, not looked up by their paths.
    assert game.eval('finds') <= 1


def test_drone_new_puppet_builds_and_places_again(game):
    game.run(DRONE)
    game.run('dron(1) drone.frame()')
    game.run('''
        puppet = { GetAddress = function() return 78 end, IsValid = function() return true end,
                   AddComponentByClass = puppet.AddComponentByClass }
        player.puppet = puppet
        drone.peers.puppet = function() return puppet end
        drone.frame()
    ''')
    assert game.eval('made') == 4 and game.eval('moves') == 4
