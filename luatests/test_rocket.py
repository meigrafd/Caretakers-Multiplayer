"""rocket.lua: the Exodus rocket's hatches, door and console between players.

The rocket is a table with the fields and functions rocket.lua reads and
calls (the hatch flags, the toggles and a state component; LaunchState is the 11
it is in the game in every state);
net is a stub that keeps what was sent. Time is game.clock (os.clock).
"""

PATH = "/Game/W.W:PersistentLevel.BP_Rocket_Functional_C_UAID_1"

SETUP = '''
SENT = {}
ROCKETS = {}
CALLS = {}
function rocketAt(path)
    local r = { bIsFuelHatch_01_Open = false, bIsFuelHatch_02_Open = false, bIsFuelHatch_03_Open = false,
        bIsDoorOpen = false, bHasTop = false, LaunchState = 11, path = path, refuse = {} }
    local function call(what) CALLS[#CALLS + 1] = what end
    function r:IsValid() return true end
    function r:GetAddress() return path end
    function r:GetFullName() return "BP_Rocket_Functional_C " .. path end
    local function toggle(flag)
        return function(self)
            call(flag)
            if not self.refuse[flag] then self[flag] = not self[flag] end
        end
    end
    r.ToggleFuelHatch_01 = toggle("bIsFuelHatch_01_Open")
    r.ToggleFuelHatch_02 = toggle("bIsFuelHatch_02_Open")
    r.ToggleFuelHatch_03 = toggle("bIsFuelHatch_03_Open")
    r.ToggleDoor = toggle("bIsDoorOpen")
    function r:SetFuelHatchTime_01(t) call("time1=" .. t) end
    function r:SetFuelHatchTime_02(t) call("time2=" .. t) end
    function r:SetFuelHatchTime_03(t) call("time3=" .. t) end
    function r:SetDoorTimeline(t) call("door=" .. t) end
    function r:SetupInteractiveState() call("setup") end
    -- The game's own: the flag, the top's parts, collision and interactions.
    function r:SetRocketTopVisible(v)
        call("top=" .. tostring(v))
        if not self.refuse.bHasTop then self.bHasTop = v end
    end
    local c = { counting = false, launched = false, rem = 40, takesLaunch = true }
    function c:IsValid() return true end
    function c:IsCounting() return self.counting end
    function c:HasLaunched() return self.launched end
    function c:HasLanding() return false end
    function c:HasLanded() return false end
    function c:HasCatching() return false end
    function c:IsReadyToLaunch() return true end
    function c:GetCountdownRemaining() return self.rem end
    function c:RequestLaunchSequence() call("RequestLaunchSequence") self.counting = true end
    function c:AbortLaunchSequence() call("AbortLaunchSequence") self.counting = false end
    function c:RequestLaunched() call("RequestLaunched") if self.takesLaunch then r:DoLaunchPlayback() end end
    r.VoyageRocketState = c
    local box = { DataAssets = {} }
    function box:AddDataAsset(d) self.DataAssets[#self.DataAssets + 1] = d end
    function box:RemoveDataAsset(d) for i, x in ipairs(self.DataAssets) do if x == d then table.remove(self.DataAssets, i) end end end
    r.CommitteeDataAssetContainer = box
    -- The game's launch: the state component is marked and a reward queued.
    function r:DoLaunchPlayback()
        call("DoLaunchPlayback")
        c.counting, c.launched = false, true
        ACTIONS[string.format("RocketReward-%d-%d", 1256, 507)] = true
    end
    function r:K2_GetActorLocation() return { X = 1256.7, Y = 507.2, Z = 55 } end
    ROCKETS[path] = r
    return r
end
ACTIONS = {}
LOCATOR = {}
function LOCATOR:IsValid() return true end
function LOCATOR:HasScheduledAction(id) return ACTIONS[id] == true end
function LOCATOR:RemoveScheduledAction(id) CALLS[#CALLS + 1] = "remove " .. id ACTIONS[id] = nil end
package.loaded.native = { all = function(cls)
    local out = {}
    if cls == "VoyageRocketActor" then for _, r in pairs(ROCKETS) do out[#out + 1] = r end end
    return out
end, first = function(cls) if cls == "VoyageLocatorSubsystem" then return LOCATOR end end }
SAMPLE = "/Game/S/DA_Sample.DA_Sample"
SAMPLES = { [SAMPLE] = { IsValid = function() return true end, GetFullName = function() return "VoyageSampleDataAsset " .. SAMPLE end } }
StaticFindObject = function(path) return ROCKETS[path] or SAMPLES[path] end
NET = { HOST = 1, me = 1 }
function NET.send(...) SENT[#SENT + 1] = "*|" .. table.concat({ ... }, "|") end
function NET.sendHost(...) SENT[#SENT + 1] = "host|" .. table.concat({ ... }, "|") end
function NET.sendTo(slot, ...)
    local t = { ... }
    for i = 1, select("#", ...) do if t[i] == nil then t[i] = "" end end
    SENT[#SENT + 1] = slot .. "|" .. table.concat(t, "|")
end
rocket = require("rocket")
function sent(prefix)
    local n = 0
    for _, s in ipairs(SENT) do if s:sub(1, #prefix) == prefix then n = n + 1 end end
    return n
end
function called(what)
    local n = 0
    for _, c in ipairs(CALLS) do if c == what then n = n + 1 end end
    return n
end
'''


