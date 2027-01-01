"""drops.lua (P27): other players' drops are queued by the handler and
spawned from the tick, a few per tick, nearest first with an age override;
one picked up before its turn is never made, and loading an item ends the
tick's spawning."""

SETUP = '''
clock = 100
logs, spawned, loads = {}, {}, {}
objects = {}
StaticFindObject = function(path) return objects[path] end
LoadAsset = function(path) loads[#loads + 1] = path objects[path] = item(path) return objects[path] end
RegisterBeginPlayPostHook = function() end
RegisterHook = function() end
FName = function(s) return s end
Rot = function(p, y, r) return { Pitch = p, Yaw = y, Roll = r } end
function item(path)
    local o = { path = path }
    function o:IsValid() return true end
    return o
end
utils = { IsValid = function() return true end }
function utils:SpawnActorsForItems(world, transform, items)
    for it in pairs(items) do spawned[#spawned + 1] = { it.path, transform.Translation.X } end
end
objects["/Script/Voyage.Default__VoyageInventoryUtils"] = utils
pawnAt = { X = 0, Y = 0, Z = 0 }
pawn = { IsValid = function() return true end, K2_GetActorLocation = function() return pawnAt end }
gone = {}
fakeProps = { goneSince = function(id) return gone[id] end, claimedPaths = {}, taken = function() return false end }
drops = require("drops")
drops.init({ send = function() end }, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end,
    function() return { Pawn = pawn, GetWorld = function() return {} end } end, function() return clock end, fakeProps)
function drop(id, path, x, from)
    drops.handle({ "drop", "1", id, path, tostring(x), "0", "0", "0", "0", "0", "1", "", "", "", "", "", "", "", "", from = from or 2 })
end
function tick() clock = clock + 0.05 drops.tick() end
objects["/Game/Items/DA_Iron.DA_Iron"] = item("/Game/Items/DA_Iron.DA_Iron")
IRON = "/Game/Items/DA_Iron.DA_Iron"
'''


def _setup(game):
    game.run(SETUP)
    return game.lua.globals()


def _spawned(game):
    return [(game.eval(f'spawned[{i}][1]'), game.eval(f'spawned[{i}][2]')) for i in range(1, game.eval('#spawned') + 1)]


def test_handler_only_queues(game):
    _setup(game)
    game.run('drop("h1", IRON, 100)')
    assert game.eval('#spawned') == 0
    assert game.eval('#drops.spawnQueue()') == 1


def test_two_a_tick_nearest_first(game):
    _setup(game)
    game.run('drop("h1", IRON, 5000) drop("h2", IRON, 100) drop("h3", IRON, 900) drop("h4", IRON, 3000)')
    game.run('tick()')
    assert [x for _, x in _spawned(game)] == [100, 900]
    game.run('tick()')
    assert [x for _, x in _spawned(game)] == [100, 900, 3000, 5000]


def test_a_two_item_drop_spawns_in_one_tick(game):
    """Two players, a small drop: as before, both copies come at once."""
    _setup(game)
    game.run('drop("h1", IRON, 100) drop("h2", IRON, 200) tick()')
    assert len(_spawned(game)) == 2


def test_old_one_goes_before_nearer_ones(game):
    _setup(game)
    game.run('drop("far", IRON, 9000) clock = clock + 3.5')
    game.run('drop("n1", IRON, 10) drop("n2", IRON, 20) tick()')
    assert [x for _, x in _spawned(game)] == [9000, 10]


def test_gone_before_its_turn_is_never_made(game):
    _setup(game)
    game.run('drop("h1", IRON, 100) gone["h1"] = clock + 0.01 tick()')
    assert game.eval('#spawned') == 0
    assert game.eval('#drops.spawnQueue()') == 0
    # A gone from before the drop came is an older thing with that id.
    game.run('gone["h2"] = clock - 5 drop("h2", IRON, 100) tick()')
    assert game.eval('#spawned') == 1


def test_loading_an_item_ends_the_ticks_spawning(game):
    _setup(game)
    game.run('drop("h1", "/Game/Items/DA_Copper.DA_Copper", 10) drop("h2", IRON, 500) tick()')
    assert game.eval('#loads') == 1
    assert game.eval('#spawned') == 0          # the load had this tick
    game.run('tick()')
    assert [p for p, _ in _spawned(game)] == ["/Game/Items/DA_Copper.DA_Copper", "/Game/Items/DA_Iron.DA_Iron"]


