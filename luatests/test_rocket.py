"""rocket.lua: the Exodus rocket's hatches, door and console between players.

The rocket is a table with the fields and functions rocket.lua reads and
calls (the hatch flags, the toggles, LaunchState and a state component);
net is a stub that keeps what was sent. Time is game.clock (os.clock).
"""

PATH = "/Game/W.W:PersistentLevel.BP_Rocket_Functional_C_UAID_1"

SETUP = '''
SENT = {}
ROCKETS = {}
CALLS = {}
function rocketAt(path)
    local r = { bIsFuelHatch_01_Open = false, bIsFuelHatch_02_Open = false, bIsFuelHatch_03_Open = false,
        bIsDoorOpen = false, LaunchState = 0, path = path, refuse = {} }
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
    local c = { counting = false }
    function c:IsValid() return true end
    function c:IsCounting() return self.counting end
    function c:RequestLaunchSequence() call("RequestLaunchSequence") self.counting = true end
    function c:AbortLaunchSequence() call("AbortLaunchSequence") self.counting = false end
    function c:MarkStarted() call("MarkStarted") r.LaunchState = 1 end
    function c:ResetState() call("ResetState") r.LaunchState = 0 end
    r.VoyageRocketState = c
    ROCKETS[path] = r
    return r
end
package.loaded.native = { all = function(cls)
    local out = {}
    if cls == "VoyageRocketActor" then for _, r in pairs(ROCKETS) do out[#out + 1] = r end end
    return out
end }
StaticFindObject = function(path) return ROCKETS[path] end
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
    game.run(f'r = rocketAt("{PATH}") r.bIsDoorOpen = true r.bIsFuelHatch_02_Open = true r.LaunchState = 3')
    _tick(game)
    assert game.eval('rocket.handle({ "ready", 0, from = 2 })') is False
    assert game.eval(f'sent("2|rkst|{PATH}|3|0|0101|s")') == 1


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
    game.run('r.VoyageRocketState.counting = true r.LaunchState = 8')
    _tick(game)
    assert game.eval(f'sent("*|rkst|{PATH}|8|1")') == 1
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
    assert game.eval(f'sent("2|rkst|{PATH}|0|1")') == 1


def test_guest_is_brought_back_when_the_host_refuses(game):
    _setup(game, me=2)
    game.run(f'r = rocketAt("{PATH}")')
    _tick(game)
    game.run(f'rocket.handle({{ "rkst", 0, "{PATH}", "0", "0", from = 1 }})')
    game.run('r.VoyageRocketState.counting = true')
    _tick(game)                                     # pressed here, asked the host
    _tick(game, 1.0)                                # still waiting for the answer
    assert game.eval('called("AbortLaunchSequence")') == 0
    game.run(f'rocket.handle({{ "rkst", 0, "{PATH}", "0", "0", from = 1 }})')   # host: no
    for _ in range(8):
        _tick(game)
    assert game.eval('called("AbortLaunchSequence")') == 1
    assert game.eval('r.VoyageRocketState.counting') is False
    assert game.eval('sent("host|rkact")') == 1     # the abort made here is not asked for


def test_guest_follows_a_countdown_started_at_the_host_once(game):
    _setup(game, me=2)
    game.run(f'r = rocketAt("{PATH}") r.VoyageRocketState.RequestLaunchSequence = function(self) CALLS[#CALLS + 1] = "RLS" end')
    _tick(game)
    game.run(f'rocket.handle({{ "rkst", 0, "{PATH}", "8", "1", from = 1 }})')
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
