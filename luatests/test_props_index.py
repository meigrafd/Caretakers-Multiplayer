"""props.lua (P18): a missed save id no longer walks every persistent
component inside the message handler. The miss is noted, props.tick runs the
index pass over several ticks when something new can have loaded, and
one-off events for an id not indexed yet are parked until the pass is done."""

SETUP = '''
clock = 100
logs = {}
walks = 0
comps = {}
FName = function(s) return s end
StaticFindObject = function(path) return nil end
RotP = function(r) return r.Pitch end
Rot = function(p, y, r) return { Pitch = p, Yaw = y, Roll = r } end
package.loaded.boat = { list = function() return {} end, find = function() return nil end }
FindObjects = function(_, cls)
    if cls == "VoyagePersistentActorComponent" then walks = walks + 1 return comps end
    return {}
end
pawnAt = { X = 0, Y = 0, Z = 0 }
pawn = { IsValid = function() return true end, K2_GetActorLocation = function() return pawnAt end }
props = require("props")
props.init({ send = function() end, sendSure = function() end }, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end,
    function() return { Pawn = pawn } end, function() return clock end)
local addr = 0
-- A module with a save id: its persistent component and owner actor.
function addThing(id)
    addr = addr + 16
    local owner = { level = 0 }
    function owner:IsValid() return true end
    function owner:GetFullName() return "BP_Barrel_C /Game/L.L:PersistentLevel.Barrel_" .. id end
    local pc = { PersistentUniqueId = id, addr = addr, owner = owner }
    function pc:IsValid() return not self.gone end
    function pc:GetAddress() return self.addr end
    function pc:GetOwner() return self.owner end
    comps[#comps + 1] = pc
    return pc, owner
end
function step() clock = clock + 0.05 props.indexStep() end
'''


def _setup(game):
    game.run(SETUP)
    return game.lua.globals()


def test_a_miss_never_walks_in_the_handler(game):
    g = _setup(game)
    game.run('addThing(-5)')
    assert game.eval('props.findById("-5")') is None
    assert g.walks == 0
    assert game.eval('props.missUnsure("-5")') is True


def test_seed_pass_indexes_and_a_miss_is_then_found_after_a_pass(game):
    g = _setup(game)
    game.run('a = addThing(-1) step()')                  # the seed pass at settle
    assert g.walks == 1
    assert game.eval('props.findById("-1") == a') is True
    game.run('b = addThing(-2)')                         # streamed in since
    assert game.eval('props.findById("-2")') is None
    game.run('step()')                                   # no dirty, no move, backoff not out
    assert g.walks == 1
    game.run('props.noteBegin() clock = clock + 2 step()')
    assert g.walks == 2
    assert game.eval('props.findById("-2") == b') is True
    assert game.eval('props.missUnsure("-2")') is False


def test_gate_backoff_and_movement(game):
    g = _setup(game)
    game.run('step() props.findById("-9")')              # seed, then a miss that stays
    game.run('clock = clock + 1.9 step()')
    assert g.walks == 1                                  # passes at most every 2 s
    game.run('clock = clock + 0.2 step()')
    assert g.walks == 2                                  # backoff 2 s ran out
    game.run('clock = clock + 3 step()')
    assert g.walks == 2                                  # now 4 s
    game.run('clock = clock + 1.1 step()')
    assert g.walks == 3
    game.run('pawnAt = { X = 6000, Y = 0, Z = 0 } clock = clock + 2.1 step()')
    assert g.walks == 4                                  # moved 60 m


def test_pass_sliced_over_ticks_skips_freed_and_reindexes_reused(game):
    g = _setup(game)
    game.run('''
        for i = 1, 40 do addThing(-100 - i) end
        local t = 0
        os.clock = function() t = t + 0.0004 return t end
        step()
    ''')
    assert game.eval('props.findById("-101") ~= nil') is True
    assert game.eval('props.findById("-140")') is None   # not reached yet
    game.run('comps[40].gone = true')                    # freed between slices
    for _ in range(20):
        game.run('step()')
    assert game.eval('props.findById("-139") ~= nil') is True
    assert game.eval('props.findById("-140")') is None
    # The same address, a new object with another id.
    game.run('''
        local pc = comps[39]
        pc.PersistentUniqueId = -777
        props.noteBegin() clock = clock + 2.1
        for i = 1, 30 do step() end
    ''')
    assert game.eval('props.findById("-777") == comps[39]') is True


def test_parked_event_runs_once_after_the_pass(game):
    g = _setup(game)
    game.run('''
        step()
        pc, owner = addThing(-3)
        ran = 0
        parked = props.findById("-3") == nil and props.parkIfUnsure("lvl", "-3", function()
            ran = ran + 1
            found = props.findById("-3")
        end)
    ''')
    assert g.parked is True
    game.run('step()')
    assert g.ran == 0
    game.run('props.noteBegin() clock = clock + 2 step() step() step()')
    assert g.ran == 1
    assert game.eval('found == pc') is True