def _setup(game, me=1):
    game.run(SETUP)
    game.run(f"NET.me = {me} rocket.init(NET, function() end, nil, {'true' if me == 1 else 'false'})")


def _tick(game, dt=0.6):
    game.clock += dt
    game.run("rocket.tick()")


def test_a_hatch_opened_here_is_sent_once(game):
    _setup(game, me=2)
    game.run(f'r = rocketAt("{PATH}")')
    _tick(game)                                     # scan and baseline: nothing sent
    assert game.eval('#SENT') == 0
    game.run('r.bIsFuelHatch_02_Open = true')
    _tick(game)
    _tick(game)
    assert game.eval(f'sent("*|rkhatch|{PATH}|2|1")') == 1
    assert game.eval('#SENT') == 1


def test_a_received_hatch_runs_the_game_toggle_and_is_not_sent_back(game):
    _setup(game, me=2)
    game.run(f'r = rocketAt("{PATH}")')
    _tick(game)
    game.run(f'rocket.handle({{ "rkhatch", 0, "{PATH}", "1", "1", from = 3 }})')
    assert game.eval('called("bIsFuelHatch_01_Open")') == 1
    assert game.eval('r.bIsFuelHatch_01_Open') is True
    _tick(game)
    _tick(game)
    assert game.eval('sent("*|rkhatch")') == 0


def test_a_door_whose_toggle_does_not_take_is_set_after_the_quiet_time(game):
    _setup(game, me=2)
    game.run(f'r = rocketAt("{PATH}") r.refuse.bIsDoorOpen = true')
    _tick(game)
    game.run(f'rocket.handle({{ "rkhatch", 0, "{PATH}", "4", "1", from = 1 }})')
    _tick(game)
    assert game.eval('r.bIsDoorOpen') is False
    _tick(game, 3.1)
    assert game.eval('r.bIsDoorOpen') is True
    assert game.eval('called("door=100")') == 1 and game.eval('called("setup")') == 1
    _tick(game)
    assert game.eval('sent("*|rkhatch")') == 0


def test_a_hatch_for_a_rocket_not_loaded_is_set_when_it_comes(game):
    _setup(game, me=2)
    _tick(game)
    game.run(f'rocket.handle({{ "rkhatch", 0, "{PATH}", "3", "1", from = 1 }})')
    game.run(f'r = rocketAt("{PATH}")')
    _tick(game, 5.1)
    assert game.eval('r.bIsFuelHatch_03_Open') is True
    _tick(game)
    assert game.eval('sent("*|rkhatch")') == 0


