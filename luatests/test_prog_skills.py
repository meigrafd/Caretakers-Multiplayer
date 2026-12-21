"""prog.lua: skills and enhancers shared or each player's own (host setting "skills")."""

FAKE = r"""
local function name(s) return { ToString = function() return s end } end
local function asset(cls, path)
    local short = path:match("%.([^%.]+)$")
    return {
        path = path,
        IsValid = function() return true end,
        GetFullName = function() return cls .. " " .. path end,
        GetFName = function() return name(short) end,
    }
end
ASSETS = {
    VoyageSkill = { asset("VoyageSkill", "/Game/S/A.A"), asset("VoyageSkill", "/Game/S/B.B"), asset("VoyageSkill", "/Game/S/C.C") },
    VoyageEnhancer = { asset("VoyageEnhancer", "/Game/E/X.X") },
    Item = { asset("Item", "/Game/I/GunA.GunA"), asset("Item", "/Game/I/GunC.GunC"), asset("Item", "/Game/I/Scanned.Scanned") },
}
-- Skill A gives GunA, skill C gives GunC; Scanned comes from no skill.
local function items(list)
    return { ForEach = function(_, fn) for i, it in ipairs(list) do fn(i, { get = function() return it end }) end end }
end
ASSETS.VoyageSkill[1].Items = items({ ASSETS.Item[1] })
ASSETS.VoyageSkill[2].Items = items({})
ASSETS.VoyageSkill[3].Items = items({ ASSETS.Item[2] })
VAULT = { n = {} }
function VAULT:IsValid() return true end
function VAULT:GetAllItems()
    local out = {}
    for p, k in pairs(self.n) do if k > 0 then out[#out + 1] = BY_PATH[p] end end
    return out
end
function VAULT:GetNumItems(it) return self.n[it.path] or 0 end
function VAULT:RemoveItem(it, k) self.n[it.path] = (self.n[it.path] or 0) - k return k end
function VAULT:AddItems(map) for it, k in pairs(map) do self.n[it.path] = (self.n[it.path] or 0) + k end return 1 end
function VAULT:GetTotalNumItems() local t = 0 for _, k in pairs(self.n) do t = t + k end return t end
function VAULT:GetNumOccupiedSlots() local t = 0 for _, k in pairs(self.n) do if k > 0 then t = t + 1 end end return t end
BY_PATH = {}
for _, list in pairs(ASSETS) do for _, a in ipairs(list) do BY_PATH[a.path] = a end end
function FindObjects(_, cls) return ASSETS[cls] or {} end
function StaticFindObject(p)
    if p:find("VoyageGameplayBlueprintFunctionLibrary", 1, true) then
        return { GetTotalExpRequired = function(_, a, b) return b * 1000 end }
    end
    return BY_PATH[p]
end

function newPS(skills, enh, level, cap)
    local ps = { held = {}, enh = {} }
    for _, p in ipairs(skills) do ps.held[p] = true end
    for p, n in pairs(enh) do ps.enh[p] = n end
    local data = { Level = level, exp = 0, LevelCapExp = cap }
    ps.PlayerGameProgress = {
        PlayerData = data,
        Skills = { Empty = function() ps.held = {} end },
        Enhancers = {
            Empty = function() ps.enh = {} end,
            ForEach = function(_, fn)
                for p, n in pairs(ps.enh) do
                    local short = p:match("%.([^%.]+)$")
                    fn({ get = function() return { PrimaryAssetName = name(short) } end },
                       { get = function() return { Points = n } end })
                end
            end,
        },
    }
    function ps:IsValid() return true end
    function ps:HasSkill(s) return self.held[s.path] == true end
    function ps:AddSkill(s) self.held[s.path] = true return true end
    function ps:AddEnhancer(e, n) self.enh[e.path] = (self.enh[e.path] or 0) + n return true end
    function ps:GetPlayerProgressPersistentData() return data end
    function ps:GainExp(arg)
        data.exp = data.exp + arg.Amount
        while data.exp >= 1000 do data.exp = data.exp - 1000 data.Level = data.Level + 1 end
        return true
    end
    return ps
end

PS = nil
PC = { GetAddress = function() return 1 end, GetInventoryComponent = function(_, t) if t == 2 then return VAULT end end }
PC.PlayerState = setmetatable({}, { __index = function(_, k) return PS[k] end })
function localPC() PC.PlayerState = PS return PC end
CLOCK = 0
function nowFn() return CLOCK end
SENT = {}
NET = {
    send = function(...) SENT[#SENT + 1] = { ... } end,
    sendTo = function() end,
    isHost = function() return false end,
}
MODE = { skills = true }
package.loaded.hostset = { get = function(k) return MODE[k] end }
GEN = 3
LOBBY = { role = function() return "guest" end, guestKey = function() return "host_World1" end,
    worldGen = function() return GEN end }
LOGS = {}
function logFn(fmt, ...) LOGS[#LOGS + 1] = string.format(fmt, ...) end
"""


