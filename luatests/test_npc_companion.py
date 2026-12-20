"""npc.lua: a companion (the game's VoyageCompanionCharacter, the teddy a
player builds) moves itself in its own tick. On a guest's copy that tick
worked against the mod: each copy "came alive" three seconds after it was
made and lay at the world's origin, 6844 m from the host's teddy
(2026-12-19, 02:03, both guests' logs). A companion's copy does not tick."""
import re
from pathlib import Path

SRC = (Path(__file__).resolve().parent.parent / "mod" / "CoopSync" / "Scripts" / "npc.lua").read_text(encoding="utf-8")

SETUP = '''
COMPANION = { IsValid = function() return true end }
StaticFindObject = function(path) if path == "/Script/Voyage.VoyageCompanionCharacter" then return COMPANION end end
npc = require("npc")
function actor(companion)
    local a = { ticks = {} }
    function a:IsA(cls) return companion and cls == COMPANION end
    function a:SetActorTickEnabled(on) self.ticks[#self.ticks + 1] = on end
    return a
end
'''


def test_a_companions_own_tick_is_switched_off_and_on_again(game):
    game.run(SETUP)
    game.run('teddy = actor(true)')
    assert game.eval('npc.stillCompanion(teddy, false)') is True
    assert game.eval('npc.stillCompanion(teddy, true)') is True
    assert list(game.eval('teddy.ticks').values()) == [False, True]


def test_any_other_creature_keeps_its_tick(game):
    game.run(SETUP)
    game.run('shark = actor(false)')
    assert game.eval('npc.stillCompanion(shark, false)') is False
    assert game.eval('#shark.ticks') == 0
    assert game.eval('npc.stillCompanion({}, false)') is False       # an actor that cannot be asked


def test_a_copy_is_stilled_when_tamed_and_released_when_untamed():
    tame = SRC[SRC.index("local function tame(a, key)"):SRC.index("untame = function(a, key)")]
    assert re.search(r"^\s*if M\.stillCompanion\(a, false\) then", tame, re.M)
    untame = SRC[SRC.index("untame = function(a, key)"):SRC.index("local function hide(a, key, quiet)")]
    assert re.search(r"^\s*M\.stillCompanion\(a, true\)\s*$", untame, re.M)


def test_the_saves_own_companion_at_a_guest_is_stilled_too(game):
    """Report 20261219-223715: the host's teddy is in the save a guest plays
    in, so it is that guest's own actor and no copy made there. Its tick
    stayed on, and at one guest it lay in the water 36 m from the host's."""
    from test_npc_line import SETUP as LINE
    game.run(LINE)
    game.run('''
        COMPANION = { IsValid = function() return true end }
        StaticFindObject = function(path) if path == "/Script/Voyage.VoyageCompanionCharacter" then return COMPANION end end
        fakeNet.me = 2
        logs = {}
        npc.init(fakeNet, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end, function() return { Pawn = nil } end,
            function() return clock end, function() end, false)
        teddy = makeShark(7)
        teddy.ticks = {}
        function teddy:IsA(cls) return cls == COMPANION end
        function teddy:SetActorTickEnabled(on) self.ticks[#self.ticks + 1] = on end
        found = { teddy }
        npc.handle({ "npcs", "5", "id7", from = 1 })
        clock = 101 npc.tick()
    ''')
    assert list(game.eval('teddy.ticks').values()) == [False]
    # Any other creature of the save keeps its tick.
    game.run('''
        shark = makeShark(8)
        shark.ticks = {}
        function shark:IsA() return false end
        function shark:SetActorTickEnabled(on) self.ticks[#self.ticks + 1] = on end
        found = { teddy, shark }
        npc.handle({ "npcs", "6", "id7,id8", from = 1 })
        clock = 103 npc.tick()
    ''')
    assert game.eval('#shark.ticks') == 0
    assert list(game.eval('teddy.ticks').values()) == [False]