def test_host_settles_two_players_crossing_on_one_hatch(game):
    _setup(game, me=1)
    game.run(f'r = rocketAt("{PATH}")')
    _tick(game)
    game.run('r.bIsFuelHatch_01_Open = true')
    _tick(game)
    assert game.eval(f'sent("*|rkhatch|{PATH}|1|1")') == 1
    # A guest closed it at the same moment: the host's open counts, for all.
    game.run(f'rocket.handle({{ "rkhatch", 0, "{PATH}", "1", "0", from = 2 }})')
    assert game.eval(f'sent("*|rkhatch|{PATH}|1|1|c")') == 1
    assert game.eval('r.bIsFuelHatch_01_Open') is True


def test_guest_takes_the_hosts_settled_word(game):
    _setup(game, me=2)
    game.run(f'r = rocketAt("{PATH}")')
    _tick(game)
    game.run('r.bIsFuelHatch_01_Open = false')
    game.run(f'rocket.handle({{ "rkhatch", 0, "{PATH}", "1", "1", "c", from = 1 }})')
    assert game.eval('r.bIsFuelHatch_01_Open') is True


def test_host_sends_its_rockets_to_a_guest_that_is_ready(game):
    _setup(game, me=1)
    game.run(f'r = rocketAt("{PATH}") r.bIsDoorOpen = true r.bIsFuelHatch_02_Open = true')
    _tick(game)
    assert game.eval('rocket.handle({ "ready", 0, from = 2 })') is False
    assert game.eval(f'sent("2|rkst|{PATH}|64|0|01010|s")') == 1


def test_guest_applies_the_snapshot_hatches(game):
    _setup(game, me=2)
    game.run(f'r = rocketAt("{PATH}")')
    _tick(game)
    game.run(f'rocket.handle({{ "rkst", 0, "{PATH}", "0", "0", "1001", "s", from = 1 }})')
    assert game.eval('r.bIsFuelHatch_01_Open') is True
    assert game.eval('r.bIsDoorOpen') is True
    assert game.eval('r.bIsFuelHatch_02_Open') is False
    _tick(game)
    assert game.eval('sent("*|rkhatch")') == 0


def test_host_announces_a_countdown(game):
    _setup(game, me=1)
    game.run(f'r = rocketAt("{PATH}")')
    _tick(game)
    game.run('r.VoyageRocketState.counting = true')
    _tick(game)
    assert game.eval(f'sent("*|rkst|{PATH}|64|1")') == 1
    _tick(game)
    assert game.eval('sent("*|rkst")') == 1


def test_guest_press_goes_to_the_host_which_makes_it(game):
    _setup(game, me=2)
    game.run(f'r = rocketAt("{PATH}")')
    _tick(game)
    game.run('r.VoyageRocketState.counting = true')
    _tick(game)
    assert game.eval(f'sent("host|rkact|{PATH}|launch")') == 1
    # The host's side of it.
    game.run(f'''
        NET.me = 1 rocket.reset() rocket.init(NET, function() end, nil, true)
        h = rocketAt("{PATH}")
        rocket.handle({{ "rkact", 0, "{PATH}", "launch", from = 2 }})
    ''')
    assert game.eval('h.VoyageRocketState.counting') is True
    assert game.eval(f'sent("2|rkst|{PATH}|64|1")') == 1


def test_guest_is_brought_back_when_the_host_refuses(game):
    _setup(game, me=2)
    game.run(f'r = rocketAt("{PATH}")')
    _tick(game)
    game.run(f'rocket.handle({{ "rkst", 0, "{PATH}", "64", "0", from = 1 }})')
    game.run('r.VoyageRocketState.counting = true')
    _tick(game)                                     # pressed here, asked the host
    _tick(game, 1.0)                                # still waiting for the answer
    assert game.eval('called("AbortLaunchSequence")') == 0
    game.run(f'rocket.handle({{ "rkst", 0, "{PATH}", "64", "0", from = 1 }})')   # host: no
    for _ in range(8):
        _tick(game)
    assert game.eval('called("AbortLaunchSequence")') == 1
    assert game.eval('r.VoyageRocketState.counting') is False
    assert game.eval('sent("host|rkact")') == 1     # the abort made here is not asked for


