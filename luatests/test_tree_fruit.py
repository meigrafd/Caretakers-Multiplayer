"""Fruit on a tree (reports 20261221-212837 and -213026): a tree bears in the
game that decides about its place only (zone.lua). A game that decides about
no plant it has loaded sets the fruit's chance to 0, and what a tree made in
a game that does not decide about it is removed, at the player's feet too;
the deciding game's fruit goes out as a "t" drop with its size and its tree,
however near that player stands, and its size is told as it grows. The
others hang the copy on their copy of the tree without physics (drops.lua),
at once or when the tree is loaded, and a new fruit on a tree is never taken
for the player's own drop."""
from conftest import table
from test_drops_bind import SETUP as DROPS, _errors
from test_ocean import SETUP as OCEAN

TREES = OCEAN + '''
local function v(t) function t:IsValid() return true end return t end
SEEDC, byPath, infos = v({}), {}, {}
kml = {}
function kml:InverseTransformLocation(tr, l) return { X = l.X - tr.X, Y = l.Y - tr.Y, Z = l.Z - tr.Z } end
local find, all = StaticFindObject, FindObjects
StaticFindObject = function(path)
    if path == "/Script/Voyage.VoyageFarmingSeedActor" then return SEEDC end
    if path == "/Script/Engine.Default__KismetMathLibrary" then return kml end
    return byPath[path] or find(path)
end
plants = {}
FindObjects = function(n, cls, ...)
    if cls == "VoyageSeedFruitInfo" then return infos end
    if cls == "VoyageFarmingSeedActor" then return plants end
    return all(n, cls, ...)
end
function tree(id, x)
    local t = v({ id = id, tr = { X = x, Y = 0, Z = 0 } })
    function t:IsA(c) return c == SEEDC end
    function t:GetTransform() return self.tr end
    function t:K2_GetActorLocation() return self.tr end
    function t:GetComponentByClass() return v({ PersistentUniqueId = self.id }) end
    plants[#plants + 1] = t
    return t
end
-- zone.lua: this game decides about every place up to x = LIMIT (nil: everywhere).
LIMIT = nil
package.loaded.zone = { ownsAt = function(l) return LIMIT == nil or l.X <= LIMIT end }
-- A fruit the tree t made (t nil: a loose one), as big as size.
function fruit(id, x, t, size)
    local a = loot(id, x)
    a.tree, a.size = t, size or 0.1
    function a:GetAttachParentActor() return self.tree end
    function a:GetActorScale3D() return { X = self.size, Y = self.size, Z = self.size } end
    byPath["/Game/L.L:PersistentLevel.Loot_" .. id] = a
    return a
end
function info(name, chance)
    local f = v({ SpawnChance = chance })
    function f:GetFullName() return "VoyageSeedFruitInfo /Game/Seeds/" .. name end
    infos[#infos + 1] = f
    return f
end
props.worldIds = {}
function drops_of() local out = {} for _, s in ipairs(sent) do if s:sub(1, 5) == "drop|" then out[#out + 1] = s end end return out end
function hungs() local out = {} for _, s in ipairs(sent) do if s:sub(1, 5) == "hung|" then out[#out + 1] = s end end return out end
'''


def _start(game, host):
    game.run(TREES)
    game.run(f'start({"true" if host else "false"}) ocean.tick() run(61)')


def test_the_leaders_fruit_goes_out_as_hanging_however_near_the_leader_stands(game):
    _start(game, True)
    game.run('t = tree(900, 60) fruit(2, 100, t, 0.1) loot(3, 120) run(6)')     # both at the leader's feet
    assert table(game.eval('drops_of()')) == [
        "drop|w2|/Game/Items/DA_Tyre.DA_Tyre|100.0|0.0|0.0|0.0|0.0|0.0|1|t||40.0|0.0|0.0|||||0.10|w900"]
    assert game.eval('props.worldIds["2"]') is True


