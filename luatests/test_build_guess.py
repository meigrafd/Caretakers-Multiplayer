"""Audit #2: a cancelled blueprint is never reported as built just because
another module, whose origin build.lua knows, stood up within 4 m of it after
the blueprint was first seen. Such modules (hook children of other
blueprints, guessed ones, modules made for other players' builds, ghosts,
copies of others' drops, the hidden puppet batteries) are never the guess."""
import pytest

WORLD = '''
clock = 100
sent, hooks, delayed = {}, {}, {}
actors = {}          -- path -> actor
local CLASSES = {}
local function cls(path)
    CLASSES[path] = CLASSES[path] or { path = path, IsValid = function() return true end,
        GetFullName = function() return "BlueprintGeneratedClass " .. path end }
    return CLASSES[path]
end
PERSIST = { IsValid = function() return true end, name = "persist" }
MODCOMP = { IsValid = function() return true end, name = "module" }
local n = 0
-- A module (or blueprint) actor at x, with a save id (or none yet).
function actor(path, classPath, x, id, isModule)
    local a = { path = path, class = classPath, loc = { X = x, Y = 0, Z = 0 }, id = id, module = isModule, alive = true }
    function a:IsValid() return self.alive end
    function a:GetFullName() return "Actor " .. self.path end
    function a:GetAddress() return self.path end
    function a:K2_GetActorLocation() return { X = self.loc.X, Y = self.loc.Y, Z = self.loc.Z } end
    function a:K2_GetActorRotation()
        if self.badRot then error("no rotation") end
        return { Pitch = 0, Yaw = 0, Roll = 0 }
    end
    function a:GetClass() return cls(classPath) end
    function a:GetAttachParentActor() return nil end
    -- The game tags what a blueprint made; module() below gives the tag.
    function a:ActorHasTag(tag) return self.tags ~= nil and self.tags[tag] == true end
    function a:SetActorEnableCollision() end
    function a:K2_SetActorLocationAndRotation(l) self.loc = { X = l.X, Y = l.Y, Z = l.Z } end
    function a:K2_DestroyActor() self.alive = false end
    function a:UpdateVisualizationItem() end
    a.RootComponent = { K2_GetComponentLocation = function() return a.loc end }
    function a:GetComponentByClass(c)
        if c == PERSIST then
            if self.noPersist then return nil end
            return { IsValid = function() return true end, PersistentUniqueId = self.id,
                K2_DestroyComponent = function() self.noPersist = true end }
        elseif c == MODCOMP and self.module then
            return { IsValid = function() return true end }
        end
    end
    function a:K2_GetComponentsByClass() return {} end
    actors[path] = a
    return a
end
function blueprint(path, x, id)
    local f = actor(path, "/Game/BP_Location_Fabricator.BP_Location_Fabricator_C", x, id, false)
    f.fab = true
    f.FabricationItemOrPattern = actor("/Game/Items/Item_Battery.Item_Battery", "/Script/Voyage.Item", 0, nil, false)
    return f
end
function module(path, x, id)
    local a = actor(path, "/Game/Modules/BP_Module_Solar.BP_Module_Solar_C", x, id, true)
    a.tags = { Fabricated = true }
    return a
end

FindObjects = function(_, className)
    local list = {}
    for _, a in pairs(actors) do
        if a.alive then
            if className == "BP_Location_Fabricator_C" and a.fab then list[#list + 1] = a
            elseif a.class:sub(-#className - 1) == "." .. className then list[#list + 1] = a
            elseif className == "VoyageModuleComponent" and a.module then
                list[#list + 1] = { IsValid = function() return true end, GetFullName = function() return "C " .. a.path .. ".Module" end,
                    GetOwner = function() return a end }
            end
        end
    end
    return list
end
LIB = { IsValid = function() return true end }
function LIB:SpawnRuntimeActorFromClass(world, c, t)
    n = n + 1
    return module("/Game/Map.Map:PersistentLevel.Spawned_" .. n, t.Translation.X, "77" .. n)
end
StaticFindObject = function(path)
    if path == "/Script/Voyage.VoyagePersistentActorComponent" then return PERSIST end
    if path == "/Script/Voyage.VoyageModuleComponent" then return MODCOMP end
    if path == "/Script/Voyage.Default__VoyageMiscBlueprintFunctionLibrary" then return LIB end
    if path:find("BP_Module_", 1, true) then return cls(path) end
    return actors[path]
end
LoadAsset = function() end
FindFirstOf = function() return nil end
FName = function(s) return s end
RegisterHook = function(path, fn) hooks[#hooks + 1] = fn return true end
ExecuteInGameThreadWithDelay = function(ms, fn) delayed[#delayed + 1] = fn end
function Rot(p, y, r) return { Pitch = p, Yaw = y, Roll = r } end
function RotP(r) return r and r.Pitch end
function runDelayed() local d = delayed delayed = {} for _, fn in ipairs(d) do pcall(fn) end end

package.loaded.boat = { isBoat = function() return false end, list = function() return {} end }
props = { isHost = true, claimedPaths = {}, sentDrops = {},
    wire = function(id) return id end, markOwn = function() end, suppressGone = function() end,
    alias = function() end, onBoat = function() return false end }
net = { HOST = 1, me = 1,
    send = function(...) sent[#sent + 1] = { ... } end, sendTo = function() end }
logged = {}
-- The player, at the origin: near every blueprint here, so it sees them go.
PAWN0 = { IsValid = function() return true end, GetWorld = function() return {} end,
    K2_GetActorLocation = function() return { X = 0, Y = 0, Z = 0 } end }
build = require("build")
build.init(net, function(...) logged[#logged + 1] = string.format(...) end, function() return clock end, props,
    function() end, function() return { Pawn = PAWN0 } end)
build.arm()
function tick() clock = clock + 1.5 build.tick() end
-- The kinds sent since the last call, as "kind key [id]".
function took()
    local out = {}
    for _, m in ipairs(sent) do
        if m[1] == "built" then out[#out + 1] = "built " .. m[2] .. " " .. m[10]
        elseif m[1] == "bpgone" then out[#out + 1] = "bpgone " .. m[2]
        else out[#out + 1] = m[1] .. " " .. tostring(m[2]) end
    end
    sent = {}
    return table.concat(out, ",")
end
-- The game's AttachSpawnedActor: the blueprint at fabPath made the module.
function hook(fabPath, modPath)
    local f, m = actors[fabPath], actors[modPath]
    for _, fn in ipairs(hooks) do fn({ get = function() return f end }, { get = function() return m end }) end
end
L = "/Game/Map.Map:PersistentLevel."
tick()      -- first poll: the world as loaded (nothing from the save)
'''


