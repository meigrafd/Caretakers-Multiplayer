"""peerpower.lua: the cables at the players' bodies come from power.lua's
body-cable index (P8) and are checked live before use; no walk over every
cable of the world."""

SETUP = '''
clock = 100
objects = {}
walks = 0
FindObjects = function() walks = walks + 1 return {} end
StaticFindObject = function(path) return objects[path] end
local addr = 0
function obj(path)
    local o = { path = path }
    addr = addr + 16
    o.addr = addr
    function o:IsValid() return not self.gone end
    function o:GetAddress() return self.addr end
    function o:GetFullName() return "Class " .. self.path end
    objects[path] = o
    return o
end
function sock(owner)
    local s = obj(owner.path .. ".Socket")
    function s:GetOwner() return owner end
    return s
end
function cable(path, a, b)
    local c = obj(path)
    c.ConnectorMeshA, c.ConnectorMeshB = "A", "B"
    c.ends = { A = a, B = b }
    function c:GetSocket(conn) return self.ends[conn] end
    return c
end
pawn = obj("/Game/L.L:PersistentLevel.Me")
bat2 = obj("/Game/L.L:PersistentLevel.Bat_2")
bat3 = obj("/Game/L.L:PersistentLevel.Bat_3")
tank = obj("/Game/L.L:PersistentLevel.Tank")
index, indexAt = {}, 100
pp = require("peerpower")
pp.init({ send = function() end, sendTo = function() end }, function() end,
    function() return { Pawn = pawn } end, function() return clock end, nil, nil, nil, nil)
pp.setCableIndex(function() return index, indexAt end)
JAG, DU2, DU3 = "@jag#ElectricSocket", "@du2#VoyageModuleSocketView", "@du3#VoyageModuleSocketView"
'''


def test_my_cable_both_ways_and_a_second_cable(game):
    game.run(SETUP)
    game.run('''
        c = cable("/C/body", sock(pawn), sock(bat2))
        index["/C/body"] = { a = JAG, b = DU2 }
        body = {}
    ''')
    c, body_is_a = game.eval('pp.myCable(2, body, bat2)')
    assert c is not None and body_is_a is True
    game.run('c.ends = { A = sock(bat2), B = sock(pawn) } index["/C/body"] = { a = DU2, b = JAG }')
    c, body_is_a = game.eval('pp.myCable(2, body, bat2)')
    assert c is not None and body_is_a is False
    # A second cable at that battery: not balanced (as before).
    game.run('cable("/C/other", sock(bat2), sock(tank)) index["/C/other"] = { a = DU2, b = "i5#Socket" }')
    assert game.eval('pp.myCable(2, body, bat2)') is None
    assert game.lua.globals().walks == 0


def test_unplugged_cable_still_in_the_index_is_not_taken(game):
    game.run(SETUP)
    game.run('''
        c = cable("/C/body", sock(pawn), sock(bat2))
        index["/C/body"] = { a = JAG, b = DU2 }
        c.ends.A = nil
    ''')
    assert game.eval('pp.myCable(2, {}, bat2)') is None


def test_stale_index_keeps_only_the_known_cable(game):
    game.run(SETUP)
    game.run('''
        c = cable("/C/body", sock(pawn), sock(bat2))
        indexAt = 90
        clock = 100
    ''')
    assert game.eval('pp.myCable(2, {}, bat2)') is None
    c, _ = game.eval('pp.myCable(2, { cablePath = "/C/body" }, bat2)')
    assert c is not None


def test_cable_between_two_others_in_either_order(game):
    game.run(SETUP)
    game.run('''
        c = cable("/C/23", sock(bat2), sock(bat3))
        index["/C/23"] = { a = DU2, b = DU3 }
    ''')
    c, first_is_a = game.eval('pp.cableBetween(2, 3, bat2, bat3)')
    assert c is not None and first_is_a is True
    c, first_is_a = game.eval('pp.cableBetween(3, 2, bat3, bat2)')
    assert c is not None and first_is_a is False


def test_ext_cable_from_a_module_not_a_loose_end(game):
    game.run(SETUP)
    game.run('''
        c = cable("/C/ext", sock(tank), sock(bat2))
        index["/C/ext"] = { a = "i5#Socket_Female", b = DU2 }
        loose = cable("/C/loose", sock(bat3), sock(bat3))
        index["/C/loose"] = { a = DU3, b = "-" }
    ''')
    c, bat_is_a = game.eval('pp.extCable(2, {}, bat2)')
    assert c is not None and bat_is_a is False
    assert game.eval('pp.extCable(3, {}, bat3)') is None


def test_ext_cable_from_another_players_battery(game):
    # With 3+ players: the copy of a cable between two others (DU2 charging
    # from DU3) must show flow at either battery.
    game.run(SETUP)
    game.run('''
        c = cable("/C/23", sock(bat2), sock(bat3))
        index["/C/23"] = { a = DU2, b = DU3 }
    ''')
    c, bat_is_a = game.eval('pp.extCable(2, {}, bat2)')
    assert c is not None and bat_is_a is True
    c, bat_is_a = game.eval('pp.extCable(3, {}, bat3)')
    assert c is not None and bat_is_a is False
    # Never the own pawn's cable as an external one.
    game.run('''
        index = {}
        cable("/C/body", sock(pawn), sock(bat2))
        index["/C/body"] = { a = JAG, b = DU2 }
    ''')
    assert game.eval('pp.extCable(2, {}, bat2)') is None