def test_a_loose_fruit_far_from_the_leader_is_world_loot_as_before(game):
    _start(game, True)
    game.run('fruit(2, 50000, nil, 1) run(6)')
    assert table(game.eval('drops_of()')) == ["drop|w2|/Game/Items/DA_Tyre.DA_Tyre|50000.0|0.0|0.0|0.0|0.0|0.0|1|w"]


def test_a_fruit_made_in_the_first_minute_of_a_world_is_sent_too(game):
    game.run(TREES)
    game.run('start(true) loot(1) ocean.tick() run(10)')
    game.run('t = tree(900, 60) fruit(2, 50000, t) loot(3) run(8)')            # 3: loose, counts as there already
    assert [s.split("|")[1] for s in table(game.eval('drops_of()'))] == ["w2"]
    game.run('run(60)')
    assert game.eval('#drops_of()') == 1


def test_a_fruit_whose_tree_cannot_be_told_still_goes_out_as_hanging(game):
    _start(game, True)
    game.run('t = tree(900, 60) t.GetTransform = nil fruit(2, 100, t, 0.3) run(6)')
    assert table(game.eval('drops_of()')) == ["drop|w2|/Game/Items/DA_Tyre.DA_Tyre|100.0|0.0|0.0|0.0|0.0|0.0|1|t|||||||||0.30|"]


def test_the_size_is_told_as_the_fruit_grows_and_when_it_is_ripe(game):
    _start(game, True)
    game.run('t = tree(900, 60) f = fruit(2, 100, t, 0.1) run(6)')
    game.run('f.size = 0.13 run(6)')
    assert table(game.eval('hungs()')) == []                  # under a step
    game.run('f.size = 0.16 run(6)')
    assert table(game.eval('hungs()')) == ["hung|w2:0.16"]
    game.run('run(12)')
    assert game.eval('#hungs()') == 1                         # not again while it stands
    game.run('f.size = 0.97 run(6) f.size = 1 run(6)')        # the last step is smaller than one: ripe is told
    assert table(game.eval('hungs()')) == ["hung|w2:0.16", "hung|w2:0.97", "hung|w2:1.00"]


def test_a_fruit_picked_or_pulled_off_is_told_of_no_more(game):
    _start(game, True)
    game.run('t = tree(900, 60) f = fruit(2, 100, t, 0.1) g = fruit(3, 110, t, 0.1) run(6)')
    game.run('f.tree = nil byPath["/Game/L.L:PersistentLevel.Loot_3"] = nil f.size, g.size = 0.5, 0.5 run(6)')
    assert table(game.eval('hungs()')) == []
    assert game.eval('next(ocean.TREE.sent)') is None


def test_a_game_that_stops_leading_goes_on_telling_of_its_own_fruits(game):
    _start(game, True)
    game.run('t = tree(900, 60) f = fruit(2, 100, t, 0.1) run(6) ocean.setRole(false) f.size = 0.4 run(6)')
    assert table(game.eval('hungs()')) == ["hung|w2:0.40"]
    game.run('run(70)')
    assert table(game.eval('gone')) == []                     # and does not remove what it sent while it led


def test_the_size_told_is_set_on_the_copy_and_not_on_the_own_fruit(game):
    _start(game, True)
    game.run('''t = tree(900, 60) f = fruit(2, 100, t, 0.1) run(6)
        function root(id)
            local r = { IsValid = function() return true end }
            function r:SetWorldScale3D(s) self.size = s.X end
            byId[id] = { GetOwner = function() return { IsValid = function() return true end, RootComponent = r } end }
            return r
        end
        mine, theirs = root("w2"), root("g7")''')
    assert game.eval('ocean.handle({ "hung", "1", "w2:0.50;g7:0.35;g8:0.9", from = 2 })') is True
    assert game.eval('theirs.size') == 0.35
    assert game.eval('mine.size') is None


