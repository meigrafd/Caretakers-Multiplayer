"""persist.lua: world changes made through the game's persistent subsystem
(UVoyagePersistentSubsystem) so the save knows about them, with the plain
engine calls as the fallback when the subsystem is missing or refuses."""

SETUP = '''
    calls = {}
    local function rec(entry) calls[#calls + 1] = entry end
    PS = {
        IsValid = function(self) return true end,
        DestroyActor = function(self, a, delay) rec({ "DestroyActor", a, delay }) end,
        SetActorNonPersistent = function(self, a) rec({ "SetActorNonPersistent", a }) end,
        AttachActor = function(self, child, parent, effect) rec({ "AttachActor", child, parent, effect }) end,
        DetachActor = function(self, child, effect) rec({ "DetachActor", child, effect }) end,
    }
    FindFirstOf = function(name)
        if name == "VoyagePersistentSubsystem" then return PS end
        return nil
    end
    function new_actor()
        local a = { kind = "actor" }
        a.K2_DestroyActor = function(self) rec({ "K2_DestroyActor", self }) end
        return a
    end
    package.loaded.persist = nil
    persist = require("persist")
    -- No lookup shared between the calls of a test, unless a test says so.
    persist.SAME_TICK = 0
'''


def test_destroy_goes_through_the_subsystem(game):
    game.run(SETUP)
    game.run('actor = new_actor() result = persist.destroy(actor)')
    assert game.eval('result') == "persistent"
    # The subsystem took it away with delay 0; the actor itself was not touched.
    assert game.eval('#calls') == 1
    assert game.eval('calls[1][1]') == "DestroyActor"
    assert game.eval('calls[1][2] == actor') is True
    assert game.eval('calls[1][3]') == 0


def test_without_the_subsystem_destroy_falls_back_to_the_engine(game):
    game.run(SETUP)
    game.run('FindFirstOf = function(name) return nil end')
    game.run('actor = new_actor() result = persist.destroy(actor)')
    assert game.eval('result') == "plain"
    assert game.eval('#calls') == 1
    assert game.eval('calls[1][1]') == "K2_DestroyActor"
    assert game.eval('calls[1][2] == actor') is True


def test_without_findfirstof_destroy_still_answers_plain(game):
    # The global is missing altogether: the lookup errors inside the pcall.
    game.run(SETUP)
    game.run('FindFirstOf = nil')
    game.run('actor = new_actor() result = persist.destroy(actor)')
    assert game.eval('result') == "plain"
    assert game.eval('#calls') == 1
    assert game.eval('calls[1][1]') == "K2_DestroyActor"


def test_a_subsystem_that_refuses_falls_back_to_the_engine(game):
    game.run(SETUP)
    game.run('PS.DestroyActor = function(self, a, delay) error("refused") end')
    game.run('actor = new_actor() result = persist.destroy(actor)')
    assert game.eval('result') == "plain"
    assert game.eval('#calls') == 1
    assert game.eval('calls[1][1]') == "K2_DestroyActor"


def test_keepout_marks_the_actor_and_needs_the_subsystem(game):
    game.run(SETUP)
    game.run('actor = new_actor() kept = persist.keepOut(actor)')
    assert game.eval('kept') is True
    assert game.eval('#calls') == 1
    assert game.eval('calls[1][1]') == "SetActorNonPersistent"
    assert game.eval('calls[1][2] == actor') is True
    # Without the subsystem nothing is marked.
    game.run('FindFirstOf = function(name) return nil end calls = {} actor = new_actor()')
    assert game.eval('persist.keepOut(actor)') is False
    assert game.eval('#calls') == 0


def test_attach_and_detach_go_through_the_subsystem(game):
    game.run(SETUP)
    game.run('''
        child, parent = new_actor(), new_actor()
        a = persist.attach(child, parent)
        d = persist.detach(child)
    ''')
    assert game.eval('a') is True and game.eval('d') is True
    assert game.eval('#calls') == 2
    assert game.eval('calls[1][1]') == "AttachActor"
    assert game.eval('calls[1][2] == child and calls[1][3] == parent') is True
    assert game.eval('calls[1][4]') is False
    assert game.eval('calls[2][1]') == "DetachActor"
    assert game.eval('calls[2][2] == child') is True
    assert game.eval('calls[2][3]') is False


def test_removals_in_one_tick_share_one_lookup(game):
    game.run(SETUP)
    game.run('''
        lookups = 0
        FindFirstOf = function(name) lookups = lookups + 1 return PS end
        persist.SAME_TICK = 1000
        persist.destroy(new_actor()) persist.destroy(new_actor()) persist.destroy(new_actor())
    ''')
    assert game.eval('lookups') == 1 and game.eval('#calls') == 3
