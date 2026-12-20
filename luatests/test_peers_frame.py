"""peers.lua's frame path (P3, P9): the tick places a puppet only while the
frame path is silent, one puppet's error does not stop the others, far and
unseen puppets are placed at a lower rate, a puppet on a deck is placed with
the relative setter and attached once, and far comes from the sender's own
world place (no game call per puppet).

The puppet mode is fixed at load (peers.lua PP.on: a player character unless
io/old_puppet.txt exists), so each placement test runs in both modes, and
the fake puppet is a character too (Mesh, CharacterMovement, IsAlive) so the
character path runs without errors here (audit #48)."""
import pytest

from conftest import table

SETUP = '''
clock = 100
logs = {}
StaticFindObject = function(path) return { IsValid = function() return true end, path = path } end
LoadAsset = StaticFindObject
FName = function(s) return s end
FindObjects = function() return {} end
FText = function(s) return s end
RotP = function(r) return r.pitch or r.Pitch end
function RotInto(t, p, y, r) t.pitch, t.Pitch, t.Yaw, t.Roll = p, p, y, r return t end
Rot = function(p, y, r) return { pitch = p, Pitch = p, Yaw = y, Roll = r } end
package.preload.UEHelpers = function() return {} end
-- The anim blueprint hook (anim.lua): kept, so a test can run it on an anim instance.
hooks = {}
function RegisterHook(path, pre, post) hooks[#hooks + 1] = { path = path, pre = pre, post = post } end
function runHooks(ai)
    local ctx = { get = function() return ai end }
    for _, h in ipairs(hooks) do h.pre(ctx) h.post(ctx) end
end
decks = {}
moves = 0
fakeBoat = { noLeak = true }
function fakeBoat.find(key) return decks[key] end
function fakeBoat.raw(key) return decks[key] end
function fakeBoat.moveActor(a, loc, rot)
    moves = moves + 1
    a.moves = a.moves + 1
    a.at = { X = loc.X, Y = loc.Y, Z = loc.Z }
    a.yaw = rot.Yaw
end
function fakeBoat.relaxOffset(off) return off end
-- A deck not attached to yet is placed from the boat's pose; none here.
function fakeBoat.poseNow() return nil end
package.loaded.boat = fakeBoat
anim = require("anim")
anim.init(nil, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end, function() return clock end)
anim.stateOf = function(id) local q = peers.find(id) return q and q.anim end
faults = require("faults")
faults.init(function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end)
peers = require("peers")
own = { X = 0, Y = 0, Z = 0 }
local pawn = { IsValid = function() return true end, K2_GetActorLocation = function() return own end }
peers.init(function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end,
    function() return { Pawn = pawn, GetControlRotation = function() return { Pitch = 0, Yaw = camYaw or 0, Roll = 0 } end } end, function() return clock end, function() end, "main")

function makeDeck(addr)
    local d = { addr = addr }
    function d:IsValid() return true end
    function d:GetAddress() return self.addr end
    return d
end

-- A puppet actor (both kinds in one); makePuppet gives it to player id.
function makeChar(id)
    local a = { moves = 0, rel = 0, attaches = 0, detaches = 0, locReads = 0, rendered = true, broken = false }
    local root = { parent = nil }
    function root:IsValid() return true end
    function root:GetAttachParent() return self.parent end
    function root:K2_SetRelativeLocationAndRotation(loc, rot) a.rel = a.rel + 1 a.relAt = { X = loc.X, Y = loc.Y, Z = loc.Z } end
    a.RootComponent = root
    a.SkeletalMeshComponent = { PlayAnimation = function() end, SetPlayRate = function() end,
        GetAnimInstance = function() return nil end }
    -- As a player character (peers.lua PP, anim.applyPawn): its anim
    -- instance (its own address per puppet), movement component and axes.
    a.yaw, a.alive, a.montages, a.velWrites, a.aiCalls, a.vecCalls = 0, true, {}, 0, 0, 0
    local ai = { addr = 7000 + id }
    function ai:IsValid() return true end
    function ai:GetAddress() return self.addr end
    function ai:Montage_Play(m) a.montages[#a.montages + 1] = m end
    function ai:PlaySlotAnimationAsDynamicMontage() end
    function ai:StopSlotAnimation() end
    a.ai = ai
    a.Mesh = { GetAnimInstance = function() a.aiCalls = a.aiCalls + 1 return ai end, IsSimulatingPhysics = function() return false end,
        K2_GetComponentLocation = function() return { X = 0, Y = 0, Z = 0 } end,
        GetAddress = function() return 8000 + id end }
    -- Every Velocity write counted: the values live in a table of their own.
    local cmv = {}
    a.CharacterMovement = setmetatable({}, { __index = cmv, __newindex = function(_, k, v)
        if k == "Velocity" then a.velWrites = a.velWrites + 1 end
        cmv[k] = v
    end })
    function a:IsAlive() return self.alive end
    function a:GetActorForwardVector()
        self.vecCalls = self.vecCalls + 1
        local r = math.rad(self.yaw)
        return { X = math.cos(r), Y = math.sin(r), Z = 0 }
    end
    function a:GetActorRightVector()
        self.vecCalls = self.vecCalls + 1
        local r = math.rad(self.yaw)
        return { X = -math.sin(r), Y = math.cos(r), Z = 0 }
    end
    function a:K2_DestroyActor() self.destroyed = true end
    function a:K2_GetComponentsByClass() return {} end
    -- Only the name tag (TextRenderComponent) is added to a character here.
    function a:AddComponentByClass(cls, _, tf)
        local t = { cls = cls.path, z = tf.Translation.Z, turns = 0 }
        function t:IsValid() return true end
        function t:SetHorizontalAlignment() end
        function t:SetVerticalAlignment() end
        function t:SetWorldSize(s) self.size = s end
        function t:SetTextRenderColor() end
        function t:SetCollisionEnabled() end
        function t:SetCastShadow() end
        function t:K2_SetText(s) self.text = s end
        function t:K2_SetWorldRotation(r) self.turns = self.turns + 1 self.yaw = r.Yaw end
        function t:K2_GetComponentLocation() return { X = 0, Y = 0, Z = 0 } end
        a.tag = t
        return t
    end
    function a:GetFullName() return "BP_FirstPersonCharacter_New_C /Game/Puppet" .. id end
    function a:IsValid()
        if self.broken then error("kaputt") end
        return true
    end
    function a:K2_GetActorLocation() self.locReads = self.locReads + 1 return { X = 0, Y = 0, Z = 0 } end
    function a:WasRecentlyRendered() return self.rendered end
    function a:K2_AttachToActor(deck)
        self.attaches = self.attaches + 1
        root.parent = { IsValid = function() return true end, GetOwner = function() return deck end,
            GetAddress = function() return deck.addr + 1 end }
    end
    function a:K2_DetachFromActor() self.detaches = self.detaches + 1 root.parent = nil end
    -- Onto an elevator's moving floor (a component, not the actor's root).
    a.floorAttaches = 0
    function a:K2_AttachToComponent(comp) self.floorAttaches = self.floorAttaches + 1 root.parent = comp end
    return a
end

-- As peers.lua keeps it: the body mesh is the character's Mesh (PP.spawn)
-- or the mesh actor's component (adoptPuppet).
function makePuppet(id)
    local a = makeChar(id)
    local p = peers.ensure(id)
    p.puppet, p.root = a, a.RootComponent
    p.skc = peers.pawnMode and a.Mesh or a.SkeletalMeshComponent
    return a
end

-- Elevators as doors.lua hands them out (liftOf, liftRaw): key -> the table
-- kept for it, with the actor and its moving floor. None loaded = not here.
lifts = {}
function makeLift(key, addr)
    local actor = makeDeck(addr)
    function actor:GetFName() return { ToString = function() return "Lift" .. addr end } end
    local floor = { addr = addr + 1 }
    function floor:IsValid() return true end
    function floor:GetAddress() return self.addr end
    function floor:GetOwner() return actor end
    -- For the frames between a floor made anew and the tick that attaches to
    -- it: placed in the world from the floor's pose (as on a boat's deck).
    function floor:K2_GetComponentToWorld() return "tf" end
    function floor:K2_GetComponentRotation() return { Yaw = 0 } end
    package.preload.UEHelpers = nil
    package.loaded.UEHelpers.GetKismetMathLibrary = function()
        return { TransformLocation = function(_, tf, l) return l end, ComposeRotators = function(_, r) return r end }
    end
    lifts[key] = { actor = actor, floor = floor }
    return lifts[key]
end
realDoors = require("doors")
function realDoors.liftRaw(key) return lifts[key] end
function realDoors.liftOf(key) local l = lifts[key] if l then return l.actor, l.floor end end

seq = 0
-- A pos line from a player: world place, optionally a deck key and the place on it.
function pos(id, st, x, y, z, deck, dx, dy, dz)
    seq = seq + 1
    peers.onPos({ "pos", tostring(seq), string.format("%.3f", st), tostring(x), tostring(y), tostring(z), "0",
        deck or "", dx and tostring(dx) or "", dy and tostring(dy) or "", dz and tostring(dz) or "", dx and "0" or "",
        from = id })
end
'''


