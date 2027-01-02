"""death.lua (audit #57): on the death screen the game's own buttons give way
to "respawn on the boat" and one "respawn at your friend" per other player
(the plain one with one other player); the buttons are made anew when a
player comes or goes while the screen is open; a respawn at a friend lands
beside that player, each slot on its own side only with more than one other
player; a friend who left meanwhile means the boat, and without a boat the
place the world loaded at.

The pawn, survival component and death screen are fakes; the revive's own
steps are not checked here (each is caught and logged on its own)."""
import math

import pytest

from conftest import table

SETUP = '''
logs = {}
loops = {}
LoopInGameThreadWithDelay = function(ms, fn) loops[#loops + 1] = fn end
local function obj(t) t = t or {} function t:IsValid() return true end return t end
local function name(s) return { ToString = function() return s end } end
SURV = obj()
WBLO = obj()
STAT = { ["/Script/Voyage.VoyageSurvivalComponent"] = SURV, ["/Script/UMG.Default__WidgetBlueprintLibrary"] = WBLO,
    ["/Game/UI/Focusable/BP_FocusableButton.BP_FocusableButton_C"] = obj() }
StaticFindObject = function(path) return STAT[path] end
FName = function(s) return s end
FText = function(s) return s end
Rot = function(p, y, r) return { Pitch = p, Yaw = y, Roll = r } end
RotP = function(r) return r.Pitch end
package.loaded.menu = { copyLook = function() end }
-- The player.
dead = false
survival = obj({ IsDead = function() return dead end, HasAttribute = function() return false end })
local comp = function() return obj({ enabled = 1, sim = false,
    GetCollisionEnabled = function(self) return self.enabled end, SetCollisionEnabled = function(self, v) self.enabled = v end,
    IsSimulatingPhysics = function(self) return self.sim end, SetSimulatePhysics = function(self, v) self.sim = v end,
    GetCollisionProfileName = function() return name("Pawn") end, GetCollisionResponseToChannel = function() return 2 end,
    RelativeLocation = { X = 0, Y = 0, Z = 0 }, RelativeRotation = { Pitch = 0, Yaw = 0, Roll = 0 } }) end
me = obj({ at = { X = 10, Y = 20, Z = 30 }, CapsuleComponent = comp(), Mesh = comp(), CharacterMovement = { MovementMode = 1 } })
function me:GetAttachParentActor() return nil end
function me:GetAddress() return 1 end
function me:K2_GetActorLocation() return self.at end
function me:K2_GetActorRotation() return { Pitch = 0, Yaw = 0, Roll = 0 } end
function me:K2_TeleportTo(dest) self.at, self.tp = dest, dest end
function me:GetComponentByClass(c) if c == SURV then return survival end end
pc = { Pawn = me }
-- The boat: its locator is found among the locator components.
boatActor = nil
FindObjects = function(_, cls)
    if cls == "VoyageLocatorComponent" and boatActor then
        return { obj({ properties = { Name = name("Mainboat") }, GetOwner = function() return boatActor end }) }
    end
    return {}
end
-- The death screen with its own buttons; the new ones are made by WBL:Create.
made = {}
panel = { AddChild = function(_, b) return obj({}) end, GetAllChildren = function() return made end }
hud = obj({ LoadGame = obj({ IsVisible = function() return true end, GetParent = function() return panel end,
    SetVisibility = function() end, Slot = {} }), ContinueFromLast = { SetVisibility = function() end } })
function hud:GetAddress() return 77 end
function hud:GetFullName() return "BP_VoyageDeathHud_C /Engine/Transient.Hud" end
function hud:RequestOverlayRemoval() self.removed = true end
FindAllOf = function(cls) if cls == "BP_VoyageDeathHud_C" and dead then return { hud } end return {} end
function WBLO:Create()
    local b = obj({ addr = 1000 + #made })
    function b:GetAddress() return self.addr end
    function b:SetText(t) self.text = t end
    function b:SetVisibility() end
    function b:RemoveFromParent() self.gone = true end
    function b:IsHovered() return self.hover == true end
    made[#made + 1] = b
    return b
end
-- The other players.
others = {}
function friend(slot, x, y, nm)
    others[#others + 1] = { id = slot, name = nm or ("P" .. slot),
        actor = obj({ K2_GetActorLocation = function() return { X = x, Y = y or 0, Z = 0 } end }) }
end
peersFake = {
    each = function(fn) for _, o in ipairs(others) do fn(o.id, o.actor) end end,
    name = function(id) for _, o in ipairs(others) do if o.id == id then return o.name end end end,
    puppet = function(id) for _, o in ipairs(others) do if o.id == id then return o.actor end end end,
    nearest = function() return others[1] and others[1].actor end,
    count = function() return #others end,
}
net = require("net")
net.me = 3
death = require("death")
death.peers = peersFake
death.init(function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end, function() return pc end, nil)
death.reset()
death.tick()                       -- alive: the body is captured, the start kept
function labels()
    local out = {}
    for _, b in ipairs(made) do if not b.gone then out[#out + 1] = b.text end end
    return out
end
'''


