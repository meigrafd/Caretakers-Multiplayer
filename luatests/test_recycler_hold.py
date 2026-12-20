"""Recyclers: one game works, the others are held by the game's own gate (the
actor tag "Recycling", which CanStartRecycling asks for), and the input put in
at the screen is a container shared by boxes.lua. Two players at one recycler,
each with input of their own, took the job from each other every half second
and emptied each other's output (report 20261218-211521)."""
from test_machines import _machines
from test_boxes_rebase import _start, X

REC = r'''
local function name(s) return { ToString = function() return s end } end
FName = function(s) return s end
TAGS = { "NoWeld", "PersistentRuntime" }
local tags = setmetatable({}, {
    __len = function() return #TAGS end,
    __newindex = function(_, i, v) assert(i == #TAGS + 1, "tags are appended") TAGS[i] = v end,
    __index = { ForEach = function(_, fn) for i, v in ipairs(TAGS) do fn(i, { get = function() return name(v) end }) end end,
                Empty = function() TAGS = {} end },
})
HIDDEN_ITEMS, CLEARED, SCREEN_CLEARED = 0, 0, 0
HID = { IsValid = function() return true end, GetAddress = function() return 71 end,
        GetTotalNumItems = function() return HIDDEN_ITEMS end,
        ClearItems = function() HIDDEN_ITEMS = 0 CLEARED = CLEARED + 1 end }
SCREEN = { IsValid = function() return true end, GetAddress = function() return 72 end,
           ClearItems = function() SCREEN_CLEARED = SCREEN_CLEARED + 1 end }
RECY = { Tags = tags, HiddenPhysicalRecycleInventory = HID, VoyageBaseInventory = SCREEN,
         IsValid = function() return true end,
         GetFullName = function() return "BP_Module_Recycler_C /Game/P.Rec" end,
         GetFName = function() return name("Rec") end,
         GetClass = function() return { GetFName = function() return name(CLASS or "BP_Module_Recycler_C") end } end }
function leader(slot) package.loaded.zone = { leader = function() return slot end } end
function held() for _, t in ipairs(TAGS) do if t == "Recycling" then return true end end return false end
'''


def test_the_copy_that_does_not_work_is_held_and_freed_when_it_works(game):
    _machines(game, 2)
    game.run(REC)
    game.run('leader(1) MACH.holdRecycler(RECY)')
    assert game.eval('held()') is True and game.eval('#TAGS') == 3
    game.run('n = #LOG MACH.holdRecycler(RECY) MACH.holdRecycler(RECY)')        # written once only
    assert game.eval('#TAGS') == 3 and game.eval('#LOG - n') == 0
    game.run('leader(2) MACH.holdRecycler(RECY)')                               # this game works now
    assert game.eval('held()') is False
    assert list(game.eval('TAGS').values()) == ["NoWeld", "PersistentRuntime"]
    assert game.eval('MACH.HOLD.held') == 1 and game.eval('MACH.HOLD.freed') == 1
    game.run('package.loaded.zone = nil')


def test_what_was_thrown_into_a_held_copy_is_emptied_and_the_working_copy_keeps_it(game):
    _machines(game, 2)
    game.run(REC)
    game.run('leader(1) HIDDEN_ITEMS = 3 MACH.holdRecycler(RECY)')
    assert game.eval('CLEARED') == 1 and game.eval('HIDDEN_ITEMS') == 0
    game.run('leader(2) HIDDEN_ITEMS = 3 MACH.holdRecycler(RECY)')
    assert game.eval('CLEARED') == 1 and game.eval('HIDDEN_ITEMS') == 3
    assert game.eval('SCREEN_CLEARED') == 0                                     # the shared input is never emptied
    game.run('package.loaded.zone = nil')


def test_another_machine_is_never_given_the_tag(game):
    _machines(game, 2)
    game.run(REC)
    game.run('CLASS = "BP_Module_Fabricator_C" leader(1) MACH.holdRecycler(RECY)')
    assert game.eval('held()') is False and game.eval('#TAGS') == 2
    game.run('package.loaded.zone = nil')


