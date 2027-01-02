"""bench/rig.py and bench/rig.lua: the test rig with real copies of the game. Here a fake
game answers; what the game itself does with the calls shows only in the game."""
import json
import pathlib
import re
import sys
import threading
import time

import pytest

BENCH = pathlib.Path(__file__).resolve().parent.parent / "bench"
sys.path.insert(0, str(BENCH))
import rig  # noqa: E402

LUA = (BENCH / "rig.lua").read_text(encoding="utf-8")

# A small world: the player at the origin looking along X, a switch 2 m away, a crate
# 30 m away, another player. Coop.say/done/after as in main.lua's test engine.
WORLD = r'''
said, done, queue, clock, calls = {}, nil, {}, 0, {}
os.clock = function() return clock end
Coop = {
    say = function(f, ...) said[#said + 1] = string.format(f, ...) end,
    done = function(err) done = err or true end,
    wait = function(ms) waits = ms end,
    after = function(ms, fn) assert(math.type(ms) == 'integer', 'whole ms only') queue[#queue + 1] = { at = clock + ms / 1000, fn = fn } end,
}
function pump()
    for _ = 1, 20000 do
        if done or #queue == 0 then return end
        table.sort(queue, function(a, b) return a.at < b.at end)
        local e = table.remove(queue, 1)
        clock = math.max(clock, e.at) + 0.01
        e.fn()
    end
end
local address = 0
local function fname(s) return { ToString = function() return s end } end
function thing(cls, x, y, z, t)
    t = t or {}
    address = address + 1
    local mine = address
    t.p = { X = x, Y = y, Z = z }
    t.IsValid = function(s) return not s.dead end
    t.GetAddress = function() return mine end
    t.GetClass = function() return { GetFName = function() return fname(cls) end } end
    t.GetFName = function() return fname(t.name or cls) end
    t.GetFullName = function() return cls .. " /Game/" .. cls end
    t.K2_GetActorLocation = function(s) return s.p end
    t.K2_GetComponentLocation = function(s) return s.p end
    -- As the door in the game: its own place is a corner, its solid parts reach from there.
    t.GetActorBounds = function(s, _, c, x)
        local h = s.half or { 0, 0, 0 }
        c.X, c.Y, c.Z, x.X, x.Y, x.Z = s.p.X, s.p.Y + h[2], s.p.Z + h[3], h[1], h[2], h[3]
    end
    t.GetAttachParentActor = function(s) return s.on end
    t.K2_GetActorRotation = function() return { Pitch = 0, Yaw = 90, Roll = 0 } end
    return t
end
function part(owner, cls, t)
    local c = thing(cls, owner.p.X, owner.p.Y, owner.p.Z, t)
    c.GetOwner = function() return owner end
    return c
end
pawn = thing("BP_Player_C", 0, 0, 90)
switch = thing("BP_Switch_C", 200, 0, 90, { key = "i1" })
crate = thing("BP_Crate_C", 3000, 0, 0, { key = "i2" })
handle = part(switch, "InteractiveObjectComponent", { name = "Handle", RequiredHoldTime = 0.5 })
switch.K2_GetComponentsByClass = function() return { handle } end
mesh = part(switch, "StaticMeshComponent", { name = "StaticMesh" })
switch.GetComponentByClass = function() return handle end
under = mesh
detector = { IsValid = function() return true end, GetHoverReference = function() return under end,
    OnInteractStart = function(_, i) calls[#calls + 1] = "press " .. i .. " at " .. clock return accepts ~= false end,
    OnInteractRelease = function() calls[#calls + 1] = "release at " .. clock end }
function pawn:IsA() return not vehicle end
function pawn:GetComponentByClass() return detector end
function pawn:AddMovementInput(d) if not wall then self.p = { X = self.p.X + d.X * 5, Y = self.p.Y + d.Y * 5, Z = self.p.Z } end end
function pawn:GetHealth(h, m) h.Health, m.MaxHealth = 75.04, 200 return true end
view = { Pitch = 0, Yaw = 0, Roll = 0 }
pc = { IsValid = function() return true end, Pawn = pawn, GetControlRotation = function() return view end, SetControlRotation = function(_, r) view = r end,
    PlayerCameraManager = { GetCameraLocation = function() return { X = 0, Y = 0, Z = 150 } end },
    GetInventoryComponent = function() return inventory end }
bolt = thing("DA_Bolt", 0, 0, 0)
inventory = { IsValid = function() return true end, GetAllItems = function() return { bolt } end, GetNumItems = function() return bolts end }
bolts = 3
Coop.localPC = function() return pc end
Coop.net = { me = 1, send = function(...) calls[#calls + 1] = table.concat({ ... }, "|") end }
Coop.lobby = { role = function() return "host" end, world = function() return "RigTest" end, home = function() return "RigTest" end,
    saveNow = function() Coop.lobby.saveResult = "saving" Coop.after(900, function() Coop.lobby.saveResult = saves or "saved" end) return true end }
other = thing("BP_Puppet_C", 500, 0, 0)
Coop.peers = { ids = function() return { 2 } end, location = function() return other.p end, puppet = function(n) return n == 2 and other or nil end,
    idOf = function(a) return a == other and 2 or nil end }
StaticFindObject = function(p) return { path = p, IsValid = function() return true end,
    IsA = function() return p:find("%.DA_") ~= nil end, GetFullName = function() return "VoyageItem " .. p end } end
LoadAsset = function() end
hat = thing("BP_Headlight_C", 0, 0, 150, { key = "i3", on = thing("BP_FirstPersonCharacter_New_C", 0, 0, 90) })
spawner = thing("BP_Spawner_C", 0, 0, 150, { key = "i4", on = thing("VoyageCameraFollowingActor", 0, 0, 150) })
theirs = thing("BP_Headlight_C", 500, 0, 150, { key = "i5", on = other })
local lists = { VoyagePersistentActorComponent = { part(hat, "P"), part(spawner, "P"), part(theirs, "P"), part(crate, "P"), part(other, "P"), part(switch, "P"), part(pawn, "P") }, InteractiveObjectComponent = { handle } }
package.loaded.native = { LIVE_BANNED = 0x30, all = function(c, banned) assert(banned == 0x30) return lists[c] or {} end }
package.loaded.power = { NP = { receiveGive = function(m) bolts = bolts + m[4] end }, keyOf = function(a) return a.key or "p" .. a:GetFName():ToString() end,
    resolveKey = function(k) return ({ i1 = switch, i2 = crate })[k] end, findSocket = function() return nil end }
package.loaded.persist = {}
package.loaded.chat = { clean = function(s) return s ~= "" and s or nil end, pack = function(s) return s end }
'''