def _die(game):
    game.run('dead = true death.tick()')


def test_one_button_per_other_player_and_the_boat(game):
    game.run(SETUP)
    game.run('friend(2, 0) friend(5, 0, 0, "Eve")')
    _die(game)
    got = table(game.eval('labels()'))
    assert len(got) == 3
    assert got[1].endswith("(P2)") and got[2].endswith("(Eve)")
    assert not got[0].endswith(")")


def test_with_one_other_player_the_plain_friend_button(game):
    game.run(SETUP)
    game.run('friend(2, 0)')
    _die(game)
    got = table(game.eval('labels()'))
    assert len(got) == 2 and not got[1].endswith(")")


def test_the_buttons_are_made_anew_when_a_player_comes(game):
    game.run(SETUP)
    game.run('friend(2, 0)')
    _die(game)
    game.run('friend(4, 0) death.tick()')
    assert len(table(game.eval('labels()'))) == 3


@pytest.mark.parametrize("me,count", [(3, 2), (5, 2), (3, 1)])
def test_a_respawn_at_a_friend_lands_on_the_own_side(game, me, count):
    game.run(SETUP)
    game.run(f'net.me = {me} friend(2, 1000, 500)')
    if count == 2:
        game.run('friend(4, -800)')
    _die(game)
    game.run('death.choose("friend:2") death.tick()')
    ang = (me - 1) * math.pi / 4 if count > 1 else 0
    want = (1000 + 80 * math.cos(ang), 500 + 80 * math.sin(ang), 120)
    got = tuple(game.eval(f'me.tp.{k}') for k in "XYZ")
    assert got == pytest.approx(want)
    assert game.eval('hud.removed') is True
    assert any("respawned (friend:2)" in l for l in table(game.eval('logs')))


def test_a_friend_who_left_means_the_boat(game):
    game.run(SETUP)
    game.run('friend(2, 1000) friend(4, 0)')
    _die(game)
    game.run('''boatActor = { IsValid = function() return true end, K2_GetActorLocation = function() return { X = 5000, Y = 6000, Z = 0 } end }
        table.remove(others, 1) death.choose("friend:2") death.tick()''')
    assert tuple(game.eval(f'me.tp.{k}') for k in "XYZ") == (5000, 6000, 400)
    assert any("no longer exists" in l for l in table(game.eval('logs')))


def test_without_a_boat_the_place_the_world_loaded_at(game):
    game.run(SETUP)
    game.run('me.at = { X = 999, Y = 999, Z = 999 }')  # walked away since the load
    _die(game)
    game.run('death.choose("boat") death.tick()')
    assert tuple(game.eval(f'me.tp.{k}') for k in "XYZ") == (10, 20, 30)


def test_a_click_on_a_hovered_button_picks_it(game):
    game.run(SETUP)
    game.run('friend(2, 1000)')
    _die(game)
    game.run('made[2].hover = true death.tick() death.mouse({ "mouse", "x", "1" }) death.tick()')
    assert game.eval('me.tp.X') == pytest.approx(1080)


def test_without_the_main_boat_the_boat_last_stood_on(game):
    # User 2026-12-08: a guest who sailed off and died could only go back to
    # the start or to the host; the game's locator did not find the barge.
    game.run(SETUP)
    game.run('''local function b(x) return { K2_GetActorLocation = function() return { X = x, Y = 0, Z = 0 } end } end
        BOATS = { id1 = b(70000), id2 = b(500) }
        package.loaded.boat = { find = function(k) return BOATS[k] end, list = function() return BOATS end }
        package.loaded.spot = { lastBoat = "id1" }''')
    _die(game)
    game.run('death.choose("boat") death.tick()')
    assert tuple(game.eval(f'me.tp.{k}') for k in "XYZ") == (70000, 0, 400)
    # No boat stood on: the nearest.
    game.run('package.loaded.spot = nil me.at = { X = 0, Y = 0, Z = 0 }')
    _die(game)
    game.run('death.choose("boat") death.tick()')
    assert game.eval('me.tp.X') == 500
    game.run('package.loaded.boat = nil')