def test_a_followers_trees_bear_nothing_and_bear_again_when_it_leads_or_leaves(game):
    game.run(TREES)
    game.run('pear = info("Pear", 0.25) start(false) ocean.tick()')
    assert game.eval('pear.SpawnChance') == 0
    game.run('apple = info("Apple", 0.5) run(5)')
    assert game.eval('apple.SpawnChance') == 0.5              # looked for every 10 s
    game.run('run(8)')
    assert game.eval('apple.SpawnChance') == 0
    game.run('ocean.setRole(true)')
    assert (game.eval('pear.SpawnChance'), game.eval('apple.SpawnChance')) == (0.25, 0.5)
    game.run('ocean.setRole(false) run(3)')
    assert game.eval('pear.SpawnChance') == 0
    game.run('ocean.reset()')                                 # the world is left
    assert (game.eval('pear.SpawnChance'), game.eval('apple.SpawnChance')) == (0.25, 0.5)


def test_the_trees_bear_again_when_the_session_ends(game):
    # A guest who leaves plays on alone: ocean.tick no longer runs, and the
    # fruit's data keeps what was written to it.
    game.run(TREES)
    game.run('pear = info("Pear", 0.25) start(false) ocean.tick()')
    assert game.eval('pear.SpawnChance') == 0
    game.run('ocean.sessionEnd()')
    assert game.eval('pear.SpawnChance') == 0.25


def test_main_tells_the_end_of_the_session():
    import pathlib
    src = (pathlib.Path(__file__).parent.parent / "mod" / "CoopSync" / "Scripts" / "main.lua").read_text(encoding="utf-8")
    leave = [l for l in src.splitlines() if l.startswith("lobby.onLeave = function()")]
    assert len(leave) == 1 and "ocean.sessionEnd()" in leave[0]


def test_the_own_chance_survives_a_second_world_as_a_follower(game):
    game.run(TREES)
    game.run('pear = info("Pear", 0.25) start(false) ocean.tick() infos = {} ocean.reset()')   # its data was not loaded on leaving
    assert game.eval('pear.SpawnChance') == 0
    game.run('infos = { pear } start(false) ocean.tick() start(true)')
    assert game.eval('pear.SpawnChance') == 0.25


def test_the_leaders_trees_are_left_alone(game):
    game.run(TREES)
    game.run('pear = info("Pear", 0.25) start(true) ocean.tick() run(70)')
    assert game.eval('pear.SpawnChance') == 0.25


def test_a_follower_removes_its_own_trees_fruit_at_its_feet_and_looks_for_the_data(game):
    game.run(TREES)
    game.run('ocean.TREE.LOOK = 150 start(false) ocean.tick() run(61)')     # one look at the start, none in this test's time
    game.run('t = tree(900, 60) fruit(2, 100, t) loot(3, 100) run(4)')
    assert table(game.eval('gone')) == []
    game.run('pear = info("Pear", 0.25) run(4)')
    assert table(game.eval('gone')) == [2]                    # the loose piece at its feet stays
    game.run('run(4)')
    assert game.eval('pear.SpawnChance') == 0                 # without waiting for the next look


def test_a_leader_bears_where_it_decides_and_not_where_only_others_do(game):
    game.run(TREES)
    game.run('pear = info("Pear", 0.25) LIMIT = 1000 start(true) ocean.tick() run(12)')
    assert game.eval('pear.SpawnChance') == 0.25              # no plant loaded: nothing switched off
    game.run('far = tree(901, 90000) run(12)')
    assert game.eval('pear.SpawnChance') == 0                 # the only plant stands in another leader's zone
    game.run('near = tree(900, 60) run(12)')
    assert game.eval('pear.SpawnChance') == 0.25              # one of its own: bears again
    game.run('LIMIT = 10 run(12)')                            # the other leader came nearer to it
    assert game.eval('pear.SpawnChance') == 0
    game.run('LIMIT = nil run(12)')
    assert game.eval('pear.SpawnChance') == 0.25


