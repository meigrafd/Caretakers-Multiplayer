"""npc.lua: a companion a player built (a teddy) is that player's own. The
game makes it follow its builder, so it lives in the builder's game; the
creatures were the leader's alone, and a guest's teddy was hidden a second
after it was done, made in no other game, and gone again each time the host
came to where its builder had been alone (user 2026-12-19, twice)."""
import pytest

from test_npc_hall import _start

OWNED = '''
COMPANION = thing("/Script/Voyage.VoyageCompanionCharacter")
OBJ["/Script/Voyage.VoyageCompanionCharacter"] = COMPANION
function teddy(id, x)
    local a = robot(id, x)
    a.companion = true
    function a:IsA(c) return c == COMPANION and self.companion end
    function a:SetActorTickEnabled(v) self.ticks = v end
    return a
end
function said(kind)
    local out = {}
    for _, s in ipairs(sent) do if s:sub(1, #kind + 1) == kind .. "|" then out[#out + 1] = s end end
    return out
end
function line(key, from, x)
    npc.handle({ "npc", tostring(seq or 1), key, ROBOT, tostring(x or 500), "0", "0", "0.0", "0", string.format("%.3f", clock), "100", "0", "", DATA, from = from })
    seq = (seq or 1) + 1
end
'''


@pytest.fixture
def guest(game):
    _start(game, False)
    game.run(OWNED)
    game.run('npc.reset()')
    return game


@pytest.fixture
def host(game):
    _start(game, True)
    game.run(OWNED)
    game.run('r = robot(7) found = { r }')
    return game


def test_a_companion_made_here_is_claimed_and_stays(guest):
    guest.run('t = teddy(50, 100) wild = robot(51, 200) r7 = robot(7) found = { t, wild, r7 }')
    guest.run('npc.handle({ "npcs", "5", "id7", from = 1 }) step(3)')
    assert guest.eval('t.hiddenInGame') is not True                 # the builder keeps its teddy
    assert guest.eval('wild.hiddenInGame') is True                  # anything else of its own is hidden as before
    assert guest.eval('said("npcmine")[1]') == "npcmine|o2_id50"
    assert guest.eval('#said("npcmine")') == 1                      # claimed once, not on every pass
    # It runs here and its place goes out under the owner's key.
    guest.run('step(6) for _ = 1, 4 do clock = clock + 0.1 npc.sendStreams() end')
    lines = [s for s in guest.eval('said("npc")').values()]
    assert lines and all(s.startswith("npc|o2_id50|") for s in lines)
    assert guest.eval('t.hiddenInGame') is not True
    # Said again for who joins later, not on every tick.
    guest.run('before = #said("npcmine") for _ = 1, 10 do step(1) npc.sendStreams() end')    # 6 s
    assert 2 <= guest.eval('#said("npcmine") - before') <= 4


def test_the_other_games_show_a_copy_that_follows_its_owner(host):
    host.run('npc.handle({ "npcmine", "1", "o2_id50", from = 2 }) line("o2_id50", 2, 500) step(1)')
    assert host.eval('#made') == 1                                  # the copy, set up with the creature's data
    host.run('found = { r, made[1] } step(6) for _ = 1, 4 do clock = clock + 0.1 npc.sendStreams() end')
    # The leader does not take the copy for a creature of its own.
    lists = list(host.eval('said("npcs")').values())
    assert lists and all(s == "npcs|id7" for s in lists)          # its own robot, not the copy
    assert not any(s.startswith("npc|id700") for s in host.eval('said("npc")').values())
    assert host.eval('#made') == 1
    # And it is put where its owner has it, frame by frame.
    host.run('moves = 0 package.loaded.boat = { moveActor = function(a) if a == made[1] then moves = moves + 1 end end }')
    host.run('line("o2_id50", 2, 900) for i = 1, 30 do clock = clock + 1 / 60 npc.frame() end')
    assert host.eval('moves') >= 1
    host.run('package.loaded.boat = nil')


def test_the_copy_is_kept_out_of_the_hosts_save(host):
    """The copy of a guest's teddy stayed in the host's save as a dead record."""
    host.run("""unsaved = {} package.loaded.persist = setmetatable({ keepOut = function(a) unsaved[#unsaved + 1] = a end }, { __index = package.loaded.persist })
        npc.handle({ "npcmine", "1", "o2_id50", from = 2 }) line("o2_id50", 2, 500) step(1)""")
    assert host.eval('#unsaved') == 1 and host.eval('unsaved[1]:GetAddress() == made[1]:GetAddress()')


def test_a_claim_under_another_players_slot_is_not_taken(host):
    host.run('npc.handle({ "npcmine", "1", "o3_id50", from = 2 }) line("o3_id50", 2, 500) step(1)')
    assert host.eval('#made') == 0