def _prog(game):
    game.run(FAKE)
    game.run('prog = require("prog") prog.init(NET, logFn, localPC, nowFn, LOBBY, "main")')
    return game


def _poll(game, seconds=3):
    game.run("CLOCK = CLOCK + %d prog.tick()" % seconds)


def _held(game):
    return sorted(game.eval('(function() local t = {} for p in pairs(PS.held) do t[#t + 1] = p end table.sort(t) return table.concat(t, ",") end)()').split(",")) if game.eval("next(PS.held) ~= nil") else []


def _own(game):
    """What this guest keeps for the host world host_World1 (state.json)."""
    return game.state().get("guestProgression", {}).get("host_World1")


def test_separate_guest_replaces_the_hosts_skills_with_its_own_and_keeps_them(game):
    _prog(game)
    game.run('MODE.skills = false PS = newPS({ "/Game/S/A.A", "/Game/S/B.B" }, { ["/Game/E/X.X"] = 3 }, 5, 40)')
    _poll(game)
    assert _held(game) == ["/Game/S/A.A", "/Game/S/B.B"]      # not yet: the world settles first
    _poll(game, 6)
    # No file yet: the guest starts with none of the host's skills, all its points free.
    assert _held(game) == [] and game.eval("next(PS.enh) == nil") and game.eval("PS.PlayerGameProgress.PlayerData.LevelCapExp") == 0
    assert any("none yet" in l for l in game.eval("LOGS").values())
    game.run('PS:AddSkill(BY_PATH["/Game/S/C.C"])')
    _poll(game)
    assert "/Game/S/C.C" in _own(game)["skills"]
    # The next session: the world comes with the host's skills again.
    game.run('prog.reset() PS = newPS({ "/Game/S/A.A" }, {}, 5, 40)')
    _poll(game)
    _poll(game, 6)
    assert _held(game) == ["/Game/S/C.C"]


def test_separate_takes_the_exp_but_not_the_skills_of_others(game):
    _prog(game)
    game.run('MODE.skills = false PS = newPS({}, {}, 2, 0)')
    game.run('prog.handle({ "prog", "5", "4", "300", "90", "/Game/S/A.A", "/Game/E/X.X=2", "3", from = 1 })')
    _poll(game)
    assert game.eval("PS.PlayerGameProgress.PlayerData.Level") == 4
    assert _held(game) == [] and game.eval("next(PS.enh) == nil")
    assert game.eval("PS.PlayerGameProgress.PlayerData.LevelCapExp") == 0


def test_shared_takes_everything_as_before(game):
    _prog(game)
    game.run('PS = newPS({}, {}, 2, 0)')
    game.run('prog.handle({ "prog", "5", "4", "300", "90", "/Game/S/A.A", "/Game/E/X.X=2", "3", from = 1 })')
    _poll(game)
    assert _held(game) == ["/Game/S/A.A"]
    assert game.eval('PS.enh["/Game/E/X.X"]') == 2
    assert game.eval("PS.PlayerGameProgress.PlayerData.LevelCapExp") == 90
    _poll(game, 10)
    assert _own(game) is None                                 # shared: nothing of its own


