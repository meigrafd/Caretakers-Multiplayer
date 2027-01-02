"""piecekeep.lua and drops.lua: a copied pile keeps the state the mod gave it.

The game builds a pile's mesh anew a moment after it was filled up and sets the
piece back to "no physics, fastened to nothing": recycler output hung at the
top of the belt (user 2026-12-15)."""

SETUP = '''
clock = 100
FName = function(s) return s end
objects = {}
StaticFindObject = function(p) return objects[p] end
local function obj(t) function t:IsValid() return not self.dead end return t end
boat = obj({ GetAddress = function() return 900 end, GetFullName = function() return "Boat B" end })
hull = obj({ GetOwner = function() return boat end })
root = obj({ sim = true, par = nil, woken = 0 })
owner = obj({ RootComponent = root, GetFullName = function() return "Piece P" end, GetAddress = function() return 5 end,
    IsActorBeingDestroyed = function(s) return s.going == true end })
objects.B, objects.P = boat, owner
function root:GetOwner() return owner end
function root:GetAttachParent() return self.par end
function root:IsSimulatingPhysics() return self.sim end
function root:SetSimulatePhysics(on) self.sim = on end
function root:WakeAllRigidBodies() self.woken = self.woken + 1 end
function root:K2_GetComponentLocation() return { X = 0, Y = 0, Z = 0 } end
remotes, hand, held = {}, nil, 0
props = { remoteOf = function(id) return remotes[id] == true end, grabbedOwnerAddr = function() return hand end,
    unfasten = function(c) c.par = nil end, ownsPhysicsAt = function() return true end,
    holdOnBoat = function(c) held = held + 1 c.par = hull return true end,
    fastenOnBoat = function(c) c.par = hull c.sim = false return true end }
keep = require("piecekeep")
keep.init(function() return clock end, props)
function lose() root.sim = false root.par = nil end
'''


def test_a_falling_pile_gets_its_physics_back(game):
    game.run(SETUP + 'keep.set(root, "a", "fall") lose() keep.tick()')
    assert game.eval("root.sim") is True
    assert game.eval("root.woken") == 1
    game.run("keep.tick()")                         # nothing lost: nothing done
    assert game.eval("root.woken") == 1


def test_a_held_pile_is_fastened_again(game):
    game.run(SETUP + 'root.sim = false root.par = hull keep.set(root, "a", "hold", boat) keep.tick()')
    assert game.eval("held") == 0
    game.run("lose() keep.tick()")
    assert game.eval("held") == 1 and game.eval("root.sim") is False


def test_a_pile_welded_at_rest_is_left_alone(game):
    game.run(SETUP + 'keep.set(root, "a", "fall") root.sim = false root.par = hull keep.tick()')
    assert game.eval("root.sim") is False
    assert game.eval("keep.count()") == 0


def test_someone_elses_piece_and_one_going_away_are_left_alone(game):
    for change in ('remotes["a"] = true', "hand = 5", "owner.going = true", "owner.dead = true"):
        game.run("package.loaded.piecekeep = nil")
        game.run(SETUP + 'keep.set(root, "a", "fall") lose() ' + change + " keep.tick()")
        assert game.eval("root.sim") is False, change
        assert game.eval("keep.count()") == 0, change


def test_only_for_a_short_time(game):
    game.run(SETUP + 'keep.set(root, "a", "fall") clock = clock + 3.1 lose() keep.tick()')
    assert game.eval("root.sim") is False
    assert game.eval("keep.count()") == 0


DROPS = SETUP + '''
speed = 0
function boat:GetVelocity() return { X = speed, Y = 0, Z = 0 } end
drops = require("drops")
drops.init({ send = function() end }, function() end, function() return nil end, function() return clock end, props)
local function up(fn, name)
    for i = 1, 60 do
        local n, v = debug.getupvalue(fn, i)
        if n == name then return v, i end
    end
end
-- The release step and its list, out of the tick.
local seen = {}
local function find(fn, name)
    if seen[fn] then return end
    seen[fn] = true
    local v = up(fn, name)
    if v then return v, fn end
    for i = 1, 200 do
        local n, w = debug.getupvalue(fn, i)
        if not n then break end
        if type(w) == "function" and debug.getinfo(w, "S").source == debug.getinfo(drops.tick, "S").source then
            local r, f = find(w, name)
            if r then return r, f end
        end
    end
end
release = find(drops.tick, "releaseMachineOutput")
queue = up(release, "machineQueue")
function underway() return #up(up(release, "releaseUnderway"), "underway") end
function tick() clock = clock + 1.1 release() keep.tick() end
'''