def ask(game, command, no="7", **args):
    """What rig.py would put into the game, and the answer."""
    game.run("said, done, queue = {}, nil, {}")
    game.run(f"{LUA}\nRIG.run({rig.lua_text(no)}, {rig.lua_text(command)}, {rig.lua_text(json.dumps(args))})\n")
    game.run("pump()")
    lines = [game.eval(f"said[{i}]") for i in range(1, game.eval("#said") + 1)]
    assert len(lines) == 1 and lines[0].startswith("RIG ") and "\n" not in lines[0] and game.eval("done") is True
    return json.loads(lines[0][4:])


@pytest.fixture
def world(game):
    game.run(WORLD)
    return game


def test_both_halves_know_the_same_commands():
    lua = set(re.findall(r"^function C\.(\w+)", LUA, re.M)) | set(re.findall(r'^C\["(\w+)"\]', LUA, re.M))
    assert lua == (set(rig.COMMANDS) - {"log"}) | set(rig.INNER)


def test_every_argument_a_command_takes_is_read_by_it():
    parts = re.split(r'^(?:function C\.(\w+)|C\["(\w+)"\] = function)', LUA, flags=re.M)
    body = {parts[i] or parts[i + 1]: parts[i + 2] for i in range(1, len(parts), 3)}
    around = LUA[LUA.index("local function around"):LUA.index("-- What is there")]
    for name, (takes, _) in rig.COMMANDS.items():
        for arg in takes.split() if name not in ("log", "lua") else []:
            # rows() reads limit, around() what near hands on.
            text = body[name] + (around if name == "near" else "")
            assert arg == "limit" or re.search(rf'a\.{arg}\b|a\["{arg}"\]', text), (name, arg)