def start(game):
    game.run(WORLD)


def place_two(game):
    """Two own blueprints 2 m apart (solar at 0, battery at 200), both sent."""
    game.run('blueprint(L .. "FabSolar", 0, "101") blueprint(L .. "FabBat", 200, "102") tick()')
    assert sorted(game.eval('took()').split(",")) == ["bp 101", "bp 102"]


def test_cancelled_next_to_hook_built_module_sends_bpgone(game):
    start(game)
    place_two(game)
    # The solar blueprint is built (hook), then the battery one is cancelled.
    game.run('''
        module(L .. "Solar", 0, "501") hook(L .. "FabSolar", L .. "Solar")
        actors[L .. "FabSolar"].alive = false tick()
    ''')
    assert game.eval('took()') == "built 101 501"
    game.run('actors[L .. "FabBat"].alive = false tick()')
    assert game.eval('took()') == "bpgone 102"


def test_cancelled_next_to_guessed_module_sends_bpgone(game):
    start(game)
    place_two(game)
    # A portable module (no hook): guessed, then the neighbour is cancelled.
    game.run('''
        module(L .. "Gen", 0, "502") actors[L .. "FabSolar"].alive = false tick()
    ''')
    assert game.eval('took()') == "built 101 502"
    game.run('actors[L .. "FabBat"].alive = false tick()')
    assert game.eval('took()') == "bpgone 102"


def test_portable_module_without_hook_is_still_built(game):
    start(game)
    game.run('blueprint(L .. "FabGen", 0, "103") tick() took()')
    game.run('module(L .. "Gen", 50, "503") actors[L .. "FabGen"].alive = false tick()')
    assert game.eval('took()') == "built 103 503"


def test_cancelled_next_to_other_players_built_module_sends_bpgone(game):
    start(game)
    game.run('blueprint(L .. "FabBat", 200, "102") tick() took()')
    # Another player's blueprint was built: this game makes the module.
    game.run('''
        build.handle({ "built", "x", "2:9", "/Game/Modules/BP_Module_Solar.BP_Module_Solar_C",
            "100", "0", "0", "0", "0", "0", "2:600", "/Game/Items/Item_Solar.Item_Solar",
            "-", "0", "0", "0", "0", "0", "0", from = 2 })
        runDelayed() tick()
    ''')
    game.run('took() actors[L .. "FabBat"].alive = false tick()')
    assert game.eval('took()') == "bpgone 102"


