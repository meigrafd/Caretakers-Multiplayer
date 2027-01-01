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
    # Every name once, and again for the 19 non-templates within NEAR (their
    # path is read anew: the kept one may be a reused address's).
    assert game.eval('names') == 38 + 19
    # The next pass (5 s later) reads only the near ones' names again.
    game.run('clock = clock + 5')
    for _ in range(5):
        game.run('clock = clock + 0.05 repair.tick()')
    assert game.eval('walks') == 2
    assert game.eval('names') == 38 + 2 * 19


def test_repair_module_at_a_reused_address_is_watched(game):
    # A module streamed in at a freed address got the old one's kept path:
    # poll found nothing there and its repair was never sent.
    game.run(REPAIR)
    game.run('''
        objects = {}
        StaticFindObject = function(path) return objects[path] end
        repair.init({ send = function(...) sent[#sent + 1] = { ... } end }, function() end,
            function() return { Pawn = pawn } end, function() return clock end, { wire = function(s) return s end },
            { idOfActor = function() return "7" end })
        old = addModule(5000, 50)                      -- far away, at address 16
        for i = 1, 5 do clock = clock + 0.05 repair.tick() end
        -- Streamed out; a new module made at the same address, near the player.
        mods = {}
        new = addModule(100, 20)
        new.addr = old.addr
        new.path = "/Game/L.L:PersistentLevel.Solar_New.Module"
        objects[new.path] = new
        function new.owner:GetFName() return { ToString = function() return "Solar_New" end } end
        function new:GetMaxDurability() return 100 end
        clock = clock + 5
        for i = 1, 5 do clock = clock + 0.05 repair.tick() end
        new.dur = 80                                   -- repaired here
        clock = clock + 1
        repair.tick()
    ''')
    assert game.eval('#sent') == 1
    assert game.eval('sent[1][1]') == "rep" and game.eval('sent[1][3]') == "80.00"


def test_repair_pass_finishes_after_half_a_second(game):
    game.run(REPAIR)
    game.run('for i = 1, 40 do addModule(i * 10, 50) end repair.tick()')
    game.run('clock = clock + 0.6 repair.tick()')       # turns were skipped: the rest goes now
    assert game.eval('names') == 2 * 40                # all near: each path read anew too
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


def test_the_lit_headlight_among_several_dark_ones_is_followed(game):
    """2026-12-11 live: three headlights on the pawn, the first two dark for
    good, the third the one the player switched on; the dark first one was
    kept for ever and the lamp went out as "off" only."""
    game.run(LAMP)
    game.run('''
        local function head(n)
            local s = spot("/Game/L.L:PersistentLevel.Headlight_C_" .. n .. ".Spot")
            s.Intensity = 0
            local a = actor("BP_Equipment_Headlight_C", { s })
            s.owner = a
            return a, s
        end
        h1, d1 = head(1)
        h2, d2 = head(2)
        h3, real = head(3)
        attached = { h1, h2, h3 }
        lamp.tick()
        real.Intensity = 12000
        for i = 1, 8 do clock = clock + 0.25 lamp.tick() end
    ''')
    assert game.eval('sent[1]') == "lamp|0"
    assert game.eval('sent[2]').startswith("lamp|1")
    game.run('real.Intensity = 0 for i = 1, 8 do clock = clock + 0.25 lamp.tick() end')
    assert game.eval('sent[3]') == "lamp|0"


def test_the_nebula_head_light_counts_too(game):
    """2026-12-12: a guest wore the Nebula head light ("...Nebula_HeadLight_C",
    capital L) and never sent its lamp."""
    game.run(LAMP)
    game.run('''
        s1 = spot("/Game/L.L:PersistentLevel.Nebula_HeadLight_C_1.Spot")
        head = actor("BP_Equipment_Nebula_HeadLight_C", { s1 })
        s1.owner = head
        attached = { head }
        lamp.tick()
    ''')
    assert game.eval('sent[1]').startswith("lamp|1")


# Equipment worn on the pawn counts even when the class name says nothing
# about "headlight": the equipment class is given as an object the actors'
# IsA is checked against.
CLASSES = '''
function cls(name, parent)
    return { GetFName = function() return { ToString = function() return name end } end,
        GetSuperStruct = function() return parent end }
end
function classed(c, spots)
    local a = actor("?", spots)
    function a:GetClass() return c end
    return a
end
'''