def test_state_says_where_the_player_is_and_what_it_has(world):
    v = ask(world, "state")["value"]
    assert v["in_world"] and v["at"] == {"x": 0, "y": 0, "z": 90} and v["health"] == 75 and v["role"] == "host"
    assert v["inventory"] == [{"item": "/Game/DA_Bolt", "count": 3}]
    assert v["players"] == [{"slot": 2, "at": {"x": 500, "y": 0, "z": 0}, "metres": 5.1}]
    assert v["looking_at"] == {"key": "i1", "class": "BP_Switch_C", "part": "StaticMesh"}


def test_a_view_down_is_a_negative_pitch(world):
    world.run("view = { Pitch = 343.2, Yaw = 254.9, Roll = 0 } under = nil")
    v = ask(world, "state")["value"]
    assert (v["pitch"], v["yaw"], v["looking_at"]) == (-16.8, -105.1, False)


def test_a_refusal_is_no_error_in_the_mods_log(world):
    world.run("logged = 0 local real = pcall pcall = function(...) local r = { real(...) } if not r[1] then logged = logged + 1 end return table.unpack(r) end")
    assert ask(world, "look", at="i9")["ok"] is False and world.eval("logged") == 0


def test_state_on_the_title_screen(world):
    world.run("pc.Pawn = { IsValid = function() return false end }")
    a = ask(world, "state")
    assert a["ok"] and a["value"]["in_world"] is False


def test_near_lists_things_but_no_players_nor_what_they_wear(world):
    assert [o["key"] for o in ask(world, "near", radius=50)["value"]["list"]] == ["i1", "i2"]
    assert [o["key"] for o in ask(world, "near")["value"]["list"]] == ["i1"]
    v = ask(world, "near", radius=50, limit=1)["value"]
    assert (v["found"], len(v["list"])) == (2, 1)
    assert ask(world, "near", radius=50, **{"class": "crate"})["value"]["list"][0]["key"] == "i2"
    assert ask(world, "near", radius=1)["value"] == {"found": 0, "list": []}


def test_goto_stands_before_the_middle_of_a_wide_thing_and_turns_to_it(world):
    world.run("""switch.half = { 55, 400, 225 }
        StaticFindObject = function(p) return { path = p, IsValid = function() return true end,
            TeleportPlayerWhenLoaded = function(_, who, to, r) view = r return { Activate = function() who.p = to end } end } end
        pc.PlayerCameraManager.GetCameraLocation = function() return { X = pawn.p.X, Y = pawn.p.Y, Z = pawn.p.Z + 50 } end""")
    assert ask(world, "goto", at="i1")["value"]["at"] == {"x": 350, "y": 400, "z": 190}
    assert abs(abs(world.eval("view.Yaw")) - 180) < 1
    assert ask(world, "goto", at="i1", side=90)["value"]["at"] == {"x": 200, "y": 890, "z": 190}
    assert ask(world, "goto", at="1000,0,90")["value"]["at"]["x"] == 1000
    assert round(world.eval("view.Yaw")) == -90     # a plain place turns nobody


def test_use_turns_there_and_holds_as_long_as_the_thing_wants(world):
    v = ask(world, "use", at="i1")["value"]
    assert v["accepted"] is True and v["used"]["key"] == "i1"
    press, release = (world.eval(f"calls[{i}]") for i in (1, 2))
    assert press.startswith("press 0") and float(release.split()[-1]) - float(press.split()[-1]) >= 0.7
    assert world.eval("view.Pitch") < 0     # down from the eyes to the switch