def test_a_copy_that_starts_all_the_same_is_held_and_claims_nothing(game):
    game.run('HOOKS = {} RegisterHook = function(path, fn) HOOKS[path:match("[^:]+$")] = fn return true end')
    m = _machines(game, 2)
    game.run(REC)
    game.run(WITH_LIST + 'leader(1) MACH.tick()')
    assert game.eval('held()') is True                                          # held when the list of machines is made
    game.run('TAGS = { "NoWeld" }')
    game.run('''
        local ctx = { get = function() return RECY end }
        HIDDEN_ITEMS = 2
        HOOKS.RecycleFromInventory(ctx, { get = function() return HID end })
    ''')
    assert game.eval('held()') is True and game.eval('HIDDEN_ITEMS') == 0
    game.run('HOOKS.RecycleFromInventory({ get = function() return RECY end }, { get = function() return SCREEN end })')
    assert game.eval('SCREEN_CLEARED') == 0
    game.run('leader(2) HIDDEN_ITEMS = 2 HOOKS.RecycleFromInventory({ get = function() return RECY end }, { get = function() return HID end })')
    assert game.eval('HIDDEN_ITEMS') == 2 and game.eval('held()') is True      # the working game's call touches nothing
    assert not any(game.eval('SENT[%d][1]' % i) in ("recin", "mown") for i in range(1, int(game.eval('#SENT')) + 1))
    game.run('package.loaded.zone = nil')


WITH_LIST = r'''
local i = 1
while true do
    local n, v = debug.getupvalue(MACH.init, i)
    if not n then break end
    if n == "boxes" then v.modulesNamed = function(match) assert(match == "Recycler") return { RECY } end end
    i = i + 1
end
'''

BOX_AS_RECYCLER = r'''
other = inventory("Other", 100)
owner.VoyageBaseInventory = box
function owner:GetComponentByClass() return other end
function owner:GetClass()
    return { GetFName = function() return { ToString = function() return "BP_Module_Recycler_C" end } end }
end
seen = 0
boxes.onRecycler = function(o) assert(o == owner) seen = seen + 1 end
'''


def test_a_recyclers_screen_input_is_shared_like_a_crate():
    """What one player puts in is in every game's recycler, and what the
    working game eats leaves every game's."""
    w = _start(3, {X: 2}, {2: {X: 3}})
    for s in w.players:
        w[s].run(BOX_AS_RECYCLER)
    w[2].put(X)
    w[2].tick()
    w.settle()
    assert [w[s].box(X) for s in (1, 2, 3)] == [3, 3, 3]
    assert w[1].lua.eval('seen') > 0 and w[3].lua.eval('seen') > 0      # machines.lua is told before the input is touched
    w[1].take(X)                                                         # the working game eats one
    w[1].tick()
    w.settle()
    assert [w[s].box(X) for s in (1, 2, 3)] == [2, 2, 2]


def test_of_a_recyclers_three_inventories_only_the_screens_is_a_container():
    """Found anew after a reset: the scan takes the screen's input, not the
    hidden intake or the output, and an undone change goes back to the
    backpack (a recycler has no loot)."""
    w = _start(2, {X: 2}, {2: {X: 3}})
    for s in w.players:
        w[s].run(BOX_AS_RECYCLER)
        w[s].run('function other:GetOwner() return owner end other.path = "Other" '
                 'FindObjects = function() return { other, box } end owner.InitialLootSpawned = nil boxes.reset()')
        w[s].tick()
    w.settle()
    w[2].run('other.c[%r] = 4' % X)        # thrown in: the hidden intake is not the container
    w[2].tick()
    w[2].tick()
    assert w.pending(2, 1) == []
    w[2].run('other.c[%r] = 0' % X)
    w[1].run('realFind = props.findById props.findById = function() return nil end')
    w[2].put(X)
    w[2].tick()
    w.deliver(2, 1)
    w.deliver(1, 2)                      # "not here": undone, back into the backpack
    assert w[2].box(X) == 2 and w[2].pack(X) == 3
    assert w[2].lua.eval('other:GetTotalNumItems()') == 0
