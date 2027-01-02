"""A gyro's anchor (user 2026-12-14/15): the hook end of its line hangs on an
anchor piece, BP_Hook_Attachment_C, an actor of its own fastened to the boat.
The line went out with a loose end only: the others saw it go into the deck.
The owner sends the piece's pose on the boat and the end's on the piece, the
others make the piece, fasten it to their boat and hang the copy's end on it.
A line taken off the gyro by another player is told to its owner, and an old
copy in the gyro's socket makes room for a newer line."""
from test_power_gate import SETUP as GATE_SETUP

# Transforms without rotation: a position, and rotations that add up.
SETUP = r'''
function RotP(r) return r.pitch end
function Rot(p, y, r) return { pitch = p, Pitch = p, Yaw = y, Roll = r } end
''' + GATE_SETUP + r'''
NP = power.NP
local function add(a, b, k) return { X = a.X + k * b.X, Y = a.Y + k * b.Y, Z = a.Z + k * b.Z } end
local function rot(a, b, k) return Rot(RotP(a) + k * RotP(b), a.Yaw + k * b.Yaw, a.Roll + k * b.Roll) end
KML = {
    InverseTransformLocation = function(_, t, p) return add(p, t.l, -1) end,
    TransformLocation = function(_, t, p) return add(p, t.l, 1) end,
    InverseTransformRotation = function(_, t, r) return rot(r, t.r, -1) end,
    TransformRotation = function(_, t, r) return rot(r, t.r, 1) end,
}
objects["/Script/Engine.Default__KismetMathLibrary"] = KML
BOAT = obj("/Game/L.L:PersistentLevel.Boat")
BOAT.at = { l = { X = 1000, Y = 0, Z = 300 }, r = Rot(0, 10, 0) }
function BOAT:GetTransform() return self.at end
BOAT.RootComponent = { boat = BOAT }
package.loaded.boat.isBoat = function(a) return a == BOAT end
package.loaded.boat.keyOf = function() return "id5" end
package.loaded.boat.find = function(k) return k == "id5" and BOAT or nil end
package.loaded.boat.claim = function() end
package.loaded.vehicles = { anchorOf = function(a, b)
    local s = a == "-" and b or b == "-" and a or ""
    return s:find("MooringSocket", 1, true) and "v1" or nil
end }
destroyed, attached = {}, {}
package.loaded.persist = {
    destroy = function(a) a.gone = true destroyed[#destroyed + 1] = a.path end,
    attach = function(a, root) a.parent = root.boat attached[#attached + 1] = a.path return true end,
}
suppressed = {}
fakeProps.suppressGone = function(id) suppressed[id] = true end

local n = 0
function newPiece(l, r)
    n = n + 1
    local p = addActor("/Game/L.L:PersistentLevel.Piece_" .. n, 900 + n)
    p.l, p.r = l, r
    function p:GetClass() return { GetFName = function() return name("BP_Hook_Attachment_C") end } end
    function p:K2_GetActorLocation() return self.l end
    function p:K2_GetActorRotation() return self.r end
    function p:K2_SetActorLocationAndRotation(l2, r2) self.l, self.r = l2, r2 end
    function p:K2_DetachFromActor() self.parent = nil end
    function p:K2_AttachToActor(b) self.parent = b end
    local m = obj(p.path .. ".StaticMesh")
    function m:GetOwner() return p end
    function m:K2_GetComponentToWorld() return { l = p.l, r = p.r } end
    p.StaticMesh = m
    return p
end
function newSphere(path, l)
    local s = obj(path)
    s.l, s.r = l, Rot(0, 0, 0)
    function s:K2_GetComponentLocation() return self.l end
    function s:K2_GetComponentRotation() return self.r end
    function s:GetAttachParent() return self.parent end
    function s:GetFName() return name("SphereB") end
    function s:K2_SetWorldLocation(l2) self.l = l2 end
    function s:K2_SetWorldLocationAndRotation(l2, r2) self.l, self.r = l2, r2 end
    function s:K2_AttachToComponent(c) self.parent = c end
    function s:K2_DetachFromComponent() self.parent = nil end
    return s
end
spawns = {}
objects["/Script/Voyage.Default__VoyageMiscBlueprintFunctionLibrary"] = {
    IsValid = function() return true end,
    SpawnRuntimeActorFromClass = function(_, w, cls, tf)
        spawns[#spawns + 1] = "runtime"
        return newPiece(tf.Translation, Rot(0, 0, 0))
    end }
obj("/Game/Blueprints/Cables/BP_Hook_Attachment.BP_Hook_Attachment_C")

gyro = addActor("/Game/L.L:PersistentLevel.Gyro", 1)
gs = addSocket(gyro, "MooringSocket")
function gyro:K2_GetComponentsByClass() return { gs } end
fakeProps.findById = function(id) return tostring(id) == "1" and { IsValid = function() return true end, GetOwner = function() return gyro end } or nil end
function pawn:GetComponentByClass(cls) return nil end
function hookLine(n, id)
    local c = addCable(n, id, gs, nil)
    c.bMooringCable = true
    c.SphereA = newSphere(c.path .. ".SphereA", { X = 0, Y = 0, Z = 0 })
    c.SphereB = newSphere(c.path .. ".SphereB", { X = 1010, Y = 20, Z = 395 })
    function c:GetWorld() return { SpawnActor = function(_, cls, l, r) spawns[#spawns + 1] = "plain" return newPiece(l, r) end } end
    function c:IsActorBeingDestroyed() return false end
    return c
end
line = hookLine("h", 201)
HOOKCLASS = "/Game/B/BP_ModuleCable_Hook.BP_ModuleCable_Hook_C"
'''