def test_guest_follows_a_countdown_started_at_the_host_once(game):
    _setup(game, me=2)
    game.run(f'r = rocketAt("{PATH}") r.VoyageRocketState.RequestLaunchSequence = function(self) CALLS[#CALLS + 1] = "RLS" end')
    _tick(game)
    game.run(f'rocket.handle({{ "rkst", 0, "{PATH}", "64", "1", from = 1 }})')
    for _ in range(10):
        _tick(game)
    # The game did not take it here: asked once, not again and again.
    assert game.eval('called("RLS")') == 1
    assert game.eval('sent("host|rkact")') == 0


def test_rkst_from_a_guest_is_ignored(game):
    _setup(game, me=3)
    game.run(f'r = rocketAt("{PATH}")')
    _tick(game)
    game.run(f'rocket.handle({{ "rkst", 0, "{PATH}", "8", "1", "1111", "s", from = 2 }})')
    for _ in range(6):
        _tick(game)
    assert game.eval('#CALLS') == 0


# --- report 20261218-222208: the rocket's LaunchState is 11 in every state ---

def test_host_takes_a_guests_launch_whatever_launchstate_says(game):
    _setup(game, me=1)
    game.run(f'h = rocketAt("{PATH}")')
    assert game.eval('h.LaunchState') == 11
    game.run(f'rocket.handle({{ "rkact", 0, "{PATH}", "launch", from = 2 }})')
    assert game.eval('called("RequestLaunchSequence")') == 1
    assert game.eval(f'sent("2|rkst|{PATH}|64|1")') == 1


def test_guest_follows_the_hosts_countdown_whatever_launchstate_says(game):
    _setup(game, me=2)
    game.run(f'r = rocketAt("{PATH}")')
    _tick(game)
    game.run(f'rocket.handle({{ "rkst", 0, "{PATH}", "64", "1", "-", "c", from = 1 }})')
    for _ in range(6):
        _tick(game)
    assert game.eval('called("RequestLaunchSequence")') == 1
    assert game.eval('r.VoyageRocketState.counting') is True
    assert game.eval('sent("host|rkact")') == 0     # made on the host's word: not asked for


def test_host_tells_that_its_rocket_launched(game):
    _setup(game, me=1)
    game.run(f'r = rocketAt("{PATH}")')
    _tick(game)
    game.run('r.VoyageRocketState.counting = true')
    _tick(game)
    game.run('r:DoLaunchPlayback()')
    _tick(game)
    assert game.eval(f'sent("*|rkst|{PATH}|65|0")') == 1


def _guest_at_a_counting_host(game):
    _setup(game, me=2)
    game.run(f'r = rocketAt("{PATH}")')
    _tick(game)
    game.run(f'rocket.handle({{ "rkst", 0, "{PATH}", "64", "0", "0000", "s", from = 1 }})')
    game.run(f'rocket.handle({{ "rkst", 0, "{PATH}", "64", "1", "-", "c", from = 1 }})')
    for _ in range(6):
        _tick(game)
    assert game.eval('r.VoyageRocketState.counting') is True


def test_guest_whose_countdown_ran_out_does_not_ask_the_host_to_stop(game):
    _guest_at_a_counting_host(game)
    # Its game did not launch at the end of the countdown (not ready here).
    game.run('r.VoyageRocketState.rem = 0.4')
    _tick(game, 3.1)                                # past the quiet time of the call made here
    game.run('r.VoyageRocketState.counting = false')
    _tick(game)
    _tick(game)
    assert game.eval('sent("host|rkact")') == 0


def test_guest_stopping_its_countdown_by_hand_asks_the_host(game):
    _guest_at_a_counting_host(game)
    game.run('r.VoyageRocketState.rem = 22')
    _tick(game, 3.1)
    game.run('r.VoyageRocketState.counting = false')
    _tick(game)
    assert game.eval(f'sent("host|rkact|{PATH}|abort")') == 1