STATIONS = '''
STAT["/Script/Engine.Default__KismetMathLibrary"] = { TransformLocation = function(_, t, l)
    return { X = t.X + l.X, Y = t.Y + l.Y, Z = t.Z + l.Z } end }
local function station(x)
    local s = { X = x, Y = 0, Z = 0 }
    function s:IsValid() return true end
    function s:GetFullName() return "BP_Module_Checkpoint_C /Game/W.W:PersistentLevel.Cp" .. x end
    function s:K2_GetActorLocation() return { X = self.X, Y = self.Y, Z = self.Z } end
    function s:K2_GetActorRotation() return { Pitch = 0, Yaw = 90, Roll = 0 } end
    function s:GetTransform() return { X = self.X, Y = self.Y, Z = self.Z } end
    return s
end
STATIONS = {}
local fa = FindAllOf
FindAllOf = function(cls) if cls == "BP_Module_Checkpoint_C" then return STATIONS end return fa(cls) end
function addStation(x) STATIONS[#STATIONS + 1] = station(x) end
'''


def test_the_nearest_backup_station_within_300_m_comes_first(game):
    # User 2026-12-08: a guest who stayed behind while the boat sailed off.
    game.run(SETUP)
    game.run(STATIONS)
    game.run('addStation(20000) addStation(5000) friend(2, 0)')
    _die(game)
    got = table(game.eval('labels()'))
    assert len(got) == 3 and "station" in got[0].lower()
    game.run('death.choose("station") death.tick()')
    assert tuple(game.eval(f'me.tp.{k}') for k in "XYZ") == (5000, 250, 110)


def test_no_backup_station_within_300_m_means_no_button_and_the_boat(game):
    game.run(SETUP)
    game.run(STATIONS)
    game.run('addStation(40000) friend(2, 0)')
    _die(game)
    assert len(table(game.eval('labels()'))) == 2
    game.run('death.choose("station") death.tick()')
    assert tuple(game.eval(f'me.tp.{k}') for k in "XYZ") == (10, 20, 30)   # no boat either: the start


def test_the_station_distance_is_the_hosts_respawn_setting(game):
    # Its own setting, apart from the zone range (user 2026-12-09).
    game.run(SETUP)
    game.run(STATIONS)
    game.run('package.loaded.hostset = { get = function(k) if k == "respawn" then return 500 end if k == "zone" then return 150 end end }')
    game.run('addStation(40000) friend(2, 0)')
    _die(game)
    assert len(table(game.eval('labels()'))) == 3
    game.run('death.choose("station") death.tick()')
    assert game.eval('me.tp.X') == 40000


def test_a_station_on_a_boat_is_not_taken(game):
    # The barge's station came first in a new world, before the player had been
    # aboard (user 2026-12-09); the boat has its own button.
    game.run(SETUP)
    game.run(STATIONS)
    game.run('addStation(3000) addStation(9000) friend(2, 0)')
    game.run('STATIONS[1].GetFullName = function() return "BP_Module_Checkpoint_C /Game/Maps/Boats/TestBoat.TestBoat:PersistentLevel.Cp" end')
    _die(game)
    game.run('death.choose("station") death.tick()')
    assert game.eval('me.tp.X') == 9000


def test_respawn_from_help_sets_health_to_its_minimum(game):
    """"Respawn" under Help (user 2026-12-11): the character dies through the
    game's own health setter, then the death screen does the rest."""
    game.run(SETUP)
    game.run('''
        HEALTH = 50
        survival.HasAttribute = function(_, t) return t == 8 end
        survival.GetAttributeMaxValue = function(_, t, o) o.OutValue = 100 return true end
        survival.GetAttributeMinValue = function(_, t, o) o.OutValue = 0 end
        survival.GetAttributeValue = function(_, t, o) o.OutValue = HEALTH end
        survival.SetAttributeValue = function(_, t, v, notify) HEALTH, NOTIFY = v, notify end
    ''')
    assert game.eval("death.suicide()") == "ok"
    assert game.eval("HEALTH") == 0 and game.eval("NOTIFY") is True
    game.run("dead = true")
    assert game.eval("death.suicide()") == "dead"
    game.run("pc = { Pawn = nil }")
    assert game.eval("death.suicide()") == "fail"


FAKE_DOORS = 'BUSY = nil package.loaded.doors = { liftBusyNear = function() return BUSY end }'