def test_cancelled_next_to_ghost_sends_bpgone_at_once(game):
    start(game)
    game.run('''
        build.learn("/Game/Items/Item_Solar.Item_Solar", "/Game/Modules/BP_Module_Solar.BP_Module_Solar_C")
        blueprint(L .. "FabBat", 200, "102") tick() took()
        -- summon: the console makes the module in front of the player.
        n = 0
    ''')
    # The ghost is summoned by the console; the stub console makes it.
    game.run('''
        build.init(net, function() end, function() return clock end, props,
            function(cmd) module(L .. "Ghost", 0, nil) end,
            function() return { Pawn = PAWN0 } end)
        build.handle({ "bp", "x", "2:7", "/Game/Items/Item_Solar.Item_Solar", "100", "0", "0", "0",
            "-", "0", "0", "0", "0", "0", "0", from = 2 })
    ''')
    assert game.eval('actors[L .. "Ghost"] ~= nil')
    game.run('actors[L .. "FabBat"].alive = false tick()')
    # No 20 s wait for a save id the ghost will never get.
    assert game.eval('took()') == "bpgone 102"


def test_cancelled_next_to_drop_copy_sends_bpgone(game):
    start(game)
    game.run('blueprint(L .. "FabBat", 200, "102") tick() took()')
    game.run('module(L .. "Dropped", 150, "504") props.claimedPaths[L .. "Dropped"] = true')
    game.run('actors[L .. "FabBat"].alive = false tick()')
    assert game.eval('took()') == "bpgone 102"


def test_cancelled_next_to_hidden_puppet_battery_sends_bpgone(game):
    start(game)
    game.run('''
        package.loaded.peerpower = { playerOfSocket = function(p) if p == L .. "Body" then return 2 end end }
        blueprint(L .. "FabBat", 200, "102") tick() took()
        module(L .. "Body", 220, "505")
        actors[L .. "FabBat"].alive = false tick()
    ''')
    assert game.eval('took()') == "bpgone 102"


def test_two_blueprints_vanishing_at_once_take_one_module_each(game):
    start(game)
    place_two(game)
    game.run('''
        module(L .. "GenA", 0, "506") module(L .. "GenB", 200, "507")
        actors[L .. "FabSolar"].alive = false actors[L .. "FabBat"].alive = false tick()
    ''')
    got = sorted(game.eval('took()').split(","))
    assert got == ["built 101 506", "built 102 507"]


def test_hook_child_waiting_for_its_id_is_still_guessed_after_the_wait(game):
    start(game)
    place_two(game)
    # The hook names the module before it has a save id, and it gets none
    # within the first wait: the guess still finds it (it is not in its own
    # blueprint's near set), and it is built when the id comes.
    game.run('''
        module(L .. "Solar", 0, nil) hook(L .. "FabSolar", L .. "Solar")
        actors[L .. "FabSolar"].alive = false tick()
    ''')
    assert game.eval('took()') == ""
    game.run('clock = clock + 21 tick()')
    assert game.eval('took()') == ""
    game.run('actors[L .. "Solar"].id = "508" tick()')
    assert game.eval('took()') == "built 101 508"
    # The other blueprint knows it as built by the first.
    game.run('actors[L .. "FabBat"].alive = false tick()')
    assert game.eval('took()') == "bpgone 102"


def test_real_copy_without_description_knows_modules_already_there(game):
    start(game)
    # A module stands where another player's blueprint is copied; describing
    # the copy fails. When the copy is removed it was not built.
    game.run('''
        module(L .. "Old", 100, "509")
        FindFirstOf = function() return {
            IsValid = function() return true end,
            Fabricate = function(_, owner, item, t)
                local f = blueprint(L .. "Copy", t.Translation.X, "110")
                f.badRot = true
                return f
            end } end
        package.loaded.boat.list = function() return { { IsValid = function() return true end } } end
        actor("/Game/Blueprints/Fabrication/BP_Physical_Fabricator_Factory.BP_Physical_Fabricator_Factory_C", "/Script/X", 0, nil, false)
        actor("/Game/Items/Item_Solar.Item_Solar", "/Script/Voyage.Item", 0, nil, false)
        build.handle({ "bp", "x", "2:7", "/Game/Items/Item_Solar.Item_Solar", "100", "0", "0", "0",
            "-", "0", "0", "0", "0", "0", "0", from = 2 })
        tick() took()
        actors[L .. "Copy"].alive = false tick()
    ''')
    assert game.eval('took()') == "bpgone 2:7"


