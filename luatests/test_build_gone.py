"""Audit #17: a blueprint missing from one poll was taken for one the player
removed, and bpgone took it out of every game. Only a player within 30 m of
where it stood now sends bpgone; one gone further away (or with the player's
place unknown) is the world unloading it: it is parked under its save id and
taken back, unannounced, when it loads again. A poll whose blueprint list is
not complete judges nothing."""

from test_build_guess import WORLD

SETUP = WORLD + '''
pawnAt = { X = 0, Y = 0, Z = 0 }
PAWN = { IsValid = function() return true end, GetWorld = function() return {} end,
    K2_GetActorLocation = function() return { X = pawnAt.X, Y = pawnAt.Y, Z = pawnAt.Z } end }
pc = { Pawn = PAWN }
muted = {}
props.suppressGone = function(id) muted[#muted + 1] = id end
build.init(net, function(...) logged[#logged + 1] = string.format(...) end, function() return clock end, props,
    function() end, function() return pc end)
function keys()
    local fabs = build.ledger()
    local out = {}
    for _, f in pairs(fabs or {}) do out[#out + 1] = f.key end
    table.sort(out)
    return table.concat(out, ",")
end
'''


def start(game):
    game.run(SETUP)


def test_far_blueprint_gone_is_parked_not_sent(game):
    start(game)
    game.run('blueprint(L .. "Fab", 5000, "101") tick()')
    assert game.eval('took()') == "bp 101"
    game.run('actors[L .. "Fab"].alive = false tick()')
    assert game.eval('took()') == ""
    # Still known (drift's build digest counts it), only not loaded.
    assert game.eval('keys()') == "101"


def test_parked_blueprint_comes_back_without_bp_and_can_be_removed(game):
    start(game)
    game.run('blueprint(L .. "Fab", 5000, "101") tick() took()')
    game.run('actors[L .. "Fab"].alive = false tick()')
    # Loaded again (another object name, the same save id): not a new one.
    game.run('blueprint(L .. "Fab2", 5000, "101") tick()')
    assert game.eval('took()') == ""
    assert game.eval('build.ledger()[L .. "Fab2"].key') == "101"
    game.run('pawnAt.X = 4900 actors[L .. "Fab2"].alive = false tick()')
    assert game.eval('took()') == "bpgone 101"


def test_near_blueprint_gone_sends_one_bpgone(game):
    start(game)
    game.run('blueprint(L .. "Fab", 200, "101") tick() took()')
    game.run('actors[L .. "Fab"].alive = false tick() tick() tick()')
    assert game.eval('took()') == "bpgone 101"
    assert game.eval('keys()') == ""


def test_failed_list_judges_nothing(game):
    start(game)
    game.run('blueprint(L .. "Fab", 200, "101") tick() took()')
    game.run('''
        local real = FindObjects
        FindObjects = function(n, c, ...)
            if c == "BP_Location_Fabricator_C" then error("no list") end
            return real(n, c, ...)
        end
        tick()
        FindObjects = real
    ''')
    assert game.eval('took()') == ""
    assert game.eval('keys()') == "101"
    game.run('tick()')
    assert game.eval('took()') == ""


def test_failed_first_list_does_not_end_the_save_poll(game):
    game.run(SETUP + '''
        build.reset()
        blueprint(L .. "Saved", 200, "-5")
        local real = FindObjects
        FindObjects = function(n, c, ...)
            if c == "BP_Location_Fabricator_C" then error("no list") end
            return real(n, c, ...)
        end
        tick()
        FindObjects = real
        tick()
    ''')
    # Seen first in a complete poll: from the save, not announced as new.
    assert game.eval('took()') == ""
    assert game.eval('build.ledger()[L .. "Saved"].fromSave') is True


def test_no_pawn_is_not_a_witness(game):
    start(game)
    game.run('blueprint(L .. "Fab", 200, "101") tick() took()')
    game.run('pc.Pawn = nil actors[L .. "Fab"].alive = false tick()')
    assert game.eval('took()') == ""
    assert game.eval('keys()') == "101"


def test_blueprint_on_a_moving_boat_is_judged_where_it_is_now(game):
    start(game)
    game.run('blueprint(L .. "Fab", 200, "101") tick() took()')
    # The boat carries it (and the player) 60 m on.
    game.run('actors[L .. "Fab"].loc.X = 6200 pawnAt.X = 6000 tick()')
    game.run('actors[L .. "Fab"].alive = false tick()')
    assert game.eval('took()') == "bpgone 101"


def _copy(game, fab_id):
    game.run('''
        FindFirstOf = function() return {
            IsValid = function() return true end,
            Fabricate = function(_, owner, item, t)
                local f = blueprint(L .. "Copy", t.Translation.X, %s)
                f.badRot = true
                return f
            end } end
        package.loaded.boat.list = function() return { { IsValid = function() return true end } } end
        actor("/Game/Blueprints/Fabrication/BP_Physical_Fabricator_Factory.BP_Physical_Fabricator_Factory_C", "/Script/X", 0, nil, false)
        actor("/Game/Items/Item_Solar.Item_Solar", "/Script/Voyage.Item", 0, nil, false)
        build.handle({ "bp", "x", "2:7", "/Game/Items/Item_Solar.Item_Solar", "5000", "0", "0", "0",
            "-", "0", "0", "0", "0", "0", "0", from = 2 })
        tick() took()
    ''' % fab_id)


def test_far_copy_without_save_id_is_dropped_quietly(game):
    start(game)
    _copy(game, "nil")
    game.run('actors[L .. "Copy"].alive = false tick()')
    assert game.eval('took()') == ""
    assert game.eval('keys()') == ""


def test_copy_gets_its_save_id_late_and_is_muted_again_when_it_comes_back(game):
    start(game)
    _copy(game, "nil")
    game.run('actors[L .. "Copy"].id = "-88" runDelayed()')
    assert game.eval('table.concat(muted, ",")') == "-88"
    game.run('actors[L .. "Copy"].alive = false tick()')
    assert game.eval('took()') == "" and game.eval('keys()') == "2:7"
    game.run('blueprint(L .. "Copy2", 5000, "-88") tick()')
    assert game.eval('took()') == ""
    assert game.eval('build.ledger()[L .. "Copy2"].copy') is True
    assert game.eval('table.concat(muted, ",")') == "-88,-88"


def test_parked_blueprint_removed_elsewhere_goes_when_it_loads(game):
    start(game)
    _copy(game, '"-88"')
    game.run('runDelayed() actors[L .. "Copy"].alive = false tick()')
    game.run('build.handle({ "bpgone", "x", "2:7", from = 2 })')
    game.run('blueprint(L .. "Copy2", 5000, "-88") tick() tick()')
    assert game.eval('actors[L .. "Copy2"].alive') is False
    assert game.eval('took()') == "" and game.eval('keys()') == ""


def test_parked_save_blueprint_is_renamed_too(game):
    game.run(SETUP + '''
        props.isHost = false net.me = 3
        names = {}
        props.wire = function(id) return names[id] or id end
        build.reset()
        blueprint(L .. "Saved", 5000, "-77")
        tick()
        actors[L .. "Saved"].alive = false tick()
        names["-77"] = "g2x5_-12" tick()
    ''')
    assert game.eval('keys()') == "g2x5_-12"
