"""build.lua's repair of the blueprints (drift.lua's "build" domain, M.heal):
a guest asks the host for the blueprints it lacks (bpask) and the host says
each again to that guest alone, with the placer's slot; a blueprint only the
guest has is said again when it placed it, and removed when it is a ghost or
a copy of one that is gone at the host."""

from test_build_guess import WORLD

ITEM = "/Game/Items/Item_Solar.Item_Solar"
SOLAR = "/Game/Modules/BP_Module_Solar.BP_Module_Solar_C"

SETUP = WORLD + '''
to, asked = {}, {}
net.sendTo = function(slot, ...) to[#to + 1] = { slot, ... } end
net.sendHost = function(...) asked[#asked + 1] = { ... } end
local ghostN = 0
-- "summon X" makes the module, as the game's console does.
build.init(net, function(...) logged[#logged + 1] = string.format(...) end, function() return clock end, props,
    function(cmd)
        ghostN = ghostN + 1
        actor(L .. "Ghost_" .. ghostN, "/Game/Modules/BP_Module_Solar." .. cmd:match("summon (.+)"), 0, nil, true)
    end,
    function() return { Pawn = PAWN0 } end)
actor("/Game/Items/Item_Solar.Item_Solar", "/Script/Voyage.Item", 0, nil, false)
-- The lines to one player since the last call: "slot kind field field ...".
function tookTo()
    local out = {}
    for _, m in ipairs(to) do
        local f = {}
        for i = 1, 20 do if m[i] ~= nil then f[#f + 1] = tostring(m[i]) end end
        out[#out + 1] = table.concat(f, " ")
    end
    to = {}
    return table.concat(out, ",")
end
function keys()
    local fabs, ghosts = build.ledger()
    local out = {}
    for _, f in pairs(fabs or {}) do out[#out + 1] = f.key end
    for k in pairs(ghosts) do out[#out + 1] = k end
    table.sort(out)
    return table.concat(out, ",")
end
function alive(pattern)
    local n = 0
    for path, a in pairs(actors) do if a.alive and path:find(pattern, 1, true) then n = n + 1 end end
    return n
end
function said(pattern)
    for _, l in ipairs(logged) do if l:find(pattern, 1, true) then return true end end
    return false
end
-- A real copy can be made here (the effect subsystem, the factory, a boat).
function copies()
    local n = 0
    FindFirstOf = function() return {
        IsValid = function() return true end,
        Fabricate = function(_, owner, item, t)
            n = n + 1
            return blueprint(L .. "Copy_" .. n, t.Translation.X, "-88" .. n)
        end } end
    package.loaded.boat.list = function() return { { IsValid = function() return true end } } end
    actor("/Game/Blueprints/Fabrication/BP_Physical_Fabricator_Factory.BP_Physical_Fabricator_Factory_C", "/Script/X", 0, nil, false)
end
function guest(slot) props.isHost = false net.me = slot end
function bp(from, key, placer)
    build.handle({ "bp", "x", key, "/Game/Items/Item_Solar.Item_Solar", "300", "0", "0", "90",
        "-", "0", "0", "0", "0", "0", "0", placer, from = from })
end
'''

LINE = ITEM + " 300 0 0 90 - 0 0 0 0 0 0"


def start(game):
    game.run(SETUP)


def test_host_says_its_own_blueprint_again_to_the_asker_only(game):
    start(game)
    game.run('blueprint(L .. "Fab", 200, "101") tick()')
    assert game.eval('took()') == "bp 101"
    game.run('build.handle({ "bpask", "x", "101", from = 3 })')
    # The line of the first time, and the placer: the host itself.
    assert game.eval('tookTo()') == "3 bp 101 /Game/Items/Item_Battery.Item_Battery 200.0 0.0 0.0 0.00 - 0 0 0 0 0 0 1"
    assert game.eval('took()') == ""                      # nothing to everyone


def test_host_does_not_answer_a_key_it_does_not_have_and_logs_it(game):
    start(game)
    game.run('blueprint(L .. "Fab", 200, "101") tick() took()')
    game.run('build.handle({ "bpask", "x", "nope", "101", from = 2 })')
    assert game.eval('tookTo()').startswith("2 bp 101 ")
    assert game.eval('said("asks for blueprint nope, which is not here")')
    assert game.eval('said("asked for 2 blueprints it lacks, 1 said again")')


def test_a_guest_answers_no_bpask(game):
    start(game)
    game.run('blueprint(L .. "Fab", 200, "101") tick() took() guest(2)')
    game.run('build.handle({ "bpask", "x", "101", from = 3 })')
    assert game.eval('tookTo()') == "" and game.eval('took()') == ""


def test_host_says_its_look_too(game):
    start(game)
    game.run('''
        local f = blueprint(L .. "Fab", 200, "101")
        f.DynamicMaterialInstOverlay = { IsValid = function() return true end,
            K2_GetVectorParameterValue = function() return { R = 1, G = 0, B = 0 } end,
            K2_GetScalarParameterValue = function() return 0.5 end }
        tick() tick() took()
        build.handle({ "bpask", "x", "101", from = 2 })
    ''')
    assert game.eval('tookTo()').split(",")[1] == "2 bplook 101 1.00 0.00 0.00 0.50"