def test_a_cancelled_blueprint_is_never_built_into_a_carried_lamp(game):
    # User 2026-12-18: a cancelled wall stair was sent as built into the
    # host's own headlamp, an equipment actor with a module component.
    start(game)
    game.run('''
        EQUIP = { IsValid = function() return true end }
        local sfo = StaticFindObject
        StaticFindObject = function(p) if p == "/Script/Voyage.VoyageEquipmentActor" then return EQUIP end return sfo(p) end
        blueprint(L .. "FabStair", 0, "104") tick() took()
        lamp = module(L .. "HeadLight", 30, "504")
        function lamp:IsA(c) return c == EQUIP end
        actors[L .. "FabStair"].alive = false tick()
    ''')
    assert game.eval('took()') == "bpgone 104"


def test_a_module_loaded_from_the_save_is_never_the_guess(game):
    # 2026-12-16 23:23 (found 2026-12-18): saved blueprints and the modules around
    # them loaded in the same second; each blueprint was taken as built into a
    # module that had stood there all along, and three turbines stood in one place.
    start(game)
    game.run('''
        blueprint(L .. "FabTurbine", 0, "105") tick() took()
        old = module(L .. "Turbine", 30, "505")
        old.saved = true
        package.loaded.placed = { fromSave = function(a) return a.saved == true end }
        actors[L .. "FabTurbine"].alive = false tick()
    ''')
    assert game.eval('took()') == "bpgone 105"


def test_a_saved_blueprint_that_streams_in_later_is_not_sent_as_new(game):
    # User 2026-12-18, 04:36: a guest 537 m from the boat sent the four saved
    # turbine blueprints on it as new; the host made a second of each.
    start(game)
    game.run('''
        package.loaded.placed = { fromSave = function(a) return a.saved == true end }
        old = blueprint(L .. "FabOld", 0, "106") old.saved = true
        blueprint(L .. "FabNew", 300, "107")
        tick()
    ''')
    assert game.eval('took()') == "bp 107"


def test_a_blueprint_of_this_save_heard_under_another_key_is_not_made_twice(game):
    start(game)
    game.run('''
        package.loaded.placed = { fromSave = function(a) return a.saved == true end }
        old = blueprint(L .. "FabOld", 0, "-9223372031514986614") old.saved = true
        tick()
    ''')
    game.run('''build.handle({ "bp", "1", "g2x750065_-9223372031514986614", "/Game/Items/Item_Battery.Item_Battery",
        "0", "0", "0", "0", "0", "0", from = 2 })''')
    assert game.eval('(function() local c = 0 for _ in pairs(actors) do c = c + 1 end return c end)()') == 2   # the blueprint and its item
    assert any("as its own, named so here, no copy" in l for l in game.eval('logged').values())


def test_a_module_no_blueprint_made_is_never_the_guess(game):
    # The game tags what a blueprint spawned "Fabricated"; a new module near a
    # vanished blueprint without the tag (placed by hand, a copy) is not it.
    start(game)
    game.run('blueprint(L .. "FabGen", 0, "105") tick() took()')
    game.run('module(L .. "Placed", 50, "505").tags = nil actors[L .. "FabGen"].alive = false tick()')
    assert game.eval('took()') == "bpgone 105"


def test_what_the_own_blueprint_became_counts_as_sent(game):
    # A statue built by a guest 5 m and more away: ocean.lua removes a loose item
    # of a guest's own game that is neither sent nor linked (2026-12-19).
    game.run(WORLD)
    game.run("""blueprint(L .. "Blue", 300, "9") tick()
    module(L .. "Statue", 300, "501") hook(L .. "Blue", L .. "Statue")
    actors[L .. "Blue"].alive = false tick()""")
    assert "built 9 501" in game.eval("took()")
    assert game.eval('props.sentDrops["501"]') is True


@pytest.mark.parametrize("told, attached, fastened", [(False, True, ["504"]), (True, True, []), (False, False, [])])
def test_a_built_item_tells_what_it_hangs_on_unless_it_went_out_as_a_drop(game, told, attached, fastened):
    """A couch a guest built on a sailing boat was made loose at the host, at a place in the world."""
    start(game)
    game.run("""told = {} function props.sendFastened(id) told[#told + 1] = tostring(id) end
        package.loaded.drops = { builtOn = function() return %s end } build.plainPiece = function() return true end
        blueprint(L .. "FabCouch", 0, "104") tick() took() props.sentDrops["504"] = %s
        module(L .. "Couch", 0, "504") hook(L .. "FabCouch", L .. "Couch") actors[L .. "FabCouch"].alive = false tick()
    """ % (str(attached).lower(), "true" if told else "nil"))
    assert game.eval('took()') == "built 104 504"
    assert list(game.eval('told').values()) == fastened
