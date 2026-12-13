"""machines.lua: the host settles every claim (fabq, recin) as it arrives (audit #26).

Two guests taking a machine the host has not loaded each saw the other's
claim last and gave the machine away; the host sent no mown because it only
settled once the claim was applied to its own copy of the machine.
"""


def _machines(game, slot, loaded=False):
    """machines.lua in the game of `slot` (1 = host). `loaded`: the machine
    with wire id "-301" (a fabricator that is also a recycler for the test)
    is in this game."""
    net = game.require("net")
    net.init("main")
    game.write_in("steam|0|slot|%d|8\n" % slot)
    net.receive()
    game.run('''
        LOADED = %s
        PARKED = {}
        PARK_NEXT = false
        local function name(s) return { ToString = function() return s end } end
        StaticFindObject = function(path) return { path = path } end
        local fab = { IsValid = function() return true end, GetQueueLength = function() return 0 end }
        MILL = { IsValid = function() return true end,
                 GetFullName = function() return "BP_Fab_C /Game/P.Fab" end,
                 GetFName = function() return name("Fab") end,
                 IsA = function() return false end,
                 GetClass = function() return { GetFName = function() return name("BP_Fab_C") end } end,
                 GetComponentByClass = function() return fab end }
        local comp = { IsValid = function() return true end, GetOwner = function() return MILL end }
        SENT = {}
        LOG = {}
        local fakeNet = setmetatable({ send = function(...) SENT[#SENT + 1] = { ... } end }, { __index = package.loaded.net })
        MACH = require("machines")
        MACH.init(fakeNet, function(fmt, ...) LOG[#LOG + 1] = string.format(fmt, ...) end, function() return nil end, os.clock,
            { findById = function(id) if LOADED and not HIDDEN and id == "-301" then return comp end end,
              wire = function(id) return id end,
              parkIfUnsure = function(kind, id, fn)
                  if not PARK_NEXT then return false end
                  PARK_NEXT = false
                  PARKED[#PARKED + 1] = fn
                  return true
              end },
            { idOfActor = function() return "-301" end, loadItem = function() return nil end }, %s)
    ''' % ("true" if loaded else "false", "true" if slot == 1 else "false"))
    return game.require("machines")


def _mown(game):
    out = []
    n = int(game.eval("#SENT"))
    for i in range(1, n + 1):
        if game.eval("SENT[%d][1]" % i) == "mown":
            out.append((game.eval("SENT[%d][2]" % i), int(game.eval("SENT[%d][3]" % i))))
    return out


def _owner(game):
    return game.eval('MACH.ledger()["/Game/P.Fab"]')


def test_host_settles_fabq_for_a_machine_it_has_not_loaded(game):
    m = _machines(game, 1)
    m.handle(game.eval('{ "fabq", 1, "-301", "/Game/I.Steel", "1", from = 2 }'))
    m.handle(game.eval('{ "fabq", 2, "-301", "/Game/I.Steel", "1", from = 3 }'))
    assert _mown(game) == [("-301", 2), ("-301", 3)]


def test_host_settles_recin_for_a_machine_it_has_not_loaded(game):
    m = _machines(game, 1)
    m.handle(game.eval('{ "recin", 1, "-301", from = 2 }'))
    m.handle(game.eval('{ "recin", 2, "-301", from = 3 }'))
    assert _mown(game) == [("-301", 2), ("-301", 3)]


def test_host_with_the_machine_loaded_sends_one_mown_per_claim_and_keeps_the_owner(game):
    m = _machines(game, 1, loaded=True)
    m.handle(game.eval('{ "fabq", 1, "-301", "/Game/I.Steel", "1", from = 2 }'))
    m.handle(game.eval('{ "recin", 2, "-301", from = 3 }'))
    assert _mown(game) == [("-301", 2), ("-301", 3)]
    assert _owner(game) == 3


def test_a_parked_claim_is_settled_at_once_and_not_again_on_replay(game):
    m = _machines(game, 1, loaded=True)
    game.run('PARK_NEXT = true HIDDEN = true')       # not indexed yet
    m.handle(game.eval('{ "recin", 1, "-301", from = 2 }'))
    assert _mown(game) == [("-301", 2)]
    game.run('HIDDEN = false')
    # A later claim arrives (found) before the parked one is replayed.
    m.handle(game.eval('{ "recin", 2, "-301", from = 3 }'))
    assert _mown(game) == [("-301", 2), ("-301", 3)]
    game.run('PARKED[1]()')
    assert _mown(game) == [("-301", 2), ("-301", 3)]
    # The host's ledger follows the order it settled, not the replay.
    assert _owner(game) == 3


def test_a_parked_claim_for_a_machine_found_on_replay_sets_the_host_owner(game):
    m = _machines(game, 1, loaded=True)
    game.run('PARK_NEXT = true HIDDEN = true')
    m.handle(game.eval('{ "recin", 1, "-301", from = 2 }'))
    assert _owner(game) is None
    game.run('HIDDEN = false')
    game.run('PARKED[1]()')
    assert _mown(game) == [("-301", 2)]
    assert _owner(game) == 2


