"""peers.lua's frame path (P3, P9): the tick places a puppet only while the
frame path is silent, one puppet's error does not stop the others, far and
unseen puppets are placed at a lower rate, a puppet on a deck is placed with
the relative setter and attached once, and far comes from the sender's own
world place (no game call per puppet)."""

SETUP = '''
clock = 100
logs = {}
StaticFindObject = function(path) return { IsValid = function() return true end, path = path } end
LoadAsset = StaticFindObject
FName = function(s) return s end
FindObjects = function() return {} end
RotP = function(r) return r.pitch or r.Pitch end
function RotInto(t, p, y, r) t.pitch, t.Pitch, t.Yaw, t.Roll = p, p, y, r return t end
Rot = function(p, y, r) return { pitch = p, Pitch = p, Yaw = y, Roll = r } end
package.preload.UEHelpers = function() return {} end
decks = {}
moves = 0
fakeBoat = { noLeak = true }
function fakeBoat.find(key) return decks[key] end
function fakeBoat.raw(key) return decks[key] end
function fakeBoat.moveActor(a, loc, rot)
    moves = moves + 1
    a.moves = a.moves + 1
    a.at = { X = loc.X, Y = loc.Y, Z = loc.Z }
end
function fakeBoat.relaxOffset(off) return off end
package.loaded.boat = fakeBoat
peers = require("peers")
own = { X = 0, Y = 0, Z = 0 }
local pawn = { IsValid = function() return true end, K2_GetActorLocation = function() return own end }
peers.init(function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end,
    function() return { Pawn = pawn } end, function() return clock end, function() end, "main")

function makeDeck(addr)
    local d = { addr = addr }
    function d:IsValid() return true end
    function d:GetAddress() return self.addr end
    return d
end

function makePuppet(id)
    local a = { moves = 0, rel = 0, attaches = 0, detaches = 0, locReads = 0, rendered = true, broken = false }
    local root = { parent = nil }
    function root:IsValid() return true end
    function root:GetAttachParent() return self.parent end
    function root:K2_SetRelativeLocationAndRotation(loc, rot) a.rel = a.rel + 1 a.relAt = { X = loc.X, Y = loc.Y, Z = loc.Z } end
    a.RootComponent = root
    a.SkeletalMeshComponent = { PlayAnimation = function() end, SetPlayRate = function() end,
        GetAnimInstance = function() return nil end }
    function a:IsValid()
        if self.broken then error("kaputt") end
        return true
    end
    function a:K2_GetActorLocation() self.locReads = self.locReads + 1 return { X = 0, Y = 0, Z = 0 } end
    function a:WasRecentlyRendered() return self.rendered end
    function a:K2_AttachToActor(deck)
        self.attaches = self.attaches + 1
        root.parent = { IsValid = function() return true end, GetOwner = function() return deck end }
    end
    function a:K2_DetachFromActor() self.detaches = self.detaches + 1 root.parent = nil end
    local p = peers.ensure(id)
    p.puppet, p.root, p.skc = a, root, a.SkeletalMeshComponent
    return a
end

seq = 0
-- A pos line from a player: world place, optionally a deck key and the place on it.
function pos(id, st, x, y, z, deck, dx, dy, dz)
    seq = seq + 1
    peers.onPos({ "pos", tostring(seq), string.format("%.3f", st), tostring(x), tostring(y), tostring(z), "0",
        deck or "", dx and tostring(dx) or "", dy and tostring(dy) or "", dz and tostring(dz) or "", dx and "0" or "",
        from = id })
end
'''


def _setup(game):
    game.run(SETUP)
    return game.lua.globals()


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


def test_tick_does_not_place_while_frames_run(game):
    _setup(game)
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


def test_tick_places_again_when_frames_stop(game):
    _setup(game)
    game.run('a = makePuppet(2)')
    _walk(game, [2], 100, 101)
    game.run('before = a.moves')
    _walk(game, [2], 101, 102, frames=False, ticks=True)
    # About 20 ticks in a second, the first 0.1 s still waits on the frames.
    assert game.eval('a.moves - before') >= 15


def test_one_puppet_error_does_not_stop_the_others(game):
    _setup(game)
    game.run('a = makePuppet(2) b = makePuppet(3)')
    _walk(game, [2, 3], 100, 100.5)
    game.run('a.broken = true before = b.moves')
    _walk(game, [2, 3], 100.5, 101.5, ticks=False)
    assert game.eval('b.moves - before') > 30


def test_far_unseen_puppet_is_placed_less_often(game):
    _setup(game)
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
    # Far is worked out from the pos lines, not by reading the puppet.
    assert game.eval('a.locReads') == 0


def test_lod_switch_off_places_every_frame(game):
    _setup(game)
    game.run('a = makePuppet(2) peers.lod = false own.X = -10000 a.rendered = false')
    _walk(game, [2], 100, 102)
    game.run('before = a.moves')
    _walk(game, [2], 102, 103)
    assert game.eval('a.moves - before') > 40


def test_deck_puppet_uses_the_relative_setter_and_attaches_once(game):
    _setup(game)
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


def test_deck_without_no_leak_places_in_the_world(game):
    _setup(game)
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


def _anim_lines(game):
    return game.eval('(function() local n = 0 for _, l in ipairs(logs) do if l:find("anim-fel", 1, true) then n = n + 1 end end return n end)()')


def test_a_lasting_anim_error_is_logged_once_per_window(game):
    # Audit #32: the anim path fails here every frame (the puppet has no
    # Mesh). It was a log line each frame; now one per puppet per 5 s of the
    # faults clock (os.clock, the game's clock here), the rest counted.
    _setup(game)
    game.run('faults = require("faults") faults.init(function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end)')
    game.run('a = makePuppet(2)')
    game.clock = 100.0
    _walk(game, [2], 100, 100.5, ticks=False)
    assert _anim_lines(game) == 1
    assert "anim-fel (docka 2) x" in game.eval('faults.repeats()')
    game.clock = 106.0
    _walk(game, [2], 100.5, 101, ticks=False)
    assert _anim_lines(game) == 2


def test_two_failing_puppets_give_one_line_each_and_both_go_on(game):
    _setup(game)
    game.run('faults = require("faults") faults.init(function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end)')
    game.run('a = makePuppet(2) b = makePuppet(3)')
    game.clock = 100.0
    _walk(game, [2, 3], 100, 100.5, ticks=False)
    assert _anim_lines(game) == 2
    game.run('before = b.moves')
    _walk(game, [2, 3], 100.5, 101, ticks=False)
    assert game.eval('b.moves - before') > 20
