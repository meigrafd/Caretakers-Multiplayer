"""swarms.lua: a burst egg sack (swed, audit #69). The host hooks DestroyEgg
and sends the sack; the hook stays for the rest of the game run, and a player
who hosted and then joined someone else sent swed on every burst in its game.
The guests took swed from anyone. Now only the host's game sends, and a
guest takes swed only from the host."""
from test_swarm_guest import GUEST

BURST = '''
BURST_FN = "/Game/Blueprints/AI/Characters/BP_EggSack01.BP_EggSack01_C:DestroyEgg"
burstHook = nil
RegisterHook = function(path, fn) if path == BURST_FN then burstHook = fn end end
destroyed = 0
SACK = { EggSackInfo = { bDestroyed = false } }
function SACK:IsValid() return true end
function SACK:GetFName() return { ToString = function() return "BP_EggSack01_C_3" end } end
function SACK:GetFullName() return "BP_EggSack01_C /Game/W.W:PersistentLevel.BP_EggSack01_C_3" end
function SACK:DestroyEgg() destroyed = destroyed + 1 self.EggSackInfo.bDestroyed = true end
local find = StaticFindObject
StaticFindObject = function(path)
    if path == BURST_FN then return { IsValid = function() return true end } end
    if path == "/Game/W.W:PersistentLevel.BP_EggSack01_C_3" then return SACK end
    return find(path)
end
-- The game bursts the sack: the hook fires.
function burst() burstHook({ get = function() return SACK end }, { get = function() return true end }) end
function swedLines() local n = 0 for _, l in ipairs(sent) do if l:sub(1, 5) == "swed|" then n = n + 1 end end return n end
function swed(from, full) swarms.handle({ "swed", "1", "/Game/W.W:PersistentLevel.BP_EggSack01_C_3", full or "1", from = from }) end
fulls = {}
function SACK:DestroyEgg(f) destroyed = destroyed + 1 fulls[#fulls + 1] = f self.EggSackInfo.bDestroyed = true end
'''


def _host(game):
    game.run(GUEST.replace("function() return clock end, false)", "function() return clock end, true)"))
    game.run(BURST)
    game.run('scan()')                    # the host hooks DestroyEgg
    assert game.eval('burstHook ~= nil') is True


def test_the_host_sends_a_burst_sack(game):
    _host(game)
    game.run('burst()')
    assert game.eval('swedLines()') == 1


def test_the_hook_sends_nothing_once_this_game_is_a_guest(game):
    _host(game)
    # The session ends; this game joins another host in the same run.
    game.run('swarms.reset() swarms.init({ HOST = 1, send = function(kind, ...) sent[#sent + 1] = table.concat({ kind, ... }, "|") end,'
             ' sendHost = function() end, sendTo = function() end }, function() end,'
             ' function() return { Pawn = { K2_GetActorLocation = function() return { X = 0, Y = 0, Z = 0 } end } } end,'
             ' function() return clock end, false)')
    game.run('burst()')
    assert game.eval('swedLines()') == 0


def test_a_guest_takes_swed_only_from_the_host(game):
    game.run(GUEST)
    game.run(BURST)
    game.run('swed(3)')
    assert game.eval('destroyed') == 0
    game.run('swed(1)')
    assert game.eval('destroyed') == 1
    game.run('swed(1)')                   # already burst here
    assert game.eval('destroyed') == 1


def test_the_host_takes_no_swed(game):
    _host(game)
    game.run('swed(2)')
    assert game.eval('destroyed') == 0


def test_the_sessions_host_takes_swed_from_a_player_leading_its_own_zone(game):
    # Upstream 0.2.54: the far player's burst sack stood whole in the world the
    # host saves, and came back after save and load.
    _host(game)
    game.run('package.loaded.zone = { leader = function() return 1 end, leaderOf = function(slot) return slot == 3 and 3 or 1 end }')
    game.run('NETS = { HOST = 1, me = 1, send = function() end, sendHost = function() end, sendTo = function() end }')
    game.run('swarms.init(NETS, function() end,'
             ' function() return { Pawn = { K2_GetActorLocation = function() return { X = 0, Y = 0, Z = 0 } end } } end,'
             ' function() return clock end, true)')
    game.run('swed(2)')          # in the host's own zone: its bursts are the host's
    assert game.eval('destroyed') == 0
    game.run('swed(3)')
    assert game.eval('destroyed') == 1
    game.run('NETS.me = 4 destroyed = 0 SACK.EggSackInfo.bDestroyed = false swed(3)')    # a zone leader that is not the host
    assert game.eval('destroyed') == 0
    game.run('package.loaded.zone = nil')


EGG = '''
EGG_FN = "/Game/Blueprints/AI/Characters/BP_EggSack01.BP_EggSack01_C:ReceiveAnyDamage"
eggCalls, eggFails, eggHook = 0, 0, nil
local reg = RegisterHook
RegisterHook = function(path, fn)
    if path == EGG_FN then
        eggCalls = eggCalls + 1
        if eggFails > 0 then eggFails = eggFails - 1 error("not yet") end
        eggHook = fn
        return
    end
    return reg(path, fn)
end
local find2 = StaticFindObject
StaticFindObject = function(path)
    if path == EGG_FN then return { IsValid = function() return true end } end
    return find2(path)
end
'''


def test_a_sack_hook_that_failed_is_tried_again(game):
    # Review L12: marked hooked whatever RegisterHook said, never tried again.
    game.run(GUEST)                       # the guest hooks the sacks
    game.run(BURST)
    game.run(EGG)
    game.run('eggFails = 1 scan()')
    assert game.eval('eggCalls') == 1 and game.eval('eggHook') is None
    game.run('for i = 1, 12 do scan() end')        # 6 s: past the 5 s between tries
    assert game.eval('eggCalls') == 2 and game.eval('eggHook ~= nil') is True
    game.run('for i = 1, 40 do scan() end')
    assert game.eval('eggCalls') == 2


def test_a_sack_hook_that_keeps_failing_is_given_up_after_three_tries(game):
    game.run(GUEST)                       # the guest hooks the sacks
    game.run(BURST)
    game.run(EGG)
    game.run('eggFails = 100 for i = 1, 100 do scan() end')    # 50 s
    assert game.eval('eggCalls') == 3


def test_a_full_destroy_after_the_burst_is_done_too(game):
    # User 2026-12-14: burst sacks were back after load. Burst is not gone: the
    # sack grows again until it is fully destroyed, and the full destroy that
    # came after the burst was dropped as "already destroyed".
    game.run(GUEST)
    game.run(BURST)
    game.run('swed(1, "0")')
    assert game.eval('destroyed') == 1 and game.eval('fulls[1]') is False
    game.run('swed(1, "0")')              # a second burst message: nothing
    assert game.eval('destroyed') == 1
    game.run('swed(1, "1")')              # the full destroy
    assert game.eval('destroyed') == 2 and game.eval('fulls[2]') is True
    game.run('swed(1, "1")')              # once only
    assert game.eval('destroyed') == 2
