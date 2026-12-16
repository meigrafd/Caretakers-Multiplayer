"""npc.lua: a ball robot's form (curled ball or unfolded) goes with the npc
line. The guests' copy of a RollerBoi stayed a rolling ball while the host's
had unfolded, and only the unfolded robot takes damage, so the guests could
not hurt it (user 2026-12-14). The host sends bLocked and bOverrideLocked
(AVoyageNPCSimpleBaseCharacter) as field 13; the guest writes them on its copy
in the frame."""

from test_npc_line import SETUP, _lines

BALL = '''
function makeBall(id)
    local a = makeShark(id)
    a.bBallLocomotion, a.bLocked, a.bOverrideLocked = true, true, false
    return a
end
'''


def _host(game):
    game.run(SETUP + BALL)
    game.run('npc.init(fakeNet, function() end, function() return {} end, function() return clock end,'
             ' function(c) consoled[#consoled + 1] = c end, true)')
    return game.lua.globals()


def _guest(game):
    game.run(SETUP + BALL)
    game.run('fakeNet.me = 2')
    game.run('npc.init(fakeNet, function() end, function() return { Pawn = nil } end, function() return clock end,'
             ' function(c) consoled[#consoled + 1] = c end, false)')
    return game.lua.globals()


def test_host_sends_the_form_and_a_change_at_once(game):
    g = _host(game)
    game.run('ball = makeBall(7) found = { ball }')
    for i in range(30):
        game.run(f'clock = {100 + i * 0.05} npc.tick() npc.sendStreams()')
    lines = _lines(g, "npc")
    assert lines and all(ln[11] == "10" for ln in lines)
    before = len(lines)
    # Unfolds while standing still: the next step sends it, not the keepalive.
    game.run('ball.bLocked = false clock = 101.55 npc.sendStreams()')
    after = _lines(g, "npc")[before:]
    # The gate's pre-roll (the still step before) and the change.
    assert [ln[11] for ln in after] == ["10", "00"]


def test_other_npcs_send_no_form_and_are_read_once(game):
    g = _host(game)
    game.run('''
        shark = makeShark(7) found = { shark }
        reads = 0
        setmetatable(shark, { __index = function(t, k)
            if k == "bBallLocomotion" then reads = reads + 1 return false end
        end })
    ''')
    for i in range(30):
        game.run(f'clock = {100 + i * 0.05} npc.tick() npc.sendStreams()')
    assert all(ln[11] == "" for ln in _lines(g, "npc"))
    assert game.eval('reads') == 1


def _adopted_ball(game, form):
    game.run('''
        package.loaded.boat = { moveActor = function() end }
        StaticFindObject = function(path) if copy and copy:GetFullName():match("%S+%s+(%S+)") == path then return copy end end
        npc.handle({ "npcs", "5", "id7", from = 1 })
        npc.handle({ "npc", "7", "id7", "/Game/NPC/BP_NPC_Ball.BP_NPC_Ball_C", "20", "0", "0", "0.0", "0", "100.000", "100", "0", "''' + form + '''", from = 1 })
        clock = 101 npc.tick()
        copy = makeBall(9)
        found = { copy }
        clock = 102.1 npc.tick()
    ''')


def test_guest_copy_unfolds_with_the_host(game):
    g = _guest(game)
    _adopted_ball(game, "10")
    for i in range(5):
        game.run(f'clock = {102.2 + i / 60} npc.frame()')
    assert game.eval('copy.bLocked') is True
    game.run('npc.handle({ "npc", "8", "id7", "", "20", "0", "0", "0.0", "0", "102.300", "100", "0", "01", from = 1 })')
    game.run('clock = 102.4 npc.frame()')
    assert game.eval('copy.bLocked') is False and game.eval('copy.bOverrideLocked') is True
    # A line without the field (an older host) leaves the form as it was.
    game.run('npc.handle({ "npc", "9", "id7", "", "20", "0", "0", "0.0", "0", "102.400", "100", "0", from = 1 })')
    game.run('clock = 102.5 npc.frame()')
    assert game.eval('copy.bLocked') is False


def test_guest_joining_later_gets_the_form_from_the_first_line(game):
    # No change needed: every line (keepalives too) carries the form.
    g = _guest(game)
    _adopted_ball(game, "00")
    game.run('clock = 102.2 npc.frame()')
    assert game.eval('copy.bLocked') is False


def test_written_only_when_different_and_a_setback_is_said_once(game):
    g = _guest(game)
    game.run('logged = {}')
    game.run('npc.init(fakeNet, function(s) logged[#logged + 1] = s end, function() return { Pawn = nil } end,'
             ' function() return clock end, function(c) consoled[#consoled + 1] = c end, false)')
    _adopted_ball(game, "00")
    game.run('''
        writes = 0
        local raw = copy
        copy = setmetatable({}, {
            __index = raw,
            __newindex = function(_, k, v) if k == "bLocked" or k == "bOverrideLocked" then writes = writes + 1 end raw[k] = v end })
        function copy:GetFullName() return raw:GetFullName() end
        function copy:GetAddress() return raw:GetAddress() end
        found = { copy }
    ''')
    game.run('clock = 102.2 npc.frame()')
    first = game.eval('writes')
    for i in range(10):
        game.run(f'clock = {102.3 + i / 60} npc.frame()')
    assert game.eval('writes') == first
    # The copy's own tick curls it again every frame: put back, said once.
    for i in range(10):
        game.run(f'rawset(getmetatable(copy).__index, "bLocked", true) clock = {102.6 + i / 60} npc.frame()')
    assert game.eval('copy.bLocked') is False
    said = [s for s in (game.eval('logged[%d]' % i) for i in range(1, 50)) if s and "set back" in s]
    assert len(said) == 1
    assert game.eval('npc.lockFought.id7') == 10


def test_a_wreck_is_left_alone(game):
    g = _guest(game)
    _adopted_ball(game, "10")
    game.run('npc.handle({ "npchp", "9", "id7", "0", from = 1 })')
    game.run('copy.Mesh = { K2_SetWorldLocationAndRotation = function() end }')
    game.run('npc.handle({ "npc", "8", "id7", "", "20", "0", "0", "0.0", "0", "102.300", "0", "0", "00", from = 1 })')
    game.run('clock = 102.4 npc.frame()')
    assert game.eval('copy.bLocked') is True