def test_host_says_a_copy_of_a_third_players_blueprint_with_its_placer_and_look(game):
    start(game)
    game.run('copies() bp(3, "3:7") build.handle({ "bplook", "x", "3:7", "1.00", "0.10", "0.20", "0.00", from = 3 })')
    assert game.eval('alive("Copy_")') == 1
    game.run('build.handle({ "bpask", "x", "3:7", from = 2 })')
    assert game.eval('tookTo()') == "2 bp 3:7 " + LINE + " 3,2 bplook 3:7 1.00 0.10 0.20 0.00"
    # Parked (the world unloaded it far from the host): still said.
    game.run('runDelayed() actors[L .. "Copy_1"].loc.X = 9000 tick() actors[L .. "Copy_1"].alive = false tick()')
    assert game.eval('keys()') == "3:7"
    game.run('build.handle({ "bpask", "x", "3:7", from = 2 })')
    assert game.eval('tookTo()').startswith("2 bp 3:7 " + LINE + " 3")
    # Removed by its placer while parked: not in the ledger, not said.
    game.run('build.handle({ "bpgone", "x", "3:7", from = 3 })')
    assert game.eval('keys()') == ""
    game.run('build.handle({ "bpask", "x", "3:7", from = 2 })')
    assert game.eval('tookTo()') == ""


def test_host_says_a_ghost_from_the_line_it_was_made_from(game):
    start(game)
    game.run('build.learn("%s", "%s") bp(3, "3:7")' % (ITEM, SOLAR))
    assert game.eval('alive("Ghost_")') == 1 and game.eval('keys()') == "3:7"
    game.run('build.handle({ "bpask", "x", "3:7", from = 2 })')
    assert game.eval('tookTo()') == "2 bp 3:7 " + LINE + " 3"
    game.run('build.handle({ "bpgone", "x", "3:7", from = 3 }) build.handle({ "bpask", "x", "3:7", from = 2 })')
    assert game.eval('tookTo()') == ""


def test_host_does_not_guess_a_blueprint_without_an_item(game):
    start(game)
    game.run('''
        local f = blueprint(L .. "Fab", 200, "101")
        f.FabricationItemOrPattern = nil
        tick() took()
        build.handle({ "bpask", "x", "101", from = 2 })
    ''')
    assert game.eval('keys()') == "101"
    assert game.eval('tookTo()') == ""
    assert game.eval('said("blueprint 101 cannot be described for player 2")')


def test_guest_shows_it_once_even_when_it_comes_twice_and_for_its_placer(game):
    start(game)
    game.run('guest(2) build.learn("%s", "%s") bp(1, "3:7", "3") bp(1, "3:7", "3")' % (ITEM, SOLAR))
    assert game.eval('alive("Ghost_")') == 1 and game.eval('keys()') == "3:7"
    # Player 3's ghost, not the host's: it goes when player 3 leaves.
    game.run('''
        LEFT = nil
        build.peers = { onLeave = function(fn) LEFT = fn end, onPuppet = function() end, each = function() end }
        tick() LEFT(1)
    ''')
    assert game.eval('alive("Ghost_")') == 1
    game.run('LEFT(3)')
    assert game.eval('alive("Ghost_")') == 0 and game.eval('keys()') == ""


def test_guest_makes_one_real_copy_when_it_comes_twice(game):
    start(game)
    game.run('guest(2) copies() bp(1, "3:7", "3") bp(1, "3:7", "3")')
    assert game.eval('alive("Copy_")') == 1 and game.eval('keys()') == "3:7"


def test_only_the_host_names_a_placer(game):
    start(game)
    game.run('guest(2) copies() bp(4, "4:1", "3")')
    assert game.eval('(function() for _, f in pairs(build.ledger()) do return f.owner end end)()') == 4


def test_guest_does_not_show_its_own_blueprint_that_is_gone_here(game):
    start(game)
    game.run('guest(2) copies() build.learn("%s", "%s") bp(1, "2:5", "2")' % (ITEM, SOLAR))
    assert game.eval('keys()') == "" and game.eval('alive("Copy_")') == 0 and game.eval('alive("Ghost_")') == 0
    assert game.eval('said("the host still has my blueprint 2:5")')


def test_guest_asks_for_all_keys_of_a_repair_in_one_line(game):
    start(game)
    game.run('guest(2)')
    assert game.eval('build.heal.ready()') is None
    game.run('build.heal.take("3:7", "1") build.heal.take("1:2", "1")')
    assert game.eval('#asked') == 0
    game.run('build.heal.done()')
    assert game.eval('#asked') == 1
    assert game.eval('table.concat(asked[1], " ")') == "bpask 3:7 1:2"
    # Nothing left over for the next repair.
    game.run('build.heal.done()')
    assert game.eval('#asked') == 1


