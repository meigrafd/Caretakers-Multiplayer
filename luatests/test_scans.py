"""scans.lua: an item one player scanned counts as scanned for everyone, so
each game's own quest logic finishes the scan task (user 2026-12-18: a guest
scanned the electro triode, the others had to scan it again)."""

SETUP = r'''
sent, logs = {}, {}
NET = { send = function(...) sent[#sent + 1] = table.concat({ ... }, "|") end }
PC = { IsValid = function() return true end, GetAddress = function() return 100 end }
OTHER = { IsValid = function() return true end, GetAddress = function() return 200 end }
local function obj(full, extra)
    local o = extra or {}
    o.IsValid = function() return true end
    o.GetFullName = function() return full end
    return o
end
ITEMS = {}
function addItem(name)
    local path = "/Game/I/" .. name .. "." .. name
    ITEMS[path] = obj("VoyageItem " .. path, { path = path })
    return ITEMS[path]
end
SCANNED, marks = {}, {}
GAME_LIB = { IsValid = function() return true end }
function GAME_LIB:HasItemBeenScanned(pc, item) assert(pc == PC) return SCANNED[item.path] == true end
function GAME_LIB:MarkItemScanned(pc, item, notify)
    assert(pc == PC)
    marks[#marks + 1] = item.path .. "|" .. tostring(notify)
    SCANNED[item.path] = true
end
MISC_LIB = { GetVoyagePersistentId = function(_, comp) return comp.id end }
PERSISTENT = {}
-- A scanned component: its actor has a persistent component with this id.
function scanned(id)
    local actor = obj("Actor a", { GetComponentByClass = function(_, cls)
        assert(cls == PERSISTENT)
        return id and obj("Comp c", { id = id }) or nil
    end })
    return obj("Mesh m", { GetOwner = function() return actor end })
end
function StaticFindObject(p)
    if p:find("VoyageGameplayBlueprintFunctionLibrary", 1, true) then return GAME_LIB end
    if p:find("VoyageMiscBlueprintFunctionLibrary", 1, true) then return MISC_LIB end
    if p == "/Script/Voyage.VoyagePersistentActorComponent" then return PERSISTENT end
    if p:find(":OnScanCompleted", 1, true) then
        return TOOL_LOADED and { IsValid = function() return true end, GetAddress = function() return TOOL_ADDR end } or nil
    end
    return ITEMS[p]
end
TOOL_LOADED, TOOL_ADDR, HOOKS, HAS_HOOKS = true, 7, 0, true
package.loaded.native = { hooks = function() return HAS_HOOKS end,
    onCall = function(path, fn) assert(path:match(":OnScanCompleted$")) HOOKS = HOOKS + 1 onScan = fn return true end }
mirrored = 0
package.loaded.prog = { mirrored = function(fn) mirrored = mirrored + 1 return fn() end }
function tool(item, object, owner)
    return obj("BP_Equipment_ScanTool_C t", { ScanItem = item, ScanObject = object,
        GetOwnerController = function() return owner or PC end })
end
-- The running quest logic: quest objects with their logic instances.
QUESTS = {}
local function map(t)
    return { ForEach = function(_, fn) for k, v in pairs(t) do fn({ get = function() return k end }, { get = function() return v end }) end end }
end
function logic(quest, cls, fields)
    local l = obj(cls .. " l", fields)
    l.GetClass = function() return { GetFName = function() return { ToString = function() return cls end } end } end
    if l.ScannedPersistentIDs then
        local ids = l.ScannedPersistentIDs
        l.ScannedPersistentIDs = setmetatable({
            ForEach = function(_, fn) for i, v in ipairs(ids) do fn(i, { get = function() return v end }) end end,
            GetArrayNum = function() return #ids end, list = ids,
        }, { __newindex = function(_, i, v) assert(i == #ids + 1) ids[i] = v end })
    end
    QUESTS[quest] = QUESTS[quest] or obj("VoyageQuestObject q", { logics = {} })
    QUESTS[quest].logics[#QUESTS[quest].logics + 1] = l
    QUESTS[quest].BlueprintLogicInstances = map(QUESTS[quest].logics)
    return l
end
SUB = { IsValid = function() return true end, QuestObjects = { ForEach = function(_, fn)
    for _, q in pairs(QUESTS) do fn({ get = function() return 0 end }, { get = function() return q end }) end
end } }
FindFirstOf = function(cls) if cls == "VoyageQuestSubsystem" then return SUB end end
scans = require("scans")
scans.init(NET, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end, function() return PC end)
function msg(from, ...)
    local m = { "scan", "1", ... }
    m.from = from
    return scans.handle(m)
end
'''

TRIODE = "/Game/I/Triode.Triode"


def _setup(game):
    game.run(SETUP)
    game.run('triode = addItem("Triode") swarm = addItem("Swarm")')


