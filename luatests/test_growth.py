"""growth.lua: a human grown in a Lazarus rack is the same for everyone (user
2026-12-19: one player started a growth, the others did not see it). The pod
grows in one game; the others hold theirs (native.gate) and show that game's
state, which goes as the game's own text (native.text). Here tables stand for
the racks, pods and seeds, and for the DLL."""

SETUP = r'''
sent, logs, ROLE, now, PEERS = {}, {}, "host", 0, 1
RACKS, PODS, BYID, Q = {}, {}, {}, { r = {}, p = {} }
HOLDS, WARDS, WARDN, CLEARS, TOLD, UNPAIRED, REFUSE, HOLD_WHY, SETS = {}, {}, 0, 0, {}, 0, {}, nil, {}
events, addr = {}, 100
local EVENTS = { "OnTargetProfessionChanged", "OnGrowingStarted", "OnGrowCancelled", "OnTraitsChanged", "OnPropertiesChanged",
    "OnPropertiesUpdated", "OnGrowTimerChanged" }
local function thing(id, f)
    addr = addr + 1
    local o = { id = id, f = f, alive = true, addr = addr }
    function o:IsValid() return self.alive end
    function o:GetAddress() return self.addr end
    BYID[id] = o
    return o
end
function rack(id, own, paused)
    local r = thing(id, { bPaused = paused == false and "False" or "True" })
    r.own, r.can = own, true
    function r:K2_GetActorLocation() return { own = self.own } end
    function r:GetAttachedPOD() return self.pod end
    function r:CanBegin() return self.can end
    RACKS[#RACKS + 1] = r
    return r
end
POD0 = { TargetProfession = "None", bHasGrowingStarted = "False", TotalGrowTimer = "0.000000", GrowTimer = "0.000000",
    HumanProgressTimerCurrent = "()", ProcessingItemsCurrent = "()", HumanPropertiesCurrent = "()",
    HumanPropertyMultipliersCurrent = "()", TraitsCurrent = "()", ConsumedItems = "()", TraitRandomState = "0", GrowSeed = "0",
    bHasHumanCurrent = "False", HumanId = "" }
function seed(p) p.seed = thing(p.id .. "seed", {}) return p.seed end
function pod(id, r, withSeed, f)
    local t = {}
    for k, v in pairs(POD0) do t[k] = v end
    for k, v in pairs(f or {}) do t[k] = v end
    local p = thing(id, t)
    if withSeed ~= false then seed(p) end
    function p:GetSeed() return self.seed end
    function p:Simulate()
        assert(self.seed and self.seed.alive or tonumber(self.f.GrowTimer) <= 0, "Simulate would never end")
        events[#events + 1] = "Simulate"
    end
    function p:OnPersistentActorPostLoad(v) events[#events + 1] = "PostLoad" .. v end
    for _, e in ipairs(EVENTS) do p[e] = { Broadcast = function(_, o) assert(o == p) events[#events + 1] = e end } end
    setmetatable(p, { __index = function(_, k) if k == "bHasGrowingStarted" then return t.bHasGrowingStarted == "True" end end })
    if r then r.pod = p end
    PODS[#PODS + 1] = p
    return p
end
-- The DLL tells of it at the next tick.
function heard(o, made) local k = o.GetSeed and "p" or "r" Q[k][#Q[k] + 1] = { o, made or false } end
local function here(list) local out = {} for _, o in ipairs(list) do if o.alive and not o.away then out[#out + 1] = o end end return out end
package.loaded.native = {
    fieldsOn = true, liveOn = true,
    text = {
        get = function(o, name) local v = o.f[name] if v == nil then return nil, "no such value" end return v end,
        set = function(o, name, v)
            if REFUSE[name] then return nil, "does not take" end
            assert(name ~= "GrowTimer" or tonumber(v) <= 0 or (o.seed and o.seed.alive), "a timer above 0 without a seed")
            o.f[name] = v SETS[#SETS + 1] = name return true
        end,
    },
    fields = function(class) return class:find("Rack", 1, true) and "r" or "p" end,
    changed = function(w, fn) local q = Q[w] Q[w] = {} for _, e in ipairs(q) do fn(e[1], e[2]) end end,
    all = function(class) return here(class == "VoyageLazarusRack" and RACKS or PODS) end,
    gate = {
        hold = function(path, p, r, field)
            assert(path == "/Script/Voyage.VoyageLazarusPOD:FeedHuman" and field == "bPaused")
            if HOLD_WHY then return nil, HOLD_WHY end
            HOLDS[#HOLDS + 1] = p.id .. ">" .. r.id return true
        end,
        ward = function(s, p, field) assert(field == "GrowTimer" and s == p.seed) WARDS[#WARDS + 1] = p.id WARDN = WARDN + 1 return true end,
        clear = function() HOLDS, WARDS, CLEARS = {}, {}, CLEARS + 1 end,
        told = function() local t = TOLD TOLD = {} return 0, UNPAIRED, table.unpack(t) end,
    },
}
package.loaded.boxes = {
    idOfActor = function(o) return o.id end,
    actorOf = function(id) local o = BYID[id] return o and o.alive and not o.away and o or nil end,
}
package.loaded.props = { wire = function(id) return id end }
package.loaded.zone = { ownsAt = function(l) return l.own end }
local function line(...) local t = table.pack(...) local o = {} for i = 1, t.n do if t[i] ~= nil then o[#o + 1] = tostring(t[i]) end end return table.concat(o, "|") end
package.loaded.growth = nil    -- a second start in one test: a module of its own
G = require("growth")
G.init({ HOST = 1, send = function(...) sent[#sent + 1] = line(...) end, sendHost = function(...) sent[#sent + 1] = "H:" .. line(...) end,
         sendTo = function(to, ...) sent[#sent + 1] = to .. ":" .. line(...) end },
    { role = function() return ROLE end }, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end,
    { count = function() return PEERS end })
function msg(from, ...) local m = { ... } table.insert(m, 2, "1") m.from = from return G.handle(m) end
function tick(dt) now = now + (dt or 1) G.tick(now) end
function clear() sent, logs, events, SETS = {}, {}, {}, {} end
'''
GROWING = '{ bHasGrowingStarted = "True", GrowTimer = "50.000000", TotalGrowTimer = "10.000000" }'


