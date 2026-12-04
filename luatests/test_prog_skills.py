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
    text = _file(game).read_text(encoding="utf-8")
    assert "vault=/Game/I/GunC.GunC" in text and "vault=/Game/I/GunA.GunA" not in text
    game.run('prog.reset() PS = newPS({ "/Game/S/A.A" }, {}, 5, 0) VAULT.n = { ["/Game/I/GunA.GunA"] = 1 }')
    _poll(game)
    _poll(game, 6)
    assert game.eval('VAULT.n["/Game/I/GunC.GunC"]') == 1 and game.eval('VAULT.n["/Game/I/GunA.GunA"]') == 0


def test_separate_host_takes_out_what_others_unlocked_and_sends_nothing(game):
    _prog(game)
    game.run('LOBBY.role = function() return "host" end')
    game.run('MODE.skills = false PS = newPS({ "/Game/S/A.A" }, {}, 5, 0) VAULT.n = { ["/Game/I/GunA.GunA"] = 1, ["/Game/I/GunC.GunC"] = 1 }')
    _poll(game)
    assert game.eval('VAULT.n["/Game/I/GunC.GunC"]') == 0 and game.eval('VAULT.n["/Game/I/GunA.GunA"]') == 1
    game.run('VAULT.n["/Game/I/Scanned.Scanned"] = 1')
    _poll(game)
    assert not any(game.eval('SENT[%d][1]' % i) == "vault" for i in range(1, game.eval('#SENT') + 1))
