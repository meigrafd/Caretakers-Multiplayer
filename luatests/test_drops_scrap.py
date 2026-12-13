"""drops.lua: the E-scrap guard (SpawnDestroyedActor hook) keeps only pieces
the mod syncs from being broken: a copy made here, or a piece this game
dropped. A piece of the world (a sea mine) is left to the game; it went into
the host's backpack as 2000 kg before (user 2026-12-12)."""
from test_drops_bind import SETUP

HOOK = SETUP.replace("RegisterHook = function() end",
                     "hooks = {}\nRegisterHook = function(name, fn) hooks[name] = fn end") + '''
MINE = "/Game/Items/DA_Item_SeaMine.DA_Item_SeaMine"
objects[MINE] = item(MINE)
moved = 0
function pawn:K2_GetComponentsByClass() moved = moved + 1 return {} end
function pawn:CollectActor() return false end
-- The piece's inventory: one empty slot state (stateOf reads no bytes).
local looseItem0 = looseItem
function looseItem(...)
    local a = looseItem0(...)
    local inv = { IsValid = function() return true end, GetNumItems = function() return 1 end,
        IsSlotOccupied = function() return false end }
    local get = a.GetComponentByClass
    function a:GetComponentByClass(c) if c == INV then return inv end return get(self, c) end
    return a
end
function scrap(a)
    hooks["/Script/Voyage.VoyageDestructibleObjectComponent:SpawnDestroyedActor"](
        { get = function() return { GetOwner = function() return a end } end })
end
props.worldIds, props.worldLoot = props.worldIds or {}, props.worldLoot or {}
props.markOwn = props.markOwn or function() end
tick()
'''


def test_a_world_piece_is_left_to_the_game(game):
    game.run(HOOK)
    game.run('mine = looseItem("Mine", MINE, 10) scrap(mine)')
    assert game.eval('moved') == 0


def test_a_copy_is_kept_from_scrapping(game):
    game.run(HOOK)
    game.run('''
        mine = looseItem("Copy", MINE, 10)
        props.claimedPaths["/Game/L.L:PersistentLevel.Copy"] = true
        scrap(mine)
    ''')
    assert game.eval('moved') > 0, game.eval('table.concat(logs, " / ")')


def test_an_own_drop_is_kept_from_scrapping(game):
    game.run(HOOK)
    game.run('''
        mine = looseItem("Drop", MINE, 10)
        props.sentDrops[mine.id] = true
        scrap(mine)
    ''')
    assert game.eval('moved') > 0, game.eval('table.concat(logs, " / ")')


def test_a_world_piece_the_host_sent_is_left_to_the_game(game):
    """Again 2026-12-12: the host's ocean scan sends a sea mine as "w" and
    marks its id as its own; broken with E it still went into the backpack."""
    game.run(HOOK)
    game.run('''
        mine = looseItem("Mine", MINE, 10)
        props.markOwn(mine.id)
        props.worldIds[mine.id] = true
        scrap(mine)
    ''')
    assert game.eval('moved') == 0


def test_a_copy_of_a_world_piece_is_left_to_the_game(game):
    game.run(HOOK)
    game.run('''
        mine = looseItem("Copy", MINE, 10)
        props.claimedPaths["/Game/L.L:PersistentLevel.Copy"] = true
        props.worldLoot["/Game/L.L:PersistentLevel.Copy"] = true
        scrap(mine)
    ''')
    assert game.eval('moved') == 0