def test_use_tries_the_other_part_when_the_game_refuses_one(world):
    world.run("""switch.half = { 55, 400, 225 }
        local box = part(switch, "BoxComponent", { name = "Box" })
        detector.GetHoverReference = function() return view.Yaw > 50 and box or mesh end
        detector.OnInteractStart = function() calls[#calls + 1] = "press" return view.Yaw > 50 end""")
    v = ask(world, "use", at="i1")["value"]
    assert v["accepted"] is True and v["used"]["part"] == "Box"
    assert world.eval("#calls") == 4    # each part pressed once, each press let go


def test_use_presses_nothing_on_the_wrong_thing(world):
    world.run('under = part(crate, "StaticMeshComponent")')
    a = ask(world, "use", at="i1")
    assert not a["ok"] and "in the way" in a["value"] and world.eval("#calls") == 0
    world.run("under = nil")
    assert "nothing to use" in ask(world, "use")["value"] and world.eval("#calls") == 0


def test_use_says_when_the_game_refuses(world):
    world.run("accepts = false")
    assert ask(world, "use")["value"]["accepted"] is False


def test_walk_arrives_or_says_it_is_stuck(world):
    v = ask(world, "walk", at="1000,0,0")["value"]
    assert v["arrived"] is True and v["at"]["x"] >= 940
    world.run("wall = true")
    v = ask(world, "walk", at="5000,0,0")["value"]
    assert v["arrived"] is False and v["left"] == pytest.approx(40.5, abs=1)


def test_nobody_is_moved_while_at_the_wheel(world):
    world.run("vehicle = true")
    for command in ("goto", "walk"):
        answer = ask(world, command, at="1000,0,0")
        assert "in a vehicle" in str(answer), answer


def test_give_save_and_chat(world):
    assert ask(world, "give", item="/Game/DA_Bolt.DA_Bolt", count=2)["value"] == {"before": 3, "now": 5}
    # A package instead of the item crashed the game.
    world.run('package.loaded.power.NP.receiveGive = function(m) given = m[3] bolts = bolts + m[4] end')
    assert ask(world, "give", item="/Game/DA_Bolt")["ok"] and world.eval("given") == "/Game/DA_Bolt.DA_Bolt"
    assert ask(world, "give", item="/Game/BP_Box.BP_Box")["value"] == "not an item: /Game/BP_Box.BP_Box"
    assert ask(world, "save")["value"] == {"saved": "RigTest"}
    world.run('saves = "failed"')
    assert ask(world, "save")["ok"] is False
    ask(world, "chat", text='say "hi" | äöü')
    assert world.eval("calls[#calls]") == 'chat|say "hi" | äöü'


def test_what_goes_wrong_is_an_answer(world):
    for command, args in (("look", {"at": "i9"}), ("walk", {}), ("cable", {"a": "x#y", "b": "x#z"}), ("lua", {"code": "error('bad')"}), ("lua", {"code": "return ("}),
                          ("lua", {"code": "return { f = function() end }"})):
        a = ask(world, command, **args)
        assert a["ok"] is False and isinstance(a["value"], str) and a["value"], (command, a)
    late = "local r = ... r.C.later(500, function() r.C.answer({ at = 7 }) end) return r.C.answer"
    assert ask(world, "lua", code=late)["value"] == {"at": 7}
    assert ask(world, "lua", code="local r = ... return { n = #r.C.around({ radius = 50 }) }")["value"] == {"n": 2}


# rig.py ------------------------------------------------------------------------

def answering(g, text):
    """Takes the next command like the game and answers with text(<its number>)."""
    def work():
        cmd = g.io / "cmd.lua"
        while not cmd.exists():
            pass
        for _ in range(100):
            try:
                src = cmd.read_text(encoding="utf-8")
                cmd.unlink()
                break
            except OSError:
                continue
        no = bytes(int(b) for b in re.findall(r"\\(\d{3})", re.findall(r"RIG\.run\((\"[^\"]*\")", src)[-1])).decode()
        (g.io / "r.tmp").write_text(text(no), encoding="utf-8")
        (g.io / "r.tmp").replace(g.io / "reply.txt")
    t = threading.Thread(target=work, daemon=True)
    t.start()
    return t


