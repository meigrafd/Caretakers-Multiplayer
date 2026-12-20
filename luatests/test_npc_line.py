"""npc.lua's npc line (P12): slim (class every 2 s), change-gated, health
changes reliably (npchp); the receiver drops stale lines and waits for the
class before it makes a copy."""
from conftest import table

SETUP = '''
clock = 100
sent, consoled = {}, {}
FindObjects = function() return found or {} end
StaticFindObject = function(path) return nil end
LoadAsset = function() end
RegisterHook = function() end
RotP = function(r) return r.Pitch end
Rot = function(p, y, r) return { Pitch = p, Yaw = y, Roll = r } end
FindFirstOf = function() return nil end
fakeNet = { HOST = 1, me = 1 }
function fakeNet.send(kind, ...) sent[#sent + 1] = table.concat({ kind, ... }, "|") end
function fakeNet.sendHost(...) end
function fakeNet.sendTo(...) end
npc = require("npc")
function makeShark(id)
    local a = { pos = { X = 0, Y = 0, Z = 0 }, yaw = 0, health = 100 }
    function a:IsValid() return true end
    function a:GetFullName() return "BP_NPC_Shark_C /Game/Map.Map:PersistentLevel.Shark" .. id end
    function a:GetAddress() return 1000 + id end
    function a:IsActorTickEnabled() return true end
    a.Controller = { IsValid = function() return true end }
    function a:GetComponentByClass() return { IsValid = function() return true end, PersistentUniqueId = id } end
    function a:GetClass()
        return { GetFullName = function() return "BlueprintGeneratedClass /Game/NPC/BP_NPC_Shark.BP_NPC_Shark_C" end,
                 GetFName = function() return { ToString = function() return "BP_NPC_Shark_C" end } end }
    end
    function a:K2_GetActorLocation() return { X = self.pos.X, Y = self.pos.Y, Z = self.pos.Z } end
    function a:K2_GetActorRotation() return { Pitch = 0, Yaw = self.yaw, Roll = 0 } end
    function a:GetHealth(h, m) h.Health = self.health m.MaxHealth = 100 return true end
    function a:SetActorHiddenInGame(v) self.hiddenInGame = v end
    return a
end
'''


def _host(game):
    game.run(SETUP)
    game.run('npc.init(fakeNet, function() end, function() return {} end, function() return clock end,'
             ' function(c) consoled[#consoled + 1] = c end, true)')
    return game.lua.globals()


def _lines(g, kind):
    out, i = [], 1
    while g.sent[i] is not None:
        if g.sent[i].split("|")[0] == kind:
            out.append(g.sent[i].split("|"))
        i += 1
    return out


def test_still_npc_sends_once_a_second_and_class_every_two(game):
    g = _host(game)
    game.run('shark = makeShark(7) found = { shark }')
    for i in range(80):                      # 4 s of ticks at 20 a second
        game.run(f'clock = {100 + i * 0.05} npc.tick() npc.sendStreams()')
    lines = _lines(g, "npc")
    assert 4 <= len(lines) <= 6
    assert lines[0][1] == "id7"
    with_class = [ln for ln in lines if ln[2] != ""]
    assert 2 <= len(with_class) <= 3
    assert with_class[0][2] == "/Game/NPC/BP_NPC_Shark.BP_NPC_Shark_C"
    # Whole centimetres, yaw to a tenth, health a whole number.
    assert lines[0][3:6] == ["0", "0", "0"] and lines[0][6] == "0.0" and lines[0][9] == "100"


def test_moving_npc_sends_every_tick_and_the_still_tick_first(game):
    g = _host(game)
    game.run('shark = makeShark(7) found = { shark }')
    for i in range(30):
        game.run(f'clock = {100 + i * 0.05} npc.tick() npc.sendStreams()')
    before = len(_lines(g, "npc"))
    for i in range(30, 40):
        game.run(f'clock = {100 + i * 0.05} shark.pos.X = shark.pos.X + 50 npc.tick() npc.sendStreams()')
    lines = _lines(g, "npc")[before:]
    # The tick before the move (still, its own stamp), then all ten moving ticks.
    assert len(lines) == 11
    assert lines[0][3] == "0" and float(lines[0][8]) < float(lines[1][8])
    stamps = [float(ln[8]) for ln in lines]
    assert stamps == sorted(stamps)