def test_output_waits_fastened_while_the_boat_is_under_way_then_falls(game):
    game.run(DROPS)
    game.run('speed = 300 root.sim = false root.par = hull queue[1] = { path = "P", id = "a", held = true, boat = keep.ref(boat) } tick()')
    assert game.eval("root.sim") is False and game.eval("underway()") == 1
    game.run("tick() tick()")
    assert game.eval("root.sim") is False and game.eval("underway()") == 1
    game.run("speed = 0 tick() tick()")
    assert game.eval("root.sim") is True and game.eval("root.par") is None
    assert game.eval("underway()") == 0


def test_what_a_player_dropped_falls_on_a_sailing_deck_at_its_speed(game):
    game.run(DROPS)
    game.run('function root:SetPhysicsLinearVelocity(v) self.v = v end props.watch = function(id) watched = id end')
    game.run('speed = 300 root.sim = false root.par = hull queue[1] = { path = "P", id = "a", held = true, hand = 2, boat = keep.ref(boat) } tick()')
    assert game.eval("root.sim") is True and game.eval("root.par") is None
    assert game.eval("root.v.X") == 300 and game.eval("watched") == "a"
    assert game.eval("underway()") == 0


def test_a_big_stack_does_not_wait_for_the_machines_gap(game):
    """One per 0.6 s, a stack of 560 boxes hung in the air for minutes (user 2027-01-01)."""
    game.run(DROPS)
    game.run("""
        function root:SetPhysicsLinearVelocity() end
        props.watch = function(id) fell = (fell or "") .. id end
        for i = 1, 3 do
            queue[#queue + 1] = { path = "P", id = "a" .. i, hand = 2 }
            queue[#queue + 1] = { path = "P", id = "b" .. i, hand = 3 }
        end
        release() first = fell release() release()
    """)
    assert game.eval("first") == "a1b1" and game.eval("fell") == "a1b1a2b2a3b3"
    assert game.eval("#queue") == 0


def test_machine_output_keeps_its_gap(game):
    game.run(DROPS)
    game.run("""
        for i = 1, 2 do queue[i] = { path = "P", id = "a", held = true } end
        release() release() waiting = #queue clock = clock + 0.7 release()
    """)
    assert game.eval("waiting") == 1 and game.eval("#queue") == 0


def test_output_taken_off_the_boat_meanwhile_is_not_touched(game):
    game.run(DROPS)
    game.run('speed = 300 root.sim = false root.par = hull queue[1] = { path = "P", id = "a", held = true, boat = keep.ref(boat) } tick()')
    game.run("root.par = nil speed = 0 tick() tick()")
    assert game.eval("root.sim") is False and game.eval("underway()") == 0


def test_every_handle_of_the_dll_is_given_back(game):
    game.run('''kept, n = {}, 0
package.loaded.native = setmetatable({ keep = function(o) n = n + 1 kept[n] = o return n end,
    get = function(h) local o = kept[h] if o and o:IsValid() then return o end end,
    release = function(h) kept[h] = nil end }, { __index = require("native") })''')
    game.run(DROPS)
    game.run('speed = 300 root.sim = false root.par = hull queue[1] = { path = "P", id = "a", held = true, boat = keep.ref(boat) } tick() tick()')
    game.run("speed = 0 tick() tick() assert(root.sim) clock = clock + 5 keep.tick()")
    assert game.eval("next(kept)") is None
    game.run('queue[1] = { path = "P", id = "a", held = true, boat = keep.ref(boat) } keep.set(root, "a", "hold", boat) drops.reset()')
    assert game.eval("next(kept)") is None


FALLS = SETUP + '''
function boat:GetVelocity() return { X = 300, Y = 0, Z = 0 } end
function root:GetPhysicsLinearVelocity() return self.v end
function root:SetPhysicsLinearVelocity(v) self.v = v end
root.v = { X = 300, Y = 0, Z = -20 }
keep.set(root, "a", "fall", boat)
'''


def test_the_new_mesh_has_the_boats_speed_again(game):
    game.run(FALLS + 'root.v = { X = 0, Y = 0, Z = -47 } clock = clock + 0.1 keep.tick()')
    assert game.eval("root.v.X") == 300 and game.eval("root.v.Z") == -47
    game.run('root.v = { X = 0, Y = 0, Z = 0 } lose() keep.tick()')
    assert game.eval("root.sim") is True and game.eval("root.v.X") == 300


def test_what_moves_or_has_come_down_is_left_alone(game):
    game.run(FALLS + 'root.v = { X = 120, Y = 0, Z = -47 } clock = clock + 0.1 keep.tick()')
    assert game.eval("root.v.X") == 120
    game.run('root.v = { X = 0, Y = 0, Z = 0 } clock = clock + 0.5 keep.tick()')
    assert game.eval("root.v.X") == 0
