"""machines.lua, the inventories a fabricator takes from (inventoriesFor):
the game's CurrentInventories and CurrentVaults are arrays of weak pointers.

Host's log 2026-12-20, 01:11:16, a guest's job mirrored at the host:
  pcall error machines.lua:234: [push_weakobjectproperty] Error:
  pcall error machines.lua:223: attempt to call a TrivialObject value (method 'Get')
  machines: an entry in the fabricator's inventory list could not be read, 31 inventories found
UE4SS's ForEach cannot hand out a weak pointer (Operation::GetParam is not
supported), so it failed at the first element of such an array, every time;
all 31 had been read one by one, and the error line was written all the same.

The arrays here behave as UE4SS's do: ForEach throws, [i] gives the weak
pointer, whose Get gives the inventory, a dead one for an entry that is gone.
main.lua writes the first failed pcall of each place into the log, so the
failed ones are counted."""


def _setup(game, inventories, vaults, pawn=1):
    net = game.require("net")
    net.init("main")
    game.write_in("steam|0|slot|1|8\n")
    net.receive()
    game.run('''
        local function name(s) return { ToString = function() return s end } end
        local addr = 0
        function inv(label, alive)
            addr = addr + 1
            local a = addr
            return { label = label, IsValid = function() return alive ~= false end, GetAddress = function() return a end }
        end
        -- A weak pointer as UE4SS gives it: Get and get, nothing else.
        local function weak(o) return { Get = function() return o end, get = function() return o end } end
        function weakArray(list)
            local t = { GetArrayNum = function() return #list end,
                ForEach = function() error("[push_weakobjectproperty] Error:\\n Operation::GetParam is not supported\\n    Operation: GetParam") end }
            return setmetatable(t, { __index = function(_, i) if list[i] ~= nil then return weak(list[i]) end end })
        end
        INVS, VAULTS, OWN = {}, {}, {}
        for i = 1, %d do INVS[i] = inv("box" .. i) end
        for i = 1, %d do VAULTS[i] = inv("vault" .. i) end
        for i = 1, %d do OWN[i] = inv("own" .. i) end
        StaticFindObject = function(path) return { path = path } end
        QUEUED = 0
        FABC = { IsValid = function() return true end, GetQueueLength = function() return QUEUED end,
                 GetFullName = function() return "C /Game/P.Fab.FC" end,
                 ItemQueue = { GetArrayNum = function() return 0 end },
                 QueueItem = function() QUEUED = QUEUED + 1 end,
                 CurrentInventories = weakArray(INVS), CurrentVaults = weakArray(VAULTS) }
        MILL = { IsValid = function() return true end,
                 GetFullName = function() return "BP_Fab_C /Game/P.Fab" end,
                 GetFName = function() return name("Fab") end,
                 IsA = function() return false end,
                 GetClass = function() return { GetFName = function() return name("BP_Fab_C") end } end,
                 GetComponentByClass = function() return FABC end }
        local comp = { IsValid = function() return true end, GetOwner = function() return MILL end }
        -- The player's own inventories come as values with a get, as the game's lists do.
        local pawnInvs = {}
        for i, o in ipairs(OWN) do pawnInvs[i] = { get = function() return o end } end
        local pc = { Pawn = { K2_GetComponentsByClass = function() return pawnInvs end },
                     GetInventoryComponent = function() return OWN[1] end }
        COUNTED = {}
        -- The module's error, warning and info lines (log.of); its debug lines go elsewhere.
        SENT, LOG = {}, {}
        local fakeNet = setmetatable({ send = function(...) SENT[#SENT + 1] = { ... } end }, { __index = package.loaded.net })
        MACH = require("machines")
        MACH.init(fakeNet, function(fmt, ...) LOG[#LOG + 1] = string.format(fmt, ...) end, function() return pc end, os.clock,
            { findById = function(id) if id == "-301" then return comp end end, wire = function(id) return id end,
              parkIfUnsure = function() return false end },
            { idOfActor = function() return "-301" end, loadItem = function() return { GetFullName = function() return "VoyageItem /Game/I.Steel" end } end,
              counts = function(i) COUNTED[#COUNTED + 1] = i.label return {} end,
              diff = function() return {}, false end, apply = function() end }, true)
        failed = {}
        local raw = pcall
        pcall = function(f, ...)
            local r = table.pack(raw(f, ...))
            if not r[1] then failed[#failed + 1] = tostring(r[2]) end
            return table.unpack(r, 1, r.n)
        end
    ''' % (inventories, vaults, pawn))
    return game.require("machines")


def _counted(game):
    # Each inventory is counted before the job and after it.
    return sorted(set(game.eval("COUNTED").values()))


def _lines(game):
    return list(game.eval("LOG").values())


def _failed(game):
    return list(game.eval("failed").values())


def test_every_inventory_is_read_and_nothing_fails(game):
    m = _setup(game, inventories=3, vaults=2)
    m.handle(game.eval('{ "fabq", 1, "-301", "/Game/I.Steel", "1", from = 2 }'))
    assert _counted(game) == ["box1", "box2", "box3", "own1", "vault1", "vault2"]
    assert game.eval("QUEUED") == 1
    assert _lines(game) == []
    assert _failed(game) == []


def test_an_inventory_that_is_gone_is_left_out_without_an_error(game):
    m = _setup(game, inventories=3, vaults=1)
    game.run('INVS[2] = inv("gone", false)')
    m.handle(game.eval('{ "fabq", 1, "-301", "/Game/I.Steel", "1", from = 2 }'))
    assert _counted(game) == ["box1", "box3", "own1", "vault1"]
    assert _lines(game) == [] and _failed(game) == []


def test_an_inventory_in_both_lists_is_counted_once(game):
    m = _setup(game, inventories=2, vaults=1)
    game.run('VAULTS[1] = INVS[2] COUNTED = {}')
    m.handle(game.eval('{ "fabq", 1, "-301", "/Game/I.Steel", "1", from = 2 }'))
    assert list(game.eval("COUNTED").values()).count("box2") == 2   # before and after, not four times


def test_an_element_that_cannot_be_read_is_said_with_its_reason(game):
    m = _setup(game, inventories=3, vaults=0)
    game.run('''
        local real = getmetatable(FABC.CurrentInventories).__index
        getmetatable(FABC.CurrentInventories).__index = function(t, i)
            if i == 2 then error("[push_weakobjectproperty] Error:\\n data pointer is nullptr\\n    Operation: Get") end
            return real(t, i)
        end''')
    m.handle(game.eval('{ "fabq", 1, "-301", "/Game/I.Steel", "1", from = 2 }'))
    assert _counted(game) == ["box1", "box3", "own1"]
    errors = _lines(game)
    assert len(errors) == 1
    assert "1 of the fabricator's inventories could not be read, 3 found" in errors[0]
    assert "CurrentInventories[2]" in errors[0] and "data pointer is nullptr" in errors[0]