def test_still_pose_follows_the_last_moving_line(game):
    # npc lines go unreliable: with only the last moving line about the stop,
    # its loss left the copy a tick short until the keepalive. Two more ticks
    # carry the still pose.
    g = _host(game)
    game.run('shark = makeShark(7) found = { shark }')
    for i in range(30):
        game.run(f'clock = {100 + i * 0.05} npc.tick() npc.sendStreams()')
    for i in range(30, 35):
        game.run(f'clock = {100 + i * 0.05} shark.pos.X = shark.pos.X + 25 npc.tick() npc.sendStreams()')
    before = len(_lines(g, "npc"))
    for i in range(35, 45):
        game.run(f'clock = {100 + i * 0.05} npc.tick() npc.sendStreams()')
    after = _lines(g, "npc")[before:]
    # The last moving line lost: the next two still carry the stop pose.
    assert len(after) == 2 and all(ln[3] == "125" for ln in after)


def test_no_preroll_from_before_a_gap(game):
    # Not stepped for a while (owned by a guest meanwhile): the line kept from
    # before is no pre-roll.
    g = _host(game)
    game.run('shark = makeShark(7) found = { shark }')
    for i in range(30):
        game.run(f'clock = {100 + i * 0.05} npc.tick() npc.sendStreams()')
    before = len(_lines(g, "npc"))
    game.run('clock = 103 shark.pos.X = 500 npc.tick() npc.sendStreams()')
    lines = _lines(g, "npc")[before:]
    assert lines and lines[0][3] == "500"


def test_health_change_goes_reliably_too(game):
    g = _host(game)
    game.run('shark = makeShark(7) found = { shark }')
    for i in range(10):
        game.run(f'clock = {100 + i * 0.05} npc.tick() npc.sendStreams()')
    game.run('shark.health = 0.3')
    for i in range(10, 30):
        game.run(f'clock = {100 + i * 0.05} npc.tick() npc.sendStreams()')
    hp = _lines(g, "npchp")
    assert hp[0] == ["npchp", "id7", "100"]
    # 0.3 is alive: rounded up, never to 0.
    assert hp[-1] == ["npchp", "id7", "1"]


def _guest(game):
    game.run(SETUP)
    game.run('fakeNet.me = 2')
    game.run('npc.init(fakeNet, function() end, function() return { Pawn = nil } end, function() return clock end,'
             ' function(c) consoled[#consoled + 1] = c end, false)')
    return game.lua.globals()


def test_guest_waits_for_the_class_and_drops_stale_lines(game):
    g = _guest(game)
    game.run('npc.handle({ "npcs", "5", "id7", from = 1 })')
    game.run('npc.handle({ "npc", "6", "id7", "", "10", "0", "0", "0.0", "0", "100.000", "100", "0", from = 1 })')
    # No class yet: no copy, and no error from the mirror pass.
    game.run('clock = 101 npc.tick() npc.sendStreams()')
    assert g.consoled[1] is None
    game.run('npc.handle({ "npc", "7", "id7", "/Game/NPC/BP_NPC_Shark.BP_NPC_Shark_C", "20", "0", "0", "0.0", "0", "100.100", "100", "0", from = 1 })')
    # A line older than the newest (unreliable lines may pass each other) is dropped.
    assert game.eval('npc.handle({ "npc", "8", "id7", "", "15", "0", "0", "0.0", "0", "100.050", "100", "0", from = 1 })')
    game.run('clock = 102.5 npc.tick() npc.sendStreams()')
    assert g.consoled[1] == "summon BP_NPC_Shark_C"


def test_npchp_from_the_owner_only(game):
    g = _guest(game)
    assert game.eval('npc.handle({ "npchp", "9", "id7", "0", from = 3 })')
    assert game.eval('npc.handle({ "npchp", "9", "id7", "0", from = 1 })')


def test_guest_copy_is_not_moved_again_while_its_pose_stands(game):
    """P19: an idle NPC the host keeps streaming is placed once, not every
    frame; a new pose or velocity places it at once, and every 0.5 s anyway.
    Its actor is kept, not looked up by path every frame."""
    g = _guest(game)
    game.run('''
        moves = 0
        package.loaded.boat = { moveActor = function() moves = moves + 1 end }
        finds = 0
        StaticFindObject = function(path) finds = finds + 1 return copy end
        npc.handle({ "npcs", "5", "id7", from = 1 })
        npc.handle({ "npc", "7", "id7", "/Game/NPC/BP_NPC_Shark.BP_NPC_Shark_C", "20", "0", "0", "0.0", "0", "100.000", "100", "0", from = 1 })
        clock = 101 npc.tick() npc.sendStreams()
        copy = makeShark(9)
        found = { copy }
        clock = 102.1 npc.tick() npc.sendStreams()
    ''')
    assert g.consoled[1] == "summon BP_NPC_Shark_C"
    # Two still lines a moment apart: the copy stands.
    game.run('npc.handle({ "npc", "8", "id7", "", "20", "0", "0", "0.0", "0", "100.100", "100", "0", from = 1 })')
    game.run('finds = 0')
    for i in range(30):
        game.run(f'clock = {102.2 + i / 60} npc.frame()')
    assert 1 <= game.eval('moves') <= 2
    assert game.eval('finds') <= 1
    # Half a second on: placed again whatever.
    game.run('before = moves')
    for i in range(40):
        game.run(f'clock = {102.8 + i / 60} npc.frame()')
    assert game.eval('moves - before') >= 1
    # A new pose: placed at once.
    game.run('npc.handle({ "npc", "9", "id7", "", "80", "0", "0", "0.0", "0", "100.300", "100", "0", from = 1 })')
    game.run('before = moves clock = 103.6 npc.frame()')
    assert game.eval('moves - before') == 1