def test_a_head_light_made_from_the_headlight_class_counts(game):
    # LightLancer and Eclipse: their own class names are not known; made from
    # the game's headlight class, they count.
    game.run(LAMP + CLASSES)
    game.run('''
        s1 = spot("/Game/L.L:PersistentLevel.Eclipse_C_1.Spot")
        head = classed(cls("BP_Equipment_Eclipse_C", cls("BP_Equipment_Headlight_C", cls("VoyageEquipmentActor"))), { s1 })
        s1.owner = head
        attached = { head }
        lamp.tick()
    ''')
    assert game.eval('sent[1]').startswith("lamp|1")


def test_the_water_jet_with_its_spot_light_is_no_lamp(game):
    # 2026-12-12 18:33: the water jet's spot light was sent as the lamp.
    game.run(LAMP + CLASSES)
    game.run('''
        s1 = spot("/Game/L.L:PersistentLevel.WaterJet_C_1.Spot")
        jet = classed(cls("BP_Equipment_WaterJet_C", cls("VoyageEquipmentActor", cls("Actor"))), { s1 })
        s1.owner = jet
        attached = { jet }
        lamp.tick()
    ''')
    assert game.eval('sent[1]') == "lamp|0"


def test_a_class_without_a_parent_ends_the_walk(game):
    game.run(LAMP + CLASSES)
    game.run('''
        s1 = spot("/Game/L.L:PersistentLevel.Thing_C_1.Spot")
        local c = { GetFName = function() return { ToString = function() return "BP_Thing_C" end } end }
        thing = classed(c, { s1 })
        s1.owner = thing
        attached = { thing }
        lamp.tick()
    ''')
    assert game.eval('sent[1]') == "lamp|0"


RECEIVER = '''
FName = FName or function(x) return x end
Rot = Rot or function(p, y, r) return { Pitch = p, Yaw = y, Roll = r } end
StaticFindObject = function(p) if p:find("SpotLightComponent") then return { IsValid = function() return true end } end return nil end
PUPPETS, MADE, DESTROYED = {}, {}, {}
function newPuppet(addr)
    local p = { addr = addr, mesh = { name = "mesh" .. addr } }
    function p:IsValid() return true end
    function p:GetAddress() return self.addr end
    function p:AddComponentByClass()
        local l = { on = nil, puppet = self }
        function l:IsValid() return not self.gone end
        function l:K2_AttachToComponent(c) self.parent = c end
        function l:K2_SetRelativeLocationAndRotation() end
        function l:SetVisibility(v) self.on = v end
        function l:GetOwner() return self.puppet end
        -- UE destroys a component only when given its owner.
        function l:K2_DestroyComponent(o) if o ~= self.puppet then return end self.gone = true DESTROYED[#DESTROYED + 1] = self end
        for _, f in ipairs({ "SetMobility", "SetIntensity", "SetOuterConeAngle", "SetInnerConeAngle",
            "SetAttenuationRadius", "SetLightColor" }) do l[f] = function() end end
        MADE[#MADE + 1] = l
        return l
    end
    return p
end
package.loaded.anim = { mesh = function(p) return p.mesh end }
package.loaded.lamp = nil
lamp = require("lamp")
lamp.peers = { puppet = function(id) return PUPPETS[id] end, onLeave = function(f) LEAVE = f end, onPuppet = function() end }
lamp.init({ send = function() end, sendTo = function() end }, function() end,
    function() return { Pawn = nil } end, function() return clock end, nil, nil)
PUPPETS[2] = newPuppet(200)
function say(on) lamp.handle({ "lamp", "0", on, "5000", "40", "20", "1000", "255", "255", "255", from = 2 }) lamp.tick() end
'''


def test_the_light_is_made_once_and_switched(game):
    game.run(LAMP + RECEIVER)
    game.run('say("1")')
    assert game.eval('#MADE') == 1 and game.eval('MADE[1].on') is True
    assert game.eval('MADE[1].parent == PUPPETS[2].mesh')
    game.run('say("0")')
    assert game.eval('#MADE') == 1 and game.eval('MADE[1].on') is False
    game.run('say("1")')
    assert game.eval('#MADE') == 1 and game.eval('MADE[1].on') is True


