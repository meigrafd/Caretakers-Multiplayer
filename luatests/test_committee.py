"""committee.lua: what one player changes at the space terminal's committees is
so for everyone (user 2026-12-19). The values are watched by the DLL and go as
the game's own text (native.text); here a table stands for the player state."""

SETUP = r'''
sent, logs, ROLE, now = {}, {}, "host", 0
VAL = { CommitteeData = "()", CommitteeHeldRewards = "()", HumanGrow = "()" }
SEEN, TAGS, calls, refuse, told = {}, {}, {}, nil, 0
PS = { alive = true, PlayerHumanSimulationChanged = { Broadcast = function() told = told + 1 end } }
function PS:IsValid() return self.alive end
PC = { PlayerState = PS, IsValid = function() return true end }
local function prop(p) return p:match("^PlayerGameProgress%.(.+)$") end
local function mapPut(p, key, v)            -- as the game's own setters do
    local got, out = CM.entries(p == "CommitteeData" and "c" or "r", VAL[p]), {}
    if v and not got.e[key] then got.order[#got.order + 1] = key end
    got.e[key] = v
    for _, k in ipairs(got.order) do if got.e[k] then out[#out + 1] = '("' .. k .. '", ' .. got.e[k] .. ")" end end
    VAL[p] = "(" .. table.concat(out, ",") .. ")"
end
package.loaded.native = {
    hooks = function() return true end,
    onCall = function(path, fn) HEARD = fn return true end,
    heldFields = function() return function(t) return t end end,
    text = {
        get = function(o, p) if o == CON then return CON.title end assert(o == PS) return VAL[prop(p)] end,
        set = function(o, p, t)
            if o == CON then if p == "ActiveCommittee" then CON.name = t else CON.title = t end return true end
            if refuse then return nil, "does not take" end VAL[prop(p)] = t return true end,
        watch = function(o, p, tag) TAGS[tag], SEEN[tag] = prop(p), VAL[prop(p)] return true end,
        changed = function(tag) if not PS.alive then return nil end local v = VAL[TAGS[tag]] local c = v ~= SEEN[tag] SEEN[tag] = v return c end,
        drop = function(tag) TAGS[tag] = nil end,
        call = function(o, fn, key, t)
            if refuse then return nil, "does not take" end
            calls[#calls + 1] = fn
            mapPut(fn == "SetCommitteeHeldRewards" and "CommitteeHeldRewards" or "CommitteeData", key, t)
            return true
        end,
    },
}
CON = { name = "None", title = "", shown = 0, OnCommitteeChanged = function(self) self.shown = self.shown + 1 HEARD(self) end,
    ActiveCommittee = { ToString = function() return CON.name end } }
package.loaded.boxes = { idOfActor = function(o) assert(o == CON) return "77" end, actorOf = function(id) return id == "77" and CON or nil end }
StaticFindObject = function() return { IsValid = function() return true end, GetAddress = function() return 5 end } end
local function line(...) local t = table.pack(...) local o = {} for i = 1, t.n do if t[i] ~= nil then o[#o + 1] = tostring(t[i]) end end return table.concat(o, "|") end
CM = require("committee")
CM.init({ send = function(...) sent[#sent + 1] = line(...) end, sendHost = function(...) sent[#sent + 1] = "H:" .. line(...) end,
          sendTo = function(to, ...) sent[#sent + 1] = to .. ":" .. line(...) end },
    { role = function() return ROLE end }, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end, function() return PC end)
function msg(from, ...) local m = { ... } table.insert(m, 2, "1") m.from = from return CM.handle(m) end
function tick() now = now + 1 CM.tick(now) end
'''
A = '(State=Active,Flags=0,StatusText=NSLOCTEXT("a","b","x, (y) | \\"z\\""),Seats=((0, (HumanId="h1")),(1, (HumanId=""))))'


def _start(game, role="host", **val):
    game.run(SETUP)
    game.run(f'ROLE = "{role}"')
    for k, v in val.items():
        game.run(f"VAL.{k} = [==[{v}]==]")
    game.run("tick() sent = {}" if role == "host" else "tick()")


def _sent(game):
    return list(game.eval("sent").values())


def test_the_games_text_is_taken_apart_at_its_own_commas(game):
    game.run(SETUP)
    game.run(f"T = [==[{A}]==] f, o = CM.fields(T)")
    assert list(game.eval("o").values()) == ["State", "Flags", "StatusText", "Seats"]
    assert game.eval("f.Seats") == '((0, (HumanId="h1")),(1, (HumanId="")))'
    assert game.eval("CM.parts('(a,(b')") is None and game.eval("#CM.parts('()')") == 0


def test_what_is_there_at_the_start_is_not_sent(game):
    _start(game, CommitteeData=f'(("Food", {A}))')
    game.run("tick()")
    assert _sent(game) == []


def test_a_committee_formed_here_goes_to_the_others(game):
    _start(game)
    game.run(f'VAL.CommitteeData = [==[(("Food", {A}))]==] tick()')
    (line,) = _sent(game)
    assert line.startswith("comm|c|Food|(State=Active,") and "%7C" in line and line.count("|") == 3


def test_only_the_field_that_changed_is_sent_and_taken(game):
    _start(game, CommitteeData='(("Food", (State=Active,Flags=0,X=1)))')
    game.run('VAL.CommitteeData = [==[(("Food", (State=Active,Flags=3,X=1)))]==] tick()')
    assert _sent(game) == ["comm|c|Food|(Flags=3)"]
    # The other changed another field at the same moment: both stay.
    game.run('msg(2, "comm", "c", "Food", "(X=7)")')
    assert game.eval("VAL.CommitteeData") == '(("Food", (State=Active,Flags=3,X=7)))'