def test_stream_lane_sends_and_the_rotation_tick_does_not(game):
    """P13: npc.tick (the world rotation) keeps scan and ownership; the lines
    go out from main.lua's stream lane (npc.sendStreams), one per call per
    owned key while it moves."""
    g = _host(game)
    game.run('shark = makeShark(7) found = { shark }')
    for i in range(10):
        game.run(f'clock = {100 + i * 0.05} shark.pos.X = shark.pos.X + 50 npc.tick()')
    assert _lines(g, "npc") == []
    for i in range(10, 20):
        game.run(f'clock = {100 + i * 0.05} shark.pos.X = shark.pos.X + 50 npc.sendStreams()')
    assert len(_lines(g, "npc")) == 10
    assert game.eval('npc.lines') == 10


def test_no_npc_list_before_the_first_scan(game):
    # The stream lane runs before the rotation's npc.tick: an empty list sent
    # then made a settled guest hide every one of its own NPCs for good.
    g = _host(game)
    game.run('shark = makeShark(7) found = { shark }')
    game.run('npc.sendStreams()')
    assert _lines(g, "npcs") == []
    game.run('npc.tick() npc.sendStreams()')
    lists = _lines(g, "npcs")
    assert len(lists) == 1 and lists[0][1] == "id7"


def test_a_renamed_copy_is_followed_not_summoned_again(game):
    """The game renames an actor it gives a save id: the copy's path stopped
    answering about once a minute, a new copy was summoned and the old one
    stayed where it was last placed (user 2026-12-04). It is found again by
    its address and keeps being placed."""
    g = _guest(game)
    game.run('''
        moved = {}
        package.loaded.boat = { moveActor = function(a) moved[#moved + 1] = a end }
        StaticFindObject = function(path) if copy and copy:GetFullName():match("%S+%s+(%S+)") == path then return copy end end
        npc.handle({ "npcs", "5", "id7", from = 1 })
        npc.handle({ "npc", "7", "id7", "/Game/NPC/BP_NPC_Shark.BP_NPC_Shark_C", "20", "0", "0", "0.0", "0", "100.000", "100", "0", from = 1 })
        clock = 101 npc.tick() npc.sendStreams()
        copy = makeShark(9)
        found = { copy }
        clock = 102.1 npc.tick() npc.sendStreams()
        hiddenFresh = copy.hiddenInGame
        for i = 1, 10 do clock = 102.2 + i / 60 npc.frame() end
        shownPlaced = copy.hiddenInGame
        -- Renamed by the game: the old path finds nothing any more.
        function copy:GetFullName() return "BP_NPC_Shark_C /Game/Map.Map:PersistentLevel.Shark-584548759" end
        npc.handle({ "npc", "8", "id7", "/Game/NPC/BP_NPC_Shark.BP_NPC_Shark_C", "90", "0", "0", "0.0", "0", "103.000", "100", "0", from = 1 })
        for i = 1, 60 do clock = 103.2 + i / 60 npc.frame() end
        clock = 104.5 npc.tick() npc.sendStreams()
        moved = {}
        npc.handle({ "npc", "9", "id7", "/Game/NPC/BP_NPC_Shark.BP_NPC_Shark_C", "400", "0", "0", "0.0", "0", "105.000", "100", "0", from = 1 })
        for i = 1, 30 do clock = 105.2 + i / 60 npc.frame() end
        clock = 107 npc.tick() npc.sendStreams()
    ''')
    assert g.consoled[1] == "summon BP_NPC_Shark_C" and g.consoled[2] is None
    assert game.eval('#moved') >= 1 and game.eval('moved[#moved] == copy')
    # Hidden where the summon put it until first placed (user 2026-12-12).
    assert game.eval('hiddenFresh') is True and game.eval('shownPlaced') is False