MODES = ["pawn", "mesh"]


def _setup(game, mode="pawn"):
    # PP.on is read once, when peers.lua loads: the file decides the mode.
    if mode == "mesh":
        (game.io.parent / "old_puppet.txt").write_text("")
    game.run(SETUP)
    assert game.eval("peers.pawnMode") == (mode == "pawn")
    return game.lua.globals()


# What the frame and tick paths catch and only log: a test of a path that
# should run cleanly fails on any of these (anim errors are folded, frame and
# tick errors logged as "puppet N: ...").
ERRORS = ("anim error", "frame error", "attempt to", ".lua:")


def _errors(game):
    logs = table(game.eval("logs"))
    return [l for l in logs if any(e in l for e in ERRORS)] + \
        [r for r in [game.eval("faults.repeats()")] if r and "anim error" in r]


def _walk(game, ids, t0, t1, frames=True, ticks=True, step=0.004, speed=300, deck=None):
    """Runs the clock from t0 to t1: pos lines at 30 Hz from each player,
    frames every 16 ms, ticks every 50 ms (offset 7 ms), on their own clocks."""
    t = t0
    next_pos, next_frame, next_tick = t0, t0, t0 + 0.007
    while t < t1:
        game.run(f'clock = {t}')
        if t >= next_pos:
            for i in ids:
                x = speed * (t - t0)
                if deck:
                    game.run(f'pos({i}, {t}, {x}, 0, 0, "{deck}", {x}, 0, 0)')
                else:
                    game.run(f'pos({i}, {t}, {x}, 0, 0)')
            next_pos += 1 / 30
        if frames and t >= next_frame:
            game.run('peers.frame()')
            next_frame += 0.016
        if ticks and t >= next_tick:
            game.run('peers.tick()')
            next_tick += 0.05
        t += step