def test_a_new_puppet_gets_a_new_light(game):
    game.run(LAMP + RECEIVER)
    game.run('say("1") PUPPETS[2] = newPuppet(201) lamp.tick()')
    assert game.eval('#MADE') == 2
    assert game.eval('MADE[2].puppet == PUPPETS[2]') and game.eval('MADE[2].on') is True


def test_nothing_is_made_while_the_lamp_is_off(game):
    game.run(LAMP + RECEIVER)
    game.run('say("0") lamp.tick()')
    assert game.eval('#MADE') == 0


def test_a_player_who_leaves_takes_the_light_away(game):
    game.run(LAMP + RECEIVER)
    game.run('say("1") LEAVE(2)')
    assert game.eval('#DESTROYED') == 1 and game.eval('DESTROYED[1] == MADE[1]')


SHOWN = LAMP + '''
made = {}
FName = function(n) return n end
Rot = function() return {} end
body = {}
puppet = { IsValid = function() return true end, GetAddress = function() return 9 end }
function puppet:AddComponentByClass(cls)
    local l = { cls = cls.path, gone = false }
    made[#made + 1] = l
    for _, f in ipairs({ "SetMobility", "K2_SetRelativeLocationAndRotation", "SetIntensity", "SetInnerConeAngle",
        "SetAttenuationRadius", "SetLightColor" }) do l[f] = function() end end
    function l:IsValid() return not self.gone end
    function l:GetOwner() return puppet end
    function l:K2_DestroyComponent() self.gone = true end
    function l:K2_AttachToComponent(_, socket) self.socket = socket end
    function l:SetOuterConeAngle() self.cone = true end
    function l:SetVisibility(on) self.on = on end
    return l
end
package.loaded.anim = { mesh = function() return body end }
for _, k in ipairs({ "Spot", "Point" }) do
    local p = "/Script/Engine." .. k .. "LightComponent"
    objects[p] = { path = k, IsValid = function() return true end }
end
attached = {}
'''


def test_the_nebula_lamp_is_a_point_light(game):
    """Only spot lights were looked for: the Nebula lamp was dark for the others."""
    game.run(LAMP + '''
        local s1 = spot("/Game/L.L:PersistentLevel.Nebula_HeadLight_C_1.Light")
        s1.LightColor = { R = 1, G = 2, B = 3 }
        function s1:GetClass() return { GetFName = function() return { ToString = function() return "PointLightComponent" end } end } end
        local head = actor("BP_Nebula_HeadLight_C", { s1 })
        s1.owner = head
        attached = { head }
        lamp.tick()
    ''')
    assert game.eval("sent[1]") == "lamp|1|5000.00|0|0|0.00|1|2|3|P"


def test_the_light_shown_is_of_the_same_kind(game):
    game.run(SHOWN + '''
        package.loaded.lamp = nil
        lamp = require("lamp")
        lamp.peers = { puppet = function() return puppet end, onLeave = function(f) leave = f end, onPuppet = function() end }
        lamp.init({ send = function() end, sendTo = function() end }, function() end, function() return { Pawn = pawn } end, function() return clock end)
        function say(what, kind) lamp.handle({ what, "1", "1", "5", "40", "20", "900", "1", "2", "3", kind, from = 2 }) lamp.tick() end
        say("lamp", "P")
    ''')
    assert (game.eval("made[1].cls"), game.eval("made[1].cone"), game.eval("made[1].on")) == ("Point", None, True)
    game.run('say("lamp", nil)')                            # an older build, or a spot light put on instead
    assert (game.eval("made[2].cls"), game.eval("made[2].cone"), game.eval("made[1].gone")) == ("Spot", True, True)
    game.run('say("stick", "P")')
    assert (game.eval("made[3].cls"), game.eval("made[3].socket"), game.eval("made[2].gone")) == ("Point", "hand_rSocket", False)
    game.run('leave(2)')
    assert game.eval("made[2].gone") and game.eval("made[3].gone")