ADOPT = '''
    package.loaded.boat = { moveActor = function() end }
    StaticFindObject = function(path) if copy and copy:GetFullName():match("%S+%s+(%S+)") == path then return copy end end
    npc.handle({ "npcs", "5", "id7", from = 1 })
    npc.handle({ "npc", "7", "id7", "/Game/NPC/BP_NPC_Shark.BP_NPC_Shark_C", "20", "0", "0", "0.0", "0", "100.000", "100", "0", from = 1 })
    clock = 101 npc.tick()
    copy = makeShark(9)
    found = { copy }
    clock = 102.1 npc.tick()
    copy.hiddenInGame = false   -- placed (no frames here; placeCopy shows it)
'''


def test_a_tamed_copy_the_host_no_longer_lists_is_hidden_after_the_grace(game):
    """Audit #27: a copy whose key left the host's list stayed tamed, frozen
    and visible for the rest of the world."""
    g = _guest(game)
    game.run(ADOPT)
    assert g.consoled[1] == "summon BP_NPC_Shark_C"
    game.run('clock = 103 npc.handle({ "npcs", "6", "", from = 1 })')
    game.run('clock = 104 npc.tick()')
    assert not game.eval('copy.hiddenInGame')          # within the grace
    game.run('clock = 108.5 npc.tick()')
    assert game.eval('copy.hiddenInGame') is True
    # The key back: a new copy is made for it.
    game.run('''
        clock = 110
        npc.handle({ "npcs", "7", "id7", from = 1 })
        npc.handle({ "npc", "8", "id7", "/Game/NPC/BP_NPC_Shark.BP_NPC_Shark_C", "20", "0", "0", "0.0", "0", "110.000", "100", "0", from = 1 })
        clock = 111 npc.tick()
    ''')
    assert g.consoled[2] == "summon BP_NPC_Shark_C"


def test_a_key_back_within_the_grace_keeps_its_copy(game):
    g = _guest(game)
    game.run(ADOPT)
    game.run('clock = 103 npc.handle({ "npcs", "6", "", from = 1 })')
    game.run('clock = 104 npc.tick()')
    game.run('clock = 105 npc.handle({ "npcs", "7", "id7", from = 1 })')
    for t in (106, 108, 110, 112):
        game.run('clock = %d npc.tick()' % t)
    assert not game.eval('copy.hiddenInGame')
    assert g.consoled[2] is None
    # Wanted again: the grace starts over when it next leaves the list.
    game.run('clock = 113 npc.handle({ "npcs", "8", "", from = 1 })')
    game.run('clock = 114 npc.tick()')
    assert not game.eval('copy.hiddenInGame')
    game.run('clock = 119 npc.tick()')
    assert game.eval('copy.hiddenInGame') is True


def test_an_own_untamed_npc_the_host_does_not_have_is_hidden_at_once(game):
    g = _guest(game)
    game.run('shark = makeShark(5) found = { shark }')
    game.run('npc.handle({ "npcs", "5", "id7", from = 1 })')
    game.run('clock = 101 npc.tick()')
    assert game.eval('shark.hiddenInGame') is True


def test_a_fresh_copy_whose_ai_and_physics_come_later_is_calmed_again(game):
    """A summoned ram shark got its controller and simulating parts a few
    frames after it was tamed: they stayed on, it sank away from where it was
    placed and was gone after 20-25 s (user 2026-12-12)."""
    g = _guest(game)
    game.run('''
        package.loaded.boat = { moveActor = function() end }
        StaticFindObject = function(path) if copy and copy:GetFullName():match("%S+%s+(%S+)") == path then return copy end end
        npc.handle({ "npcs", "5", "id7", from = 1 })
        npc.handle({ "npc", "7", "id7", "/Game/NPC/BP_NPC_Shark.BP_NPC_Shark_C", "20", "0", "0", "0.0", "0", "100.000", "100", "0", from = 1 })
        clock = 101 npc.tick()
        copy = makeShark(9)
        copy.Controller = nil
        found = { copy }
        clock = 102.1 npc.tick()
        -- Later: a controller that ticks, a body that simulates.
        ctl = { tick = true, IsValid = function() return true end }
        function ctl:IsActorTickEnabled() return self.tick end
        function ctl:SetActorTickEnabled(v) self.tick = v end
        function ctl:StopMovement() end
        copy.Controller = ctl
        body = { sim = true }
        function body:IsSimulatingPhysics() return self.sim end
        function body:SetSimulatePhysics(v) self.sim = v end
        function body:GetFName() return { ToString = function() return "Mesh" end } end
        function copy:K2_GetComponentsByClass() return { body } end
        FName = FName or function(s) return s end
        npc.handle({ "npcs", "6", "id7", from = 1 })
        clock = 103.2 npc.tick()
        early = { ctl.tick, body.sim }
        -- After the settle time nothing is touched any more.
        ctl.tick, body.sim = true, true
        npc.handle({ "npcs", "7", "id7", from = 1 })
        clock = 110 npc.tick()
    ''')
    assert g.consoled[1] == "summon BP_NPC_Shark_C"
    assert game.eval('early[1]') is False and game.eval('early[2]') is False
    assert game.eval('ctl.tick') is True and game.eval('body.sim') is True


