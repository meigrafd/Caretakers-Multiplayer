"""props.lua: a built-in module is not welded like a crate. With the crate's
marks ("Detachable", the welded object type) the game let a copy of a guest's
signal chip go when the host walked over it: it came off the boat four times
in one log and lay 651 m behind while its builder still had it (user
2026-12-19). Told by the game's own component for pieces a player can carry
(VoyageDynamicCollisionComponent), which most built-in modules do not have, and
for those that have it by the root their class makes: without physics of its
own it is built in (a guest's wind turbine fell off at one shot, report
20261222-003820)."""
from test_props_watch import SETUP
from test_stack import TAGS

PIECES = TAGS + '''
MODULE, LOOSE = { IsValid = function() return true end }, { IsValid = function() return true end }
classes = { ["/Script/Voyage.VoyageModuleComponent"] = MODULE, ["/Script/Voyage.VoyageDynamicCollisionComponent"] = LOOSE }
defaults = {}
StaticFindObject = function(path) return classes[path] or defaults[path] end
-- module: has the module component; loose: has the game's component of a piece one can carry.
function piece(module, loose, ...)
    local a, r = actorWith(false, ...)
    local comp = { IsValid = function() return true end }
    function a:GetComponentByClass(cls)
        if (cls == MODULE and module) or (cls == LOOSE and loose) then return comp end
    end
    -- Its root is made in the game's code: no blueprint template of it.
    function a:GetClass()
        return { IsValid = function() return true end, GetSuperStruct = function() return native_class end,
            GetFullName = function() return "BlueprintGeneratedClass /Game/M/BP_Chip.BP_Chip_C" end }
    end
    function r:GetFName() return { ToString = function() return "RootMesh" end } end
    function a:GetFName() return { ToString = function() return "BP_Chip_C-1" end } end
    r.calls = {}
    function r:SetCollisionObjectType(t) self.calls[#self.calls + 1] = "type " .. t end
    function r:SetCollisionResponseToChannel(ch, v) self.calls[#self.calls + 1] = "ch" .. ch .. " " .. v end
    return a, r
end
function tags(a) return table.concat(a.Tags, ",") end
'''


# A blueprint class: its name, the class above it and the physics flag of the
# root it makes itself (nil: made by a class above).
CLASSES = '''
function class(name, super, sim, kind)
    local path = "/Game/M/" .. name .. "." .. name .. "_C"
    if sim ~= nil then
        defaults[path .. ":Support_GEN_VARIABLE"] = { IsValid = function() return true end, BodyInstance = { bSimulatePhysics = sim },
            GetCollisionObjectType = function() return kind end, GetCollisionResponseToChannel = function() return 2 end }
    end
    return { IsValid = function() return true end, GetSuperStruct = function() return super end,
        GetFullName = function() return "BlueprintGeneratedClass " .. path end }
end
native_class = { IsValid = function() return true end, GetFullName = function() return "Class /Script/Voyage.VoyageModuleActor" end,
    GetSuperStruct = function() error("asked above the game's own class") end }
function of(cls, ...)
    local a, r = piece(true, true, ...)
    function a:GetClass() return cls end
    function r:GetFName() return { ToString = function() return "Support" end } end
    return a, r
end
'''


def _setup(game):
    game.run(SETUP + PIECES + CLASSES)


def test_a_built_in_module_gets_the_chain_tag_and_nothing_of_a_crate(game):
    _setup(game)
    game.run('a, r = piece(true, false, "Restored") props.setWelded(r, true)')
    assert game.eval('tags(a)') == "Restored,WeldChain"
    assert game.eval('#r.calls') == 0                    # its own collision type and answers stay
    game.run('props.setWelded(r, true)')
    assert game.eval('tags(a)') == "Restored,WeldChain"  # not twice
    game.run('props.setWelded(r, false)')
    assert game.eval('tags(a)') == "Restored,WeldChain" and game.eval('#r.calls') == 0


def test_a_piece_one_can_carry_is_still_welded_as_a_crate(game):
    _setup(game)
    game.run('a, r = piece(true, true, "Restored") props.setWelded(r, true)')        # a player box: a module too
    assert game.eval('tags(a)') == "Restored,Detachable,WeldChain"
    assert game.eval('r.calls[1]') == "type 22"
    game.run('b, rb = piece(false, false, "X") props.setWelded(rb, true)')           # a plain crate
    assert game.eval('tags(b)') == "X,Detachable,WeldChain"


def test_without_the_games_class_everything_stays_as_it_was(game):
    _setup(game)
    game.run('classes["/Script/Voyage.VoyageDynamicCollisionComponent"] = nil')
    game.run('a, r = piece(true, false, "X") props.setWelded(r, true)')
    assert game.eval('tags(a)') == "X,Detachable,WeldChain"