def test_a_leader_removes_its_fruit_on_a_tree_another_leader_decides_about(game):
    game.run(TREES)
    game.run('LIMIT = 1000 start(true) ocean.tick() run(61)')
    game.run('far, near = tree(901, 90000), tree(900, 60) fruit(2, 90040, far) fruit(3, 100, near) loot(4, 90040) run(8)')
    assert table(game.eval('gone')) == [2]                    # the loose piece there is left as before
    assert [s.split("|")[1] for s in table(game.eval('drops_of()'))] == ["w3"]
    assert table(game.eval('hungs()')) == []


def test_a_fruit_sent_before_is_not_sent_again_after_following_and_leading_anew(game):
    _start(game, True)
    game.run('t = tree(900, 60) f = fruit(2, 100, t, 0.1) run(6) ocean.setRole(false) run(10) ocean.setRole(true) run(70)')
    assert game.eval('#drops_of()') == 1
    assert table(game.eval('gone')) == []


def test_a_follower_removes_a_fruit_its_tree_made_in_the_first_minute(game):
    game.run(TREES)
    game.run('start(false) loot(1) ocean.tick() run(10)')
    game.run('t = tree(900, 60) fruit(2, 50000, t) loot(3) run(10)')
    assert table(game.eval('gone')) == [2]


def test_a_follower_keeps_the_copy_of_the_leaders_fruit_and_the_saves(game):
    _start(game, False)
    game.run('t = tree(900, 60) copies[2] = true fruit(2, 100, t) fruit(3, 100, t).zone = "Zone_1" run(20)')
    assert table(game.eval('gone')) == []


HUNG = DROPS + '''
PEAR = "/Game/Items/DA_Pear.DA_Pear"
objects[PEAR] = item(PEAR)
kml = { IsValid = function() return true end }
function kml:TransformLocation(tr, rel) return { X = tr.X + rel.X, Y = tr.Y + rel.Y, Z = tr.Z + rel.Z } end
objects["/Script/Engine.Default__KismetMathLibrary"] = kml
attached, trees = {}, {}
sub = { IsValid = function() return true end }
function sub:AttachActor(child, parent, effect) attached[#attached + 1] = child.name .. ">" .. parent.name .. ">" .. tostring(effect) child.parent = parent end
package.loaded.persist = { attach = function(c, p) return pcall(function() sub:AttachActor(c, p, false) end) end,
    destroy = function() end }
function tree(id, x)
    local t = { IsValid = function() return true end, Root = { name = "Root" .. id }, tr = { X = x, Y = 0, Z = 0 } }
    function t:GetTransform() return self.tr end
    trees[id] = { IsValid = function() return true end, GetOwner = function() return t end }
    return t
end
function props.findById(id) return trees[id] end
local spawn = utils.SpawnActorsForItems
function utils:SpawnActorsForItems(world, transform, items, settings)
    spawnPhysics = settings.bSimulatePhysics
    spawn(self, world, transform, items)
    local a = copies[#copies]
    function a.RootComponent:SetWorldScale3D(s) a.size = s.X end
end
-- A "t" drop: world place x, seen from the tree at rel, size, the tree's id.
function hung(id, x, rel, size, treeId)
    drops.handle({ "drop", "1", id, PEAR, tostring(x), "0", "0", "0", "0", "0", "1", "t", "", rel and tostring(rel) or "", rel and "0" or "",
        rel and "0" or "", "", "", "", "", size, treeId, from = 1 })
end
'''


def test_the_copy_of_a_hanging_fruit_is_hung_on_the_tree_at_its_size(game):
    game.run(HUNG)
    game.run('tree("1:900", 1000) hung("1:77", 100, 40, "0.35", "1:900") tick() tick()')
    a = 'copies[1]'
    assert table(game.eval('aliases')) == ["1:77=501"]
    assert table(game.eval('attached')) == ["Copy1>Root1:900>false"]
    assert game.eval(a + '.physics') is False
    assert game.eval(a + '.size') == 0.35
    assert game.eval(a + '.at.X') == 1040                     # where this game's tree stands, not the sender's place
    assert table(game.eval('drops_sent()')) == []
    assert _errors(game) == []