@pytest.mark.parametrize("mode", MODES)
def test_tick_does_not_place_while_frames_run(game, mode):
    _setup(game, mode)
    game.run('a = makePuppet(2)')
    _walk(game, [2], 100, 101)
    frame_moves = game.eval('a.moves')
    assert frame_moves > 30
    # Ticks alone now (frames carried on): count what the ticks add.
    game.run('before = a.moves')
    _walk(game, [2], 101, 102, frames=True, ticks=False)
    only_frames = game.eval('a.moves - before')
    game.run('before = a.moves')
    _walk(game, [2], 102, 103, frames=True, ticks=True)
    both = game.eval('a.moves - before')
    # Within one frame's worth: the ticks placed nothing of their own.
    assert abs(both - only_frames) <= 2
    assert _errors(game) == []


@pytest.mark.parametrize("mode", MODES)
def test_tick_places_again_when_frames_stop(game, mode):
    _setup(game, mode)
    game.run('a = makePuppet(2)')
    _walk(game, [2], 100, 101)
    game.run('before = a.moves')
    _walk(game, [2], 101, 102, frames=False, ticks=True)
    # About 20 ticks in a second, the first 0.1 s still waits on the frames.
    assert game.eval('a.moves - before') >= 15
    assert _errors(game) == []


@pytest.mark.parametrize("mode", MODES)
def test_one_puppet_error_does_not_stop_the_others(game, mode):
    _setup(game, mode)
    game.run('a = makePuppet(2) b = makePuppet(3)')
    _walk(game, [2, 3], 100, 100.5)
    game.run('a.broken = true before = b.moves')
    _walk(game, [2, 3], 100.5, 101.5, ticks=False)
    assert game.eval('b.moves - before') > 30