def test_a_loose_body_stays_loose_with_its_physics_off(game):
    """The whale's body is loose from its capsule. Attached to it on a copy,
    the game took the body's relative place for its world place and threw a
    guest climbing onto the whale 9.4 km away, the boat he steered with him
    (user 2026-12-17, 00:39): its physics goes off, it is never attached."""
    game.run('''
        npc = require("npc")
        FName = FName or function(s) return s end
        StaticFindObject = function(path) return { path = path } end
        function comp(addr, parent)
            local c = { addr = addr, parent = parent, sim = true, IsValid = function() return true end }
            function c:GetAddress() return self.addr end
            function c:GetAttachParent() return self.parent end
            function c:IsSimulatingPhysics() return self.sim end
            function c:SetSimulatePhysics(v) self.sim = v end
            function c:GetFName() return { ToString = function() return "CharacterMesh0" end } end
            function c:K2_AttachToComponent(p, _, l, r, s) self.parent, self.rules = p, { l, r, s } end
            function c:K2_SetRelativeLocationAndRotation(l, r) self.rel, self.rot = l, r end
            return c
        end
        root = comp(1) root.sim = false
        mesh = comp(2)
        a = { RootComponent = root, Mesh = mesh }
        cdo = { Mesh = { RelativeLocation = { X = -515.5, Y = 0, Z = -1219.8 }, RelativeRotation = { Pitch = 0, Yaw = -90, Roll = 0 } } }
        function a:GetClass() return { GetCDO = function() return cdo end } end
        function a:K2_GetComponentsByClass() return { root, mesh } end
        parts = npc.calm(a)
        again = npc.calm(a)
        -- An attached mesh (a shark's) stays as it is.
        held = comp(3, root)
        b = { RootComponent = root, Mesh = held, GetClass = a.GetClass }
        function b:K2_GetComponentsByClass() return { held } end
        partsB = npc.calm(b)
    ''')
    assert table(game.eval('parts')) == ["physics off on CharacterMesh0"]
    assert game.eval('mesh.sim') is False
    assert game.eval('mesh.parent') is None and game.eval('mesh.rules') is None and game.eval('mesh.rel') is None
    assert game.eval('again') is None
    assert table(game.eval('partsB')) == ["physics off on CharacterMesh0"] and game.eval('held.rel') is None


WHALE = '''
FName = FName or function(s) return s end
function looseBody(a)
    local root = { IsValid = function() return true end, GetAddress = function() return 1 end }
    local m = { IsValid = function() return true end, GetAddress = function() return 2 end,
        pos = { X = -10, Y = 500, Z = -1220 }, rot = { Pitch = 0.1, Yaw = 180, Roll = 0.4 } }
    function m:GetAttachParent() return nil end
    function m:IsSimulatingPhysics() return true end
    function m:K2_GetComponentLocation() return { X = a.pos.X + self.pos.X, Y = a.pos.Y + self.pos.Y, Z = a.pos.Z + self.pos.Z } end
    function m:K2_GetComponentRotation() return self.rot end
    function m:K2_SetWorldLocationAndRotation(l, r) self.at, self.atRot = l, r end
    a.RootComponent, a.Mesh = root, m
    return m
end
'''