def test_separate_vault_is_own(game):
    _prog(game)
    # The host's world: skill A held by the host, its gun in the vault, a scanned item too.
    game.run('MODE.skills = false PS = newPS({ "/Game/S/A.A" }, {}, 5, 0) VAULT.n = { ["/Game/I/GunA.GunA"] = 1, ["/Game/I/Scanned.Scanned"] = 1 }')
    _poll(game)
    _poll(game, 6)
    # The guest holds no skill: the host's gun is out, the scanned item stays.
    assert game.eval('VAULT.n["/Game/I/GunA.GunA"]') == 0 and game.eval('VAULT.n["/Game/I/Scanned.Scanned"]') == 1
    # Another player's unlock is not taken.
    game.run('prog.handle({ "vault", "1", "/Game/I/GunC.GunC", from = 1 })')
    assert game.eval('VAULT.n["/Game/I/GunC.GunC"]') is None
    # Its own unlock is kept in its file and comes back next session.
    game.run('PS:AddSkill(BY_PATH["/Game/S/C.C"]) VAULT.n["/Game/I/GunC.GunC"] = 1')
    _poll(game)
    own = _own(game)
    assert "/Game/I/GunC.GunC" in own["vault"] and "/Game/I/GunA.GunA" not in own["vault"]
    game.run('prog.reset() PS = newPS({ "/Game/S/A.A" }, {}, 5, 0) VAULT.n = { ["/Game/I/GunA.GunA"] = 1 }')
    _poll(game)
    _poll(game, 6)
    assert game.eval('VAULT.n["/Game/I/GunC.GunC"]') == 1 and game.eval('VAULT.n["/Game/I/GunA.GunA"]') == 0


def test_separate_host_takes_out_what_others_unlocked_and_sends_only_scans(game):
    # User 2026-12-18: a scan costs no points; a mission asking to scan parts
    # waited for every player to scan them again. Skill items stay one's own.
    _prog(game)
    game.run('LOBBY.role = function() return "host" end')
    game.run('MODE.skills = false PS = newPS({ "/Game/S/A.A" }, {}, 5, 0) VAULT.n = { ["/Game/I/GunA.GunA"] = 1, ["/Game/I/GunC.GunC"] = 1 }')
    _poll(game)
    assert game.eval('VAULT.n["/Game/I/GunC.GunC"]') == 0 and game.eval('VAULT.n["/Game/I/GunA.GunA"]') == 1
    game.run('VAULT.n["/Game/I/Scanned.Scanned"] = 1 VAULT.n["/Game/I/GunC.GunC"] = 1')
    _poll(game)
    vault = [game.eval('SENT[%d][2]' % i) for i in range(1, game.eval('#SENT') + 1) if game.eval('SENT[%d][1]' % i) == "vault"]
    assert vault == ["/Game/I/Scanned.Scanned"]


def test_separate_a_scan_of_another_comes_in_and_their_skill_items_do_not(game):
    _prog(game)
    game.run('LOBBY.role = function() return "host" end')
    game.run('MODE.skills = false PS = newPS({ "/Game/S/A.A" }, {}, 5, 0) VAULT.n = { ["/Game/I/GunA.GunA"] = 1 }')
    _poll(game)
    game.run('prog.handle({ "vault", "2", "/Game/I/GunC.GunC;/Game/I/Scanned.Scanned", from = 2 })')
    assert game.eval('VAULT.n["/Game/I/Scanned.Scanned"]') == 1
    assert (game.eval('VAULT.n["/Game/I/GunC.GunC"]') or 0) == 0


# Audit #37: a snapshot is bound to the world it was taken in. lobby counts the
# host's worlds (worldGen, up by one each time the host leaves the map), the
# guest takes the number over with the world file, and every "prog" carries it
# as msg[8]: a line from another world is dropped by whoever gets it.

def _line(gen, level="5"):
    return 'prog.handle({ "prog", "9", "%s", "0", "90", "/Game/S/A.A", "/Game/E/X.X=2", %s, from = 2 })' % (
        level, "nil" if gen is None else '"%s"' % gen)


def test_guest_drops_a_snapshot_of_another_world(game):
    _prog(game)
    game.run('PS = newPS({}, {}, 2, 0)')
    game.run(_line(2))
    _poll(game)
    assert game.eval("PS.PlayerGameProgress.PlayerData.Level") == 2
    assert _held(game) == []
    game.run(_line(None))                                     # no number: not this world's either
    _poll(game)
    assert game.eval("PS.PlayerGameProgress.PlayerData.Level") == 2
    game.run(_line(3))
    _poll(game)
    assert game.eval("PS.PlayerGameProgress.PlayerData.Level") == 5
    assert _held(game) == ["/Game/S/A.A"]


