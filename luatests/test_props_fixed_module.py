"""props.lua: a built-in module is not welded like a crate. With the crate's
marks ("Detachable", the welded object type) the game let a copy of a guest's
signal chip go when the host walked over it: it came off the boat four times
in one log and lay 651 m behind while its builder still had it (user
2026-12-19). Told by the game's own component for pieces a player can carry
(VoyageDynamicCollisionComponent), which a built-in module does not have."""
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
    function a:GetClass() return { GetFullName = function() return "BlueprintGeneratedClass /Game/M/BP_Chip.BP_Chip_C" end } end
    function a:GetFName() return { ToString = function() return "BP_Chip_C-1" end } end
    r.calls = {}
    function r:SetCollisionObjectType(t) self.calls[#self.calls + 1] = "type " .. t end
    function r:SetCollisionResponseToChannel(ch, v) self.calls[#self.calls + 1] = "ch" .. ch .. " " .. v end
    return a, r
end
function tags(a) return table.concat(a.Tags, ",") end
'''


def _setup(game):
    game.run(SETUP + PIECES)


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