def test_the_scanner_is_hooked_once_through_the_dll(game):
    _setup(game)
    game.run('TOOL_LOADED = false scans.tick(1) scans.tick(3)')
    assert game.eval('HOOKS') == 0                          # no scanner in the world yet
    game.run('TOOL_LOADED = true scans.tick(4) scans.tick(7) scans.tick(20)')
    assert game.eval('HOOKS') == 1
    game.run('scans.reset() scans.tick(30)')                # the next world, the class still loaded
    assert game.eval('HOOKS') == 1
    game.run('TOOL_ADDR = 8 scans.reset() scans.tick(40)')  # loaded anew at another place
    assert game.eval('HOOKS') == 2


def test_without_the_dlls_hooks_it_says_so_once(game):
    _setup(game)
    game.run('HAS_HOOKS = false scans.tick(1) scans.tick(10) scans.tick(20)')
    assert game.eval('HOOKS') == 0
    assert [l for l in game.eval('logs').values() if "not shared" in l] == ["scans: not heard without the DLL's hooks, not shared"]


def test_an_own_scan_is_sent_with_what_was_scanned(game):
    _setup(game)
    game.run('scans.tick(1) onScan(tool(triode, scanned(4711)))')
    assert list(game.eval('sent').values()) == ["scan|%s|4711" % TRIODE]
    game.run('onScan(tool(triode, scanned(nil))) onScan(tool(triode, nil))')   # nothing persistent, no object
    assert list(game.eval('sent').values())[1:] == ["scan|%s|0" % TRIODE] * 2


def test_another_characters_scanner_is_not_sent(game):
    _setup(game)
    game.run('scans.tick(1) onScan(tool(triode, scanned(1), OTHER))')
    game.run('onScan(tool(nil, nil))')                      # a scanner without an item
    assert game.eval('#sent') == 0


def test_a_scan_of_another_player_is_marked_here_and_not_sent_back(game):
    _setup(game)
    assert game.eval('msg(2, "%s", "0")' % TRIODE) is True
    assert list(game.eval('marks').values()) == [TRIODE + "|false"]   # without the note
    assert game.eval('mirrored') == 1                       # its exp is not this player's gain
    assert game.eval('#sent') == 0
    game.run('msg(3, "%s", "0")' % TRIODE)                  # a third player's scan of the same item
    assert game.eval('#marks') == 1
    assert any("scanned by player 2, marked as scanned here" in l for l in game.eval('logs').values())


def test_an_item_not_here_and_other_kinds_are_left_alone(game):
    _setup(game)
    game.run('msg(2, "/Game/I/Nope.Nope", "0")')
    assert game.eval('#marks') == 0
    assert any("not found here" in l for l in game.eval('logs').values())
    assert game.eval('scans.handle({ "vault", "1", "x", from = 2 })') is False


def test_the_first_scan_mission_is_told(game):
    _setup(game)
    game.run('first = logic("Build", "BP_QuestLogic_ScanObject_C", { IsInitialScanQuest = true, InitialScanCompleted = false, NumScanRequired = 1 })')
    game.run('other = logic("Build", "BP_QuestLogic_And_C", { IsInitialScanQuest = true, InitialScanCompleted = false, NumScanRequired = 1 })')
    game.run('msg(2, "%s", "0")' % TRIODE)
    assert game.eval('first.InitialScanCompleted') is True
    assert game.eval('other.InitialScanCompleted') is False  # not a scan logic: untouched


def test_the_players_count_a_mission_of_several_scans_together(game):
    _setup(game)
    game.run('many = logic("Hearts", "BP_QuestLogic_ScanObject_C", { IsInitialScanQuest = false, NumScanRequired = 10, Item = swarm, ScannedPersistentIDs = { 5 } })')
    game.run('one = logic("Triode", "BP_QuestLogic_ScanObject_C", { IsInitialScanQuest = false, NumScanRequired = 1, Item = triode, ScannedPersistentIDs = {} })')
    game.run('wrong = logic("Else", "BP_QuestLogic_ScanObject_C", { IsInitialScanQuest = false, NumScanRequired = 3, Item = triode, ScannedPersistentIDs = {} })')
    game.run('msg(2, "/Game/I/Swarm.Swarm", "77") msg(2, "/Game/I/Swarm.Swarm", "77") msg(3, "/Game/I/Swarm.Swarm", "5")')
    assert list(game.eval('many.ScannedPersistentIDs.list').values()) == [5, 77]
    game.run('msg(3, "/Game/I/Swarm.Swarm", "0")')          # scanned something without an id
    assert game.eval('#many.ScannedPersistentIDs.list') == 2
    assert game.eval('#one.ScannedPersistentIDs.list') == 0 and game.eval('#wrong.ScannedPersistentIDs.list') == 0
    assert any("quest logic: 2 of 10" in l for l in game.eval('logs').values())
    assert list(game.eval('marks').values()) == ["/Game/I/Swarm.Swarm|false"]


def test_a_quest_system_that_cannot_be_read_still_leaves_the_item_marked(game):
    _setup(game)
    game.run('SUB.QuestObjects = { ForEach = function() error("gone") end }')
    game.run('msg(2, "%s", "0")' % TRIODE)
    assert game.eval('#marks') == 1
    assert any("quest logic not told" in l for l in game.eval('logs').values())