def test_a_loose_body_s_pose_goes_along_and_its_moves_alone_are_sent(game):
    """The whale's body stays level while its capsule rocks, and surfacing is
    a push on the body (measured 2026-12-17): its pose goes along."""
    g = _host(game)
    game.run(WHALE + 'whale = makeShark(7) body = looseBody(whale) shark = makeShark(8) found = { whale, shark }')
    for i in range(30):
        game.run(f'clock = {100 + i * 0.05} npc.tick() npc.sendStreams()')
    lines = _lines(g, "npc")
    w = [ln for ln in lines if ln[1] == "id7"]
    s = [ln for ln in lines if ln[1] == "id8"]
    assert w[0][13] == "-10,500,-1220,0.1,180.0,0.4"
    assert s[0][13] == ""
    before = len(w)
    # The actor still, the body tilting: sent at once (with the still line
    # before it, as for any start of motion).
    game.run('body.rot = { Pitch = 6, Yaw = 180, Roll = 0.4 } clock = 101.6 npc.tick() npc.sendStreams()')
    w = [ln for ln in _lines(g, "npc") if ln[1] == "id7"]
    assert len(w) > before and w[-1][13] == "-10,500,-1220,6.0,180.0,0.4"
    # A dead whale's mesh is the pose itself: no body field.
    game.run('whale.health = 0 for i = 1, 30 do clock = 102 + i * 0.05 npc.tick() npc.sendStreams() end')
    w = [ln for ln in _lines(g, "npc") if ln[1] == "id7"]
    assert w[-1][13] == ""


def test_pitch_and_roll_go_to_a_tenth_of_a_degree(game):
    # Whole degrees moved the whale's platform, 12 m above its capsule, in
    # 20 cm steps: it twitched at the guests (user 2026-12-17).
    g = _host(game)
    game.run('shark = makeShark(7) function shark:K2_GetActorRotation() return { Pitch = -2.64, Yaw = 10, Roll = 0.36 } end found = { shark }')
    for i in range(10):
        game.run(f'clock = {100 + i * 0.05} npc.tick() npc.sendStreams()')
    ln = _lines(g, "npc")[0]
    assert ln[7] == "-2.6" and ln[10] == "0.4"


def test_a_loose_body_is_read_and_blended(game):
    game.run('npc = require("npc")')
    assert game.eval('npc.bodyRead("")') is None and game.eval('npc.bodyRead(nil)') is None
    assert game.eval('npc.bodyRead("1,2")') is None
    assert game.eval('npc.bodyRead("-10,500,-1220,0.1,180.0,-0.4").roll') == -0.4
    game.run('m = npc.bodyLerp(npc.bodyRead("0,0,0,0,170,0"), npc.bodyRead("10,0,-20,4,-170,0"), 0.5)')
    assert [game.eval('m.' + k) for k in ("dx", "dz", "pitch")] == [5, -10, 2]
    assert game.eval('m.yaw') == 180 or game.eval('m.yaw') == -180          # across 180, not through 0
    assert game.eval('npc.bodyLerp(nil, npc.bodyRead("1,1,1,0,0,0")).dx') == 1


def test_a_copy_s_body_is_put_where_the_owner_s_is(game):
    g = _guest(game)
    game.run(WHALE + '''
        package.loaded.boat = { moveActor = function(a, l) a.pos = l end }
        StaticFindObject = function(path) return copy end
        npc.handle({ "npcs", "5", "id7", from = 1 })
        npc.handle({ "npc", "7", "id7", "/Game/NPC/BP_NPC_Shark.BP_NPC_Shark_C", "100", "200", "0", "0.0", "0", "100.000", "100", "0", "", "", "-10,500,-1220,0.1,180.0,0.4", from = 1 })
        clock = 101 npc.tick() npc.sendStreams()
        copy = makeShark(9)
        body = looseBody(copy)
        found = { copy }
        clock = 102.1 npc.tick() npc.sendStreams()
        npc.handle({ "npc", "8", "id7", "", "100", "200", "0", "0.0", "0", "100.050", "100", "0", "", "", "-10,500,-1220,0.1,180.0,0.4", from = 1 })
        for i = 1, 40 do clock = 102.2 + i / 60 npc.frame() end
    ''')
    assert game.eval('body.at.X') == 90 and game.eval('body.at.Y') == 700 and game.eval('body.at.Z') == -1220
    assert game.eval('body.atRot.Yaw') == 180 and game.eval('body.atRot.Roll') == 0.4
    # The game turns the body's physics on again later: off at once, said once.
    game.run('''
        sims = 0
        function body:IsSimulatingPhysics() return self.sim ~= false end
        function body:SetSimulatePhysics(v) self.sim = v sims = sims + 1 end
        for i = 1, 5 do clock = 103 + i / 60 npc.frame() end
        body.sim = true
        for i = 1, 5 do clock = 104 + i / 60 npc.frame() end
    ''')
    assert game.eval('body.sim') is False and game.eval('sims') == 2
    assert game.eval('npc.bodyWoke.id7') is True


