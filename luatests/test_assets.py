"""assets.lua: assets loaded in the background with the engine's own
"Async Load Asset" (tried in the game 2026-12-12, bench/probe_asyncload.lua),
and the old LoadAsset whenever that does not work."""

SETUP = '''
    T = 100
    os.clock = function() return T end
    WORLD, READY, OLD, ASKED, LOGS = {}, {}, {}, {}, {}
    local function obj(path) return { path = path, IsValid = function() return true end } end
    StaticFindObject = function(p) return WORLD[p] and obj(p) or nil end
    LoadAsset = function(p)
        OLD[#OLD + 1] = p
        if NO_SUCH[p] then return nil end
        WORLD[p] = true
        return obj(p)
    end
    NO_SUCH = {}
    KSL = { IsValid = function() return true end }
    function KSL:MakeSoftObjectPath(p) return { p = p } end
    function KSL:Conv_SoftObjPathToSoftObjRef(sp) return { p = sp.p } end
    function KSL:IsValidSoftObjectReference(r) return VALID ~= false end
    function KSL:LoadAsset(ctx, r, delegate, info)
        if THROWS then error("Operation not supported") end
        ASKED[#ASKED + 1] = { path = r.p, delegate = delegate, linkage = info.Linkage, uuid = info.UUID, target = info.CallbackTarget, ctx = ctx }
    end
    function KSL:Conv_SoftObjectReferenceToObject(r)
        if READY[r.p] then return obj(r.p) end
        return { IsValid = function() return false end }
    end
    PC = { IsValid = function() return true end }
    package.loaded.UEHelpers = {
        GetKismetSystemLibrary = function() return KSL end,
        GetPlayerController = function() return PC end,
    }
    local log = require("log")
    log.sink = function(level, fmt, ...) LOGS[#LOGS + 1] = level .. ": " .. string.format(fmt, ...) end
    log.debugOn = true
    assets = require("assets")
    -- The engine brings the asset in.
    function arrive(p) WORLD[p], READY[p] = true, true end
'''


def _logs(game):
    return list(game.eval("LOGS").values())


def test_an_asset_is_asked_for_once_and_taken_when_the_engine_has_it(game):
    game.run(SETUP)
    assert game.eval('assets.want("/Game/A.A")') is None
    assert game.eval('assets.pending("/Game/A.A")') is True
    assert game.eval("#OLD") == 0 and game.eval("#ASKED") == 1
    # No delegate and no link: the engine calls nothing back.
    assert game.eval("ASKED[1].delegate") is None and game.eval("ASKED[1].linkage") == -1
    assert game.eval("ASKED[1].target == PC and ASKED[1].ctx == PC") is True
    game.run('T = 100.05 assets.tick()')
    assert game.eval('assets.want("/Game/A.A")') is None and game.eval("#ASKED") == 1
    game.run('arrive("/Game/A.A") T = 100.1 assets.tick()')
    assert game.eval('assets.want("/Game/A.A").path') == "/Game/A.A"
    assert game.eval('assets.pending("/Game/A.A")') is False and game.eval("#OLD") == 0
    assert any("A loaded in the background after 100 ms" in l for l in _logs(game))


def test_an_object_still_being_loaded_is_not_handed_out(game):
    """UE4SS finds an object the loader has made but not finished; only the
    engine's own answer counts."""
    game.run(SETUP)
    game.run('assets.want("/Game/A.A") WORLD["/Game/A.A"] = true T = 100.1 assets.tick()')
    assert game.eval('assets.want("/Game/A.A")') is None and game.eval('assets.find("/Game/A.A")') is None
    game.run('READY["/Game/A.A"] = true assets.tick()')
    assert game.eval('assets.find("/Game/A.A").path') == "/Game/A.A"


def test_what_is_loaded_already_is_not_asked_for(game):
    game.run(SETUP)
    game.run('WORLD["/Game/A.A"] = true')
    assert game.eval('assets.want("/Game/A.A").path') == "/Game/A.A"
    assert game.eval("#ASKED") == 0 and game.eval("#OLD") == 0


def test_each_load_has_an_id_of_its_own(game):
    game.run(SETUP)
    game.run('assets.want("/Game/A.A") assets.want("/Game/B.B")')
    assert game.eval("ASKED[1].uuid ~= ASKED[2].uuid") is True