def test_the_pose_goes_out_on_the_boat_and_comes_back_on_a_boat_elsewhere(game):
    game.run(SETUP)
    game.run('''
    none = power.hookOf(line, "i1#MooringSocket", "-")
    P = newPiece({ X = 1010, Y = 20, Z = 390 }, Rot(3, 100, 0))
    P.parent = BOAT
    line.SphereB.parent = P.StaticMesh
    txt = power.hookOf(line, "i1#MooringSocket", "-")
    hk = power.parseHook(txt)
    BOAT.at = { l = { X = 5000, Y = 0, Z = 310 }, r = Rot(0, 40, 0) }
    copy = hookLine("c", 202)
    hung = power.placeHook("k", copy, copy.SphereB, hk)
    again = power.placeHook("k", copy, copy.SphereB, hk)
    Q = objects[NP.hookCopies.k.path]
    ''')
    assert game.eval("none") == ""
    assert game.eval("hk.boat") == "id5" and game.eval("hk.l.X") == 10 and game.eval("hk.el.Z") == 5
    assert game.eval("hung") is True and game.eval("again") is True
    assert game.eval("#spawns") == 1 and game.eval("spawns[1]") == "runtime"      # the host's is saved
    assert game.eval("Q.l.X") == 5010 and game.eval("Q.l.Z") == 400
    assert game.eval("RotP(Q.r)") == 3 and game.eval("Q.r.Yaw") == 130
    assert game.eval("Q.parent == BOAT") is True and game.eval("#attached") == 1
    assert game.eval("copy.SphereB.parent == Q.StaticMesh") is True
    assert game.eval("copy.SphereB.l.Z") == 405


def test_a_piece_set_after_the_line_was_sent_goes_out_once_also_on_a_moving_boat(game):
    game.run(SETUP)
    game.run('''
    poll()
    sent = {}
    NP.hookSent = NP.hookSent or {}
    line.Cable.CableLength = 800          -- a change made here: the line goes out
    poll()
    before = cableLines()
    P = newPiece({ X = 1010, Y = 20, Z = 390 }, Rot(0, 0, 0))
    P.parent = BOAT
    line.SphereB.parent = P.StaticMesh
    poll()
    set = cableLines()
    last = sent[#sent][2]
    for i = 1, 5 do
        BOAT.at.l.X, P.l = BOAT.at.l.X + 100, { X = P.l.X + 100, Y = 20, Z = 390 }
        poll()
    end
    moving = cableLines()
    line.SphereB.parent = nil
    poll()
    off = cableLines()
    ''')
    assert game.eval("before") == 1
    assert game.eval("set") == 2 and "id5;10.0;20.0;90.0;" in game.eval("last")
    assert game.eval("moving") == 2
    assert game.eval("off") == 3


