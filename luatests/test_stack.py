"""stack.lua and its use in props.lua: crates on pallets, and pallets that creep
over the deck (user 2026-12-15)."""
from test_props_watch import BOAT, SETUP

TAGS = '''
function tagList(...)
    local t = { ... }
    function t:ForEach(fn) for i, n in ipairs(self) do fn(i, { get = function() return { ToString = function() return n end } end }) end end
    function t:Empty() for i = #self, 1, -1 do self[i] = nil end end
    return t
end
function hasTag(a, n) for _, x in ipairs(a.Tags) do if x == n then return true end end return false end
function actorWith(base, ...)
    local r = { IsValid = function() return true end, GetAddress = function() return 501 end,
        ComponentHasTag = function(_, n) return base and n == "WeldBase" end }
    local a = { Tags = tagList(...), RootComponent = r, IsValid = function() return true end, GetAddress = function() return 500 end,
        ActorHasTag = function(s, n) return hasTag(s, n) end }
    function r:GetOwner() return a end
    return a, r
end
'''


def test_a_pallet_never_keeps_the_tag_that_drops_its_load(game):
    game.run(SETUP + TAGS)
    game.run('''
        stack = require("stack")
        a = actorWith(true, "Restored", "Detachable", "WeldChain")
        done, again = stack.freeChain(a), stack.freeChain(a)
        b = actorWith(false, "Detachable", "WeldChain")
        other = stack.freeChain(b)
    ''')
    assert game.eval('done') is True and game.eval('again') is False
    assert game.eval('table.concat(a.Tags, ",")') == "Restored,Detachable"
    assert game.eval('other') is False and game.eval('hasTag(b, "WeldChain")') is True


def test_the_mods_own_weld_tags(game):
    game.run(SETUP + TAGS)
    game.run('''
        for _, n in ipairs({ "SetCollisionObjectType", "SetCollisionResponseToChannel" }) do _G[n] = function() end end
        function weldTags(base, on, ...)
            local a, r = actorWith(base, ...)
            r.SetCollisionObjectType = function() end
            r.SetCollisionResponseToChannel = function() end
            props.setWelded(r, on)
            return table.concat(a.Tags, ",")
        end
    ''')
    assert game.eval('weldTags(true, true, "X")') == "X,Detachable"
    assert game.eval('weldTags(true, true, "X", "WeldChain")') == "X,Detachable"
    assert game.eval('weldTags(false, true, "X")') == "X,Detachable,WeldChain"
    assert game.eval('weldTags(false, false, "X", "Detachable", "WeldChain")') == "X"


def test_the_sweep_takes_one_pallet_a_tick_from_the_live_list(game):
    game.run(SETUP + TAGS)
    game.run('''
        stack, native = require("stack"), require("native")
        list = {}
        for i = 1, 3 do list[i] = actorWith(true, "Detachable", "WeldChain") end
        native.liveOn = true
        native.all = function() return list, 1 end
        function left() local n = 0 for _, a in ipairs(list) do if hasTag(a, "WeldChain") then n = n + 1 end end return n end
        stack.sweep(0) one = left()
        stack.sweep(0) stack.sweep(0)
    ''')
    assert game.eval('one') == 2 and game.eval('left()') == 0


def test_the_tick_frees_the_pallets_without_the_dll_too(game):
    game.run(SETUP + TAGS)
    game.run('''
        a = actorWith(true, "Detachable", "WeldChain")
        local find = FindObjects
        FindObjects = function(n, cls, ...) if cls == "BP_Donk_Pallet_New_C" then return { a } end return find(n, cls, ...) end
        pcall(props.tick)
    ''')
    assert game.eval('hasTag(a, "WeldChain")') is False