def test_host_drops_a_snapshot_of_the_world_it_left(game):
    _prog(game)
    game.run('NET.isHost = function() return true end LOBBY.role = function() return "host" end')
    game.run('PS = newPS({}, {}, 2, 0)')
    game.run('GEN = 4')                                       # the host has left world 3
    game.run(_line(3))
    _poll(game)
    assert game.eval("PS.PlayerGameProgress.PlayerData.Level") == 2
    game.run(_line(4))
    _poll(game)
    assert game.eval("PS.PlayerGameProgress.PlayerData.Level") == 5


def test_sent_snapshot_carries_the_world_number(game):
    _prog(game)
    game.run('PS = newPS({}, {}, 2, 0) GEN = 7')
    _poll(game)
    sent = [game.eval("SENT[%d]" % i) for i in range(1, game.eval("#SENT") + 1)]
    progs = [s for s in sent if s[1] == "prog"]
    assert progs and all(s[7] == "7" for s in progs)


def test_lobby_without_a_world_number_counts_as_zero(game):
    _prog(game)
    game.run('LOBBY.worldGen = nil PS = newPS({}, {}, 2, 0)')
    game.run(_line(0))
    _poll(game)
    assert game.eval("PS.PlayerGameProgress.PlayerData.Level") == 5
    sent = [game.eval("SENT[%d]" % i) for i in range(1, game.eval("#SENT") + 1)]
    assert [s[7] for s in sent if s[1] == "prog"][-1] == "0"


def test_the_kept_values_are_named_in_english_and_an_old_file_moves_over(game):
    (game.io / "progression_host_World1.txt").write_text(
        "cap=40\nskill=/Game/S/C.C\nenh=/Game/E/X.X=3\nvault=/Game/I/GunC.GunC\n", encoding="utf-8")
    _prog(game)
    game.run('MODE.skills = false PS = newPS({ "/Game/S/A.A" }, {}, 5, 0)')
    _poll(game)
    _poll(game, 6)
    assert _held(game) == ["/Game/S/C.C"] and game.eval('PS.enh["/Game/E/X.X"]') == 3
    assert not (game.io / "progression_host_World1.txt").exists()
    own = _own(game)
    assert own["levelCapExp"] == 40 and own["skills"] == ["/Game/S/C.C"]
    assert own["enhancers"] == [{"item": "/Game/E/X.X", "points": 3}]


def test_separate_guest_keeps_the_start_skills_and_their_items(game):
    """Players' report 2026-12-10: a guest in separate mode started with no
    skill at all, and its vault lost the start items (dismantle tool, head
    light, repair tool...). A skill whose items are all start items stays."""
    _prog(game)
    game.run('prog.START_ITEMS = { ["/Game/I/GunA.GunA"] = true }')
    game.run('MODE.skills = false PS = newPS({ "/Game/S/A.A", "/Game/S/C.C" }, {}, 5, 0) '
             'VAULT.n = { ["/Game/I/GunA.GunA"] = 1, ["/Game/I/GunC.GunC"] = 1 }')
    _poll(game)
    _poll(game, 6)
    # A (start item only) stays; C, the host's own unlock, goes with its gun.
    assert _held(game) == ["/Game/S/A.A"]
    assert game.eval('VAULT.n["/Game/I/GunA.GunA"]') == 1 and game.eval('VAULT.n["/Game/I/GunC.GunC"]') == 0
    # A start item stays in the vault even without its skill.
    game.run('prog.reset() PS = newPS({}, {}, 5, 0) VAULT.n = { ["/Game/I/GunA.GunA"] = 1 }')
    _poll(game)
    _poll(game, 6)
    assert game.eval('VAULT.n["/Game/I/GunA.GunA"]') == 1