def _start(game, world, role="host"):
    game.run(SETUP)
    game.run(f'ROLE = "{role}"')
    game.run(world)
    game.run("tick() clear()")


def _list(game, name):
    return list(game.eval(name).values())


def test_what_is_there_at_the_start_is_not_sent_and_other_messages_are_not_taken(game):
    _start(game, 'R = rack("R1", true) P = pod("7", R)')
    game.run("tick()")
    assert _list(game, "sent") == []
    assert game.eval('msg(2, "comm", "c", "x")') is False and game.eval('msg(2, "grow", "r", "R1", "c")') is True


def test_a_pause_set_here_goes_to_the_others_in_the_tick_the_dll_tells_it(game):
    _start(game, 'R = rack("R1", true) P = pod("7", R)')
    game.run('R.f.bPaused = "False" heard(R) tick(0.1)')
    assert _list(game, "sent") == ["grow|r|R1|c|bPaused|=False"]
    assert any("rack R1 changed here (bPaused), sent" in line for line in _list(game, "logs"))
    game.run("clear() tick()")
    assert _list(game, "sent") == []


def test_a_pod_in_a_rack_another_game_grows_is_held_and_one_of_this_game_is_not(game):
    _start(game, 'A = rack("R1", true) B = rack("R2", false) pod("7", A) pod("8", B) pod("9", nil, false)')
    assert _list(game, "HOLDS") == ["8>R2"]
    # Every pod with a seed has its timer guarded, whoever grows it.
    assert sorted(_list(game, "WARDS")) == ["7", "8"]
    assert game.eval("CLEARS") == 1
    game.run("tick() tick()")
    assert game.eval("CLEARS") == 1, "set anew although nothing changed"


def test_the_holds_follow_who_grows_and_which_pod_is_in_the_rack(game):
    _start(game, 'A = rack("R1", true) P = pod("7", A)')
    assert _list(game, "HOLDS") == []
    game.run("A.own = false tick()")
    assert _list(game, "HOLDS") == ["7>R1"]
    # A pod put into a rack: held in the tick the DLL tells of the rack, not a second later.
    game.run('B = rack("R2", false) tick() X = pod("8", nil) tick() B.pod = X heard(B) tick(0.1)')
    assert sorted(_list(game, "HOLDS")) == ["7>R1", "8>R2"]
    game.run("A.own = true B.own = true tick()")
    assert _list(game, "HOLDS") == []