def test_the_piece_goes_with_the_line_and_the_end_back_where_it_hung(game):
    game.run(SETUP)
    game.run('''
    hk = power.parseHook("id5;10;20;90;0;0;0;0;0;5;0;0;0")
    home = obj("/Game/L.L:PersistentLevel.Home")
    line.SphereB.parent = home
    power.placeHook("k", line, line.SphereB, hk)
    piece = NP.hookCopies.k.path
    power.placeHook("k", line, line.SphereB, nil)
    ''')
    assert game.eval("destroyed[1] == piece") is True
    assert game.eval("line.SphereB.parent == home") is True
    assert game.eval("suppressed['901']") is True
    game.run('''
    power.placeHook("k", line, line.SphereB, hk)
    piece = NP.hookCopies.k.path
    line.gone = true
    clock = clock + 5
    NP.sweepHooks()
    ''')
    assert game.eval("destroyed[2] == piece") is True
    assert game.eval("next(NP.hookCopies) == nil") is True


def test_without_the_boat_here_no_piece_is_made(game):
    game.run(SETUP)
    assert game.eval('power.placeHook("k", line, line.SphereB, power.parseHook("idX;1;2;3;0;0;0;0;0;0;0;0;0"))') is False
    assert game.eval("#spawns") == 0
    assert game.eval('power.parseHook("id5;1;2;3;0;0;0")') is None


def test_an_old_copy_in_the_gyros_socket_makes_room_but_an_own_line_stays(game):
    game.run(SETUP)
    key = 'NP.heldElsewhere("ig3x9_9", "i1#MooringSocket", "-")'
    assert game.eval(key) is not None
    args = '("ig3x9_9", HOOKCLASS, "i1#MooringSocket", "-")'
    assert game.eval("NP.busyFor" + args) is not None          # this game's own
    assert game.eval("#destroyed") == 0
    game.run('NP.copies["201"] = 3')
    assert game.eval("NP.busyFor" + args) is None
    assert game.eval("destroyed[1] == line.path") is True
    assert game.eval("suppressed['201']") is True


def test_a_line_taken_off_the_gyro_here_is_told_and_one_not_in_hand_is_not(game):
    # Not in hand: the copy the game could not plug hung loose at the gyro's
    # socket beside the guest on deck, and its removal took the host's real
    # line away (user 2026-12-18).
    for inHand, told in ((True, True), (False, False)):
        game.run(SETUP)
        game.run('''
        NP.copies["201"] = 3
        NP.setLength(line, 1000, 100)
        NP.keepMooringCopies()
        clock = clock + 10
        line.socks = {}
        ''')
        game.run('NP.endNear = function() return true end NP.grabbing = function() return %s end' % ("true" if inHand else "false"))
        game.run('NP.keepMooringCopies()')
        assert game.eval("destroyed[1] == line.path") is True
        assert (game.eval("suppressed['201']") is None) is told
        game.run('package.loaded.power = nil')


def test_a_saved_line_is_hung_on_the_piece_it_lies_at(game):
    game.run(SETUP)
    game.run('''
    P = newPiece({ X = 1010, Y = 20, Z = 390 }, Rot(0, 0, 0))
    package.loaded.native = nil
    local native = require("native")
    far = newPiece({ X = 3000, Y = 20, Z = 390 }, Rot(0, 0, 0))
    local was = FindObjects
    FindObjects = function(n, cls, ...) if cls == "BP_Hook_Attachment_C" then return { far, P } end return was(n, cls, ...) end
    ok = NP.adoptPiece("k", line, "i1#MooringSocket", "-")
    twice = NP.adoptPiece("k", line, "i1#MooringSocket", "-")
    ''')
    assert game.eval("ok") is True and game.eval("twice") is False
    assert game.eval("line.SphereB.parent == P.StaticMesh") is True