PALLET = BOAT + '''
attached = {}
package.loaded.persist = { attach = function(child, parent)
    attached[#attached + 1] = parent
    child.RootComponent.parent = parent
    child.RootComponent.welded = true
    return true
end }
persistCls = {}
palletOwner = { IsValid = function() return true end, GetAddress = function() return 600 end,
    GetAttachParentActor = function() return boatActor end,
    GetFName = function() return { ToString = function() return "Pallet" end } end,
    GetFullName = function() return "BP_Donk_Pallet_New_C /Game/L.L:Pallet" end,
    ActorHasTag = function() return false end,
    GetComponentByClass = function() return { IsValid = function() return true end, PersistentUniqueId = -77,
        GetAddress = function() return 602 end, GetOwner = function() return palletOwner end } end }
pallet = { IsValid = function() return true end, GetAddress = function() return 601 end, GetOwner = function() return palletOwner end,
    GetFName = function() return { ToString = function() return "MeshComponent" end } end,
    K2_GetComponentToWorld = function() return {} end, GetAttachParent = function() return hull end,
    ComponentHasTag = function(_, n) return n == "WeldBase" end }
palletOwner.RootComponent = pallet
deck = hull
hull.ComponentHasTag = function(_, n) return n == "WeldBase" end
boatActor.RootComponent = hull
package.loaded.boat.isBoat = function(a) return a == boatActor end
below = pallet
lib.LineTraceSingle = function(_, _, _, _, _, _, _, _, out) if not below then return false end
    out.Component = { get = function() return below end } return true end
lib.InverseTransformLocation = function(_, _, l) return l end
function crate()
    local c = boatPiece()
    local o = c:GetOwner()
    o.RootComponent = c
    o.GetAddress = function() return 700 end
    o.ActorHasTag = function() return false end
    o.SetActorEnableCollision = function() end
    c.at = { X = 0, Y = 0, Z = 0 }
    function c:K2_GetComponentLocation() return self.at end
    return c
end
'''


def test_another_players_crate_is_welded_to_the_pallet_it_stands_on(game):
    game.run(PALLET)
    game.run('c = crate() props.watch("g2x1_5", c) rested("g2x1_5")')
    assert game.eval('#attached') == 1 and game.eval('attached[1] == pallet') is True
    assert game.eval('welds') == 0                       # the game's own weld, not a second one
    assert "|-77|MeshComponent|" in next(s for s in game.eval('sent').values() if s.startswith("weld|"))


def test_on_the_bare_deck_it_is_fastened_to_the_hull_and_not_welded(game):
    game.run(PALLET)
    game.run('below = deck c = crate() props.watch("g2x1_5", c) rested("g2x1_5")')
    assert game.eval('welds') == 0
    assert game.eval('#attached') == 1 and game.eval('attached[1] == hull') is True


def _look(game, step, n=1):
    for _ in range(n):
        game.run(f'c.at = {{ X = c.at.X + {step}, Y = 0, Z = 0 }} for i = 1, 10 do props.awaitTick("h1", a) end')


def _waiting(game):
    game.run(PALLET)
    game.run('below = deck c = crate() a = { comp = c, path = c.path, untilT = clock + 30 }')


def test_a_creeping_piece_gets_the_games_weld(game):
    _waiting(game)
    # A part of the deck with a name of this game alone lies under it.
    game.run('below = { IsValid = hull.IsValid, ComponentHasTag = hull.ComponentHasTag, GetAddress = function() return 78 end }')
    _look(game, 2)                                       # the first look: nothing to compare
    _look(game, 2)
    assert game.eval('#attached') == 0                   # once may be the end of the landing
    _look(game, 2)
    assert game.eval('#attached') == 1 and game.eval('attached[1] == hull') is True
    assert game.eval('has("weld")') is True and game.eval('welds') == 0


def test_a_still_piece_and_a_shoved_one_are_left_to_the_game(game):
    for step in (0, 0.4, 60):
        game.run('package.loaded.props, package.loaded.stack = nil, nil')
        _waiting(game)
        _look(game, step, 8)
        assert game.eval('#attached') == 0, step


def test_nothing_is_welded_on_a_moving_or_followed_boat_or_off_a_weld_part(game):
    for change in ('boatActor.GetVelocity = function() return { X = 900, Y = 0, Z = 0 } end',
                   'package.loaded.boat.peerControls = function() return true end',
                   'hull.ComponentHasTag = function() return false end'):
        game.run('package.loaded.props, package.loaded.stack = nil, nil')
        _waiting(game)
        game.run(change)
        _look(game, 2, 8)
        assert game.eval('#attached') == 0, change
