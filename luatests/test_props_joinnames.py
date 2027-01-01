"""Audit #16: the host's real copy of a guest's blueprint lies in the save under
the host's own save id. A player who joins later knows it only by that bare
id unless the host names it in the joiner's id map; then build.lua renames
the save blueprint to the placer's key, and bpgone/built for it match."""

from test_build_guess import WORLD
from test_props_gone_race import SETUP as ENDS

PROPS = '''
clock = 100
logs, sentTo = {}, {}
FName = function(s) return s end
StaticFindObject = function(path) return nil end
RotP = function(r) return r.Pitch end
package.loaded.boat = { list = function() return {} end, find = function() return nil end }
net = { HOST = 1, me = 1, send = function() end, sendSure = function() end,
    sendTo = function(slot, kind, ...) sentTo[#sentTo + 1] = { slot = slot, kind = kind, f = { ... } } end }
props = require("props")
props.init(net, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end,
    function() return { Pawn = nil } end, function() return clock end)
-- The id map lines sent to slot, each as "w=l,w=l".
function idmapTo(slot)
    local out = {}
    for _, e in ipairs(sentTo) do
        if e.slot == slot and e.kind == "idmap" and e.f[1] ~= "end" then
            local p = {}
            for i = 1, #e.f - 1, 2 do p[#p + 1] = e.f[i] .. "=" .. e.f[i + 1] end
            out[#out + 1] = table.concat(p, ",")
        end
    end
    return table.concat(out, ";")
end
function joinerReady(slot)
    clock = clock + 10
    props.noteSave(slot)
    props.handle({ "ready", "x", from = slot })
    for _ = 1, 5 do pcall(props.tick) end
end
'''


def test_host_names_the_copy_in_a_joiners_id_map(game):
    game.run(PROPS + 'props.isHost = true props.nameForJoiners("-77", "g2x5_-12") joinerReady(3)')
    assert game.eval('idmapTo(3)') == "g2x5_-12=-77"


def test_host_name_is_only_for_joiners(game):
    # The host's own wire() and lookups stay as they were.
    game.run(PROPS + 'props.isHost = true props.nameForJoiners("-77", "g2x5_-12")')
    assert game.eval('props.wire("-77")') == "-77"


def test_a_copy_made_after_the_joiners_save_is_not_named(game):
    game.run(PROPS + 'props.isHost = true clock = 200 props.noteSave(3) clock = 210 props.nameForJoiners("-77", "g2x5_-12")'
             ' props.handle({ "ready", "x", from = 3 }) for _ = 1, 5 do pcall(props.tick) end')
    assert game.eval('idmapTo(3)') == ""


def test_an_own_new_id_keeps_its_own_name(game):
    game.run(PROPS + 'props.isHost = true props.markOwn("-77") props.nameForJoiners("-77", "g2x5_-12") joinerReady(3)')
    assert game.eval('idmapTo(3)') == "h-77=-77"


def test_a_guest_never_names_for_joiners(game):
    game.run(PROPS + 'props.isHost = false net.me = 2 props.nameForJoiners("-77", "g2x5_-12") joinerReady(3)')
    assert game.eval('idmapTo(3)') == ""


def test_joiner_takes_the_name_from_the_host(game):
    game.run(PROPS + 'props.isHost = false net.me = 3'
             ' props.handle({ "idmap", "x", "g2x5_-12", "-77", from = 1 })')
    assert game.eval('props.wire("-77")') == "g2x5_-12"


# build.lua on both sides --------------------------------------------------------

def test_host_copy_is_named_for_joiners(game):
    game.run(WORLD)
    game.run('''
        named = {}
        props.nameForJoiners = function(l, w) named[#named + 1] = l .. "=" .. w end
        FindFirstOf = function() return {
            IsValid = function() return true end,
            Fabricate = function(_, owner, item, t) return blueprint(L .. "Copy", t.Translation.X, "-77") end } end
        package.loaded.boat.list = function() return { { IsValid = function() return true end } } end
        actor("/Game/Blueprints/Fabrication/BP_Physical_Fabricator_Factory.BP_Physical_Fabricator_Factory_C", "/Script/X", 0, nil, false)
        actor("/Game/Items/Item_Solar.Item_Solar", "/Script/Voyage.Item", 0, nil, false)
        build.handle({ "bp", "x", "g2x5_-12", "/Game/Items/Item_Solar.Item_Solar", "100", "0", "0", "0",
            "-", "0", "0", "0", "0", "0", "0", from = 2 })
    ''')
    assert game.eval('table.concat(named, ",")') == "-77=g2x5_-12"