def test_the_host_says_no_to_a_companion_its_world_has(host):
    host.run('''mine = teddy(50, 0)
        package.loaded.props = { findByIdNow = function(id) if id == "50" then
            return { IsValid = function() return true end, GetOwner = function() return mine end } end end }
        npc.handle({ "npcmine", "1", "o2_id50", from = 2 }) line("o2_id50", 2, 500) step(1)''')
    assert host.eval('said("npcnot")[1]') == "npcnot|o2_id50"
    assert host.eval('#made') == 0
    host.run('package.loaded.props = nil')


def test_told_no_the_claimant_hides_it_like_any_own_creature(guest):
    guest.run('t = teddy(50, 100) r7 = robot(7) found = { t, r7 }')
    guest.run('npc.handle({ "npcs", "5", "id7", from = 1 }) step(2)')
    guest.run('npc.handle({ "npcnot", "1", "o2_id50", from = 3 }) step(6)')        # only the host's word counts
    assert guest.eval('t.hiddenInGame') is not True
    guest.run('npc.handle({ "npcnot", "1", "o2_id50", from = 1 }) step(6)')
    assert guest.eval('t.hiddenInGame') is True


def test_a_players_companion_goes_with_the_player(host):
    host.run('removed = {} npc.removeActor = function(a) removed[#removed + 1] = a end')
    host.run('npc.handle({ "npcmine", "1", "o2_id50", from = 2 }) line("o2_id50", 2, 500) step(1)')
    host.run('leave(2)')
    assert host.eval('#removed') == 1 and host.eval('removed[1] == made[1]') is True
    host.run('line("o2_id50", 2, 600) step(6)')
    assert host.eval('#made') == 1                                  # and no new copy from a late line


def _fields(game, key):
    return [x.split("|") for x in game.eval('said("npc")').values() if x.split("|")[1] == key]


def test_a_companions_owner_sends_how_it_walks(host):
    """User 2026-12-19: "the creature's animation is missing". Its anim
    instance reads the character's own values, which a copy's tick never
    writes (read live: the copy 0 0 0 and not on the ground, Speed 0)."""
    host.run('t = teddy(50, 100) t.LocomotionVelocity = { X = 0.1, Y = -0.1, Z = 0 } t.bOnGround = true found = { r, t }')
    host.run('step(4) for _ = 1, 3 do clock = clock + 0.1 npc.sendStreams() end')
    first = _fields(host, "id50")
    assert first and first[0][14] == "0,0,0,1"                     # standing on the ground; a few mm/s are still
    assert all(len(f) < 15 or f[14] == "" for f in _fields(host, "id7"))     # a robot has no such word
    # Standing where it is, it starts to walk: that alone is a line.
    host.run('n = #said("npc") t.LocomotionVelocity = { X = 150, Y = 0, Z = 0 } clock = clock + 0.1 npc.sendStreams()')
    assert host.eval('#said("npc") - n') >= 1 and _fields(host, "id50")[-1][14] == "150,0,0,1"
    # Its power gone, standing still: that alone is a line too.
    host.run('for _ = 1, 40 do clock = clock + 0.1 npc.sendStreams() end')        # the lines after the change have gone out
    host.run('n = #said("npc") t.bPoweredDown = true clock = clock + 0.1 npc.sendStreams()')
    assert host.eval('#said("npc") - n') >= 1 and _fields(host, "id50")[-1][14] == "150,0,0,9"


def test_a_copy_gets_its_owners_gait(host):
    host.run('npc.handle({ "npcmine", "1", "o2_id50", from = 2 }) line("o2_id50", 2, 500) step(1)')
    host.run('package.loaded.boat = { moveActor = function() end }')
    host.run('''function gait(x, text)
            npc.handle({ "npc", tostring(seq), "o2_id50", "", tostring(x), "0", "0", "0.0", "0", string.format("%.3f", clock), "100", "0", "", "", "", text, from = 2 })
            seq = seq + 1 clock = clock + 1 / 60 npc.frame()
        end
        gait(600, "150,-20,0,1")''')
    c = "made[1]"
    assert host.eval(f'{c}.LocomotionVelocity.X') == 150 and host.eval(f'{c}.LocomotionVelocity.Y') == -20
    assert host.eval(f'{c}.bOnGround') is True and host.eval(f'{c}.bPoweredDown') is False
    host.run('gait(700, "0,0,0,10")')
    assert host.eval(f'{c}.LocomotionVelocity.X') == 0
    assert host.eval(f'{c}.bOnGround') is False and host.eval(f'{c}.bSwimming') is True and host.eval(f'{c}.bPoweredDown') is True
    # Not written again frame by frame, but again after a while (a copy made anew has none of it).
    host.run(f'{c}.bSwimming = false for _ = 1, 20 do clock = clock + 1 / 60 npc.frame() end')
    assert host.eval(f'{c}.bSwimming') is False
    host.run('clock = clock + 3 npc.frame()')
    assert host.eval(f'{c}.bSwimming') is True
    host.run('package.loaded.boat = nil')
