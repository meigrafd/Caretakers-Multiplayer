"""uplink.lua: an uplink tower one player charged or activated is told to the
others and noted per world (kept over restarts) for where it is not loaded.
Setting the others' tower is prepared and off until tried in a running game."""

SETUP = r'''
sent, logs, hooked, STORE, TOWERS, DLL, ROLE = {}, {}, {}, {}, {}, true, "host"
package.loaded.native = { hooks = function() return DLL end,
    onCall = function(path, fn) local n = path:match(":(.+)$") hooked[n] = fn return true end }
StaticFindObject = function(path) return { IsValid = function() return true end, GetAddress = function() return 1 end } end
FindAllOf = function(cls) assert(cls == "BP_Uplink_Tower_V2_C") return TOWERS end
function tower(name, inst)
    local t = { calls = {}, UplinkCharged = false, UplinkActivated = false, bIsCharging = false }
    function t:IsValid() return true end
    function t:GetFullName() return "BP_Uplink_Tower_V2_C /Game/Maps/W.W:PersistentLevel.Isle_LevelInstance_" .. (inst or 1) .. "." .. name end
    function t:OnUplinkCharged() self.UplinkCharged = true self.calls[#self.calls + 1] = "charged" end
    function t:OnPersistentActorPostLoad(v) self.calls[#self.calls + 1] = "postload" .. v end
    TOWERS[#TOWERS + 1] = t
    return t
end
UP = require("uplink")
UP.init({ send = function(...) sent[#sent + 1] = table.concat({ ... }, "|") end },
    { getIn = function(k, s) return STORE[k] and STORE[k][s] end, setIn = function(k, s, v) STORE[k] = STORE[k] or {} STORE[k][s] = v end },
    { role = function() return ROLE end, worldId = function() return "w1" end, guestKey = function() return "h_w1" end },
    function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end)
UP.tick(1)
ID = "/Game/Maps/W.W:PersistentLevel.Isle_LevelInstance_#.T1"
function msg(from, id, state) local m = { "uplink", "1", id, tostring(state) } m.from = from return UP.handle(m) end
'''


def test_charged_and_activated_are_sent_once_each(game):
    game.run(SETUP)
    game.run('t = tower("T1") hooked.OnActivationSwitchToggleState(t)')      # switch thrown, not charged: nothing
    assert game.eval('#sent') == 0
    game.run('t.UplinkCharged = true hooked.OnUplinkCharged(t) hooked.OnUplinkCharged(t)')
    game.run('t.UplinkActivated = true hooked.OnActivationSwitchToggleState(t) hooked.OnActivationSwitchToggleState(t)')
    assert list(game.eval('sent').values()) == ["uplink|%s|2" % game.eval('ID'), "uplink|%s|3" % game.eval('ID')]
    assert game.eval('STORE.uplinks.w1[ID]') == 3


def test_the_same_tower_has_the_same_name_in_every_game(game):
    game.run(SETUP)
    game.run('t = tower("T1", 7) t.UplinkCharged = true hooked.OnUplinkCharged(t)')
    assert game.eval('sent[1]') == "uplink|%s|2" % game.eval('ID')


def test_what_another_player_says_is_noted_and_not_set_while_apply_is_off(game):
    game.run(SETUP)
    game.run('t = tower("T1")')
    assert game.eval('msg(2, ID, 3)') is True
    assert game.eval('#t.calls') == 0 and game.eval('t.UplinkActivated') is False
    assert game.eval('STORE.uplinks.w1[ID]') == 3
    assert any("holds 0 here, not set" in l for l in game.eval('logs').values())
    game.run('t.UplinkCharged = true hooked.OnUplinkCharged(t)')              # known to all already: not sent
    assert game.eval('#sent') == 0


def test_with_apply_on_the_tower_is_set_the_games_own_way_and_not_sent_back(game):
    game.run(SETUP)
    game.run('UP.CFG.APPLY = true t = tower("T1") msg(2, ID, 2)')
    assert list(game.eval('t.calls').values()) == ["charged"]
    game.run('msg(2, ID, 3)')
    assert list(game.eval('t.calls').values()) == ["charged", "postload0"] and game.eval('t.UplinkActivated') is True
    game.run('msg(3, ID, 2) hooked.OnUplinkCharged(t) hooked.OnActivationSwitchToggleState(t)')   # never back, never again
    assert game.eval('#t.calls') == 2 and game.eval('#sent') == 0
    game.run('UP.CFG.APPLY = false')


def test_a_tower_not_loaded_is_set_when_it_loads(game):
    game.run(SETUP)
    game.run('UP.CFG.APPLY = true msg(2, ID, 3)')
    assert any("not loaded here, noted" in l for l in game.eval('logs').values())
    game.run('UP.reset() UP.tick(20)')                                        # also after a restart
    game.run('t = tower("T1") hooked.ReceiveBeginPlay(t)')
    assert game.eval('t.UplinkActivated') is True and game.eval('#sent') == 0
    game.run('UP.CFG.APPLY = false')


def test_a_guest_keeps_its_own_notes_and_bad_lines_change_nothing(game):
    game.run(SETUP)
    game.run('ROLE = "guest" msg(1, ID, 2) msg(1, ID, 9) msg(1, nil, 3)')
    game.run('msg(1, ID, 3) msg(1, ID, 2)')                                   # a late 'charged' never takes 'activated' back
    assert game.eval('STORE.uplinks.h_w1[ID]') == 3
    game.run('STORE.uplinks.h_w1[ID] = 2')
    assert game.eval('STORE.uplinks.h_w1[ID]') == 2 and game.eval('STORE.uplinks.w1') is None
    assert game.eval('UP.handle({ "scan", "1", "x" })') is False
