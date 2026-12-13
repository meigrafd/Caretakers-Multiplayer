"""power.lua's copy adoption (audit #35): spawnCopy keeps the cable the
spawn itself gave (the host's runtime spawn returns it, a guest's summon
has it in the world at once) by path, and adoptPending takes that one. It
used to take the first cable not there before the spawn: a cable this
player laid in that window was adopted as the copy (and destroyed when its
ends did not fit), and of two copies made in one tick the first could take
the second's. The fallback without a path skips other classes and cables
already adopted. Mocks from test_power_kept_real.py."""
from test_power_gate import SETUP
from test_power_kept_real import EXTRA

ADOPT = '''
CLASS = "/Game/Cable.BP_ModuleCable_Electric_C"
obj(CLASS)
aliases = {}
fakeProps.alias = function(peerId, localId) aliases[#aliases + 1] = peerId .. "=" .. localId end
logs = {}
function mklog(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end
function logged(pat)
    for _, l in ipairs(logs) do if l:find(pat, 1, true) then return true end end
    return false
end
nextId = 900
-- A new cable in the world: at the end of the list, or at the front (the
-- order FindObjects gives is the game's).
function newCable(front, cls)
    nextId = nextId + 1
    local c = addCable("N" .. nextId, nextId, nil, nil)
    if cls then function c:GetClass() return { GetFullName = function() return "Class " .. cls end, GetFName = function() return name("X") end } end end
    function c:IsA(k) return k == cableClass end
    function c:K2_DestroyActor() destroyed[#destroyed + 1] = self.path self.gone = true end
    function c:StartCableReelIn() return true end
    if front then table.remove(cables) table.insert(cables, 1, c) end
    return c
end
-- Host: the game's runtime spawn returns the new cable.
lib = obj("/Script/Voyage.Default__VoyageMiscBlueprintFunctionLibrary")
function lib:SpawnRuntimeActorFromClass() return newCable(false) end
function pawn:GetWorld() return {} end
-- Guest: summon puts it in the world (SUMMON_MAKES false: nothing comes).
SUMMON_MAKES = true
function consoleFn(cmd) if cmd:find("^summon") and SUMMON_MAKES then newCable(false) end end
function asRole(me, others)
    fakeNet.me = me
    guests = {}
    for _, s in ipairs(others) do guests[s] = true end
    power.init(fakeNet, mklog, function() return { Pawn = pawn } end, function() return clock end, fakeProps,
        consoleFn, me == 1, nil)
end
function spawn(key) power.spawnCopy(key, CLASS, "i11#Socket_1", "i12#Socket_1", 1000, 500, 2) end
function adopt()
    clock = clock + 0.6
    pcall(power.adoptPending)
end
function idOf(c) return tostring(c.pc.PersistentUniqueId) end
function destroyedPath(c)
    for _, p in ipairs(destroyed) do if p == c.path then return true end end
    return false
end
'''


def _setup(game, me=1, others=(2,)):
    game.run(SETUP)
    game.run(EXTRA)
    game.run(ADOPT)
    game.run(f'asRole({me}, {{ {", ".join(str(s) for s in others)} }})')
    game.run('poll() poll()')


def _aliases(game):
    return game.eval('table.concat(aliases, ";")')


def test_host_adopts_its_spawn_not_a_cable_laid_in_the_window(game):
    _setup(game)
    game.run('spawn("i555") C = cables[#cables]')
    game.run('R = newCable(true)')          # laid here meanwhile, first in the list
    game.run('adopt()')
    assert _aliases(game) == "555=" + game.eval('idOf(C)')
    assert not game.eval('destroyedPath(R)')


def test_two_copies_in_one_tick_each_adopt_their_own(game):
    _setup(game)
    game.run('spawn("i555") C1 = cables[#cables] spawn("i556") C2 = cables[#cables]')
    # The game lists the second first.
    game.run('table.remove(cables) table.insert(cables, 1, C2)')
    game.run('adopt() adopt()')
    assert _aliases(game) == "555=" + game.eval('idOf(C1)') + ";556=" + game.eval('idOf(C2)')


def test_guest_adopts_what_its_summon_made(game):
    _setup(game, me=2, others=(1,))
    game.run('spawn("i555") C = cables[#cables]')
    game.run('R = newCable(true)')
    game.run('adopt()')
    assert _aliases(game) == "555=" + game.eval('idOf(C)')
    assert not game.eval('destroyedPath(R)')


def test_fallback_skips_other_classes_and_adopted_cables(game):
    _setup(game, me=2, others=(1,))
    game.run('SUMMON_MAKES = false spawn("i555") spawn("i556")')
    # Nothing came with the summons; later a mooring line, then the two copies.
    game.run('F = newCable(false, "/Game/Cable.BP_MooringCable_C") C1 = newCable(false) C2 = newCable(false)')
    game.run('adopt() adopt()')
    assert _aliases(game) == "555=" + game.eval('idOf(C1)') + ";556=" + game.eval('idOf(C2)')


def test_fallback_gives_up_after_five_seconds(game):
    _setup(game, me=2, others=(1,))
    game.run('SUMMON_MAKES = false spawn("i555")')
    for _ in range(10):
        game.run('adopt()')
    assert _aliases(game) == ""
    assert game.eval('logged("summon gave no cable")')


LOADING = '''
    local assets = require("assets")
    assets.want = function(p) if p == CLASS then return nil end return { path = p } end
    assets.pending = function(p) return p == CLASS end
'''


def test_a_copy_whose_class_is_still_loading_waits(game):
    # The class is loaded in the background (assets.lua): the caller comes
    # again at the time returned, no cable is made meanwhile.
    _setup(game)
    game.run(LOADING)
    game.run('''
        local a, b = power.spawnCopy("k9", CLASS, "i11#Socket_1", "i12#Socket_1", 1000, 500, 2, true)
        WAITED, AGAIN = a, b
    ''')
    assert game.eval('WAITED') == game.eval('clock + 0.2')
    assert game.eval('AGAIN') is True
    assert game.eval('#cables') == 3                    # the three from the setup, nothing made


def test_a_caller_that_does_not_come_again_does_not_wait(game):
    # Without mayWait the class loading is not waited for: the copy is made
    # now, loaded the old way if need be.
    _setup(game)
    game.run(LOADING)
    game.run('R1, R2 = power.spawnCopy("k9", CLASS, "i11#Socket_1", "i12#Socket_1", 1000, 500, 2)')
    assert game.eval('R1') is None and game.eval('R2') is None
    game.run('C = cables[#cables]')                     # the host's runtime spawn made it
    assert game.eval('#cables') == 4
    assert game.eval('idOf(C)') == "901"


def test_a_kept_cable_of_another_class_is_removed_not_adopted(game):
    _setup(game)
    game.run('function lib:SpawnRuntimeActorFromClass() return newCable(false, "/Game/Cable.BP_Other_C") end')
    game.run('spawn("i555") C = cables[#cables] adopt()')
    assert _aliases(game) == ""
    assert game.eval('destroyedPath(C)') and game.eval('#suppressed') == 1
    assert game.eval('logged("is of class")')
