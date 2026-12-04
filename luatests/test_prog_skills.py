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
}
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
PC = { GetAddress = function() return 1 end, GetInventoryComponent = function() return nil end }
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
LOBBY = { role = function() return "guest" end, guestKey = function() return "host_World1" end }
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


def _file(game):
    return game.io / "progression_host_World1.txt"


def test_separate_guest_replaces_the_hosts_skills_with_its_own_and_keeps_them(game):
    _prog(game)
    game.run('MODE.skills = false PS = newPS({ "/Game/S/A.A", "/Game/S/B.B" }, { ["/Game/E/X.X"] = 3 }, 5, 40)')
    _poll(game)
    assert _held(game) == ["/Game/S/A.A", "/Game/S/B.B"]      # not yet: the world settles first
    _poll(game, 6)
    # No file yet: the guest starts with none of the host's skills, all its points free.
    assert _held(game) == [] and game.eval("next(PS.enh) == nil") and game.eval("PS.PlayerGameProgress.PlayerData.LevelCapExp") == 0
    assert any("inga ännu" in l for l in game.eval("LOGS").values())
    game.run('PS:AddSkill(BY_PATH["/Game/S/C.C"])')
    _poll(game)
    assert "skill=/Game/S/C.C" in _file(game).read_text(encoding="utf-8")
    # The next session: the world comes with the host's skills again.
    game.run('prog.reset() PS = newPS({ "/Game/S/A.A" }, {}, 5, 40)')
    _poll(game)
    _poll(game, 6)
    assert _held(game) == ["/Game/S/C.C"]


def test_separate_takes_the_exp_but_not_the_skills_of_others(game):
    _prog(game)
    game.run('MODE.skills = false PS = newPS({}, {}, 2, 0)')
    game.run('prog.handle({ "prog", "5", "4", "300", "90", "/Game/S/A.A", "/Game/E/X.X=2", from = 1 })')
    _poll(game)
    assert game.eval("PS.PlayerGameProgress.PlayerData.Level") == 4
    assert _held(game) == [] and game.eval("next(PS.enh) == nil")
    assert game.eval("PS.PlayerGameProgress.PlayerData.LevelCapExp") == 0


def test_shared_takes_everything_as_before(game):
    _prog(game)
    game.run('PS = newPS({}, {}, 2, 0)')
    game.run('prog.handle({ "prog", "5", "4", "300", "90", "/Game/S/A.A", "/Game/E/X.X=2", from = 1 })')
    _poll(game)
    assert _held(game) == ["/Game/S/A.A"]
    assert game.eval('PS.enh["/Game/E/X.X"]') == 2
    assert game.eval("PS.PlayerGameProgress.PlayerData.LevelCapExp") == 90
    _poll(game, 10)
    assert not _file(game).exists()                           # shared: no own file