def test_a_copy_the_game_is_destroying_is_not_moved(game):
    """The game removed a summoned angel a minute after it appeared; moved in
    that frame, the guest's game crashed (user 2026-12-13)."""
    g = _guest(game)
    game.run('''
        moved = {}
        package.loaded.boat = { moveActor = function(a) moved[#moved + 1] = a end }
        StaticFindObject = function(path) if copy and copy:GetFullName():match("%S+%s+(%S+)") == path then return copy end end
        npc.handle({ "npcs", "5", "id7", from = 1 })
        npc.handle({ "npc", "7", "id7", "/Game/NPC/BP_NPC_Shark.BP_NPC_Shark_C", "20", "0", "0", "0.0", "0", "100.000", "100", "0", from = 1 })
        clock = 101 npc.tick() npc.sendStreams()
        copy = makeShark(9)
        found = { copy }
        clock = 102.1 npc.tick() npc.sendStreams()
        for i = 1, 10 do clock = 102.2 + i / 60 npc.frame() end
        before = #moved
        function copy:IsActorBeingDestroyed() return true end
        npc.handle({ "npc", "8", "id7", "/Game/NPC/BP_NPC_Shark.BP_NPC_Shark_C", "90", "0", "0", "0.0", "0", "103.000", "100", "0", from = 1 })
        for i = 1, 30 do clock = 103.2 + i / 60 npc.frame() end
    ''')
    assert g.consoled[1] == "summon BP_NPC_Shark_C"
    assert game.eval('before') >= 1
    assert game.eval('#moved') == game.eval('before')


def test_a_copy_is_shown_dead_once_when_the_owner_says_so(game):
    # User 2026-12-14: the laser shark dead at the host swam on at a guest.
    # Here the copy cannot die by the game's own damage (no combat subsystem
    # in this mock): the game's death visuals, once (test_npc_wreck.py has
    # the rest).
    g = _guest(game)
    game.run('''
        package.loaded.boat = { moveActor = function() end }
        StaticFindObject = function(path) return copy end
        npc.handle({ "npcs", "5", "id7", from = 1 })
        npc.handle({ "npc", "7", "id7", "/Game/NPC/BP_NPC_Shark.BP_NPC_Shark_C", "20", "0", "0", "0.0", "0", "100.000", "100", "0", from = 1 })
        clock = 101 npc.tick() npc.sendStreams()
        copy = makeShark(9)
        shown = 0
        function copy:OnVisualizeDeath() shown = shown + 1 end
        found = { copy }
        clock = 102.1 npc.tick() npc.sendStreams()
        npc.handle({ "npchp", "9", "id7", "0", from = 1 })
        npc.handle({ "npchp", "10", "id7", "0", from = 1 })
    ''')
    assert game.eval('shown') == 1


HANDLE_RUN = '''
    logged = {}
    local nat = require("native")
    nat.keep = function(a) return { a = a } end
    nat.get = function(h) if handleAlive then return h.a end end
    nat.release = function() end
    package.loaded.boat = { moveActor = function() end }
    StaticFindObject = function(path) if copy and copy:GetFullName():match("%S+%s+(%S+)") == path then return copy end end
    npc.handle({ "npcs", "5", "id7", from = 1 })
    npc.handle({ "npc", "7", "id7", "/Game/NPC/BP_NPC_Shark.BP_NPC_Shark_C", "20", "0", "0", "0.0", "0", "100.000", "100", "0", from = 1 })
    clock = 101 npc.tick() npc.sendStreams()
    copy = makeShark(9)
    found = { copy }
    clock = 102.1 npc.tick() npc.sendStreams()
    -- Its path stops answering, and the lookup by address does not find it either.
    function copy:GetFullName() return "BP_NPC_Shark_C /Game/Map.Map:PersistentLevel.Shark-584548759" end
    StaticFindObject = function() return nil end
    found = {}
    clock = 104 npc.tick() npc.sendStreams()
    clock = 106 npc.tick() npc.sendStreams()
'''


def test_a_copy_is_followed_by_its_handle_when_its_path_fails(game):
    """Copies were lost 34 and 42 times in a quarter of an hour and summoned
    anew each time (reports 20261214-235907); the lookup by address never
    found one. The DLL's handle follows the copy whatever its name."""
    g = _guest(game)
    game.run('handleAlive = true' + HANDLE_RUN)
    assert g.consoled[1] == "summon BP_NPC_Shark_C" and g.consoled[2] is None


def test_a_copy_the_game_removed_is_logged_with_its_age(game):
    g = _guest(game)
    game.run('handleAlive = false' + HANDLE_RUN)
    assert g.consoled[2] == "summon BP_NPC_Shark_C"


