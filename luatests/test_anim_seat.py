"""anim.applyPawn's seat pose (user 2026-12-14): taken from the vehicle the
puppet sits in (its PossessedVehicleAnimationBlueprint linked as a layer, the
puppet pointing at the vehicle), so a vehicle added later needs no update; the
seated idle only for a vehicle without a class of its own."""
from test_peers_frame import _setup

SEAT = '''
function vehicle(addr, abp)
    local v = { PossessedVehicleAnimationBlueprint = abp }
    function v:IsValid() return true end
    function v:GetAddress() return addr end
    function v:GetClass() return { GetFName = function() return { ToString = function() return "BP_Gyro_C" end } end } end
    return v
end
function layer(name)
    local c = { name = name }
    function c:IsValid() return true end
    function c:GetFName() return { ToString = function() return name end } end
    return c
end
linked, unlinked, slotPlays = {}, {}, 0
function frame(seated, veh)
    clock = clock + 1 / 60
    anim.applyPawn(st, a, nil, 0, seated, nil, a.Mesh, veh)
end
'''


def _start(game):
    _setup(game)
    game.run(SEAT)
    game.run('a = makeChar(2) st = anim.newState()')
    game.run('''
        a.Mesh.LinkAnimClassLayers = function(_, c) linked[#linked + 1] = c end
        a.Mesh.UnlinkAnimClassLayers = function(_, c) unlinked[#unlinked + 1] = c end
        local ai = a.Mesh:GetAnimInstance()
        ai.PlaySlotAnimationAsDynamicMontage = function() slotPlays = slotPlays + 1 end
        ai.StopSlotAnimation = function() end
    ''')


def test_the_vehicles_own_seat_is_linked_once(game):
    _start(game)
    game.run('gyroLayer = layer("ABP_Gyro_Seat_C") gyro = vehicle(7, gyroLayer)')
    for _ in range(5):
        game.run('frame(true, gyro)')
    assert game.eval('#linked') == 1 and game.eval('linked[1] == gyroLayer')
    assert game.eval('a.PossessedVehicle == gyro')
    assert game.eval('slotPlays') == 0                    # no jet ski idle over it


def test_getting_out_unlinks_it(game):
    _start(game)
    game.run('gyroLayer = layer("L") gyro = vehicle(7, gyroLayer) frame(true, gyro) frame(false, nil)')
    assert game.eval('#unlinked') == 1 and game.eval('unlinked[1] == gyroLayer')
    assert game.eval('a.PossessedVehicle') is None


def test_another_vehicle_gets_its_own_seat(game):
    _start(game)
    game.run('l1, l2 = layer("A"), layer("B") frame(true, vehicle(7, l1)) frame(true, vehicle(8, l2))')
    assert game.eval('#linked') == 2 and game.eval('linked[2] == l2')
    assert game.eval('#unlinked') == 1 and game.eval('unlinked[1] == l1')


def test_a_vehicle_without_a_class_gets_the_seated_idle(game):
    _start(game)
    game.run('frame(true, vehicle(9, nil))')
    assert game.eval('#linked') == 0
    assert game.eval('slotPlays') == 1


WIND = '''
objs = StaticFindObject
StaticFindObject = function(p) if p:find("AudioComponent") then return { IsValid = function() return true end } end return objs(p) end
function soundComp(name)
    local c = { VolumeMultiplier = 0.8, Sound = { IsValid = function() return true end,
        GetFName = function() return { ToString = function() return name end } end } }
    function c:IsValid() return true end
    function c:SetVolumeMultiplier(v) self.VolumeMultiplier = v end
    return c
end
wind, steps = soundComp("MTS_Pla_Fol_Falling_WindLoop"), soundComp("MTS_Pla_Fol_Footsteps")
comps, asked = { steps, wind }, 0
function a:GetAddress() return 55 end
function a:K2_GetComponentsByClass() asked = asked + 1 return comps end
function ride(seated, n)
    for _ = 1, n or 1 do
        clock = clock + 1 / 60
        anim.applyPawn(st, a, { fwd = 1500, right = 0, up = 0 }, 0, seated, nil, a.Mesh, nil)
    end
end
'''


def test_no_wind_of_a_fall_from_another_player(game):
    """On foot too (user 2026-12-19: one jumps off a height, all hear the wind);
    until then it was only silent in a vehicle and loud again after."""
    _start(game)
    game.run(WIND)
    game.run('ride(false, 1)')
    assert game.eval('wind.VolumeMultiplier') == 0 and game.eval('steps.VolumeMultiplier') == 0.8
    game.run('ride(false, 5)')
    assert game.eval('a.CharacterMovement.Velocity.X') == 1500
    game.run('ride(true, 5)')
    assert game.eval('a.CharacterMovement.Velocity.X') == 0
    game.run('ride(false, 5)')
    assert game.eval('a.CharacterMovement.Velocity.X') == 1500
    assert game.eval('wind.VolumeMultiplier') == 0
    assert game.eval('asked') == 1                       # found: not looked for again


def test_a_wind_made_later_is_found(game):
    _start(game)
    game.run(WIND)
    game.run('comps = {} ride(true, 60)')
    assert game.eval('asked') == 1
    game.run('comps = { wind } ride(true, 70)')
    assert game.eval('wind.VolumeMultiplier') == 0