def test_an_impossible_cable_length_is_cut_to_the_longest_one(game):
    # A cable state of 13.9 km (2026-12-16) is 69,000 segments: cut to 1 km.
    game.run(SETUP)
    game.run('''
    c = { path = "c", GetFullName = function() return "Class /G.c" end, Cable = { CableLength = 120, NumSegments = 6, Particles = { 1, 2, 3, 4, 5, 6, 7 } }, CableSegmentLength = 20, IsValid = function() return true end,
        GetFName = function() return { ToString = function() return "Cable_1" end } end }
    function c:AddSegments(i, n) self.added = (self.added or 0) + n end
    NP.setLength(c, 0, 1387940)
    ''')
    assert game.eval("c.added") == 100000 / 20 - 6
    game.run('c2 = { GetFullName = c.GetFullName, Cable = { CableLength = 120, NumSegments = 6, Particles = {} }, GetFName = c.GetFName, AddSegments = c.AddSegments } NP.setLength(c2, 0, 3200)')
    assert game.eval("c2.added") == 3200 / 20 - 6


MOORED = '''
bollard = addActor("/Game/L.L:PersistentLevel.Bollard", 2)
bs = addSocket(bollard, "Post")
boatEnd = addSocket(gyro, "Cleat")
moored = hookLine("m", 301)
moored.socks = { A = boatEnd, B = bs }
NP.copies["301"] = 2
NP.setLength(moored, 0, 800)
NP.plugsSent[power.keyOf(moored)] = "i1#Cleat|i2#Post"
NP.absentSocket = function() return nil end        -- both are here
function step() clock = clock + 1 NP.keepMooringCopies() end
step()
function at(x) for _, s in ipairs({ moored.SphereA, moored.SphereB }) do s.l = { X = x, Y = 0, Z = 0 } end end
'''


def test_a_moored_copy_whose_bollard_unloads_is_made_again(game):
    game.run(SETUP)
    game.run(MOORED)
    assert game.eval("#destroyed") == 0
    game.run("at(150000) moored.socks.B = nil step()")
    assert game.eval("destroyed[1] == moored.path") is True
    assert game.eval('suppressed["301"]') is True               # its owner keeps the line
    assert game.eval('NP.wishOf("cable", "i301") ~= nil') is True
    game.run('w = NP.wishOf("cable", "i301").msgs[1]')
    assert game.eval("w[3]") == "i301" and game.eval("w[5]") == "i1#Cleat" and game.eval("w[6]") == "i2#Post"
    assert game.eval("w[8]") == "800" and game.eval("w.from") == 2


def test_a_moored_copy_let_go_by_this_player_is_not(game):
    game.run(SETUP)
    game.run(MOORED)
    game.run("at(300) moored.socks.B = nil step()")
    assert game.eval("destroyed[1] == moored.path") is True
    assert game.eval('suppressed["301"]') is None               # that is told to its owner
    assert game.eval('NP.wishOf("cable", "i301")') is None


def test_a_moored_copy_its_owner_let_go_meanwhile_is_not(game):
    game.run(SETUP)
    game.run(MOORED)
    game.run('NP.plugsSent["i301"] = "i1#Cleat|-" at(150000) moored.socks.B = nil step()')
    assert game.eval("destroyed[1] == moored.path") is True
    assert game.eval('NP.wishOf("cable", "i301")') is None


def test_back_within_the_second_the_line_is_made_again_all_the_same(game):
    # The line came out while the guest was far off, and is looked at when it is
    # back already: not taken for unplugged here.
    game.run(SETUP)
    game.run(MOORED)
    game.run('at(0) NP.unloadedOut[power.keyOf(moored)] = { a = "i1#Cleat", b = "i2#Post" } moored.socks.B = nil step()')
    assert game.eval("destroyed[1] == moored.path") is True and game.eval('suppressed["301"]') is True


def test_a_line_whose_bollard_is_not_here_was_not_unplugged_by_anyone(game):
    game.run(SETUP)
    game.run(MOORED)
    game.run('at(0) NP.absentSocket = function() return "i2#Post" end moored.socks.B = nil step()')
    assert game.eval('suppressed["301"]') is True