def test_guest_copy_is_not_named(game):
    game.run(WORLD)
    game.run('''
        props.isHost = false net.me = 3
        named = {}
        props.nameForJoiners = function(l, w) named[#named + 1] = l .. "=" .. w end
        FindFirstOf = function() return {
            IsValid = function() return true end,
            Fabricate = function(_, owner, item, t) return blueprint(L .. "Copy", t.Translation.X, "-77") end } end
        package.loaded.boat.list = function() return { { IsValid = function() return true end } } end
        actor("/Game/Blueprints/Fabrication/BP_Physical_Fabricator_Factory.BP_Physical_Fabricator_Factory_C", "/Script/X", 0, nil, false)
        actor("/Game/Items/Item_Solar.Item_Solar", "/Script/Voyage.Item", 0, nil, false)
        build.handle({ "bp", "x", "g2x5_-12", "/Game/Items/Item_Solar.Item_Solar", "100", "0", "0", "0",
            "-", "0", "0", "0", "0", "0", "0", from = 2 })
    ''')
    assert game.eval('#named') == 0


def test_joiner_renames_the_save_blueprint_and_bpgone_removes_it(game):
    game.run(WORLD)
    game.run('''
        props.isHost = false net.me = 3
        names, muted = {}, {}
        props.wire = function(id) return names[id] or id end
        props.suppressGone = function(id) muted[#muted + 1] = id end
        build.reset()
        blueprint(L .. "FabSaved", 0, "-77")
        tick()      -- the joiner's first poll: the blueprint came with the save
    ''')
    assert game.eval('build.ledger()[L .. "FabSaved"].key') == "-77"
    game.run('names["-77"] = "g2x5_-12" tick()')
    assert game.eval('build.ledger()[L .. "FabSaved"].key') == "g2x5_-12"
    # Removed or built here it goes out under the placer's key (bpgone/built);
    # props must not also send gone|g2x5_-12, which took the placer's original.
    assert game.eval('table.concat(muted, ",")') == "-77"
    game.run('build.handle({ "bpgone", "x", "g2x5_-12", from = 2 })')
    assert game.eval('build.ledger()[L .. "FabSaved"]') is None
    assert game.eval('actors[L .. "FabSaved"].alive') is False


def _names(game):
    return sorted(filter(None, game.eval('NAMES').split(",")))


def test_what_ended_while_a_player_loads_keeps_its_name_for_that_player(game):
    """A teddy's blueprint made before a joiner's save was finished at the host while the
    joiner loaded. Left out of the names, the host's gone found nothing there, and the
    joiner's own blueprint made a second teddy (report 20270101-232648)."""
    game.run(ENDS)
    game.run('''
        props.isHost, NET.me, NAMES = true, 1, ""
        NET.sendTo = function(slot, kind, ...)
            if kind == "idmap" and (...) ~= "end" then
                local f = { ... }
                for i = 1, #f, 2 do NAMES = NAMES .. f[i] .. "=" .. f[i + 1] .. "," end
            end
        end
        before, during, stays = piece(-501, 1), piece(-502, 1), piece(-503, 1)
        for _, id in ipairs({ "-501", "-502", "-503" }) do props.markOwn(id) end
        clock = clock + 1 pickUp(before, 0)
        clock = clock + 1 props.noteSave(3)
        clock = clock + 1 pickUp(during, 0)
        clock = clock + 1 props.handle({ "ready", "x", from = 3 })
        for _ = 1, 5 do tick() end
    ''')
    assert _names(game) == ["h-502=-502", "h-503=-503"]      # not the one that is in no save


def test_a_gone_heard_before_the_name_takes_the_piece_once_it_is_named(game):
    game.run(ENDS)
    game.run('''
        props.isHost = false
        a, c = piece(-502, 1) COMPS = { c }
        for _ = 1, 80 do tick() end
        props.handle({ "gone", "1", "h-502", from = 1 })
        for _ = 1, 80 do tick() end
    ''')
    assert game.eval('#destroyed') == 0
    game.run('props.handle({ "idmap", "1", "h-502", "-502", from = 1 }) for _ = 1, 80 do tick() end')
    assert game.eval('destroyed[1]') == -502
