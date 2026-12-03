"""P26: repair.lua's module scan over several turns with names kept per
address, and lamp.lua finding the own headlight among the pawn's attached
actors instead of every spot light in the world."""

REPAIR = '''
clock = 100
logs, sent = {}, {}
walks, names = 0, 0
mods = {}
FindObjects = function(_, cls) if cls == "VoyageModuleComponent" then walks = walks + 1 return mods end return {} end
StaticFindObject = function(path) return nil end
local addr = 0
function addModule(x, dur, template)
    addr = addr + 16
    local owner = { x = x }
    function owner:IsValid() return true end
    function owner:K2_GetActorLocation() return { X = self.x, Y = 0, Z = 0 } end
    local c = { addr = addr, dur = dur, owner = owner,
        path = template and "/Game/X.Default__BP_Solar_C" or ("/Game/L.L:PersistentLevel.Solar_" .. addr .. ".Module") }
    function c:IsValid() return true end
    function c:GetAddress() return self.addr end
    function c:GetFullName() names = names + 1 return "VoyageModuleComponent " .. self.path end
    function c:GetOwner() return self.owner end
    function c:GetDurability() return self.dur end
    mods[#mods + 1] = c
    return c
end
pawn = { IsValid = function() return true end, K2_GetActorLocation = function() return { X = 0, Y = 0, Z = 0 } end }
repair = require("repair")
repair.init({ send = function(...) sent[#sent + 1] = { ... } end }, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end,
    function() return { Pawn = pawn } end, function() return clock end, { wire = function(s) return s end }, {})
'''


def test_repair_scan_spreads_over_turns_and_keeps_names(game):
    game.run(REPAIR)
    game.run('''
        for i = 1, 37 do addModule(i * 100, 50) end      -- 20 of them within 20 m
        addModule(0, 50, true)                         -- a template next to the player
    ''')
    game.run('repair.tick()')
    assert game.eval('walks') == 1
    first = game.eval('names')
    assert 0 < first < 38                              # only part of the list this turn
    for _ in range(4):
        game.run('clock = clock + 0.05 repair.tick()')
    assert game.eval('names') == 38
    # The next pass (5 s later) reads no name again.
    game.run('clock = clock + 5')
    for _ in range(5):
        game.run('clock = clock + 0.05 repair.tick()')
    assert game.eval('walks') == 2
    assert game.eval('names') == 38


def test_repair_pass_finishes_after_half_a_second(game):
    game.run(REPAIR)
    game.run('for i = 1, 40 do addModule(i * 10, 50) end repair.tick()')
    game.run('clock = clock + 0.6 repair.tick()')       # turns were skipped: the rest goes now
    assert game.eval('names') == 40
    game.run('clock = clock + 0.05 repair.tick()')
    assert game.eval('walks') == 1


LAMP = '''
clock = 100
sent = {}
spotWalks = 0
FindObjects = function(_, cls) if cls == "SpotLightComponent" then spotWalks = spotWalks + 1 end return {} end
StaticFindObject = function(path) return objects[path] end
objects = {}
local function name(s) return { ToString = function() return s end } end
pawn = { addr = 1 }
function pawn:IsValid() return true end
function pawn:GetAddress() return self.addr end
function actor(cls, spots)
    local a = { cls = cls, spots = spots or {} }
    function a:IsValid() return true end
    function a:GetClass() return { GetFName = function() return name(self.cls) end } end
    function a:GetAttachParentActor() return pawn end
    function a:K2_GetComponentsByClass() return self.spots end
    return a
end
function spot(path)
    local s = { path = path, Intensity = 5000 }
    function s:IsValid() return true end
    function s:GetFullName() return "SpotLightComponent " .. self.path end
    function s:IsVisible() return true end
    function s:GetOwner() return self.owner end
    objects[path] = s
    return s
end
function pawn:GetAttachedActors(out) for i, a in ipairs(attached) do out[i] = a end end
lamp = require("lamp")
lamp.init({ send = function(kind, ...) sent[#sent + 1] = table.concat({ kind, ... }, "|") end }, function() end,
    function() return { Pawn = pawn } end, function() return clock end, function() end, nil)
'''


def test_lamp_found_among_attached_actors(game):
    game.run(LAMP)
    game.run('''
        s1 = spot("/Game/L.L:PersistentLevel.Headlight_C_1.Spot")
        head = actor("BP_Headlight_C", { s1 })
        s1.owner = head
        attached = { actor("BP_Backpack_C"), head, actor("BP_Weapon_C") }
        lamp.tick()
    ''')
    assert game.eval('spotWalks') == 0
    assert game.eval('sent[1]').startswith("lamp|1")


def test_no_headlight_no_lamp_and_no_world_walk(game):
    game.run(LAMP)
    game.run('attached = { actor("BP_Backpack_C") } for i = 1, 20 do clock = clock + 0.25 lamp.tick() end')
    assert game.eval('spotWalks') == 0
    assert game.eval('#sent') == 1 and game.eval('sent[1]') == "lamp|0"