# A skill given back at a join is not unlocked again: the game's AddSkill
# begins the skill's quest, shows a note for each tool of the skill and one for
# what the vault lacked, whatever its flag says (2026-12-15).
GAME_ADD = """
QUEST = { IsValid = function() return true end }
NOQUEST = { IsValid = function() return false end }
for _, s in ipairs(ASSETS.VoyageSkill) do s.Unlock = { QuestOnUnlock = NOQUEST } end
ASSETS.VoyageSkill[3].Unlock.QuestOnUnlock = QUEST
NOTES, BEGUN, NOTIFIED = {}, 0, 0
function VAULT:AddItems(map, _, notify)
    for it, k in pairs(map) do self.n[it.path] = (self.n[it.path] or 0) + k end
    if notify then NOTIFIED = NOTIFIED + 1 end
    return 1
end
function likeTheGame(ps)
    ps.SkillToolUnlockMessageListIndex, ps.SkillVaultUnlockMessageListIndex = 1, 2
    ps.PaintSetVaultUnlockMessageListIndex, ps.ScanVaultUnlockMessageListIndex, ps.DiscoveryMessageListIndex = 2, 2, 0
    function ps:AddSkill(s)
        if FAIL == s.path then error("threw") end
        self.held[s.path] = true
        local new = 0
        s.Items:ForEach(function(_, e)
            local it = e:get()
            if VAULT:GetNumItems(it) == 0 then VAULT.n[it.path] = 1 new = new + 1 end
            if self.SkillToolUnlockMessageListIndex >= 0 then NOTES[#NOTES + 1] = "tool " .. it.path end
        end)
        if new > 0 and self.SkillVaultUnlockMessageListIndex >= 0 then NOTES[#NOTES + 1] = "vault" end
        local q = s.Unlock.QuestOnUnlock
        if q and q:IsValid() then BEGUN = BEGUN + 1 end
        return true
    end
    -- The state's fields are written through the controller's wrapper.
    setmetatable(PC, nil)
    return ps
end
function localPC() PC.PlayerState = PS return PC end
"""


def _guest_file(game):
    (game.io / "progression_host_World1.txt").write_text(
        "cap=40\nskill=/Game/S/A.A\nskill=/Game/S/C.C\nvault=/Game/I/GunA.GunA\n"
        "vault=/Game/I/GunC.GunC\nvault=/Game/I/Scanned.Scanned\n", encoding="utf-8")


def _quiet(game):
    assert game.eval("#NOTES") == 0 and game.eval("BEGUN") == 0 and game.eval("NOTIFIED") == 0
    # All as it was for what is learned in play.
    assert game.eval("PS.SkillToolUnlockMessageListIndex") == 1 and game.eval("PS.SkillVaultUnlockMessageListIndex") == 2
    assert game.eval("PS.DiscoveryMessageListIndex") == 0
    assert game.eval("ASSETS.VoyageSkill[3].Unlock.QuestOnUnlock == QUEST")


def test_own_skills_come_back_without_notes_and_quests(game):
    _guest_file(game)
    _prog(game)
    game.run(GAME_ADD)
    # The host holds A; C and the scanned item are this guest's own.
    game.run('MODE.skills = false PS = likeTheGame(newPS({ "/Game/S/A.A" }, {}, 5, 0)) VAULT.n = { ["/Game/I/GunA.GunA"] = 1 }')
    _poll(game)
    _poll(game, 6)
    assert _held(game) == ["/Game/S/A.A", "/Game/S/C.C"]
    assert game.eval('VAULT.n["/Game/I/GunC.GunC"]') == 1 and game.eval('VAULT.n["/Game/I/Scanned.Scanned"]') == 1
    _quiet(game)
    # Learned in play: the note and the quest as always.
    game.run('PS.held = {} PS:AddSkill(BY_PATH["/Game/S/C.C"], true)')
    assert game.eval("#NOTES") == 1 and game.eval("BEGUN") == 1


def test_an_emptied_vault_is_filled_without_notes_and_quests(game):
    _prog(game)
    game.run(GAME_ADD)
    game.run('LOBBY.role = function() return "host" end')
    game.run('PS = likeTheGame(newPS({ "/Game/S/A.A", "/Game/S/C.C" }, {}, 5, 0)) VAULT.n = {}')
    _poll(game)
    assert _held(game) == ["/Game/S/A.A", "/Game/S/C.C"]
    assert game.eval('VAULT.n["/Game/I/GunC.GunC"]') == 1
    _quiet(game)


def test_a_call_that_throws_leaves_notes_and_quest_as_they_were(game):
    _guest_file(game)
    _prog(game)
    game.run(GAME_ADD)
    game.run('FAIL = "/Game/S/C.C" MODE.skills = false PS = likeTheGame(newPS({ "/Game/S/A.A" }, {}, 5, 0))'
             ' VAULT.n = { ["/Game/I/GunA.GunA"] = 1 }')
    _poll(game)
    _poll(game, 6)
    _quiet(game)