def test_a_pod_that_grows_here_is_looked_at_once_a_second_and_only_what_changed_is_sent(game):
    _start(game, f'R = rack("R1", true, false) P = pod("7", R, true, {GROWING})')
    game.run('P.f.GrowTimer = "49.000000" P.f.TotalGrowTimer = "11.000000" tick()')
    assert _list(game, "sent") == ["grow|p|7|c|TotalGrowTimer|=11.000000|GrowTimer|=49.000000"]
    assert _list(game, "logs") == [], "the growth going on is not logged every second"
    game.run('clear() P.f.GrowTimer = "48.500000" tick(0.5)')
    assert _list(game, "sent") == [], "looked at before the second was over"
    game.run("tick(0.5)")
    assert _list(game, "sent") == ["grow|p|7|c|GrowTimer|=48.500000"]
    # Looked at on the DLL's word: the next look is a second after that one.
    game.run('P.f.GrowSeed = "9" heard(P) tick(0.9) clear() P.f.GrowTimer = "47.000000" tick(0.1)')
    assert _list(game, "sent") == []
    game.run("tick()")
    assert _list(game, "sent") == ["grow|p|7|c|GrowTimer|=47.000000"]


def test_a_pod_that_grows_in_another_game_is_not_looked_at_without_the_dlls_word(game):
    _start(game, f'R = rack("R1", false, false) P = pod("7", R, true, {GROWING})')
    game.run('P.f.TargetProfession = "/Game/T.Doctor" tick()')
    assert _list(game, "sent") == []
    game.run("heard(P) tick()")
    assert _list(game, "sent") == ["grow|p|7|c|TargetProfession|=/Game/T.Doctor"]


def test_another_games_state_is_set_told_to_the_screens_and_not_sent_back(game):
    _start(game, 'R = rack("R1", false) P = pod("7", R)', role="guest")
    assert game.eval("WARDN") == 1
    game.run('msg(1, "grow", "r", "R1", "c", "bPaused", "=False")')
    game.run('msg(1, "grow", "p", "7", "c", "bHasGrowingStarted", "=True", "GrowTimer", "=59.000000", "TotalGrowTimer", "=1.000000",'
             ' "HumanPropertiesCurrent", "=((/Game/P.Mind, 1.000000))", "GrowSeed", "=77")')
    assert game.eval("R.f.bPaused") == "False" and game.eval("P.f.GrowTimer") == "59.000000" and game.eval("P.f.GrowSeed") == "77"
    assert _list(game, "events") == ["OnGrowingStarted", "OnPropertiesChanged", "OnPropertiesUpdated", "OnGrowTimerChanged"]
    assert game.eval("WARDN") == 2, "a timer above 0 was written without its guard set in that moment"
    game.run("heard(R) heard(P) tick()")
    assert _list(game, "sent") == []
    # The same again changes nothing and tells nobody.
    game.run('clear() msg(1, "grow", "p", "7", "c", "GrowTimer", "=59.000000")')
    assert _list(game, "SETS") == [] and _list(game, "events") == []


def test_an_empty_value_and_the_separators_come_through(game):
    _start(game, 'R = rack("R1", true) P = pod("7", R, true, { HumanId = "A1" })')
    game.run('P.f.HumanId = "" P.f.ConsumedItems = "((a|b, 2%))" heard(P) tick()')
    assert _list(game, "sent") == ["grow|p|7|c|ConsumedItems|=((a%7Cb, 2%25))|HumanId|="]
    game.run('P.f.HumanId = "x" msg(2, "grow", "p", "7", "f", "HumanId", "=", "ConsumedItems", "=((c%7Cd, 1%25))")')
    assert game.eval("P.f.HumanId") == "" and game.eval("P.f.ConsumedItems") == "((c|d, 1%))"
    # A field that is not shared, a value without its mark: not taken.
    game.run('clear() msg(2, "grow", "p", "7", "c", "GrowSpeed", "=9", "GrowSeed", "5")')
    assert _list(game, "SETS") == []


def test_the_game_that_grows_answers_a_change_with_the_whole_state_and_only_a_change(game):
    _start(game, 'R = rack("R1", true) P = pod("7", R)')
    game.run('msg(2, "grow", "r", "R1", "c", "bPaused", "=False")')
    assert _list(game, "sent") == ["grow|r|R1|f|bPaused|=False"]
    game.run('clear() msg(2, "grow", "p", "7", "c", "TargetProfession", "=/Game/T.Doctor")')
    (line,) = _list(game, "sent")
    assert line.startswith("grow|p|7|f|TargetProfession|=/Game/T.Doctor|bHasGrowingStarted|=False|") and line.endswith("|HumanId|=")
    # Another game's last word is taken and not answered: two games that both
    # think they grow it would answer each other for ever.
    game.run('clear() msg(2, "grow", "r", "R1", "f", "bPaused", "=True")')
    assert game.eval("R.f.bPaused") == "True" and _list(game, "sent") == []
    # Nothing changed: nothing to settle.
    game.run('msg(2, "grow", "r", "R1", "c", "bPaused", "=True")')
    assert _list(game, "sent") == []