@pytest.fixture
def one(tmp_path):
    g = rig.Game("guest", tmp_path)
    g.io.mkdir(parents=True)
    return g


def test_a_command_goes_out_and_its_answer_comes_back(one):
    assert one.io.name == "rigguest1" and rig.io_name("guest3") == "rigguest3" and rig.io_name("host") == "righost" and rig.io_name("main") == "main"
    answering(one, lambda no: f'RIG {{"id": "{no}", "ok": true, "value": {{"a": 1}}}}\nDONE ok\n')
    assert one.do("state", timeout=5) == {"a": 1}


def test_refusals_lua_errors_and_silence_are_errors(one):
    answering(one, lambda no: f'RIG {{"id": "{no}", "ok": false, "value": "not here: i9"}}\nDONE ok\n')
    with pytest.raises(rig.RigError, match="not here: i9"):
        one.do("look", timeout=5, at="i9")
    answering(one, lambda no: "DONE error: cmd:3: boom\n")
    with pytest.raises(rig.RigError, match="boom"):
        one.do("state", timeout=5)
    # The late answer of an earlier command is not taken for this one's.
    answering(one, lambda no: 'RIG {"id": "1", "ok": true, "value": "old"}\nDONE ok\n')
    with pytest.raises(rig.RigError, match="no answer"):
        one.do("state", timeout=-2)
    with pytest.raises(rig.RigError, match="did not take it"):
        one.do("state", timeout=-2.9)
    assert not (one.io / "cmd.lua").exists()


def test_a_crashed_game_is_said_at_once_and_why(one, tmp_path, monkeypatch):
    monkeypatch.setattr(rig, "saved_dir", lambda: tmp_path)
    (one.io / "rig.pid").write_text("4")
    monkeypatch.setattr(rig.subprocess, "run", lambda c, **k: type("R", (), {"stdout": f'"{rig.EXE}","4","Console"'}))
    one.check_alive()
    monkeypatch.setattr(rig.subprocess, "run", lambda c, **k: type("R", (), {"stdout": "INFO: none"}))
    for name, io in (("a", "righost"), ("b", "rigguest1")):
        report = tmp_path / "Crashes" / name / "CrashContext.runtime-xml"
        report.parent.mkdir(parents=True)
        report.write_text(f"<ErrorMessage>fault {name}</ErrorMessage><CommandLine>-coopIo={io} -windowed</CommandLine>")
    began = time.monotonic()
    with pytest.raises(rig.RigError, match="the game is gone, crashed: fault b"):
        one.do("state", timeout=30)
    assert time.monotonic() - began < 5 and not (one.io / "cmd.lua").exists()


def test_wrong_commands_never_reach_the_game(one):
    for command, args in (("fly", {}), ("walk", {"to": "1,2,3"}), ("lua", {"file": "nowhere.lua"}), ("lua", {})):
        with pytest.raises(rig.RigError):
            one.do(command, **args)
    assert not list(one.io.iterdir())


def test_arguments_keep_keys_and_texts_as_typed():
    assert rig.arguments(["at=1,2,3", "radius=8", "free=true", "text=007", "key=i-92=3"]) == {"at": "1,2,3", "radius": 8, "free": True, "text": "007", "key": "i-92=3"}
    assert rig.arguments(["item=C:/Program Files/Git/Game/Data/X.X"]) == rig.arguments(["item=/Game/Data/X.X"]) == {"item": "/Game/Data/X.X"}
    with pytest.raises(rig.RigError):
        rig.arguments(["radius"])


def test_only_the_rigs_own_copies_are_its_own():
    assert rig.ours(r'"C:\g\V.exe" -coopIo=righost -windowed') == "righost"
    for line in (r'"C:\g\V.exe"', "-coopIo=main", "-coopIo=testhost", "-coopIo=righost2", "-coopIo=rigguest1-x", None):
        assert rig.ours(line) is None


