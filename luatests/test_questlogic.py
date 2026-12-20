"""questlogic.lua: mission tasks whose progress is a count or a flag inside
the running logic object, fed by an event only the acting player's game gets
(a part recycled, a consumable used). The others' logic is raised to it."""

SETUP = r'''
sent, logs = {}, {}
NET = { send = function(...) sent[#sent + 1] = table.concat({ ... }, "|") end }
PC = { IsValid = function() return true end }
local nextAddr = 0
local function obj(full, extra)
    local o = extra or {}
    nextAddr = nextAddr + 1
    local addr = nextAddr
    o.IsValid = function() return true end
    o.GetFullName = function() return full end
    o.GetAddress = function() return addr end
    return o
end
ITEMS = {}
function addItem(name)
    local path = "/Game/I/" .. name .. "." .. name
    ITEMS[path] = obj("VoyageItem " .. path, { path = path })
    return ITEMS[path]
end
LOADED, ADDR, HOOKS, HAS_HOOKS, fns = {}, {}, {}, true, {}
function StaticFindObject(p)
    local cls, fn = p:match("%.([%w_]+):([%w_]+)$")
    if cls then
        if not LOADED[cls] then return nil end
        return { IsValid = function() return true end, GetAddress = function() return ADDR[cls] or 1 end }
    end
    return ITEMS[p]
end
package.loaded.native = { hooks = function() return HAS_HOOKS end,
    onCall = function(path, fn)
        local cls = path:match("%.([%w_]+):")
        HOOKS[cls] = (HOOKS[cls] or 0) + 1
        fns[cls] = fn
        return true
    end }
local function map(pairsOf)
    return { ForEach = function(_, fn) for _, e in ipairs(pairsOf()) do fn({ get = function() return e[1] end }, { get = function() return e[2] end }) end end }
end
QUESTS = {}     -- name -> { key -> logic }
function logic(quest, key, cls, fields)
    local l = obj(cls .. " l", fields)
    l.GetClass = function() return { GetFName = function() return { ToString = function() return cls end } end } end
    if cls == "BP_QuestLogic_UseConsumable_C" then
        l.used = {}     -- item -> n
        l.UsedItems = map(function() local t = {} for it, n in pairs(l.used) do t[#t + 1] = { it, n } end return t end)
        function l:OnItemUsed(pc, item) assert(pc == PC) self.used[item] = (self.used[item] or 0) + 1 end
    end
    QUESTS[quest] = QUESTS[quest] or {}
    QUESTS[quest][key] = l
    return l
end
SUB = { IsValid = function() return true end, QuestObjects = map(function()
    local t = {}
    for name, logics in pairs(QUESTS) do
        t[#t + 1] = { { PrimaryAssetName = { ToString = function() return name end } },
            obj("VoyageQuestObject q", { BlueprintLogicInstances = map(function()
                local l = {}
                for key, o in pairs(logics) do l[#l + 1] = { { ToString = function() return key end }, o } end
                return l
            end) }) }
    end
    return t
end) }
FindFirstOf = function(cls) if cls == "VoyageQuestSubsystem" then return SUB end end
ql = require("questlogic")
ql.init(NET, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end, function() return PC end)
function msg(from, ...)
    local m = { "qlogic", "1", ... }
    m.from = from
    return ql.handle(m)
end
function load(cls) LOADED[cls] = true end
RECYCLE, USE = "BP_QuestLogic_RecycleItem_C", "BP_QuestLogic_UseConsumable_C"
'''


def _setup(game):
    game.run(SETUP)


def test_each_class_is_hooked_once_when_it_is_loaded(game):
    _setup(game)
    game.run('ql.tick(1) ql.tick(5) ql.tick(12)')
    assert game.eval('next(HOOKS) == nil')                  # no quest uses them yet
    game.run('load(RECYCLE) ql.tick(13) ql.tick(23) ql.tick(40)')
    assert dict(game.eval('HOOKS').items()) == {"BP_QuestLogic_RecycleItem_C": 1}
    game.run('ql.reset() ql.tick(50)')                      # the next world, the class still loaded
    assert game.eval('HOOKS[RECYCLE]') == 1
    game.run('ADDR[RECYCLE] = 9 ql.reset() ql.tick(60)')    # loaded anew at another place
    assert game.eval('HOOKS[RECYCLE]') == 2


def test_without_the_dlls_hooks_it_says_so_once(game):
    _setup(game)
    game.run('HAS_HOOKS = false load(RECYCLE) ql.tick(1) ql.tick(20) ql.reset() ql.tick(40)')
    assert game.eval('next(HOOKS) == nil')
    assert len([l for l in game.eval('logs').values() if "counts not shared" in l]) == 1


def test_a_count_is_sent_when_it_changes_and_only_then(game):
    _setup(game)
    game.run('load(RECYCLE) l = logic("Q_Recycle", "T2_0", RECYCLE, { TotalRecycled = 0 }) ql.tick(1)')
    game.run('fns[RECYCLE](l) fns[RECYCLE](l)')             # other quest events: nothing counted
    assert game.eval('#sent') == 0
    game.run('l.TotalRecycled = 1 fns[RECYCLE](l) fns[RECYCLE](l)')
    assert list(game.eval('sent').values()) == ["qlogic|Q_Recycle|T2_0|BP_QuestLogic_RecycleItem_C|TotalRecycled=1"]
    game.run('l.TotalRecycled = 2 fns[RECYCLE](l)')
    assert game.eval('#sent') == 2