def test_an_asset_that_does_not_come_is_loaded_the_old_way(game):
    game.run(SETUP)
    game.run('assets.want("/Game/A.A") T = 104.9 assets.tick()')
    assert game.eval("#OLD") == 0
    game.run('T = 105 assets.tick()')
    assert list(game.eval("OLD").values()) == ["/Game/A.A"]
    assert game.eval('assets.want("/Game/A.A").path') == "/Game/A.A"
    assert any(l.startswith("warn: assets: /Game/A.A did not come in 5 s") for l in _logs(game))
    # The next asset is tried in the background again.
    assert game.eval('assets.want("/Game/B.B")') is None and game.eval("#ASKED") == 2


def test_a_path_that_loads_neither_way_is_left_alone_for_a_while(game):
    game.run(SETUP)
    game.run('NO_SUCH["/Game/X.X"] = true assets.want("/Game/X.X") T = 105 assets.tick()')
    assert game.eval('assets.failed("/Game/X.X")') is True
    game.run('T = 120')
    assert game.eval('assets.want("/Game/X.X")') is None
    assert game.eval("#ASKED") == 1 and game.eval("#OLD") == 1
    game.run('T = 136')
    assert game.eval('assets.failed("/Game/X.X")') is False
    assert game.eval('assets.want("/Game/X.X")') is None and game.eval("#ASKED") == 2


def test_an_engine_call_that_fails_turns_the_background_off(game):
    game.run(SETUP)
    game.run('THROWS = true')
    assert game.eval('assets.want("/Game/A.A").path') == "/Game/A.A"
    assert game.eval("assets.background") is False
    assert sum("loading the old way from now on" in l for l in _logs(game)) == 1
    game.run('THROWS = false')
    assert game.eval('assets.want("/Game/B.B").path') == "/Game/B.B"
    assert list(game.eval("OLD").values()) == ["/Game/A.A", "/Game/B.B"] and game.eval("#ASKED") == 0


def test_a_reference_the_engine_reads_no_path_in_is_not_loaded_with(game):
    game.run(SETUP)
    game.run('VALID = false')
    assert game.eval('assets.want("/Game/A.A").path') == "/Game/A.A"
    assert game.eval("assets.background") is False and game.eval("#ASKED") == 0


def test_what_was_on_its_way_when_the_background_went_off_is_loaded_the_old_way(game):
    game.run(SETUP)
    game.run('assets.want("/Game/A.A") THROWS = true assets.want("/Game/B.B") assets.tick()')
    assert sorted(game.eval("OLD").values()) == ["/Game/A.A", "/Game/B.B"]
    assert game.eval('assets.pending("/Game/A.A")') is False


def test_loaded_but_never_reported_ready_turns_the_background_off(game):
    game.run(SETUP)
    game.run('assets.want("/Game/A.A") WORLD["/Game/A.A"] = true T = 105 assets.tick()')
    assert game.eval("assets.background") is False and game.eval("#OLD") == 0
    assert game.eval('assets.want("/Game/A.A").path') == "/Game/A.A"


def test_without_a_world_the_old_way_is_used(game):
    game.run(SETUP)
    game.run('PC = { IsValid = function() return false end }')
    assert game.eval('assets.want("/Game/A.A").path') == "/Game/A.A"
    assert game.eval("#ASKED") == 0 and game.eval("assets.background") is True


def test_a_new_world_forgets_what_was_asked_for(game):
    game.run(SETUP)
    game.run('assets.want("/Game/A.A") assets.reset() T = 106 assets.tick()')
    assert game.eval("#OLD") == 0 and game.eval('assets.pending("/Game/A.A")') is False


def test_a_class_path_is_there_after_the_old_load_of_its_blueprint(game):
    """LoadAsset answers with the asset; a class path gives nothing back but
    the class is loaded."""
    game.run(SETUP)
    game.run('''
        PC = { IsValid = function() return false end }
        LoadAsset = function(p) WORLD[p] = true return nil end
    ''')
    assert game.eval('assets.want("/Game/BP.BP_C").path') == "/Game/BP.BP_C"