def test_a_game_that_does_not_grow_it_takes_a_change_without_answering(game):
    _start(game, 'R = rack("R1", false) P = pod("7", R)', role="guest")
    game.run('msg(3, "grow", "r", "R1", "c", "bPaused", "=False")')
    assert game.eval("R.f.bPaused") == "False" and _list(game, "sent") == []


def test_a_pod_in_no_rack_has_the_hosts_last_word(game):
    _start(game, 'P = pod("7", nil)')
    game.run('msg(2, "grow", "p", "7", "c", "TargetProfession", "=/Game/T.Doctor")')
    assert len(_list(game, "sent")) == 1
    _start(game, 'P = pod("7", nil)', role="guest")
    game.run('msg(3, "grow", "p", "7", "c", "TargetProfession", "=/Game/T.Doctor")')
    assert _list(game, "sent") == []


def test_a_change_not_sent_yet_is_not_lost_under_anothers(game):
    _start(game, 'R = rack("R1", false) P = pod("7", R)', role="guest")
    game.run('P.f.TargetProfession = "/Game/T.Cook" msg(1, "grow", "p", "7", "c", "GrowSeed", "=5")')
    assert _list(game, "sent") == ["grow|p|7|c|TargetProfession|=/Game/T.Cook"]
    assert game.eval("P.f.GrowSeed") == "5" and game.eval("P.f.TargetProfession") == "/Game/T.Cook"


def test_a_timer_above_0_is_never_written_without_the_seed_and_waits_for_it(game):
    _start(game, 'R = rack("R1", false, false) P = pod("7", R, false)', role="guest")
    game.run('msg(1, "grow", "p", "7", "c", "bHasGrowingStarted", "=True", "GrowTimer", "=59.000000", "TotalGrowTimer", "=1.000000")')
    assert game.eval("P.f.GrowTimer") == "0.000000" and game.eval("P.f.bHasGrowingStarted") == "True"
    assert any("pod 7 has no seed here" in line for line in _list(game, "logs"))
    # The timer it does not have is no change made here.
    game.run("clear() heard(P) tick()")
    assert _list(game, "sent") == []
    game.run('msg(1, "grow", "p", "7", "c", "GrowTimer", "=58.000000") seed(P) clear() tick()')
    # Guarded when it is written, and again with the holds set anew for the new seed.
    assert game.eval("P.f.GrowTimer") == "58.000000" and game.eval("WARDN") == 2
    assert _list(game, "sent") == [] and _list(game, "events") == ["OnGrowTimerChanged"]


def test_a_timer_at_0_or_below_is_written_without_a_seed(game):
    _start(game, f'R = rack("R1", false, false) P = pod("7", R, false, {GROWING})', role="guest")
    game.run('P.f.GrowTimer = "0.000000" heard(P) tick() clear()')
    game.run('msg(1, "grow", "p", "7", "c", "GrowTimer", "=-0.980000", "bHasHumanCurrent", "=True", "HumanId", "=A9")')
    assert game.eval("P.f.GrowTimer") == "-0.980000" and game.eval("P.f.bHasHumanCurrent") == "True"


def test_a_timer_the_dll_set_to_0_with_its_seed_is_not_sent_and_comes_back_with_a_seed(game):
    _start(game, f'R = rack("R1", false, false) P = pod("7", R, true, {GROWING})', role="guest")
    # The seed is destroyed; the DLL sets the timer to 0 in that call and says so.
    game.run('P.seed.alive = false P.f.GrowTimer = "0.000000" TOLD = { P } heard(P) tick()')
    assert _list(game, "sent") == []
    assert any("the seed of pod 7 was destroyed while it grew" in line for line in _list(game, "logs"))
    game.run("clear() seed(P) tick()")
    assert game.eval("P.f.GrowTimer") == "50.000000" and _list(game, "sent") == []
    # The human was grown in the other game meanwhile: its timer is the word.
    game.run('P.seed.alive = false P.f.GrowTimer = "0.000000" TOLD = { P } tick()')
    game.run('msg(1, "grow", "p", "7", "c", "GrowTimer", "=-0.500000", "bHasHumanCurrent", "=True") seed(P) tick()')
    assert game.eval("P.f.GrowTimer") == "-0.500000"