def test_a_change_not_sent_yet_is_not_lost_under_anothers(game):
    _start(game, CommitteeData='(("Food", (Flags=0,X=1)))')
    game.run('VAL.CommitteeData = [==[(("Food", (Flags=3,X=1)))]==] msg(2, "comm", "c", "Food", "(X=7)")')
    assert _sent(game)[0] == "comm|c|Food|(Flags=3)"


def test_the_host_answers_a_guests_change_with_what_it_is_then_and_a_guest_does_not(game):
    _start(game)
    game.run('msg(2, "comm", "c", "Food", "(State=Active,Flags=1)") tick()')
    assert _sent(game) == ["comm|c|Food|(State=Active,Flags=1)"]
    assert list(game.eval("calls").values()) == ["AddOrUpdateCommitteeData"]


def test_a_guest_takes_it_without_sending_it_on(game):
    _start(game, role="guest")
    game.run('sent = {} msg(1, "comm", "c", "Food", "(State=Active)") tick()')
    assert _sent(game) == [] and game.eval("VAL.CommitteeData") == '(("Food", (State=Active)))'
    game.run('calls = {} msg(1, "comm", "c", "Food", "(State=Active)")')
    assert game.eval("#calls") == 0


def test_humans_are_known_by_their_id_and_the_game_is_told(game):
    _start(game, HumanGrow='((UniqueID="a",Timestamp=1))')
    game.run('msg(2, "comm", "h", "b", [==[(UniqueID="b",Timestamp=2)]==])')
    assert game.eval("VAL.HumanGrow") == '((UniqueID="a",Timestamp=1),(UniqueID="b",Timestamp=2))'
    assert game.eval("told") == 1
    game.run('VAL.HumanGrow = [==[((UniqueID="b",Timestamp=2))]==] sent = {} tick()')
    assert _sent(game) == ["comm|h|a"]


def test_held_rewards_are_set_and_taken_away(game):
    _start(game)
    game.run('msg(2, "comm", "r", "Food", "(Items=((x, 2)))")')
    assert game.eval("VAL.CommitteeHeldRewards") == '(("Food", (Items=((x, 2)))))'
    game.run('msg(2, "comm", "r", "Food")')
    assert game.eval("VAL.CommitteeHeldRewards") == "()"


def test_a_newcomer_asks_until_the_host_has_answered_and_drops_what_is_gone(game):
    _start(game, role="guest", CommitteeData='(("Old", (State=Active)),("Food", (State=None)))')
    assert _sent(game) == ["H:commask"]
    game.run('for _ = 1, 6 do tick() end')
    assert _sent(game) == ["H:commask"] * 2
    game.run('sent = {} msg(1, "commall", "c", "Food") msg(1, "comm", "c", "Food", "(State=Active)") for _ = 1, 9 do tick() end')
    assert _sent(game) == [] and game.eval("VAL.CommitteeData") == '(("Food", (State=Active)))'


def test_the_host_answers_a_newcomer(game):
    _start(game, CommitteeData='(("Food", (State=Active)))')
    game.run('msg(3, "commask")')
    assert _sent(game) == ["3:commall|c|Food", "3:comm|c|Food|(State=Active)", "3:commall|r|", "3:commall|h|"]


def test_an_entry_the_game_does_not_take_stops_nothing_else(game):
    _start(game)
    game.run('refuse = true msg(2, "comm", "c", "Food", "(State=New)") refuse = nil')
    game.run('msg(2, "comm", "c", "Food", "(State=Active)")')
    assert game.eval("VAL.CommitteeData") == '(("Food", (State=Active)))'


def test_a_player_state_that_is_gone_is_looked_up_anew(game):
    _start(game)
    game.run('PS.alive = false tick() PS.alive = true tick() VAL.CommitteeData = [==[(("Food", (State=Active)))]==] tick()')
    assert _sent(game) == ["comm|c|Food|(State=Active)"]


def test_without_the_dll_nothing_is_shared_and_nothing_breaks(game):
    game.run(SETUP)
    game.run("package.loaded.native.text = nil tick() tick()")
    assert game.eval('msg(2, "comm", "c", "Food", "(State=Active)")') is True and _sent(game) == []


def test_the_committee_chosen_at_a_console_is_chosen_for_the_others(game):
    _start(game)
    game.run('CON.name, CON.title = "Food", "Food | x" CON:OnCommitteeChanged(true)')
    assert _sent(game) == ["commsel|77|Food|Food %7C x"]


def test_one_chosen_by_another_is_shown_and_not_sent_back(game):
    _start(game)
    game.run('msg(2, "commsel", "77", "Food", "Food %7C x")')
    assert game.eval("CON.name") == "Food" and game.eval("CON.title") == "Food | x" and game.eval("CON.shown") == 1
    assert _sent(game) == []
    game.run('msg(2, "commsel", "77", "Food", "") msg(2, "commsel", "78", "Food", "")')
    assert game.eval("CON.shown") == 1
    # Cleared here afterwards: that is this player's doing.
    game.run('CON.name = "None" CON:OnCommitteeChanged(true) CON.name = "Food" CON:OnCommitteeChanged(true)')
    assert _sent(game) == ["commsel|77|None|Food | x".replace(" | ", " %7C "), "commsel|77|Food|Food %7C x"]