def test_guest_launches_its_rocket_when_the_hosts_has_launched(game):
    _guest_at_a_counting_host(game)
    game.run('r.VoyageRocketState.counting = false r.VoyageRocketState.rem = 0')
    game.run(f'rocket.handle({{ "rkst", 0, "{PATH}", "65", "0", "-", "c", from = 1 }})')
    for _ in range(12):
        _tick(game)
    assert game.eval('called("RequestLaunched")') == 1
    assert game.eval('called("DoLaunchPlayback")') == 1
    assert game.eval('r.VoyageRocketState.launched') is True
    assert game.eval('sent("host|rkact")') == 0


def test_guest_plays_the_launch_itself_when_the_state_component_does_not(game):
    _guest_at_a_counting_host(game)
    game.run('r.VoyageRocketState.counting = false r.VoyageRocketState.takesLaunch = false')
    game.run(f'rocket.handle({{ "rkst", 0, "{PATH}", "65", "0", "-", "c", from = 1 }})')
    for _ in range(20):
        _tick(game)
    assert game.eval('called("RequestLaunched")') == 1
    assert game.eval('called("DoLaunchPlayback")') == 1     # the rocket's own playback, once
    assert game.eval('r.VoyageRocketState.launched') is True


def test_guest_lets_its_own_countdown_launch_and_is_not_stopped(game):
    _guest_at_a_counting_host(game)
    # The host's rocket is up a moment before this game's countdown ends.
    game.run(f'rocket.handle({{ "rkst", 0, "{PATH}", "65", "0", "-", "c", from = 1 }})')
    for _ in range(12):
        _tick(game)
    assert game.eval('called("AbortLaunchSequence")') == 0
    assert game.eval('called("RequestLaunched")') == 0
    game.run('r:DoLaunchPlayback()')                # the countdown here ends in the game's launch
    for _ in range(12):
        _tick(game)
    assert game.eval('called("DoLaunchPlayback")') == 1
    assert game.eval('called("RequestLaunched")') == 0


def test_guest_does_not_launch_for_a_rocket_that_flew_before_it_came(game):
    _setup(game, me=2)
    game.run(f'r = rocketAt("{PATH}")')
    _tick(game)
    game.run(f'rocket.handle({{ "rkst", 0, "{PATH}", "65", "0", "0000", "s", from = 1 }})')
    for _ in range(12):
        _tick(game)
    assert game.eval('#CALLS') == 0


def test_an_older_hosts_launchstate_is_no_word_about_the_flight(game):
    _setup(game, me=2)
    game.run(f'r = rocketAt("{PATH}")')
    _tick(game)
    game.run(f'rocket.handle({{ "rkst", 0, "{PATH}", "8", "0", from = 1 }})')
    game.run(f'rocket.handle({{ "rkst", 0, "{PATH}", "11", "0", from = 1 }})')
    for _ in range(12):
        _tick(game)
    assert game.eval('#CALLS') == 0


def test_guest_takes_its_own_reward_out_when_the_host_launched_too(game):
    _guest_at_a_counting_host(game)
    game.run('r.VoyageRocketState.counting = false')
    game.run(f'rocket.handle({{ "rkst", 0, "{PATH}", "65", "0", "-", "c", from = 1 }})')
    for _ in range(12):
        _tick(game)
    assert game.eval('called("remove RocketReward-1256-507")') == 1
    assert game.eval('next(ACTIONS)') is None


def test_guest_alone_at_the_rocket_keeps_its_reward(game):
    _setup(game, me=2)
    game.run(f'r = rocketAt("{PATH}")')
    _tick(game)
    game.run('r.VoyageRocketState.counting = true')
    _tick(game)
    game.run('r:DoLaunchPlayback()')
    for _ in range(12):
        _tick(game)
    assert game.eval('ACTIONS["RocketReward-1256-507"]') is True
    assert game.eval('called("remove RocketReward-1256-507")') == 0