def test_a_logic_of_no_running_quest_is_not_sent(game):
    _setup(game)
    game.run('load(RECYCLE) ql.tick(1) logic("Q", "K", RECYCLE, { TotalRecycled = 0 })')
    game.run('stray = logic("X", "K", RECYCLE, { TotalRecycled = 3 }) QUESTS.X = nil fns[RECYCLE](stray)')
    assert game.eval('#sent') == 0


def test_another_players_count_raises_this_games_and_is_not_sent_back(game):
    _setup(game)
    game.run('load(RECYCLE) l = logic("Q", "K", RECYCLE, { TotalRecycled = 1 }) ql.tick(1)')
    game.run('other = logic("Q", "K2", RECYCLE, { TotalRecycled = 0 })')
    assert game.eval('msg(2, "Q", "K", RECYCLE, "TotalRecycled=3")') is True
    assert game.eval('l.TotalRecycled') == 3 and game.eval('other.TotalRecycled') == 0
    game.run('fns[RECYCLE](l)')                             # the next event here finds nothing new
    assert game.eval('#sent') == 0
    game.run('msg(3, "Q", "K", RECYCLE, "TotalRecycled=2")')  # a lower count never takes anything away
    assert game.eval('l.TotalRecycled') == 3
    assert any("told by player 2: TotalRecycled 1 -> 3" in l for l in game.eval('logs').values())


def test_a_flag_once_set_stays_set(game):
    _setup(game)
    game.run('C = "BP_QuestLogic_RocketItemsCollected_C" l = logic("Q", "K", C, { AllItemsFound = false, HasCollectedAllItems = false })')
    game.run('msg(2, "Q", "K", C, "AllItemsFound=1,HasCollectedAllItems=1")')
    assert game.eval('l.AllItemsFound') is True and game.eval('l.HasCollectedAllItems') is True
    game.run('msg(3, "Q", "K", C, "AllItemsFound=0,HasCollectedAllItems=0")')
    assert game.eval('l.HasCollectedAllItems') is True
    game.run('load(C) ql.tick(1) l2 = logic("Q2", "K", C, { AllItemsFound = true, HasCollectedAllItems = true }) fns[C](l2)')
    assert list(game.eval('sent').values()) == ["qlogic|Q2|K|%s|AllItemsFound=1,HasCollectedAllItems=1" % "BP_QuestLogic_RocketItemsCollected_C"]


def test_used_consumables_are_told_through_the_games_own_handler(game):
    _setup(game)
    game.run('pill = addItem("Pill") drink = addItem("Drink") load(USE) ql.tick(1)')
    game.run('l = logic("Q", "K", USE, {}) l.used[pill] = 1 fns[USE](l)')
    assert list(game.eval('sent').values()) == ["qlogic|Q|K|BP_QuestLogic_UseConsumable_C|/Game/I/Pill.Pill=1"]
    game.run('msg(2, "Q", "K", USE, "/Game/I/Pill.Pill=3,/Game/I/Drink.Drink=1,/Game/I/Nope.Nope=2")')
    assert game.eval('l.used[pill]') == 3 and game.eval('l.used[drink]') == 1
    game.run('msg(2, "Q", "K", USE, "/Game/I/Pill.Pill=3,/Game/I/Drink.Drink=1")')   # the same again: no use added
    assert game.eval('l.used[pill]') == 3
    game.run('fns[USE](l)')
    assert game.eval('#sent') == 1                          # what came from the other is not sent back


def test_a_logic_not_running_here_yet_is_told_when_it_runs(game):
    _setup(game)
    game.run('msg(2, "Later", "K", RECYCLE, "TotalRecycled=2") ql.tick(1)')
    game.run('l = logic("Later", "K", RECYCLE, { TotalRecycled = 0 }) ql.tick(5)')
    assert game.eval('l.TotalRecycled') == 0                # not looked at every tick
    game.run('ql.tick(12)')
    assert game.eval('l.TotalRecycled') == 2
    game.run('l.TotalRecycled = 0 ql.tick(30)')             # told once, not again
    assert game.eval('l.TotalRecycled') == 0


def test_a_wrong_class_or_kind_changes_nothing(game):
    _setup(game)
    game.run('l = logic("Q", "K", RECYCLE, { TotalRecycled = 0, FinishCount = 0 })')
    assert game.eval('msg(2, "Q", "K", "BP_QuestLogic_IsFabricating_C", "FinishCount=5")') is True
    assert game.eval('msg(2, "Q", "K", "BP_Something_C", "TotalRecycled=5")') is True
    assert game.eval('l.TotalRecycled') == 0 and game.eval('l.FinishCount') == 0
    assert game.eval('ql.handle({ "scan", "1", "x", from = 2 })') is False