def test_parked_event_runs_with_its_miss_after_ten_seconds(game):
    g = _setup(game)
    game.run('''
        step()
        ran = 0
        props.findById("-404")
        props.parkIfUnsure("lvl", "-404", function() ran = ran + 1 again = props.parkIfUnsure("lvl", "-404", function() end) end)
        props.findById("-404")
        props.parkIfUnsure("lvl", "-404", function() ran = ran + 1 again = props.parkIfUnsure("lvl", "-404", function() end) end)
    ''')
    # Nothing new loads: the backoff passes still come; once one is done the
    # newest event (the older was replaced) runs, and a miss is final then.
    for _ in range(300):
        game.run('step()')
    assert g.ran == 1
    assert g.again is False


def test_rest_for_an_unindexed_crate_waits_for_the_pass(game):
    g = _setup(game)
    game.run('''
        step()
        pc, owner = addThing(-8)
        owner.RootComponent = { IsValid = function() return true end, GetAttachParent = function() return nil end,
            SetSimulatePhysics = function() end, K2_GetComponentLocation = function() return { X = 0, Y = 0, Z = 0 } end }
        function owner:SetActorEnableCollision() end
        function owner:K2_SetActorLocationAndRotation() end
        settled = 0
        local raw = props.settle
        props.settle = function(id) settled = settled + 1 end
        props.handle({ "rest", "1", "-8", from = 2 })
    ''')
    assert game.eval('settled') == 0                       # parked, not settled on nothing
    game.run('''
        props.noteBegin() clock = clock + 2
        for i = 1, 3 do step() end
    ''')
    assert game.eval('settled') == 1                       # run once the pass found it


def test_parked_events_of_one_tick_replay_in_the_order_they_came(game):
    # Parked in one pump they share untilT (os.clock): sorted on it alone, a
    # fabq then fabx for an unindexed fabricator ran newest first.
    g = _setup(game)
    game.run('''
        step()
        order = {}
        for i = 1, 5 do
            props.findById("-6")
            props.parkIfUnsure(nil, "-6", function() order[#order + 1] = i end)
        end
        props.findById("-7")
        props.parkIfUnsure(nil, "-7", function() order[#order + 1] = 6 end)
        addThing(-6) addThing(-7)
        props.noteBegin() clock = clock + 2
        for i = 1, 3 do step() end
    ''')
    assert [g.order[i] for i in range(1, 7)] == [1, 2, 3, 4, 5, 6]


def test_rest_after_poses_that_missed_places_the_last_pose_first(game):
    # The carried poses of a crate not indexed yet only noted; the parked rest
    # then settled with no remote entry and the copy stayed where it was.
    g = _setup(game)
    game.run('''
        step()
        moved = {}
        package.loaded.boat.moveActor = function(a, loc, rot) moved[#moved + 1] = loc.X end
        pc, owner = addThing(-8)
        local root = { IsValid = function() return true end, GetAttachParent = function() return nil end,
            SetSimulatePhysics = function() end, K2_GetComponentLocation = function() return { X = 0, Y = 0, Z = 0 } end }
        function root:GetOwner() return owner end
        owner.RootComponent = root
        function owner:SetActorEnableCollision() end
        comps[#comps] = nil                       -- streamed in after the pass
        settled = 0
        props.settle = function(id) settled = settled + 1 end
        props.handle({ "prop", "1", "-8", "5", "0", "0", "0", "0", "0", "", "1.0", "1", from = 2 })
        props.handle({ "prop", "2", "-8", "7", "0", "0", "0", "0", "0", "", "1.1", "1", from = 2 })
        props.handle({ "rest", "3", "-8", from = 2 })
        comps[#comps + 1] = pc
    ''')
    assert game.eval('settled') == 0 and game.eval('#moved') == 0
    game.run('''
        props.noteBegin() clock = clock + 2
        for i = 1, 3 do step() end
    ''')
    assert game.eval('settled') == 1
    assert game.eval('moved[#moved]') == 7


def test_pass_counter_moves_when_a_pass_is_done(game):
    # power.lua's wishes (audit #5) are tried again after each finished pass.
    g = _setup(game)
    assert game.eval('props.passNo()') == 0
    game.run('step()')                                   # the seed pass at settle
    assert game.eval('props.passNo()') == 1
    game.run('props.findById("-3")')                     # a miss: wanted
    game.run('step()')
    assert game.eval('props.passNo()') == 1              # no new pass within 2 s
    game.run('props.noteBegin() clock = clock + 2 step()')
    assert game.eval('props.passNo()') == 2