def test_missing_item_is_dropped_and_not_loaded_again(game):
    _setup(game)
    game.run('LoadAsset = function(path) loads[#loads + 1] = path return nil end')
    game.run('drop("h1", "/Game/Items/DA_Gone.DA_Gone", 10) tick() drop("h2", "/Game/Items/DA_Gone.DA_Gone", 10) tick()')
    assert game.eval('#loads') == 1
    assert game.eval('#drops.spawnQueue()') == 0


def test_reset_clears_the_queue(game):
    _setup(game)
    game.run('drop("h1", IRON, 100) drops.reset()')
    assert game.eval('#drops.spawnQueue()') == 0


def test_a_drop_build_made_already_is_not_made_again(game):
    # User 2026-12-18: a blueprint's item came as built and as a drop.
    _setup(game)
    game.run('package.loaded.build = { madeFor = { h1 = true } }')
    game.run('drop("h1", IRON, 100) drop("h2", IRON, 200) tick()')
    assert [x for _, x in _spawned(game)] == [200]
    game.run('package.loaded.build = nil')


def test_a_built_decoration_is_made_from_its_item_where_it_stands(game):
    """User 2026-12-19: a statue one player built stood in the other games as
    an empty shell. build.lua hands it here; it is made like any item copy."""
    _setup(game)
    game.run('package.loaded.build = { madeFor = { s1 = true } }')         # as build.lua marks it
    game.run('how = drops.makeBuilt(3, "s1", IRON, { X = 700, Y = 0, Z = 0 }, Rot(0, 90, 0)) tick()')
    assert game.eval('how') == "queued"
    assert [x for _, x in _spawned(game)] == [700]
    game.run('drop("s1", IRON, 700, 3) tick()')                             # the builder's own line later: no second one
    assert len(_spawned(game)) == 1
    game.run('package.loaded.build = nil')


def test_a_built_decoration_whose_drop_line_waits_is_made_once(game):
    _setup(game)
    game.run('drop("s1", IRON, 700, 3)')
    game.run('package.loaded.build = { madeFor = { s1 = true } }')
    game.run('how = drops.makeBuilt(3, "s1", IRON, { X = 700, Y = 0, Z = 0 }, Rot(0, 0, 0)) tick() tick()')
    assert game.eval('how') == "by their drop line waiting here"
    assert [x for _, x in _spawned(game)] == [700]
    game.run('package.loaded.build = nil')


def test_a_landing_is_no_longer_told_once_someone_takes_the_thing(game):
    """A seed dropped, picked up and put into a pod within seconds was still followed:
    its poses and its rest came after the weld and took the others' copy out of the
    pod's socket (report 20270101-225339). Here the real props.lua says who has it."""
    game.run(SETUP)
    game.run('''
        sent = {}
        net = { send = function(k, id) sent[#sent + 1] = k .. " " .. id end, me = 1, HOST = 1 }
        package.loaded.props = nil
        props = require("props")
        fakeProps.taken = props.taken
        fakeProps.sendProp = function(id) sent[#sent + 1] = "prop " .. id end
        drops.init(net, function() end, function() return {} end, function() return clock end, fakeProps)
        props.init(net, function() end, function() return {} end, function() return clock end)
        seed = { IsValid = function() return true end, GetFullName = function() return "C /Seed" end,
                 GetAddress = function() return 7 end, K2_GetComponentLocation = function() return { X = 0, Y = 0, Z = 0 } end }
        require("alive").of = function(o) return o end
        function ticks(n) for _ = 1, n do clock = clock + 0.05 drops.followTick() end end
        drops.follow("h-1", seed) drops.follow("h-2", seed)
        ticks(2)
    ''')
    assert game.eval('#sent') == 4
    game.run('sent = {} props.watch("h-1", seed, true) ticks(20)')
    got = [game.eval(f'sent[{i}]') for i in range(1, game.eval('#sent') + 1)]
    assert "prop h-1" not in got and "rest h-1" not in got
    assert got[-1] == "rest h-2"                     # one that nobody takes still tells its rest