def test_a_copy_whose_tree_is_not_here_waits_without_physics_and_is_hung_when_it_is(game):
    game.run(HUNG)
    game.run('hung("1:77", 100, 40, "0.35", "1:900") tick() tick()')
    assert table(game.eval('attached')) == []
    assert (game.eval('copies[1].physics'), game.eval('copies[1].at.X'), game.eval('copies[1].size')) == (False, 100, 0.35)
    assert len([l for l in table(game.eval('logs')) if "is not hung on a tree here yet (tree 1:900: not found)" in l]) == 1
    game.run('for i = 1, 200 do tick() end')                  # 10 s: asked twice, nothing found, said once
    assert game.eval('#drops.HUNG.waiting') == 1
    assert len([l for l in table(game.eval('logs')) if "is not hung" in l]) == 1
    game.run('tree("1:900", 1000) for i = 1, 120 do tick() end')
    assert table(game.eval('attached')) == ["Copy1>Root1:900>false"]
    assert game.eval('copies[1].at.X') == 1040
    assert game.eval('#drops.HUNG.waiting') == 0
    assert _errors(game) == []


def test_a_copy_the_game_does_not_hang_goes_on_waiting_and_says_so_once(game):
    game.run(HUNG)
    game.run('''tree("1:900", 1000) local attach = sub.AttachActor
        sub.AttachActor = function() error("refused") end
        hung("1:77", 100, 40, "0.35", "1:900") tick() tick() for i = 1, 300 do tick() end
        waitingThen = #drops.HUNG.waiting
        sub.AttachActor = attach for i = 1, 120 do tick() end
    ''')
    assert game.eval('waitingThen') == 1
    assert len([l for l in table(game.eval('logs')) if "is not hung on a tree here yet (tree 1:900: the game refused)" in l]) == 1
    assert table(game.eval('attached')) == ["Copy1>Root1:900>false"]
    assert game.eval('#drops.HUNG.waiting') == 0
    assert _errors(game) == []


def test_a_waiting_copy_that_is_gone_is_forgotten(game):
    game.run(HUNG)
    game.run('hung("1:77", 100, 40, "0.35", "1:900") tick() tick()')
    game.run('copies[1].IsValid = function() return false end for i = 1, 120 do tick() end tree("1:900", 1000) for i = 1, 120 do tick() end')
    assert game.eval('#drops.HUNG.waiting') == 0
    assert table(game.eval('attached')) == []
    assert _errors(game) == []


def test_a_copy_without_a_named_tree_does_not_wait(game):
    game.run(HUNG)
    game.run('hung("1:77", 100, nil, "0.35", "") tick() tick()')
    assert game.eval('#drops.HUNG.waiting') == 0
    assert game.eval('copies[1].physics') is False


def test_a_world_drop_still_falls(game):
    game.run(HUNG)
    game.run('''tree("1:900", 1000)
        drops.handle({ "drop", "1", "1:78", PEAR, "100", "0", "0", "0", "0", "0", "1", "w", from = 1 }) tick() tick()''')
    assert table(game.eval('attached')) == []
    assert game.eval('copies[1].physics') is True


def test_a_new_fruit_on_this_games_tree_is_not_the_players_drop(game):
    game.run(HUNG)
    game.run('''package.loaded.ocean = { TREE = { of = function(a) return a.parent end } }
        f = looseItem("Fruit", PEAR, 100) f.parent = {} begin(f)
        g = looseItem("Dropped", PEAR, 120) begin(g) tick() tick()''')
    assert table(game.eval('drops_sent()')) == ["1:502"]
    assert _errors(game) == []