def test_a_module_dressed_by_an_older_build_is_put_right(game):
    _setup(game)
    game.run('''
        own = { IsValid = function() return true end, GetCollisionObjectType = function() return 1 end,
            GetCollisionResponseToChannel = function(_, ch) return 2 end }
        defaults["/Game/M/BP_Chip.Default__BP_Chip_C"] = { IsValid = function() return true end, RootComponent = own }
        a, r = piece(true, false, "Restored", "Detachable", "WeldChain")
        did, again = props.undress(a), props.undress(a)
    ''')
    assert game.eval('did') is True and game.eval('again') is False
    assert game.eval('tags(a)') == "Restored,WeldChain"
    assert list(game.eval('r.calls').values()) == ["type 1", "ch6 2", "ch22 2"]


def test_what_one_can_carry_keeps_its_marks(game):
    _setup(game)
    game.run('box = piece(true, true, "Detachable", "WeldChain") crate = piece(false, false, "Detachable", "WeldChain")')
    assert game.eval('props.undress(box)') is False and game.eval('props.undress(crate)') is False
    assert game.eval('tags(box)') == "Detachable,WeldChain"


def test_the_world_is_gone_through_once_and_again_after_a_new_world(game):
    _setup(game)
    game.run('''
        native = require("native")
        asked = {}
        list = { piece(true, false, "Detachable", "WeldChain"), piece(true, true, "Detachable"), piece(true, false, "WeldChain") }
        native.all = function(cls, banned) asked[#asked + 1] = cls return list end
    ''')
    assert game.eval('props.undressAll()') == 1
    assert game.eval('asked[1]') == "VoyageModuleActor"
    assert game.eval('tags(list[1])') == "WeldChain" and game.eval('tags(list[2])') == "Detachable"
    assert [l for l in game.eval('logs').values() if "1 built-in modules had a crate's marks" in l]


def test_the_pass_runs_in_a_settled_world_and_is_due_again_after_reset():
    import re
    from pathlib import Path
    src = (Path(__file__).resolve().parent.parent / "mod" / "CoopSync" / "Scripts" / "props.lua").read_text(encoding="utf-8")
    tick = src[src.index("function IX.followedTick(comp)"):]
    assert re.match(r"function IX\.followedTick\(comp\)\s+if live and not IX\.undressed then\s+IX\.undressed = true\s+local okU, errU = pcall\(IX\.undressAll\)", tick)
    reset = src[src.index("function M.reset()"):]
    assert re.match(r"function M\.reset\(\)\s+IX\.undressed = false", reset)


def test_a_wind_turbine_is_built_in_though_it_has_the_loose_pieces_component(game):
    _setup(game)
    game.run('turbine = class("BP_Turbine", native_class, false, 1) a, r = of(turbine, "Restored") props.setWelded(r, true)')
    assert game.eval('tags(a)') == "Restored,WeldChain"         # "Detachable" too: one shot and it falls off
    assert game.eval('#r.calls') == 0
    game.run('barrel = class("BP_Barrel", native_class, true, 5) b, rb = of(barrel, "Restored") props.setWelded(rb, true)')
    assert game.eval('tags(b)') == "Restored,Detachable,WeldChain" and game.eval('rb.calls[1]') == "type 22"


def test_the_root_is_the_nearest_class_s_that_makes_it(game):
    _setup(game)
    game.run('''
        base = class("BP_Panel", native_class, false, 1)
        plain = class("BP_Panel_Level2", class("BP_Panel_Rotator", base))        -- both take the root from the base
        carried = class("BP_Upgrade", base, true, 5)                              -- its own root over the base's
    ''')
    assert game.eval('props.fixedPiece((of(plain)))') is True
    assert game.eval('props.fixedPiece((of(carried)))') is False


def test_a_class_is_looked_up_once_and_one_not_to_be_told_again(game):
    _setup(game)
    game.run('''
        turbine, unknown = class("BP_Turbine", native_class, false, 1), class("BP_Unknown", native_class)
        looked = 0
        local find = StaticFindObject
        StaticFindObject = function(p) if p:find("GEN_VARIABLE", 1, true) then looked = looked + 1 end return find(p) end
        first, second = props.fixedPiece((of(turbine))), props.fixedPiece((of(turbine)))
        once = looked
        no1, no2 = props.fixedPiece((of(unknown))), props.fixedPiece((of(unknown)))
    ''')
    assert game.eval('first') is True and game.eval('second') is True and game.eval('once') == 1
    assert game.eval('no1') is False and game.eval('no2') is False and game.eval('looked') == 3


def test_a_turbine_dressed_by_an_older_build_is_put_right_from_its_template(game):
    _setup(game)
    game.run('''
        a, r = of(class("BP_Turbine", native_class, false, 1), "Restored", "AutoWelded", "Detachable", "WeldChain")
        did = props.undress(a)
    ''')
    assert game.eval('did') is True and game.eval('tags(a)') == "Restored,AutoWelded,WeldChain"
    assert list(game.eval('r.calls').values()) == ["type 1", "ch6 2", "ch22 2"]