def test_a_mooring_copy_gets_segments_and_no_line_pulls_a_boat_another_moves(game):
    # A line of 20 m laid by another was a copy of four segments here: it pulled
    # the boat about at 2.4 m/s, and was never at rest for a follower (2027-01-01).
    game.run(SETUP)
    game.run('''
    boat = package.loaded.boat
    copy, own = hookLine("copy", 301), hookLine("own", 302)
    for _, c in ipairs({ copy, own }) do
        c.socks.B = gs
        c.CableStrengthMax, c.CableSegmentLength = 1e9, 20
        function c:GetClass() return { GetCDO = function() return { CableStrengthMax = 1e9 } end } end
        c.Cable.Particles, c.Cable.NumSegments = { 1, 2, 3, 4, 5 }, 4
        function c:AddSegments(_, n) self.added = (self.added or 0) + n end
    end
    NP.copies["301"] = 2
    NP.setLength(copy, 2000, 2020)
    boat.list = function() return { id5 = BOAT } end
    boat.linesOf = function() return { copy.path, own.path } end
    function look(theirs) boat.peerControls = function() return theirs end clock = clock + 1 NP.keepMooringCopies() end
    length = copy.Cable.CableLength
    look(true)
    ''')
    assert game.eval("copy.added") == 2020 / 20 - 4
    assert game.eval("copy.CableStrengthMax") == 0 and game.eval("own.CableStrengthMax") == 0
    assert game.eval("copy.Cable.CableLength == length") is True        # the game's to set
    game.run("look(false)")
    # The value of the line's own class: 1000, the one of the C++ class under it,
    # held no boat, and a guest at the wheel sailed off moored (2027-01-02).
    assert game.eval("copy.CableStrengthMax") == 1e9 and game.eval("own.CableStrengthMax") == 1e9


def test_an_own_line_that_moors_nothing_any_more_pulls_again(game):
    """A jet ski tied to the boat with the line that had moored it while another game moved it."""
    game.run(SETUP)
    game.run('''
        own = hookLine("own", 302)
        own.CableStrengthMax = 1e9
        function own:GetClass() return { GetCDO = function() return { CableStrengthMax = 1e9 } end } end
        boat = package.loaded.boat
        boat.list = function() return { id5 = BOAT } end
        boat.peerControls = function() return true end
        boat.mooringCables = { own.path }
        function look(moors) boat.linesOf = function() return moors and { own.path } or {} end clock = clock + 1 NP.keepMooringCopies() end
        look(true) MOORED = own.CableStrengthMax
        NP.tows = function() return nil end
        look(false)
    ''')
    assert game.eval("MOORED") == 0 and game.eval("own.CableStrengthMax") == 1e9


def test_a_line_to_a_creature_pulls_only_where_the_creature_is_run(game):
    """A whale in tow: the host runs it, so the line has to draw it there though the
    host only follows the boat, and must not tug the boat of the guest who steers."""
    game.run(SETUP)
    game.run('''
        local npc = require("npc")
        npc.known = function(k) return k == "id-77" end
        npc.ownerOf = function() return OWNER end
        boat = package.loaded.boat
        line = hookLine("tow", 301)
        line.CableStrengthMax = 1000
        function line:GetClass() return { GetCDO = function() return { CableStrengthMax = 1000 } end } end
        boat.list = function() return { id5 = BOAT } end
        boat.linesOf = function() return {} end             -- a line to a creature moors no boat
        boat.mooringCables = { line.path }
        function look(owner, theirs)
            OWNER = owner
            boat.peerControls = function() return theirs end
            clock = clock + 1
            NP.keepMooringCopies()
            return line.CableStrengthMax
        end
        tows = NP.tows
        NP.tows = function() return tows("-", "i-77#VoyageModuleSocketView1") end
        ME = net and net.me or 1
    ''')
    assert game.eval("look(ME, true)") == 1000
    assert game.eval("look(ME + 1, false)") == 0
    assert game.eval("look(ME, true)") == 1000
    assert game.eval('tows("i-78#Bollard", "-")') is None