def test_differences_between_two_games():
    def at(x, cls="C"):
        return {"class": cls, "x": x, "y": 0, "z": 0}
    d = rig.differences({"a": at(0), "b": at(100), "c": at(200), "edge": at(2100)}, {"a": at(20), "b": at(300), "d": at(0)}, (0, 0, 0), 20, 50)
    assert ([o["class"] for o in d["only_host"]], len(d["only_guest"]), [(m["key"], m["cm"]) for m in d["moved"]], d["same"], d["compared"]) == (["C"], 1, [("b", 200)], False, 3)
    assert rig.differences({"a": at(0)}, {"a": at(1)}, (0, 0, 0), 20, 50)["same"] is True
    # A number of each game's own: matched by class and place, but no save id ever is.
    mine, yours = "pX:BP_Piece_C_2147472357", "pX:BP_Piece_C_2147472184"
    assert rig.differences({mine: at(0)}, {yours: at(9)}, (0, 0, 0), 20, 50)["same"] is True
    assert rig.differences({mine: at(0)}, {yours: at(99)}, (0, 0, 0), 20, 50)["same"] is False
    assert rig.differences({"i-1": at(0)}, {"i-2": at(0)}, (0, 0, 0), 20, 50)["same"] is False


@pytest.fixture
def pc(tmp_path, monkeypatch):
    """A PC with two worlds, a singleplayer save and no game running."""
    saved, folder = tmp_path / "Saved", tmp_path / "Win64"
    for f in ("CoopWorlds/Slot1.sav", "CoopWorlds/Auto-Slot1-20270101-100000.sav", "CoopWorlds/_client.sav", "SaveGames/123/AutoSave_0.sav",
              "SaveGames/123/Account.sav", "CoopWorlds/.backups/Slot1_2027-01-01_17_07_43.sav"):
        (saved / f).parent.mkdir(parents=True, exist_ok=True)
        (saved / f).write_text(f)
    folder.mkdir()
    launched = []
    monkeypatch.setattr(rig, "WORK", tmp_path / "work")
    monkeypatch.setattr(rig, "SESSION", tmp_path / "work" / "session.json")
    monkeypatch.setattr(rig, "saved_dir", lambda: saved)
    monkeypatch.setattr(rig, "win64", lambda: folder)
    monkeypatch.setattr(rig, "processes", lambda: [])
    monkeypatch.setattr(rig, "launch", lambda g, f: launched.append(g.who))
    monkeypatch.setattr(rig.Game, "do", lambda g, c, timeout=60, **a: launched.append((g.who, c, a)))
    monkeypatch.setattr(rig.Game, "wait_log", lambda g, p, s: None)
    return saved, folder, launched


def files(d):
    return {str(p.relative_to(d)).replace("\\", "/"): p.read_text() for p in d.rglob("*") if p.is_file()}