def test_a_capsule_built_on_the_rocket_here_is_told_to_everyone(game):
    """Report 20261219-222626: the fabricated capsule is the rocket's own flag
    (bHasTop), set in the builder's game alone."""
    _setup(game, me=1)
    game.run(f'r = rocketAt("{PATH}")')
    _tick(game)
    game.run('r.bHasTop = true')                    # the game's OnCapsuleActorSpawned_Event
    _tick(game)
    _tick(game)
    assert game.eval(f'sent("*|rkhatch|{PATH}|5|1")') == 1
    assert game.eval('#SENT') == 1


def test_a_capsule_built_elsewhere_is_put_on_here_with_the_games_own_call(game):
    _setup(game, me=3)
    game.run(f'r = rocketAt("{PATH}")')
    _tick(game)
    game.run(f'rocket.handle({{ "rkhatch", 0, "{PATH}", "5", "1", from = 1 }})')
    assert game.eval('called("top=true")') == 1
    assert game.eval('r.bHasTop') is True
    _tick(game)
    _tick(game)
    assert game.eval('sent("*|rkhatch")') == 0      # not sent back
    # Taken off again at the other (its booster came back).
    game.run(f'rocket.handle({{ "rkhatch", 0, "{PATH}", "5", "0", from = 1 }})')
    assert game.eval('called("top=false")') == 1 and game.eval('r.bHasTop') is False


def test_a_capsule_for_a_rocket_not_loaded_is_put_on_when_it_comes(game):
    _setup(game, me=2)
    _tick(game)
    game.run(f'rocket.handle({{ "rkhatch", 0, "{PATH}", "5", "1", from = 1 }})')
    game.run(f'r = rocketAt("{PATH}")')
    _tick(game, 5.1)
    assert game.eval('r.bHasTop') is True and game.eval('called("top=true")') == 1


def test_a_capsule_the_games_call_does_not_take_is_set_by_its_flag(game):
    _setup(game, me=2)
    game.run(f'r = rocketAt("{PATH}") r.refuse.bHasTop = true')
    _tick(game)
    game.run(f'rocket.handle({{ "rkhatch", 0, "{PATH}", "5", "1", from = 1 }})')
    _tick(game)
    assert game.eval('r.bHasTop') is False
    _tick(game, 3.1)
    assert game.eval('r.bHasTop') is True
    assert game.eval('called("top=true")') == 2 and game.eval('called("setup")') == 1
    _tick(game)
    assert game.eval('sent("*|rkhatch")') == 0


def test_the_hosts_snapshot_carries_the_capsule(game):
    _setup(game, me=1)
    game.run(f'r = rocketAt("{PATH}") r.bHasTop = true')
    _tick(game)
    game.run('rocket.handle({ "ready", 0, from = 2 })')
    assert game.eval(f'sent("2|rkst|{PATH}|64|0|00001|s")') == 1


def test_a_guest_takes_the_capsule_from_the_snapshot_and_an_older_hosts_does_not_touch_it(game):
    _setup(game, me=2)
    game.run(f'r = rocketAt("{PATH}")')
    _tick(game)
    game.run(f'rocket.handle({{ "rkst", 0, "{PATH}", "64", "0", "00001", "s", from = 1 }})')
    assert game.eval('r.bHasTop') is True
    # Four flags from a host of an earlier build: the capsule stays as it is.
    game.run(f'rocket.handle({{ "rkst", 0, "{PATH}", "64", "0", "0000", "s", from = 1 }})')
    assert game.eval('r.bHasTop') is True and game.eval('called("top=false")') == 0


def test_guest_takes_its_own_reward_out_when_the_hosts_word_comes_after_its_own_launch(game):
    """Guest's log 2026-12-19, 23:41:47: "launched here and not at the host,
    this game's own reward is kept" and "launched at the host" in the same
    second. The guest got a platform of its own, 260 m from the host's."""
    _guest_at_a_counting_host(game)
    game.run('r:DoLaunchPlayback()')                # the countdown here ends first
    _tick(game)
    assert game.eval('ACTIONS["RocketReward-1256-507"]') is True
    game.run(f'rocket.handle({{ "rkst", 0, "{PATH}", "65", "0", "-", "c", from = 1 }})')
    for _ in range(4):
        _tick(game)
    assert game.eval('called("remove RocketReward-1256-507")') == 1
    assert game.eval('next(ACTIONS)') is None


