"""boat.lua: which switches are the throttle and wheel levers was worked out
again five times a second (and on every tick with a lever value to apply).
The list is kept until the number of switches changes, a kept lever is gone,
or LEVERS_KEEP s have passed."""
from test_boat_menu_pin import SETUP

LEVERS = SETUP + '''
classified = 0
local function module(cls, name)
    local a = {}
    function a:IsValid() return true end
    function a:GetClass() classified = classified + 1 return { GetFName = function() return { ToString = function() return cls end } end } end
    function a:GetComponentByClass() return nil end
    function a:GetFullName() return cls .. " /Game/World." .. name end
    return a
end
function lever(cls, name, value)
    local sw = { Value = value, valid = true, parent = module(cls, name) }
    function sw:IsValid() return self.valid end
    function sw:GetParentActor() return self.parent end
    return sw
end
function StaticFindObject() return nil end
all = { lever("BP_Throttle_C", "T1", 0.5), lever("BP_LightSwitch_C", "L1", 1), lever("BP_Steering_C", "S1", 0.1) }
FindObjects = function() return all end
function find(name)
    local seen = {}
    local function walk(fn)
        if seen[fn] then return end
        seen[fn] = true
        local i = 1
        while true do
            local k, v = debug.getupvalue(fn, i)
            if not k then return end
            if k == name then return v end
            if type(v) == "function" then
                local a = walk(v)
                if a ~= nil then return a end
            end
            i = i + 1
        end
    end
    for _, fn in pairs(boat) do
        if type(fn) == "function" then
            local a = walk(fn)
            if a ~= nil then return a end
        end
    end
end
levers = find("controlLevers")
function keys()
    local out = {}
    for _, c in ipairs(levers()) do out[#out + 1] = c.key end
    table.sort(out)
    return table.concat(out, " ")
end
'''


def test_the_list_is_kept_between_calls(game):
    game.run(LEVERS)
    assert game.eval("keys()") == "p/Game/World.S1 p/Game/World.T1"
    game.run("classified = 0 for _ = 1, 10 do clock = clock + 0.2 keys() end")
    assert game.eval("classified") == 0


def test_a_lever_built_is_found_on_the_next_call(game):
    game.run(LEVERS)
    game.run("keys()")
    game.run("all[#all + 1] = lever('BP_Throttle_C', 'T2', 0)")
    assert game.eval("keys()") == "p/Game/World.S1 p/Game/World.T1 p/Game/World.T2"


def test_a_lever_that_is_gone_leaves_the_list(game):
    game.run(LEVERS)
    game.run("keys()")
    # Gone, and another switch built in the same moment: the number is the same.
    game.run("all[1].valid = false all[1] = lever('BP_LightSwitch_C', 'L2', 0)")
    assert game.eval("keys()") == "p/Game/World.S1"


def test_the_list_is_made_anew_after_a_while(game):
    game.run(LEVERS)
    game.run("keys()")
    # A light switch taken off and a wheel built between two calls: same number, all kept levers valid.
    game.run("all[2] = lever('BP_Steering_C', 'S2', 0)")
    assert game.eval("keys()") == "p/Game/World.S1 p/Game/World.T1"
    game.run("clock = clock + 5.1")
    assert game.eval("keys()") == "p/Game/World.S1 p/Game/World.S2 p/Game/World.T1"


def test_a_new_world_keeps_no_lever(game):
    game.run(LEVERS)
    game.run("keys() boat.reset() all = { lever('BP_Throttle_C', 'T9', 0), lever('BP_LightSwitch_C', 'L1', 1), lever('BP_Steering_C', 'S9', 0) }")
    assert game.eval("keys()") == "p/Game/World.S9 p/Game/World.T9"