@pytest.mark.parametrize("mode", MODES)
def test_far_unseen_puppet_is_placed_less_often(game, mode):
    _setup(game, mode)
    game.run('a = makePuppet(2)')
    # 100 m away (FAR_CM is 60 m), and not drawn.
    game.run('own.X = -10000 a.rendered = false')
    _walk(game, [2], 100, 101)
    game.run('before = a.moves')
    _walk(game, [2], 101, 102)
    lod = game.eval('a.moves - before')
    assert 5 <= lod <= 12
    # Seen again: every frame at once.
    game.run('a.rendered = true before = a.moves')
    _walk(game, [2], 102, 103)
    assert game.eval('a.moves - before') > 40
    # Far is worked out from the pos lines, not by reading the puppet. A
    # character puppet is read once per PP.CHECK (1 s) by the broken check.
    if mode == "mesh":
        assert game.eval('a.locReads') == 0
    else:
        assert 1 <= game.eval('a.locReads') <= 3
    assert _errors(game) == []


@pytest.mark.parametrize("mode", MODES)
def test_lod_switch_off_places_every_frame(game, mode):
    _setup(game, mode)
    game.run('a = makePuppet(2) peers.lod = false own.X = -10000 a.rendered = false')
    _walk(game, [2], 100, 102)
    game.run('before = a.moves')
    _walk(game, [2], 102, 103)
    assert game.eval('a.moves - before') > 40
    assert _errors(game) == []


@pytest.mark.parametrize("mode", MODES)
def test_deck_puppet_uses_the_relative_setter_and_attaches_once(game, mode):
    _setup(game, mode)
    game.run('decks.id1 = makeDeck(500) a = makePuppet(2)')
    _walk(game, [2], 100, 102, deck="id1")
    assert game.eval('a.attaches') == 1
    assert game.eval('a.rel') > 60 and game.eval('a.moves') == 0
    # A sample in the deck's frame: a player character puppet stands at the
    # capsule centre like the sender's, a mesh puppet's feet 102 below it.
    assert game.eval('a.relAt.Z') == (0 if game.eval('peers.pawnMode') else -102)
    # The boat's actor made anew (another address): attached again at once.
    game.run('decks.id1 = makeDeck(600)')
    _walk(game, [2], 102, 102.2, deck="id1")
    assert game.eval('a.attaches') == 2
    # Off the deck: detached once, placed in the world again.
    _walk(game, [2], 102.2, 103)
    assert game.eval('a.detaches') == 1 and game.eval('a.moves') > 20
    assert _errors(game) == []


@pytest.mark.parametrize("mode", MODES)
def test_deck_without_no_leak_places_in_the_world(game, mode):
    _setup(game, mode)
    game.run('''
        fakeBoat.noLeak = false
        decks.id1 = makeDeck(500)
        function fakeBoat.poseNow(key) return decks[key], "tf", { Yaw = 0 } end
        package.preload.UEHelpers = nil
        package.loaded.UEHelpers.GetKismetMathLibrary = function()
            return { TransformLocation = function(_, tf, l) return l end, ComposeRotators = function(_, a) return a end }
        end
        a = makePuppet(2)
    ''')
    _walk(game, [2], 100, 101, deck="id1")
    assert game.eval('a.rel') == 0 and game.eval('a.moves') > 20
    assert _errors(game) == []


# Report 20261218-220107: each game runs its own elevator ride and a puppet is
# shown a little behind its player, so at 4 m a second the host's puppet rode
# 1.1 to 2.5 m under the floor the guest stood on. A player on an elevator
# sends the place in the frame of its moving floor; the puppet is attached to
# this game's floor and placed in that frame.
@pytest.mark.parametrize("mode", MODES)
def test_a_puppet_on_an_elevator_rides_this_games_floor(game, mode):
    _setup(game, mode)
    game.run('l = makeLift("lift:/L", 700) a = makePuppet(2)')
    _walk(game, [2], 100, 102, deck="lift:/L")
    # Attached to the moving floor, not to the actor (its root stays put).
    assert game.eval('a.floorAttaches') == 1 and game.eval('a.attaches') == 0
    assert game.eval('a.RootComponent.parent == l.floor')
    assert game.eval('a.rel') > 60 and game.eval('a.moves') == 0
    assert any("rides elevator Lift700" in l for l in table(game.eval("logs")))
    # The elevator's actor made anew: attached to the new floor at once, and
    # not placed in the old one's frame meanwhile.
    game.run('l2 = makeLift("lift:/L", 800)')
    _walk(game, [2], 102, 102.2, deck="lift:/L")
    assert game.eval('a.floorAttaches') == 2 and game.eval('a.RootComponent.parent == l2.floor')
    # Off the elevator: detached once, placed in the world again.
    _walk(game, [2], 102.2, 103)
    assert game.eval('a.detaches') == 1 and game.eval('a.moves') > 20
    assert _errors(game) == []