def test_guest_sends_no_mown_and_takes_the_hosts_word(game):
    m = _machines(game, 2, loaded=True)
    m.handle(game.eval('{ "fabq", 1, "-301", "/Game/I.Steel", "1", from = 3 }'))
    m.handle(game.eval('{ "recin", 2, "-301", from = 3 }'))
    assert _mown(game) == []
    assert _owner(game) == 3
    m.handle(game.eval('{ "mown", 3, "-301", "2", from = 1 }'))
    assert _owner(game) == 2


def _watch(game, me_at=300):
    """A guest (slot 2) next to a fabricator whose queue is QUEUE: a list of
    {item path, count, dependency}."""
    net = game.require("net")
    net.init("main")
    game.write_in("steam|0|slot|2|8\n")
    net.receive()
    game.run('''
        local function name(s) return { ToString = function() return s end } end
        local function at(x) return function() return { X = x, Y = 0, Z = 0 } end end
        QUEUE = {}
        local function item(p) return { GetFullName = function() return "VoyageItem " .. p end } end
        FABC = { IsValid = function() return true end, GetFullName = function() return "C /Game/P.Fab.FC" end,
                 GetQueueLength = function() return #QUEUE end }
        FABC.ItemQueue = setmetatable({ GetArrayNum = function() return #QUEUE end }, { __index = function(_, i)
            local e = QUEUE[i]
            return e and { Item = item(e[1]), Count = e[2], bIsDependency = e[3] == true }
        end })
        FAB = { IsValid = function() return true end, K2_GetActorLocation = at(0),
                GetFullName = function() return "BP_Fab_C /Game/P.Fab" end,
                GetFName = function() return name("Fab") end, IsA = function() return false end,
                GetClass = function() return { GetFName = function() return name("BP_Fab_C") end } end }
        FABC.GetOwner = function() return FAB end
        StaticFindObject = function(path)
            if path == "/Game/P.Fab" then return FAB elseif path == "/Game/P.Fab.FC" then return FABC end
            return { path = path }
        end
        FindObjects = function(_, cls) if cls == "VoyageFabricatorComponent" then return { FABC } end return {} end
        HOOKS = {}
        RegisterHook = function(name, fn) HOOKS[name] = fn end
        package.loaded.slots = { take = function() return true end }
        SENT, LOG = {}, {}
        CLOCK = 0
        local fakeNet = setmetatable({ send = function(...) SENT[#SENT + 1] = { ... } end }, { __index = package.loaded.net })
        local pc = { Pawn = { K2_GetActorLocation = at(%d) } }
        package.loaded.machines = nil
        MACH = require("machines")
        MACH.init(fakeNet, function(fmt, ...) LOG[#LOG + 1] = string.format(fmt, ...) end, function() return pc end,
            function() return CLOCK end,
            { findById = function() return nil end, wire = function(id) return id end, parkIfUnsure = function() return false end },
            { idOfActor = function() return "-301" end, modulesNamed = function() return {} end }, false)
        function step() CLOCK = CLOCK + 5 MACH.tick() end
        function fabq()
            local out = {}
            for _, s in ipairs(SENT) do if s[1] == "fabq" then out[#out + 1] = s[3] .. " x" .. s[4] end end
            return table.concat(out, ",")
        end
    ''' % me_at)


def test_a_queue_the_hook_missed_is_sent_as_this_players(game):
    """Report 20261211-225431: a guest queued ammo at the screen, no QueueItem
    hook call in his game, so nothing reached the host."""
    _watch(game)
    game.run('QUEUE = { { "/Game/Ammo.DA_Old", 2 } } step()')   # the save's queue: baseline
    assert game.eval("fabq()") == ""
    game.run('QUEUE = { { "/Game/Ammo.DA_Old", 2 }, { "/Game/Ammo.DA_Ammo", 1 }, { "/Game/P.DA_Dep", 4, true } } step()')
    assert game.eval("fabq()") == "/Game/Ammo.DA_Ammo x1"
    assert _owner(game) == 2
    # Queued again: the same entry grows.
    game.run('QUEUE[2][2] = 6 step()')
    assert game.eval("fabq()") == "/Game/Ammo.DA_Ammo x1,/Game/Ammo.DA_Ammo x5"
    # Made (the count goes down): nothing sent.
    game.run('QUEUE[2][2] = 3 step()')
    assert game.eval("fabq()") == "/Game/Ammo.DA_Ammo x1,/Game/Ammo.DA_Ammo x5"


def test_a_queue_the_hook_saw_is_not_sent_twice(game):
    _watch(game)
    game.run('step()')
    game.run('''
        local function box(v) return { get = function() return v end } end
        local it = { GetFullName = function() return "VoyageItem /Game/Ammo.DA_Ammo" end,
                     GetFName = function() return { ToString = function() return "DA_Ammo" end } end }
        HOOKS["/Script/Voyage.VoyageFabricatorComponent:QueueItem"](box(FABC), box(it), box(2))
        QUEUE = { { "/Game/Ammo.DA_Ammo", 2 } }
        step()
    ''')
    assert game.eval("fabq()") == "/Game/Ammo.DA_Ammo x2"


def test_far_from_the_fabricator_its_queue_is_not_watched(game):
    _watch(game, me_at=10000)
    game.run('step() QUEUE = { { "/Game/Ammo.DA_Ammo", 1 } } step()')
    assert game.eval("fabq()") == ""
