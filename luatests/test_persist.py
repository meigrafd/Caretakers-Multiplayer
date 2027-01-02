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


REWRITE = '''
    COMP = { IsValid = function() return true end }
    wrote = {}
    package.loaded.native = {
        first = function(name) return FindFirstOf(name) end,
        saveBytes = function(ps, pc, fresh) wrote[#wrote + 1] = { ps, pc, fresh } return "bytes" end,
    }
    StaticFindObject = function(path) return { path = path } end
    function saved_actor()
        local a = new_actor()
        a.GetComponentByClass = function(self, cls) asked = cls.path return COMP end
        return a
    end
'''


def test_rewrite_has_the_game_write_the_actors_record_anew(game):
    game.run(SETUP + REWRITE)
    game.run('actor = saved_actor() result = persist.rewrite(actor)')
    assert game.eval('result') is True
    assert game.eval('asked') == "/Script/Voyage.VoyagePersistentActorComponent"
    assert game.eval('#wrote') == 1
    assert game.eval('wrote[1][1] == PS and wrote[1][2] == COMP and wrote[1][3] == true') is True


def test_rewrite_says_no_without_a_save_component_or_a_subsystem(game):
    game.run(SETUP + REWRITE)
    game.run('actor = saved_actor() actor.GetComponentByClass = function() return nil end')
    assert game.eval('persist.rewrite(actor)') is False and game.eval('#wrote') == 0
    game.run('FindFirstOf = function() return nil end')
    assert game.eval('persist.rewrite(saved_actor())') is False and game.eval('#wrote') == 0


# --- keepWhole: a helper of the mod is never taken apart -------------------------
# User 2026-12-20 (report 20261220-211952): a guest's dismantle tool took the
# hidden crate on the host's puppet apart, and the copy of the host's backpack
# lay on the ground. The game's own mark: an actor with the tag NoRecycle is
# refused by BP_VoyageEffectSubsystem's CanRecycle, which every way of taking
# something apart asks first.

WHOLE = '''
    FName = function(s) return { name = s, ToString = function() return s end } end
    function tags(...)
        local t = {}
        for _, n in ipairs({ ... }) do t[#t + 1] = FName(n) end
        return setmetatable(t, { __index = { ForEach = function(self, f)
            for i, v in ipairs(self) do f(i, { get = function() return v end }) end
        end } })
    end
    function names(a)
        local out = {}
        for i, v in ipairs(a.Tags) do out[i] = v:ToString() end
        return table.concat(out, ",")
    end
    errors = {}
    require("log").error = function(fmt, ...) errors[#errors + 1] = string.format(fmt, ...) end
'''


def test_keep_whole_puts_the_games_mark_on_the_actor(game):
    game.run(SETUP + WHOLE)
    game.run('actor = new_actor() actor.Tags = tags() result = persist.keepWhole(actor)')
    assert game.eval('result') is True
    assert game.eval('names(actor)') == "NoRecycle"
    assert game.eval('#errors') == 0


def test_keep_whole_keeps_the_tags_the_actor_has_and_marks_once(game):
    game.run(SETUP + WHOLE)
    game.run('actor = new_actor() actor.Tags = tags("Fabricated", "Detachable")')
    game.run('persist.keepWhole(actor) persist.keepWhole(actor)')
    assert game.eval('names(actor)') == "Fabricated,Detachable,NoRecycle"


def test_keep_whole_says_so_when_the_actor_cannot_be_marked(game):
    game.run(SETUP + WHOLE)
    game.run('actor = new_actor() result = persist.keepWhole(actor)')      # no Tags to write
    assert game.eval('result') is False
    assert game.eval('#errors') == 1 and "can be taken apart" in game.eval('errors[1]')


def _told(game, takes="true", parent="HULL"):
    game.run(SETUP)
    game.run("""
        IFACE, HULL = { IsValid = function() return true end }, { IsValid = function() return true end }
        StaticFindObject = function(p)
            if p == "/Script/Voyage.VoyageWeldInterface" then return IFACE end
            if p == "/Script/Engine.Default__KismetSystemLibrary" then
                return { DoesImplementInterface = function(_, a, i) return i == IFACE and %s end }
            end
        end
        port = { RootComponent = { IsValid = function() return true end, GetAttachParent = function() return %s end } }
        function port:OnAttach(c) on = c end
        told = persist.tell(port)""" % (takes, parent))
    return game.eval("told"), game.eval("on ~= nil and on == HULL")


def test_an_attached_port_is_told_what_it_hangs_on(game):
    """Without it a guest's data ports had no module at the host (read 2027-01-02)."""
    assert _told(game) == (True, True)


def test_what_takes_no_such_word_or_hangs_on_nothing_is_not_called(game):
    assert _told(game, takes="false") == (False, False)
    assert _told(game, parent="nil") == (False, False)
