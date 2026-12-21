"""props.lua's log text for a piece handed to another game's physics: how it
stood when it was let go of. A plant a guest set on the wheelhouse roof hung
under the roof at the host, where the guest had let go of it; whether it was
through the roof in the guest's hand already, the logs did not say (user
2026-12-21)."""
from test_loose_match import PROPS

SCENE = PROPS + '''
KSL = { IsValid = function() return true end }
UNDER = nil     -- what the trace finds: { z = , name = }
function KSL:LineTraceSingle(ctx, from, to, _, _, ignore, _, out, ignoreSelf)
    traced = { ctx = ctx, from = from.Z, to = to.Z, ignore = ignore[1], ignoreSelf = ignoreSelf }
    if not UNDER or UNDER.z < to.Z then return false end
    out.OutHit = { ImpactPoint = { X = from.X, Y = from.Y, Z = UNDER.z },
        Component = { get = function() return { GetFullName = function() return UNDER.name end } end } }
    return true
end
do
    local real = StaticFindObject
    StaticFindObject = function(path)
        if path == "/Script/Engine.Default__KismetSystemLibrary" then return KSL end
        return real(path)
    end
end
OWNER = { IsValid = function() return true end }
PIECE = { IsValid = function() return true end,
    K2_GetComponentLocation = function() return { X = 10, Y = 20, Z = 675 } end,
    K2_GetComponentRotation = function() return { Pitch = 1.4, Yaw = -90, Roll = 0 } end }
function PAWN:K2_GetActorLocation() return { X = 0, Y = 0, Z = 850 } end
'''


def test_it_tells_the_turn_the_players_height_and_what_is_under_it(game):
    game.run(SCENE)
    game.run('UNDER = { z = 655, name = "StaticMeshComponent /Game/Maps/W.W:PersistentLevel.BP_Boat_Barge_C14.Roof" }')
    assert game.eval('props.letGoText(PIECE, OWNER)') == \
        "turned 1 -90 0, my middle 175 cm above it, 20 cm over BP_Boat_Barge_C14.Roof"
    # One trace, straight down, past the piece itself.
    assert game.eval('traced.from') == 675 and game.eval('traced.to') == 375
    assert game.eval('traced.ignore == OWNER and traced.ctx == OWNER and traced.ignoreSelf == true') is True


def test_nothing_under_it_is_said(game):
    game.run(SCENE)
    assert game.eval('props.letGoText(PIECE, OWNER)') == \
        "turned 1 -90 0, my middle 175 cm above it, nothing under it within 300 cm"


def test_a_piece_that_cannot_be_read_gives_an_empty_text(game):
    game.run(SCENE)
    game.run('BAD = { K2_GetComponentLocation = function() error("gone") end }')
    assert game.eval('props.letGoText(BAD, OWNER)') == ""


def test_without_a_pawn_the_rest_is_still_told(game):
    game.run(SCENE)
    game.run('function PAWN:K2_GetActorLocation() error("no pawn") end')
    assert game.eval('props.letGoText(PIECE, OWNER)') == "turned 1 -90 0, nothing under it within 300 cm"