# --- The reward platform: a guest never saw the host's (report 20270102-010517) ---

REWARD = '''
local function named(n) return { ToString = function() return n end } end
function crate(name)
    return { IsValid = function() return true end, GetFName = function() return named(name) end }
end
function platform(id)
    local a = { PersistentComponent = { IsValid = function() return true end, PersistentUniqueId = id }, SpawnedItems = false,
        SinkTimer = 600, RewardBoxes = {}, at = { X = 100, Y = 200, Z = 5 }, yaw = 0, wet = true, put = {}, physics = true, moves = 0 }
    a.Items = { ForEach = function(_, fn) for _, n in ipairs({ "iron", "gold" }) do
        fn({ get = function() return { IsValid = function() return true end, n = n } end }) end end }
    a.BP_BuoyancyComponent = { IsInWaterBody = function() return a.wet end }
    a.RootComponent = { SetSimulatePhysics = function(_, v) a.physics = v end }
    function a:IsValid() return not self.gone end
    function a:K2_GetActorLocation() return self.at end
    function a:K2_GetActorRotation() return { Pitch = 0, Yaw = self.yaw, Roll = 0 } end
    function a:K2_SetActorLocationAndRotation(l, r, _, _, teleport) self.at, self.yaw, self.tp, self.moves = l, r.Yaw, teleport, self.moves + 1 end
    function a:GetClass() return { GetFName = function() return named("BP_Rocket_Reward_Base_C") end } end
    function a:SpawnBoxes() self.RewardBoxes = { crate("c1"), crate("c2") } end
    function a:SpawnItemType(i) self.put[#self.put + 1] = i.n end
    return a
end
local all = package.loaded.native.all
package.loaded.native.all = function(cls, ...)
    if cls == "BP_Rocket_Reward_Base_C" then return { P } end
    return all(cls, ...)
end
TAKEN, SAVED, DOLL = {}, false, { X = 1e6, Y = 0, Z = 0 }
package.loaded.placed = { fromSave = function() return SAVED end, take = function(a) TAKEN[#TAKEN + 1] = a return true end }
package.loaded.peers = { each = function(fn) fn(2, { K2_GetActorLocation = function() return DOLL end }) end }
package.loaded.props = { wire = function(id) return "w" .. id end,
    findById = function(id) return id == "w7" and P and { IsValid = function() return true end, GetOwner = function() return P end } or nil end }
function pos(...)
    local m = { "rkpos", 0, "w7", ... }
    m.from = 1
    rocket.handle(m)
end
'''


def test_the_host_gives_its_reward_platform_and_its_crates_to_the_others_once(game):
    _setup(game)
    game.run(REWARD + "P = platform(7)")
    _tick(game)
    assert game.eval("#TAKEN == 1 and TAKEN[1] == P")
    assert game.eval('SENT[#SENT]') == "*|rkpos|w7|100.0|200.0|5.0|0.00|0.00|0.00"
    game.run("P.SpawnedItems = true P:SpawnBoxes()")        # the host stood at it: its own game's doing
    for _ in range(20):
        _tick(game)
    assert game.eval("#TAKEN == 3 and TAKEN[2] == P.RewardBoxes[1] and TAKEN[3] == P.RewardBoxes[2]")
    assert game.eval("#P.put") == 0


def test_a_platform_of_the_save_is_only_told_where_it_is(game):
    _setup(game)
    game.run(REWARD + "SAVED = true P = platform(7)")
    _tick(game)
    assert game.eval("#TAKEN") == 0 and game.eval('sent("*|rkpos|w7")') == 1


def test_a_guest_at_the_platform_gets_its_crates_without_the_host(game):
    _setup(game)
    game.run(REWARD + "P = platform(7) P.wet = false DOLL = { X = 1500, Y = 200, Z = 0 }")
    _tick(game)
    assert game.eval("P.SpawnedItems") is False             # still coming down
    game.run("P.wet = true")
    _tick(game, 5.1)
    assert game.eval("P.SpawnedItems") is True and game.eval("#P.put") == 0
    for _ in range(12):
        _tick(game, 5.1)
    assert game.eval("table.concat(P.put, ',')") == "iron,gold"
    assert game.eval("#TAKEN") == 3