DLL_AT_PLACE = '''
    logged = {}
    local nat = require("native")
    nat.spawnOn = true
    nat.spawn = function(context, class, loc, rot, settings)
        spawnX, spawnY, spawnZ, spawnSettings = loc.X, loc.Y, loc.Z, settings
        return makeShark(9)
    end
    cls = { IsValid = function() return true end, GetAddress = function() return 7 end }
    StaticFindObject = function(path)
        if path == "/Game/NPC/BP_NPC_Shark.BP_NPC_Shark_C" then return cls end
    end
    npc.handle({ "npcs", "5", "id7", from = 1 })
    npc.handle({ "npc", "7", "id7", "/Game/NPC/BP_NPC_Shark.BP_NPC_Shark_C", "20", "0", "0", "0.0", "0", "100.000", "100", "0", from = 1 })
    clock = 101 npc.tick() npc.sendStreams()
'''


def test_a_copy_is_made_by_the_dll_at_the_creatures_place(game):
    """The DLL makes the copy at the host's creature's place, with
    InitialLifeSpan 0 in before it begins play: summoned as before it was
    made in front of the player, hidden, and moved half a second later."""
    g = _guest(game)
    game.run(DLL_AT_PLACE)
    # No summon in front of the player.
    assert g.consoled[1] is None
    assert game.eval('spawnX') == 20 and game.eval('spawnY') == 0 and game.eval('spawnZ') == 0
    assert game.eval('spawnSettings') == "InitialLifeSpan:f32=0"


DLL_NONE = '''
    logged = {}
    local nat = require("native")
    nat.spawnOn = true
    nat.spawn = function(context, class, loc, rot, settings) return nil, "the game made no actor" end
    cls = { IsValid = function() return true end, GetAddress = function() return 7 end }
    StaticFindObject = function(path)
        if path == "/Game/NPC/BP_NPC_Shark.BP_NPC_Shark_C" then return cls end
    end
    npc.handle({ "npcs", "5", "id7", from = 1 })
    npc.handle({ "npc", "7", "id7", "/Game/NPC/BP_NPC_Shark.BP_NPC_Shark_C", "20", "0", "0", "0.0", "0", "100.000", "100", "0", from = 1 })
    clock = 101 npc.tick() npc.sendStreams()
'''


def test_a_copy_is_summoned_when_the_dll_makes_none(game):
    """The DLL made no actor of the copy: summoned in front of the player as
    before, and adopted half a second later when it appears."""
    g = _guest(game)
    game.run(DLL_NONE)
    assert g.consoled[1] == "summon BP_NPC_Shark_C"


DLL_ENDED = '''
    logged = {}
    spawns = 0
    local nat = require("native")
    nat.spawnOn = true
    nat.keep = function(a) return { a = a } end
    nat.get = function(h) return h.a end
    nat.release = function() end
    nat.unwatchEnd = function() end
    nat.watchEnd = function(a, fn) endFn = fn return 1 end
    nat.spawn = function(context, class, loc, rot, settings)
        spawns = spawns + 1
        return makeShark(9)
    end
    cls = { IsValid = function() return true end, GetAddress = function() return 7 end }
    StaticFindObject = function(path)
        if path == "/Game/NPC/BP_NPC_Shark.BP_NPC_Shark_C" then return cls end
    end
    npc.handle({ "npcs", "5", "id7", from = 1 })
    npc.handle({ "npc", "7", "id7", "/Game/NPC/BP_NPC_Shark.BP_NPC_Shark_C", "20", "0", "0", "0.0", "0", "100.000", "100", "0", from = 1 })
    clock = 101 npc.tick() npc.sendStreams()
'''


def test_a_copy_the_game_ended_is_made_anew_after_a_wait(game):
    """A copy the game ends (watchEnd) is forgotten at once and made anew
    after RETRY_FIRST s, twice as long after each end in a row: a copy the
    game ends at once would be made every tick otherwise."""
    g = _guest(game)
    game.run(DLL_ENDED)
    assert game.eval('spawns') == 1
    game.run('endFn(0, "Pawn.Pawn:ReceiveTick | Voyage+1")')
    # Not within the first wait (RETRY_FIRST is 2 s).
    game.run('clock = 102.1 npc.tick() npc.sendStreams()')
    assert game.eval('spawns') == 1
    game.run('clock = 103.5 npc.tick() npc.sendStreams()')
    assert game.eval('spawns') == 2
    game.run('endFn(0, "Pawn.Pawn:ReceiveTick | Voyage+1")')
    # The wait grew: twice as long after an end in a row.
    game.run('clock = 105 npc.tick() npc.sendStreams()')
    assert game.eval('spawns') == 2
    game.run('clock = 107.6 npc.tick() npc.sendStreams()')
    assert game.eval('spawns') == 3
