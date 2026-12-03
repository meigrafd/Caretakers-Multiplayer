"""anim.lua: a stamped montage (amon) plays when the puppet's shown moment
reaches the sender's stamp (P23), else as before after the puppet delay."""

SETUP = '''
StaticFindObject = function(path) return { IsValid = function() return true end, path = path } end
LoadAsset = function(path) return StaticFindObject(path) end
anim = require("anim")
played = {}
sent = {}
local fakeNet = { send = function(...) sent[#sent + 1] = table.concat({ ... }, "|") end }
anim.init(fakeNet, function() end, function() return senderClock end)
st = anim.newState()
anim.stateOf = function(slot) return st end
skc = {
    PlayAnimation = function(self, m, loop) played[#played + 1] = m.path end,
    SetPlayRate = function() end,
    IsPlaying = function() return true end,
    GetAnimInstance = function() return nil end,
}
function amon(stamp)
    anim.handle({ "amon", "5", "/Game/A/AM_Swing.AM_Swing", stamp, from = 2 })
end
function frame(show) return anim.apply(st, skc, nil, 0.16, 0.016, false, show) end
'''


def _setup(game):
    game.run(SETUP)
    return game.lua.globals()


def test_plays_when_the_shown_body_reaches_the_stamp(game):
    g = _setup(game)
    g.amon("100.000")
    g.frame(99.90)
    g.frame(99.99)
    assert len(g.played) == 0
    g.frame(100.01)
    assert g.played[1] == "/Game/A/AM_Swing.AM_Swing"


def test_without_a_stamp_it_waits_the_puppet_delay_as_before(game):
    g = _setup(game)
    g.amon(None)
    g.frame(50.0)
    assert len(g.played) == 0
    game.clock += 0.1
    g.frame(50.0)
    assert len(g.played) == 0
    game.clock += 0.1
    g.frame(50.0)
    assert len(g.played) == 1


def test_without_a_shown_moment_it_waits_the_puppet_delay(game):
    g = _setup(game)
    g.amon("100.000")
    g.frame(None)
    assert len(g.played) == 0
    game.clock += 0.2
    g.frame(None)
    assert len(g.played) == 1


def test_stale_or_foreign_stamp_plays_at_once(game):
    g = _setup(game)
    g.amon("500.000")            # another clock (a world load in between)
    g.frame(100.0)
    assert len(g.played) == 1


def test_never_waits_longer_than_a_second(game):
    g = _setup(game)
    g.amon("100.900")
    g.frame(100.0)
    assert len(g.played) == 0
    game.clock += 1.1            # the shown moment stopped moving (no positions)
    g.frame(100.0)
    assert len(g.played) == 1


def test_sender_stamps_its_montage(game):
    g = _setup(game)
    game.run('''
        senderClock = 42.5
        local m = { IsValid = function() return true end,
                    GetFullName = function() return "AnimMontage /Game/A/AM_Swing.AM_Swing" end }
        local ai = { GetCurrentActiveMontage = function() return m end,
                     Montage_GetPosition = function() return 0.0 end,
                     IsValid = function() return true end }
        local pawn = { Mesh = { GetAnimInstance = function() return ai end } }
        anim.send(pawn)
        anim.send(pawn, ai)        -- the same montage again: nothing new
    ''')
    assert g.sent[1] == "amon|/Game/A/AM_Swing.AM_Swing|42.500"
    # Only the montage: the gait goes with pos (P15), no "anim" line.
    assert g.sent[2] is None


def test_sender_sends_no_gait_line(game):
    g = _setup(game)
    game.run('''
        local ai = { GetCurrentActiveMontage = function() return nil end, IsValid = function() return true end,
                     GroundSpeedForward = 300, GroundSpeedRight = 0, GroundSpeedUp = 0, IsAlive = true }
        local pawn = { Mesh = { GetAnimInstance = function() return ai end } }
        for i = 1, 20 do anim.send(pawn, ai) end
        f1, f2, f3, f4, f5, f6 = anim.fields(pawn)
        sameAi = (f6 == ai)
    ''')
    assert g.sent[1] is None
    assert g.f1 == "300" and g.f4 == "-" and g.sameAi