def test_the_respawn_waits_while_an_elevator_near_the_friend_moves(game):
    # The friend rides one (user 2026-12-12): an elevator here near the
    # friend that moved recently holds the respawn until it settles.
    game.run(SETUP)
    game.run('friend(2, 1000, 500)')
    game.run(FAKE_DOORS)
    _die(game)
    game.run('BUSY = "Lift"')
    game.run('death.choose("friend:2") death.tick() death.tick() death.tick()')
    assert game.eval('me.tp') is None
    game.run('BUSY = nil death.tick() death.tick()')
    assert game.eval('me.tp.X') is not None


def test_the_respawn_waits_while_the_friend_rides(game):
    # The friend climbs faster than LIFT.CLIMB (60 cm/s): 50 cm each 0.1 s.
    # The puppet's height comes from a global raised between the ticks.
    game.run(SETUP)
    game.run('friend(2, 1000, 500)')
    game.run(FAKE_DOORS)
    game.run('ZC = 0 others[1].actor.K2_GetActorLocation = function() return { X = 1000, Y = 500, Z = ZC } end')
    _die(game)
    game.run('death.choose("friend:2")')
    for _ in range(3):
        game.clock += 0.1
        game.run('ZC = ZC + 50 death.tick()')
        assert game.eval('me.tp') is None
    # It stands still again: after the settle time (2 s) the respawn goes on.
    game.clock += 3
    game.run('death.tick() death.tick()')
    assert game.eval('me.tp.X') is not None


def test_without_the_doors_module_it_does_not_wait(game):
    # No doors module: nothing to ask, the respawn goes at once.
    game.run(SETUP)
    game.run('friend(2, 1000, 500)')
    game.run('package.loaded.doors = nil')
    _die(game)
    game.run('death.choose("friend:2") death.tick()')
    assert game.eval('me.tp.X') is not None


TAGS = '''
TAGLIST = {}
function tagArray(names)
    TAGLIST = {}
    for i, n in ipairs(names) do TAGLIST[i] = n end
    return setmetatable({}, {
        __index = function(_, k)
            if k == "ForEach" then
                return function(_, fn) for i, n in ipairs(TAGLIST) do fn(i, { get = function() return { ToString = function() return n end } end }) end end
            elseif k == "Empty" then
                return function() TAGLIST = {} end
            end
        end,
        __newindex = function(_, i, v) TAGLIST[i] = v end,
    })
end
'''


def test_the_revive_takes_the_games_not_persistent_tag_off(game):
    # Death tags the character NotPersistent; left on, no later save held it
    # and the next load gave an empty player (user 2026-12-14).
    game.run(SETUP)
    game.run(TAGS)
    game.run('who = { Tags = tagArray({ "PersistentRuntime", "Restored", "NotPersistent" }) }')
    assert game.eval('death.unNotPersistent(who)') is True
    assert list(game.eval('TAGLIST').values()) == ["PersistentRuntime", "Restored"]
    assert game.eval('death.unNotPersistent(who)') is False


def logged(game, text):
    return any(text in l for l in game.eval("logs").values())


def test_a_body_without_capsule_collision_is_not_taken_as_alive(game):
    """After deaths while sailing the revive put back a capsule without
    collision (2026-12-15): the body taken as alive was not a walking one."""
    game.run(SETUP)
    game.run('death.reset()  me.CapsuleComponent.enabled = 0  death.tick()')
    assert game.eval("death.notTakenWhy") == "capsule without collision"
    # Dying now leaves nothing to put back: the capsule is not set to 0.
    game.run('''
    me.CapsuleComponent.enabled = 3
    death.tick()
    death.watch = { from = os.clock(), fixes = 0, fixedAt = -100 }
    me.CapsuleComponent.enabled = 0
    death.watchBody(me)
    ''')
    assert game.eval("me.CapsuleComponent.enabled") == 3


def test_after_the_revive_an_undone_capsule_is_put_back_and_logged(game):
    game.run(SETUP)
    game.run('''
    me.CapsuleComponent.enabled = 3
    death.tick()
    death.watch = { from = os.clock(), fixes = 0, fixedAt = -100 }
    me.CapsuleComponent.enabled = 0
    death.watchBody(me)
    ''')
    # Put back as taken at the first look (SETUP: collision 1).
    assert game.eval("me.CapsuleComponent.enabled") == 1
    assert logged(game, "body was undone (capsule collision changed)")


def test_in_a_seat_the_watch_leaves_the_capsule_to_the_game(game):
    game.run(SETUP)
    game.run('''
    me.CapsuleComponent.enabled = 3
    death.tick()
    death.watch = { from = os.clock(), fixes = 0, fixedAt = -100 }
    me.CapsuleComponent.enabled = 0
    me.CharacterMovement.MovementMode = 0
    death.watchBody(me)
    ''')
    assert game.eval("me.CapsuleComponent.enabled") == 0