# Skills a mission's finished steps give (questskills.lua) are every
# player's, whatever the host's setting: "First Roots" gave its Eden parts to
# the host alone (report 20261221-202550).

def test_a_missions_skills_are_given_with_own_skills_too_and_only_once(game):
    _prog(game)
    game.run(GAME_ADD)
    game.run('LOBBY.role = function() return "host" end MODE.skills = false')
    game.run('PS = likeTheGame(newPS({ "/Game/S/A.A" }, {}, 5, 0)) VAULT.n = { ["/Game/I/GunA.GunA"] = 1 }')
    # In play, as the game gives a skill: its note, its quest, its item.
    assert game.eval('prog.giveMission("Roots", { "/Game/S/A.A", "/Game/S/C.C" }, false)') == 1
    assert _held(game) == ["/Game/S/A.A", "/Game/S/C.C"]
    assert game.eval('VAULT.n["/Game/I/GunC.GunC"]') == 1
    assert game.eval("#NOTES") == 2 and game.eval("BEGUN") == 1
    assert any("1 skills of the mission Roots given here (a step was done): C" in l for l in game.eval("LOGS").values())
    assert game.eval('prog.giveMission("Roots", { "/Game/S/A.A", "/Game/S/C.C" }, false)') == 0
    assert game.eval("#NOTES") == 2


def test_a_missions_skills_of_a_loaded_world_come_without_notes_and_quests(game):
    _prog(game)
    game.run(GAME_ADD)
    game.run('LOBBY.role = function() return "host" end')
    game.run('PS = likeTheGame(newPS({ "/Game/S/A.A" }, {}, 5, 0)) VAULT.n = { ["/Game/I/GunA.GunA"] = 1 }')
    assert game.eval('prog.giveMission("Roots", { "/Game/S/C.C" }, true)') == 1
    assert _held(game) == ["/Game/S/A.A", "/Game/S/C.C"] and game.eval('VAULT.n["/Game/I/GunC.GunC"]') == 1
    _quiet(game)


def test_a_missions_skill_that_cannot_be_given_is_said_and_the_others_are(game):
    _prog(game)
    game.run(GAME_ADD)
    game.run('LoadAsset = function() end FAIL = "/Game/S/B.B" PS = likeTheGame(newPS({}, {}, 5, 0))')
    assert game.eval('prog.giveMission("Roots", { "/Game/S/B.B", "/Game/S/Gone.Gone", "/Game/S/C.C" }, true)') == 1
    assert _held(game) == ["/Game/S/C.C"]
    logs = list(game.eval("LOGS").values())
    assert any("skill /Game/S/B.B of the mission Roots not given" in l for l in logs)
    assert any("cannot find skill /Game/S/Gone.Gone of the mission Roots" in l for l in logs)
    _quiet(game)


def test_without_a_player_no_mission_skill_is_given(game):
    _prog(game)
    game.run('function localPC() return nil end')
    game.run('prog.init(NET, logFn, localPC, nowFn, LOBBY, "main")')
    assert game.eval('prog.giveMission("Roots", { "/Game/S/C.C" }, true)') is None
    assert game.eval('prog.settled()') is False


def test_the_skills_are_settled_once_a_guests_own_are_in_place_and_the_missions_are_asked_again(game):
    _prog(game)
    game.run('AGAIN = 0 package.loaded.questskills = { again = function() AGAIN = AGAIN + 1 end }')
    game.run('PS = newPS({ "/Game/S/A.A" }, {}, 5, 0)')
    assert game.eval('prog.settled()') is True              # shared: as the world has them
    game.run('MODE.skills = false')
    assert game.eval('prog.settled()') is False             # the guest's own come first
    _poll(game)
    assert game.eval('prog.settled()') is False and game.eval('AGAIN') == 0
    _poll(game, 6)
    assert game.eval('prog.settled()') is True and game.eval('AGAIN') == 1
    _poll(game)
    assert game.eval('AGAIN') == 1
    # The host's are its world's.
    game.run('prog.reset() LOBBY.role = function() return "host" end')
    assert game.eval('prog.settled()') is True
