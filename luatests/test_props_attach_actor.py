"""props.lua: cargo fastened to the hull and unfastened through the game's
persistent subsystem (AttachActor / DetachActor), so the save gets the hull
as the parent (stock-take 2026-12-14); Unreal's attach and detach where the
subsystem is missing or the piece did not end up on the hull."""
from conftest import table
from test_loose_match import PROPS

ATTACH = PROPS + '''
function upval(fn, name)
    local i = 1
    while true do
        local n, v = debug.getupvalue(fn, i)
        if not n then return nil end
        if n == name then return v end
        i = i + 1
    end
end
fasten = upval(props.holdOnBoat, "fastenWithoutWeld")
ops = {}
HULL = { addr = 500 }
function HULL:IsValid() return true end
function HULL:GetAddress() return self.addr end
function piece()
    local comp = { phys = true, parent = nil }
    local owner = { RootComponent = comp }
    function comp:IsValid() return true end
    function comp:GetAddress() return 600 end
    function comp:GetOwner() return owner end
    function comp:GetAttachParent() return self.parent end
    function comp:SetSimulatePhysics(v) self.phys = v ops[#ops + 1] = "physics " .. tostring(v) end
    function comp:K2_AttachToComponent(p) self.parent = p ops[#ops + 1] = "unreal attach" end
    function comp:K2_DetachFromComponent() self.parent = nil ops[#ops + 1] = "unreal detach" end
    function comp:SetCollisionEnabled() end
    function comp:SetCollisionObjectType() end
    function comp:SetCollisionResponseToChannel() end
    function owner:GetAddress() return 700 end
    function owner:IsValid() return true end
    owner.Tags = {}
    return comp, owner
end
PS = { works = true }
function PS:IsValid() return true end
function PS:AttachActor(child, parent, effect)
    ops[#ops + 1] = "game attach"
    if self.works then child.RootComponent.parent = parent child.RootComponent.phys = true end
end
function PS:DetachActor(child)
    ops[#ops + 1] = "game detach"
    if self.works then child.RootComponent.parent = nil end
end
FindFirstOf = function(n) if n == "VoyagePersistentSubsystem" and PS then return PS end end
package.loaded.persist = nil
require("persist").SAME_TICK = 0
'''


def test_fastened_through_the_game_and_physics_stays_off(game):
    game.run(ATTACH)
    game.run('comp = piece() fasten(comp, HULL)')
    assert game.eval('comp.parent == HULL') is True
    assert game.eval('comp.phys') is False
    assert "game attach" in table(game.eval('ops'))
    assert "unreal attach" not in table(game.eval('ops'))


def test_unreal_attach_when_the_game_did_not_attach(game):
    game.run(ATTACH)
    game.run('PS.works = false comp = piece() fasten(comp, HULL)')
    assert game.eval('comp.parent == HULL') is True
    assert table(game.eval('ops'))[-1] == "unreal attach"


def test_unreal_attach_without_the_subsystem(game):
    game.run(ATTACH)
    game.run('PS = nil comp = piece() fasten(comp, HULL)')
    assert game.eval('comp.parent == HULL') is True
    assert "game attach" not in table(game.eval('ops'))


def test_unfastened_through_the_game(game):
    game.run(ATTACH)
    game.run('comp = piece() comp.parent = HULL props.unfasten(comp)')
    assert game.eval('comp.parent') is None
    assert "game detach" in table(game.eval('ops')) and "unreal detach" not in table(game.eval('ops'))


def test_unreal_detach_when_the_game_left_it_on(game):
    game.run(ATTACH)
    game.run('PS.works = false comp = piece() comp.parent = HULL props.unfasten(comp)')
    assert game.eval('comp.parent') is None
    assert table(game.eval('ops'))[-1] in ("unreal detach", "physics true", "physics false")
    assert "unreal detach" in table(game.eval('ops'))
