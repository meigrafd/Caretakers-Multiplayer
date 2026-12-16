"""Recycler output the host had put to rest was knocked about later on the host's
side only: the guests saw it stacked in the air where it lay scattered on the
host's floor (user 2026-12-10). A rested piece that moved is sent again."""
from test_props_stuck import SETUP

PIECE = '''
package.loaded.boat.list = function() return {} end
sent = {}
props.init({ send = function(...) sent[#sent + 1] = table.concat({ ... }, "|") end, sendSure = function() end },
    function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end,
    function() return { Pawn = { IsValid = function() return true end } } end, function() return clock end)
at = { X = 0, Y = 0, Z = 0 }
piece = { IsValid = function() return true end, GetAddress = function() return 77 end,
    GetAttachParent = function() return nil end, K2_GetComponentLocation = function() return at end,
    K2_GetComponentRotation = function() return { Pitch = 0, Yaw = 0, Roll = 0 } end,
    GetFullName = function() return "StaticMeshComponent /Game/X.Piece:Mesh" end }
piece.GetOwner = function() return { RootComponent = piece, IsValid = function() return true end, IsActorBeingDestroyed = function() return false end } end
StaticFindObject = function(path) if path == "/Game/X.Piece:Mesh" then return piece end end
function rests() local n = 0 for _, l in ipairs(sent) do if l:sub(1, 4) == "rest" then n = n + 1 end end return n end
'''


def test_a_rested_piece_that_moved_is_sent_again(game):
    game.run(SETUP + PIECE)
    game.run('props.noteRested("h-1", piece)')
    game.run("clock = clock + 3 props.resendMoved()")
    assert game.eval("rests()") == 0
    # Knocked 80 cm away: sent once it has stopped moving.
    game.run("at = { X = 80, Y = 0, Z = 0 } clock = clock + 3 props.resendMoved()")
    assert game.eval("rests()") == 0
    game.run("clock = clock + 3 props.resendMoved()")
    assert game.eval("rests()") == 1
    game.run("clock = clock + 3 props.resendMoved()")
    assert game.eval("rests()") == 1


def test_a_piece_fastened_since_is_no_longer_sent(game):
    game.run(SETUP + PIECE)
    game.run('props.noteRested("h-1", piece)')
    game.run("piece.GetAttachParent = function() return { IsValid = function() return true end, GetAddress = function() return 9 end } end")
    game.run("at = { X = 80, Y = 0, Z = 0 } clock = clock + 3 props.resendMoved() clock = clock + 3 props.resendMoved()")
    assert game.eval("rests()") == 0


def test_a_piece_being_destroyed_is_not_sent_from_the_worlds_origin(game):
    game.run(SETUP + PIECE)
    game.run("at = { X = 500, Y = 0, Z = 0 }")
    game.run('props.noteRested("h-1", piece)')
    game.run("piece.GetOwner = function() return { RootComponent = piece, IsValid = function() return true end, IsActorBeingDestroyed = function() return true end } end")
    game.run("at = { X = 0, Y = 0, Z = 0 } for _ = 1, 3 do clock = clock + 3 props.resendMoved() end")
    assert game.eval("rests()") == 0
