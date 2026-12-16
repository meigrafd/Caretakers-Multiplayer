"""boat.lua: a boat the host takes from an owner who went away with throttle
left gets its throttle levers put to 0 through the game's lever (SetValue),
so it stops for real and is saved stopped (stock-take 2026-12-14). Only the
levers on that boat; levers already at 0 are left."""
from test_boat_menu_pin import SETUP

ZERO = SETUP + '''
function upval(fn, name)
    local i = 1
    while true do
        local n, v = debug.getupvalue(fn, i)
        if not n then return nil end
        if n == name then return v end
        i = i + 1
    end
end
own = upval(boat.peerLeft, "own")
local function actor(addr, cls, parent)
    local a = { addr = addr, parent = parent }
    function a:IsValid() return true end
    function a:GetAddress() return self.addr end
    function a:GetAttachParentActor() return self.parent end
    function a:GetClass() return { GetFName = function() return { ToString = function() return cls end } end } end
    return a
end
BOAT = actor(1, "BP_Barge_C", nil)
OTHER = actor(2, "BP_Barge_C", nil)
local function lever(module, value)
    local sw = { Value = value }
    function sw:IsValid() return true end
    function sw:GetParentActor() return module end
    function sw:SetValue(v) self.Value = v end
    return sw
end
deck = actor(10, "BP_Deck_C", BOAT)
L1 = lever(actor(11, "BP_Throttle_C", deck), 0.8)
L2 = lever(actor(12, "BP_Throttle_C", OTHER), 0.5)
L3 = lever(actor(13, "BP_Steering_C", BOAT), 0.3)
L4 = lever(actor(14, "BP_Throttle_C", BOAT), 0)
FindObjects = function() return { L1, L2, L3, L4 } end
'''


def test_only_this_boats_throttle_goes_to_zero(game):
    game.run(ZERO)
    assert game.eval('own.zeroThrottle(BOAT)') == 1
    assert game.eval('L1.Value') == 0
    assert game.eval('L2.Value') == 0.5      # another boat
    assert game.eval('L3.Value') == 0.3      # the wheel
    assert game.eval('L4.Value') == 0