def test_a_human_grown_in_another_game_appears_the_way_the_game_loads_one(game):
    _start(game, f'R = rack("R1", false, false) P = pod("7", R, true, {GROWING})', role="guest")
    game.run('msg(1, "grow", "p", "7", "c", "GrowTimer", "=-0.980000", "bHasHumanCurrent", "=True", "HumanId", "=A9", "GrowSeed", "=0")')
    assert _list(game, "events") == ["PostLoad0", "OnGrowTimerChanged"]
    assert any("the human of pod 7 is grown, shown here" in line for line in _list(game, "logs"))
    game.run('clear() msg(1, "grow", "p", "7", "f", "bHasHumanCurrent", "=True", "HumanId", "=A9", "GrowSeed", "=1")')
    assert game.eval("P.f.GrowSeed") == "1" and _list(game, "events") == [], "shown a second time"


def test_a_cancel_and_a_target_from_another_game_renew_the_forecast_only_with_a_seed(game):
    _start(game, f'R = rack("R1", false, false) P = pod("7", R, true, {GROWING})', role="guest")
    game.run('msg(1, "grow", "p", "7", "c", "bHasGrowingStarted", "=False", "GrowTimer", "=0.000000", "TotalGrowTimer", "=0.000000")')
    assert _list(game, "events") == ["OnGrowCancelled", "Simulate"]
    game.run('clear() msg(1, "grow", "p", "7", "c", "TargetProfession", "=/Game/T.Doctor", "GrowSeed", "=12")')
    assert _list(game, "events") == ["OnTargetProfessionChanged", "Simulate"]
    game.run('clear() P.seed.alive = false msg(1, "grow", "p", "7", "c", "TargetProfession", "=None")')
    assert _list(game, "events") == ["OnTargetProfessionChanged"]
    # While it grows the game itself renews the forecast (with the rack's contents).
    _start(game, f'R = rack("R1", false, false) P = pod("7", R, true, {GROWING})', role="guest")
    game.run('msg(1, "grow", "p", "7", "c", "TraitRandomState", "=4", "TraitsCurrent", "=(/Game/T.Calm)")')
    assert _list(game, "events") == ["OnTraitsChanged"]


def test_what_is_said_of_one_not_loaded_here_is_kept_and_put_onto_it_when_it_loads(game):
    _start(game, 'R = rack("R1", false) R.away = true P = pod("7", R) P.away = true', role="guest")
    game.run('msg(1, "grow", "r", "R1", "c", "bPaused", "=False") msg(1, "grow", "p", "7", "c", "GrowSeed", "=4")')
    game.run('msg(1, "grow", "p", "7", "c", "GrowSeed", "=5", "TargetProfession", "=/Game/T.Doctor")')
    assert _list(game, "SETS") == []
    game.run("R.away = false P.away = false heard(R, true) heard(P, true) tick()")
    assert game.eval("R.f.bPaused") == "False" and game.eval("P.f.GrowSeed") == "5" and game.eval("P.f.TargetProfession") == "/Game/T.Doctor"
    assert _list(game, "sent") == [], "what it was told came back as a change made here"
    assert any("rack R1 is loaded here now" in line for line in _list(game, "logs"))


def test_one_loaded_again_is_taken_as_it_is(game):
    _start(game, 'R = rack("R1", false) P = pod("7", R)', role="guest")
    # The same pod as another object, with what this game saved of it: no change made here.
    game.run('P.away = true tick() Q2 = pod("7", R, true, { GrowSeed = "3", TargetProfession = "/Game/T.Cook" }) tick()')
    assert _list(game, "sent") == []
    game.run('Q2.f.GrowSeed = "4" heard(Q2) tick()')
    assert _list(game, "sent") == ["grow|p|7|c|GrowSeed|=4"]


def test_a_newcomer_asks_the_host_until_it_has_answered(game):
    game.run(SETUP)
    game.run('ROLE = "guest" R = rack("R1", false) tick()')
    assert _list(game, "sent") == ["H:growask"]
    game.run("for _ = 1, 6 do tick() end")
    assert _list(game, "sent") == ["H:growask"] * 2
    game.run('clear() msg(2, "growall") for _ = 1, 6 do tick() end')
    assert _list(game, "sent") == ["H:growask"], "an answer that is not the host's was taken for it"
    game.run('clear() msg(1, "growall") for _ = 1, 12 do tick() end')
    assert _list(game, "sent") == []