@pytest.mark.parametrize("mode", MODES)
def test_an_elevator_not_loaded_here_leaves_the_puppet_in_the_world(game, mode):
    _setup(game, mode)
    game.run('a = makePuppet(2)')
    _walk(game, [2], 100, 101, deck="lift:/L")
    assert game.eval('a.floorAttaches') == 0 and game.eval('a.attaches') == 0
    assert game.eval('a.rel') == 0 and game.eval('a.moves') > 20
    assert _errors(game) == []


@pytest.mark.parametrize("mode", MODES)
def test_an_elevator_that_goes_while_ridden_is_not_placed_on(game, mode):
    _setup(game, mode)
    game.run('makeLift("lift:/L", 700) a = makePuppet(2)')
    _walk(game, [2], 100, 101, deck="lift:/L")
    n = game.eval('a.rel')
    assert n > 20
    # Streamed out: its table is gone, the floor's memory may be freed. No
    # relative place into it, from the first frame on.
    game.run('lifts["lift:/L"] = nil')
    _walk(game, [2], 101, 101.5, deck="lift:/L")
    assert game.eval('a.rel') == n
    assert _errors(game) == []


@pytest.mark.parametrize("mode", MODES)
def test_from_a_boats_deck_onto_an_elevator(game, mode):
    _setup(game, mode)
    game.run('decks.id1 = makeDeck(500) l = makeLift("lift:/L", 700) a = makePuppet(2)')
    _walk(game, [2], 100, 101, deck="id1")
    assert game.eval('a.attaches') == 1
    _walk(game, [2], 101, 102, deck="lift:/L")
    assert game.eval('a.floorAttaches') == 1 and game.eval('a.RootComponent.parent == l.floor')
    _walk(game, [2], 102, 103, deck="id1")
    assert game.eval('a.attaches') == 2
    assert _errors(game) == []


def _anim_lines(game):
    return game.eval('(function() local n = 0 for _, l in ipairs(logs) do if l:find("anim error", 1, true) then n = n + 1 end end return n end)()')


def test_a_lasting_anim_error_is_logged_once_per_window(game):
    # Audit #32: the anim path fails here every frame (its mesh's anim
    # instance cannot be had). It was a log line each frame; now one per
    # puppet per 5 s of the faults clock (os.clock, the game's clock here),
    # the rest counted.
    _setup(game)
    game.run('a = makePuppet(2) a.Mesh.GetAnimInstance = function() error("kaputt") end')
    game.clock = 100.0
    _walk(game, [2], 100, 100.5, ticks=False)
    assert _anim_lines(game) == 1
    assert "anim error (puppet 2) x" in game.eval('faults.repeats()')
    game.clock = 106.0
    _walk(game, [2], 100.5, 101, ticks=False)
    assert _anim_lines(game) == 2


def test_two_failing_puppets_give_one_line_each_and_both_go_on(game):
    _setup(game)
    game.run('a = makePuppet(2) b = makePuppet(3)')
    game.run('a.Mesh.GetAnimInstance = function() error("kaputt") end b.Mesh.GetAnimInstance = a.Mesh.GetAnimInstance')
    game.clock = 100.0
    _walk(game, [2, 3], 100, 100.5, ticks=False)
    assert _anim_lines(game) == 2
    game.run('before = b.moves')
    _walk(game, [2, 3], 100.5, 101, ticks=False)
    assert game.eval('b.moves - before') > 20


@pytest.mark.parametrize("mode", MODES)
def test_an_unseen_puppet_with_an_arrow_on_the_screen_moves_every_frame(game, mode):
    # marks.lua draws the arrow at the puppet: at the low rate it would step.
    _setup(game, mode)
    game.run('a = makePuppet(2)')
    game.run('own.X = -10000 a.rendered = false peers.find(2).markOn = true')
    _walk(game, [2], 100, 101)
    game.run('before = a.moves')
    _walk(game, [2], 101, 102)
    assert game.eval('a.moves - before') > 30
    assert _errors(game) == []