def test_an_unmoved_platform_is_told_now_and_then_a_moved_one_at_once(game):
    _setup(game)
    game.run(REWARD + "SAVED = true P = platform(7)")
    _tick(game)
    _tick(game)
    assert game.eval('sent("*|rkpos")') == 1
    game.run("P.at = { X = 130, Y = 200, Z = 5 }")
    _tick(game)
    assert game.eval('sent("*|rkpos")') == 2
    _tick(game, 5.1)
    assert game.eval('sent("*|rkpos")') == 3


def test_a_guests_platform_follows_the_hosts(game):
    _setup(game, me=2)
    game.run(REWARD + 'P = platform(7) pos("100", "200", "5", "0", "170", "0")')
    # No crates and no sinking of its own, and no physics that drifts.
    assert game.eval("P.SpawnedItems and P.SinkTimer > 1e8 and not P.physics")
    game.run('rocket.frame() pos("200", "200", "5", "0", "-170", "0")')
    game.clock += 0.25
    game.run("rocket.frame()")
    assert abs(game.eval("P.at.X") - 150) < 0.01 and abs(game.eval("P.yaw") - 180) < 0.01      # the short way round
    assert game.eval("P.tp") is False                       # who stands on it is carried
    game.clock += 1
    game.run("rocket.frame() n = P.moves rocket.frame() rocket.frame()")
    assert game.eval("P.at.X") == 200 and game.eval("P.moves == n")
    game.run('P.gone = true P = nil pos("1", "2", "3", "0", "0", "0") rocket.frame()')


def test_only_the_host_says_where_the_platform_is(game):
    _setup(game, me=2)
    game.run(REWARD + 'P = platform(7) rocket.handle({ "rkpos", 0, "w7", "1", "2", "3", "0", "0", "0", from = 3 })')
    assert game.eval("P.physics") is True


def test_a_reward_queued_before_the_guest_came_is_taken_out(game):
    """Test rig 2027-01-02: joined between the launch and the delivery, each guest had a
    second capsule of its own, with crates of its own."""
    for me, left in ((2, None), (1, True)):
        _setup(game, me=me)
        game.run(f'r = rocketAt("{PATH}") ACTIONS["RocketReward-1256-507"] = true')
        _tick(game)
        assert game.eval('ACTIONS["RocketReward-1256-507"]') is left
        game.run('rocket.reset()')


def test_a_sample_put_in_here_is_told_and_one_from_another_player_is_put_in(game):
    _setup(game, me=2)
    game.run(f'r = rocketAt("{PATH}") box = r.CommitteeDataAssetContainer')
    _tick(game)
    game.run('box:AddDataAsset(SAMPLES[SAMPLE])')
    _tick(game)
    assert game.eval(f'sent("*|rksample|{PATH}|" .. SAMPLE .. "|1")') == 1
    game.run(f'SENT = {{}} rocket.handle({{ "rksample", 0, "{PATH}", SAMPLE, "0", from = 1 }})')
    _tick(game)
    _tick(game)
    assert game.eval('#box.DataAssets') == 0 and game.eval('sent("*|rksample")') == 0


def test_the_launch_taking_the_samples_is_not_told(game):
    _setup(game)
    game.run(f'r = rocketAt("{PATH}") box = r.CommitteeDataAssetContainer box:AddDataAsset(SAMPLES[SAMPLE])')
    _tick(game)
    game.run('rocket.handle({ "ready", 0, from = 3 })')
    assert game.eval(f'sent("3|rksample|{PATH}|" .. SAMPLE .. "|1")') == 1
    game.run('r:DoLaunchPlayback() box.DataAssets = {}')
    _tick(game)
    game.run('r.VoyageRocketState.launched = false')
    _tick(game)
    _tick(game)
    assert game.eval('sent("*|rksample")') == 0