OFF = 'SPAWN = false package.loaded.hostset = { get = function(k) if k == "friendspawn" then return SPAWN end end }'


def test_the_host_can_turn_the_respawn_at_players_off(game):
    # User 2026-12-20: a host setting; off, only the boat and a backup station
    # are offered. Switched while the death screen is open, the buttons follow.
    game.run(SETUP)
    game.run(OFF)
    game.run('friend(2, 0) friend(5, 0, 0, "Eve")')
    _die(game)
    got = table(game.eval('labels()'))
    assert len(got) == 1 and not got[0].endswith(")")
    game.run('SPAWN = true death.tick()')
    assert len(table(game.eval('labels()'))) == 3
    game.run('SPAWN = false death.tick()')
    assert len(table(game.eval('labels()'))) == 1
    game.run('package.loaded.hostset = nil')


def test_a_respawn_at_a_player_asked_for_while_off_means_the_boat(game):
    game.run(SETUP)
    game.run(OFF)
    game.run('friend(2, 1000)')
    _die(game)
    game.run('''boatActor = { IsValid = function() return true end, K2_GetActorLocation = function() return { X = 5000, Y = 6000, Z = 0 } end }
        death.choose("friend:2") death.tick()''')
    assert tuple(game.eval(f'me.tp.{k}') for k in "XYZ") == (5000, 6000, 400)
    assert any("turned the respawn at players off" in l for l in table(game.eval('logs')))
    game.run('package.loaded.hostset = nil')


def test_after_a_respawn_the_body_is_kept_warm_for_a_while(game):
    """On a cold land place the revived player froze to death within seconds."""
    game.run(SETUP)
    _die(game)
    game.run('''
        AT = { [1] = 12, [7] = 40 }
        survival.HasAttribute = function(_, t) return AT[t] ~= nil end
        survival.GetAttributeMaxValue = function(_, t, o) o.OutValue = 100 return true end
        survival.GetAttributeMinValue = function(_, t, o) o.OutValue = 0 end
        survival.GetAttributeValue = function(_, t, o) o.OutValue = AT[t] end
        survival.SetAttributeValue = function(_, t, v) AT[t] = v end
        T = 1000
        os.clock = function() return T end
        death.keepWarm() dead = false
        loops[1]()
    ''')
    assert (game.eval("AT[1]"), game.eval("AT[7]")) == (37, 0)
    game.run("AT[1] = 39 loops[1]()")                       # a fever is not cooled
    assert game.eval("AT[1]") == 39
    game.run("AT[1] = 5 dead = true loops[1]()")            # not while dead
    assert game.eval("AT[1]") == 5
    game.run("dead = false T = 1301 loops[1]() loops[1]()") # over
    assert game.eval("AT[1]") == 5
    game.run("death.keepWarm()")
    assert game.eval("#loops") == 1                         # one loop, however often


def test_on_a_boat_not_loaded_here_goes_where_it_was_last_told_to_be(game):
    # A guest died, the others sailed on: revived "on the boat" where the world
    # had once loaded, far astern (test rig 2027-01-02).
    game.run(SETUP)
    game.run('''package.loaded.spot = { lastBoat = "id1" }
        package.loaded.resync = { farBoat = function(k) return k == "id1" and { X = 70000, Y = 8000, Z = 30 } end,
            revivedAt = function(at) told, deadThen = at.X, dead end }''')
    _die(game)
    assert "boat" in table(game.eval("labels()"))[0].lower()
    game.run('death.choose("boat") death.tick()')
    assert tuple(game.eval(f'me.tp.{k}') for k in "XYZ") == (70000, 8000, 430)
    assert game.eval('told') == 70000
    game.run('package.loaded.spot, package.loaded.resync = nil, nil')


def test_a_taken_place_on_the_boat_means_the_nearest_free_one(game):
    """4 m above the Surface Runner is its roof: the teleport was refused and the
    player stood up where they had died (2027-01-02)."""
    game.run(SETUP)
    game.run('''boatActor = { IsValid = function() return true end, K2_GetActorLocation = function() return { X = 5000, Y = 6000, Z = 0 } end }
        function me:K2_TeleportTo() return false end
        function me:SafeTeleport(at) self.safe = at end''')
    _die(game)
    game.run('death.choose("boat") death.tick()')
    assert tuple(game.eval(f'me.safe.{k}') for k in "XYZ") == (5000, 6000, 400)