def test_start_plays_in_a_copy_and_stop_leaves_everything_as_it_was(pc):
    saved, folder, launched = pc
    before = files(saved)
    out = rig.start("Slot1", 2)
    assert launched == ["host", ("host", "host", {"world": "RigTest"}), "guest1", ("guest1", "join", {"address": "127.0.0.1"}), "guest2", ("guest2", "join", {"address": "127.0.0.1"})]
    assert files(saved) == {**before, "CoopWorlds/RigTest.sav": before["CoopWorlds/Slot1.sav"]} and (folder / "steam_appid.txt").read_text() == "1783560"
    kept = files(pathlib.Path(out["backup"]))
    assert kept == {k: v for k, v in before.items() if "_client" not in k and ".backups" not in k}
    # Played on and started again: as last saved only when asked for, else a fresh copy.
    (saved / "CoopWorlds" / "RigTest.sav").write_text("played")
    (saved / "CoopWorlds" / "righost-RigTest.sav").write_text("the guest's copy")
    (saved / "CoopWorlds" / "Auto-RigTest-20270101-170925.sav").write_text("the mod's own before loading")
    for n in ("RigTest_2027-01-01_17_16_50", "mc-RigTest_2027-01-01_17_27_20"):
        (saved / "CoopWorlds" / ".backups" / f"{n}.sav").write_text("the game's own")
    (saved / "SaveGames" / "123" / "Account.sav").write_text("LastGame Coop/Auto-RigTest-20270101-170925")
    again = rig.start(keep=True)
    assert again["backup"] == out["backup"] and again["copy_of"] is None and files(pathlib.Path(out["backup"])) == kept
    assert files(saved)["CoopWorlds/RigTest.sav"] == "played"
    again = rig.start()
    assert again["backup"] == out["backup"] and again["copy_of"] == "Slot1" and files(pathlib.Path(out["backup"])) == kept
    assert files(saved)["CoopWorlds/RigTest.sav"] == before["CoopWorlds/Slot1.sav"]
    with pytest.raises(rig.RigError, match="keep"):
        rig.start("Slot1", keep=True)
    assert rig.stop()["worlds_missing_since_start"] == []
    assert files(saved) == before and not (folder / "steam_appid.txt").exists()


def test_continue_is_put_back_when_a_guest_closed_last(pc):
    saved, _, _ = pc
    account = saved / "SaveGames" / "123" / "Account.sav"
    was = account.read_text()
    rig.start("Slot1", 1)
    account.write_text("LastGame Coop/_client")
    rig.stop()
    assert account.read_text() == was


def test_an_account_file_played_on_since_stays(pc):
    saved, _, _ = pc
    rig.start("Slot1", 0)
    (saved / "SaveGames" / "123" / "Account.sav").write_text("LastGame Coop/Slot1, and more progress")
    rig.stop()
    assert "progress" in (saved / "SaveGames" / "123" / "Account.sav").read_text()


def test_a_steam_appid_that_was_there_stays(pc):
    saved, folder, _ = pc
    (folder / "steam_appid.txt").write_text("mine")
    rig.start("Slot1", 0)
    rig.stop()
    assert (folder / "steam_appid.txt").read_text() == "mine"


def test_start_refuses_before_it_changes_anything(pc, monkeypatch):
    saved, folder, launched = pc
    for args in ((), ("Slot2",), ("RigTest",), ("Slot1", 8)):
        with pytest.raises(rig.RigError):
            rig.start(*args)
    (saved / "CoopWorlds" / "RigTest.sav").write_text("a player's own")
    with pytest.raises(rig.RigError, match="rename"):
        rig.start("Slot1")
    monkeypatch.setattr(rig, "processes", lambda: [(1, rig.EXE, None)])
    with pytest.raises(rig.RigError, match="running"):
        rig.start("Slot1")
    assert not launched and not (folder / "steam_appid.txt").exists() and files(saved)["CoopWorlds/RigTest.sav"] == "a player's own"


def test_another_game_is_never_closed(monkeypatch):
    killed, alive = [], [(5, rig.EXE, None), (6, rig.EXE, "righost"), (7, rig.EXE, "rigguest1"), (8, "coopnet.exe", None)]
    monkeypatch.setattr(rig, "processes", lambda: [p for p in alive if str(p[0]) not in killed])
    monkeypatch.setattr(rig.subprocess, "run", lambda c, **k: killed.append(c[2]))
    rig.close_copies()
    assert killed == ["7", "6"]


def test_a_copy_keeps_no_autosaves(tmp_path):
    g = rig.Game("host", tmp_path)
    rig.prepare(g, tmp_path)
    settings = json.loads((g.io / "state.json").read_text())["hostSettings"]
    assert settings["autosaveMinutes"] == 0 and settings["debugOutput"] is True


def test_the_command_line_answers_in_json(pc, capsys):
    assert rig.main(["start", "Slot9"]) == 1
    assert "Slot1" in json.loads(capsys.readouterr().out)["error"]
    assert rig.main(["commands"]) == 0 and "walk" in json.loads(capsys.readouterr().out)