def test_the_host_answers_with_all_it_has_and_was_told_of(game):
    _start(game, 'R = rack("R1", true, false) P = pod("7", R)')
    game.run('msg(3, "grow", "p", "99", "c", "GrowSeed", "=8") clear() P.f.GrowSeed = "2" msg(2, "growask")')
    lines = _list(game, "sent")
    assert lines[0] == "2:grow|r|R1|f|bPaused|=False" and lines[-1] == "2:growall" and len(lines) == 5
    # What changed here and was not sent yet goes to everyone, before the answer.
    assert lines[1] == "grow|p|7|c|GrowSeed|=2"
    assert lines[2].startswith("2:grow|p|7|f|TargetProfession|=None|") and "|GrowSeed|=2|" in lines[2]
    assert lines[3] == "2:grow|p|99|f|GrowSeed|=8"
    # A guest does not answer.
    _start(game, 'R = rack("R1", true)', role="guest")
    game.run('msg(3, "growask")')
    assert _list(game, "sent") == []


def test_a_value_this_game_does_not_take_is_said_once_and_the_rest_is_set(game):
    _start(game, 'R = rack("R1", false) P = pod("7", R)', role="guest")
    game.run('REFUSE.TargetProfession = true for _ = 1, 3 do msg(1, "grow", "p", "7", "c", "TargetProfession", "=/Game/T.X", "GrowSeed", "=6") end')
    assert game.eval("P.f.GrowSeed") == "6"
    assert len([line for line in _list(game, "logs") if "pod 7 does not take TargetProfession here" in line]) == 1


def test_the_end_of_a_held_call_not_heard_stops_the_sharing_and_lets_go_of_the_pods(game):
    _start(game, 'R = rack("R1", false) P = pod("7", R)', role="guest")
    assert _list(game, "HOLDS") == ["7>R1"]
    game.run('UNPAIRED = 1 tick() R.f.bPaused = "False" heard(R) tick()')
    assert _list(game, "HOLDS") == [] and _list(game, "sent") == []
    assert any("not shared in this game any more" in line for line in _list(game, "logs"))
    assert game.eval('msg(1, "grow", "r", "R1", "c", "bPaused", "=True")') is True and game.eval("R.f.bPaused") == "False"


def test_a_pod_that_cannot_be_held_stops_the_sharing(game):
    game.run(SETUP)
    game.run('ROLE, HOLD_WHY = "guest", "the function cannot be hooked" R = rack("R1", false) P = pod("7", R) tick() tick()')
    assert any("holding a pod that grows in another game: the function cannot be hooked" in line for line in _list(game, "logs"))
    assert _list(game, "HOLDS") == []


def test_alone_or_without_a_session_nothing_is_held_and_nothing_is_read(game):
    _start(game, 'R = rack("R1", false) P = pod("7", R)', role="guest")
    assert _list(game, "HOLDS") == ["7>R1"]
    game.run('PEERS = 0 R.f.bPaused = "False" heard(R) tick()')
    assert _list(game, "HOLDS") == [] and _list(game, "sent") == []
    game.run("PEERS = 1 tick()")
    assert _list(game, "HOLDS") == ["7>R1"]
    game.run('ROLE = "none" tick()')
    assert _list(game, "HOLDS") == []


def test_a_rack_set_running_that_cannot_begin_in_the_game_that_grows_it_is_said(game):
    _start(game, 'R = rack("R1", true) P = pod("7", R)')
    game.run('R.can = false msg(2, "grow", "r", "R1", "c", "bPaused", "=False")')
    assert any("rack R1 was set running by another player, but it cannot begin in this game" in line for line in _list(game, "logs"))
    _start(game, 'R = rack("R1", true) P = pod("7", R)')
    game.run('msg(2, "grow", "r", "R1", "c", "bPaused", "=False")')
    assert not any("cannot begin" in line for line in _list(game, "logs"))


def test_a_left_world_is_forgotten(game):
    _start(game, 'R = rack("R1", false) P = pod("7", R)', role="guest")
    game.run('msg(1, "grow", "p", "99", "c", "GrowSeed", "=8") G.reset()')
    assert _list(game, "HOLDS") == []
    game.run('RACKS, PODS = {}, {} X = pod("99", nil) clear() tick()')
    assert game.eval("X.f.GrowSeed") == "0" and _list(game, "sent") == ["H:growask"]