def test_many_keys_go_in_several_lines(game):
    start(game)
    game.run('guest(2) build.heal.PART = 30 for i = 1, 10 do build.heal.take("3:10" .. i, "1") end build.heal.done()')
    lines = game.eval('#asked')
    assert lines > 1
    n = 0
    for i in range(1, lines + 1):
        line = game.eval('table.concat(asked[%d], " ")' % i)
        assert line.startswith("bpask ") and len(line) - len("bpask ") <= 30
        n += len(line.split()) - 1
    assert n == 10


def test_guest_does_not_ask_for_one_it_is_finishing(game):
    start(game)
    game.run('guest(2) blueprint(L .. "Fab", 0, "101") tick()')
    key = game.eval('took()').split()[1]
    # Built, the module has no save id yet: built waits, the key is gone here.
    game.run('module(L .. "Solar", 0, nil) hook(L .. "Fab", L .. "Solar") actors[L .. "Fab"].alive = false tick()')
    assert game.eval('took()') == "" and game.eval('keys()') == ""
    assert game.eval('(pcall(build.heal.take, "%s", "1"))' % key) is False
    game.run('build.heal.done()')
    assert game.eval('#asked') == 0


def test_guest_says_its_own_blueprint_again_when_the_host_lacks_it(game):
    start(game)
    game.run('guest(2) blueprint(L .. "Fab", 200, "101") tick()')
    first = game.eval('table.concat(sent[1], " ")')
    assert first.startswith("bp 101 ")
    game.run('sent = {} build.heal.extra("101", "1")')
    assert game.eval('#sent') == 1 and game.eval('table.concat(sent[1], " ")') == first     # to everyone
    assert game.eval('actors[L .. "Fab"].alive') is True
    game.run('sent = {} tick() tick()')
    assert game.eval('took()') == "" and game.eval('keys()') == "101"


def test_guest_never_removes_its_own_blueprint_under_a_key_another_made_too(game):
    start(game)
    game.run('guest(2) blueprint(L .. "Fab", 200, "101") tick() took() bp(3, "101")')
    game.run('build.heal.extra("101", "1")')
    assert game.eval('actors[L .. "Fab"].alive') is True
    assert game.eval('took()') == "bp 101"


def test_guest_removes_a_ghost_that_is_gone_at_the_host(game):
    start(game)
    game.run('guest(2) build.learn("%s", "%s") bp(3, "3:7")' % (ITEM, SOLAR))
    assert game.eval('alive("Ghost_")') == 1
    game.run('build.heal.extra("3:7", "1") tick() tick()')
    assert game.eval('alive("Ghost_")') == 0 and game.eval('keys()') == ""
    assert game.eval('took()') == ""                      # and says nothing of it


def test_guest_removes_a_copy_that_is_gone_at_the_host(game):
    start(game)
    game.run('guest(2) copies() bp(3, "3:7") tick()')
    assert game.eval('alive("Copy_")') == 1
    game.run('build.heal.extra("3:7", "1") tick() tick()')
    assert game.eval('alive("Copy_")') == 0 and game.eval('keys()') == ""
    assert game.eval('took()') == ""


def test_not_ready_while_a_save_blueprint_waits_for_its_name(game):
    # The host's name has come, poll has not renamed the blueprint yet: its
    # old key would be removed as "only here".
    game.run(SETUP + '''
        guest(3)
        names = {}
        props.wire = function(id) return names[id] or id end
        build.reset()
    ''')
    assert game.eval('build.heal.ready()') == "the blueprints here are not listed yet"
    game.run('blueprint(L .. "Saved", 200, "-77") tick()')
    assert game.eval('build.heal.ready()') is None
    game.run('names["-77"] = "g2x5_-12"')
    assert game.eval('build.heal.ready()') == "a blueprint from the save is being renamed"
    game.run('ready = false props.idsReady = function() return ready end tick()')
    assert game.eval('keys()') == "g2x5_-12"
    assert game.eval('build.heal.ready()') == "the host's names have not all come"
    game.run('ready = true')
    assert game.eval('build.heal.ready()') is None


def test_a_finished_blueprint_leaves_the_ledger_in_both_games(game):
    # So the repair never asks a finished one back as a ghost.
    start(game)
    game.run('blueprint(L .. "Fab", 0, "101") tick() took()')
    game.run('module(L .. "Solar", 0, "501") hook(L .. "Fab", L .. "Solar") actors[L .. "Fab"].alive = false tick()')
    assert game.eval('took()') == "built 101 501" and game.eval('keys()') == ""
    game.run('guest(2) copies() bp(1, "1:9")')
    assert game.eval('keys()') == "1:9"
    game.run('''build.handle({ "built", "x", "1:9", "%s", "300", "0", "0", "0", "0", "0", "601", "%s",
        "-", "0", "0", "0", "0", "0", "0", from = 1 })''' % (SOLAR, ITEM))
    assert game.eval('keys()') == "" and game.eval('alive("Copy_")') == 0


def test_main_wires_the_repair():
    from conftest import SCRIPTS
    main = (SCRIPTS / "main.lua").read_text(encoding="utf-8")
    assert "heal = { build = build.heal, machines = machines.heal }" in main
    assert "build.handle(msg)" in main
