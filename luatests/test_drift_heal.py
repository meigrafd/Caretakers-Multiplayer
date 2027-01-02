"""drift.lua's repair: a drifted domain is asked for, sent by the host and taken; net.lua's store whole at a join."""


def _drift(game, slot):
    net = game.require("net")
    net.init("main")
    game.write_in("steam|0|slot|%d|8\n" % slot)
    net.receive()
    game.run('''
        FABS, GHOSTS = {}, {}
        DOORS, DOOR_AT = {}, {}
        OWNER, OWNER_KEY, OWNER_AT = {}, {}, {}
        DRIFT_LOG, TAKEN, EXTRA, HANDLED = {}, {}, {}, {}
        BUILD, BUILD_READY = {}, nil
        package.loaded.bugreport = { note = function() end }
        D = require("drift")
        D.init(package.loaded.net, function(fmt, ...) DRIFT_LOG[#DRIFT_LOG + 1] = string.format(fmt, ...) end, {
            build = function() return FABS, GHOSTS end,
            doors = function() return DOORS, DOOR_AT end,
            machines = function() return OWNER, OWNER_KEY, OWNER_AT end,
            idsReady = function() return true end,
            heal = { doors = {
                take = function(k, v) TAKEN[#TAKEN + 1] = k .. "=" .. v DOORS[k] = v DOOR_AT[k] = os.clock() end,
                extra = function(k, v) EXTRA[#EXTRA + 1] = k .. "=" .. v end,
            }, build = {
                ready = function() return BUILD_READY end,
                take = function(k, v) BUILD[#BUILD + 1] = "take " .. k .. "=" .. v end,
                extra = function(k, v) BUILD[#BUILD + 1] = "extra " .. k .. "=" .. v end,
                done = function() BUILD[#BUILD + 1] = "~done" end,
            } },
            handle = function(f) HANDLED[#HANDLED + 1] = table.concat(f, "|") end,
        })
    ''')
    return net, game.require("drift")


SEQ = [1000]


def _in(game, net, drift, line):
    SEQ[0] += 1
    game.write_in(line.replace("#", str(SEQ[0]), 1) + "\n")
    for m in list(net.receive().values()):
        if m[1] == "sum":
            drift.apply(m)
        elif m[1] == "heal":
            drift.healAsked(m)
        elif m[1] == "healset":
            drift.healSet(m)


def _out(game, kind, third=None):
    out = []
    for line in game.out_lines():
        f = line.split("|")
        if f[0].startswith("@"):
            f = f[1:] + [f[0]]
        if f[0] == kind and (third is None or f[2] == third):
            out.append(f)
    return out


def _vals(game, name):
    return sorted(game.eval(name).values())


def _guest(game):
    net, d = _drift(game, 2)
    d.tick()
    game.clock += d.ARM_DELAY + d.QUIET + 1
    d.tick()
    return net, d


def _differ(game, net, d, times, doors="9:deadbeef", build="0:00000000"):
    for _ in range(times):
        game.clock += d.SEND_EVERY
        d.tick()
        _in(game, net, d, "1>sum|#|%s|%s|0:00000000" % (build, doors))


def test_a_drifted_domain_is_asked_for_once_and_not_again_too_soon(game):
    # One ask per EVERY: the result of a repair is not known sooner.
    net, d = _guest(game)
    _differ(game, net, d, d.CONFIRM - 1)
    assert _out(game, "heal", "doors") == []
    _differ(game, net, d, 1)
    assert len(_out(game, "heal", "doors")) == 1
    _differ(game, net, d, 2)                      # 20 s later: still the one
    assert len(_out(game, "heal", "doors")) == 1
    _differ(game, net, d, 1)
    assert len(_out(game, "heal", "doors")) == 2


def test_no_more_than_tries_asks_and_the_hint_only_then(game):
    # What a repair cannot mend is not asked for ever; and the player is told
    # only when no repair is under way any more.
    net, d = _guest(game)
    _differ(game, net, d, d.CONFIRM)
    assert d.hint() is None and list(d.status().stuck.values()) == []
    assert list(d.status().drifting.values()) == ["doors"]
    _differ(game, net, d, 40)
    assert len(_out(game, "heal", "doors")) == d.HEAL.TRIES
    assert d.hint() == "doors"


def test_a_match_lets_a_later_drift_ask_again(game):
    net, d = _guest(game)
    _differ(game, net, d, 40)
    _differ(game, net, d, 1, doors="0:00000000")
    assert d.hint() is None
    _differ(game, net, d, d.CONFIRM)
    assert len(_out(game, "heal", "doors")) == d.HEAL.TRIES + 1


def test_builds_are_asked_for_and_shown_only_when_the_repair_gave_up(game):
    net, d = _guest(game)
    _differ(game, net, d, d.CONFIRM, doors="0:00000000", build="3:00000001")
    assert len(_out(game, "heal", "build")) == 1
    assert d.hint() is None
    _differ(game, net, d, 40, doors="0:00000000", build="3:00000001")
    assert len(_out(game, "heal", "build")) == d.HEAL.TRIES
    assert d.hint() == "blueprints"


def test_host_sends_its_blueprint_keys_and_they_fold_to_its_digest(game):
    net, d = _drift(game, 1)
    game.run('FABS["/a"] = { key = "k1" } FABS["/b"] = { key = "k1" } FABS["/c"] = { key = "" } GHOSTS["3:7"] = "/g"')
    d.saw(2)
    d.tick()
    game.clock += d.SEND_EVERY
    d.tick()
    _in(game, net, d, "2>heal|#|build")
    got = _entries(game, "build")
    assert got == {"k1": "1", "3%3A7".replace("%3A", ":"): "1"}
    assert d.fold(game.lua.table_from(got)) == _out(game, "sum")[-1][2]
    assert d.fold(d.entries("build")) == _out(game, "sum")[-1][2]


def test_guest_hands_the_blueprint_keys_to_the_build_repair(game):
    net, d = _guest(game)
    game.run('FABS["/a"] = { key = "mine" } GHOSTS["3:7"] = "/g" GHOSTS["same"] = "/s"')
    game.clock += d.SAMPLE_EVERY
    d.tick()
    game.clock += d.QUIET + 1
    d.tick()
    # Not ready (a blueprint from the save is being renamed): nothing is touched.
    game.run('BUILD_READY = "renaming"')
    _in(game, net, d, "1>healset|#|build|1|1|same=1;1:2=1")
    assert _vals(game, "BUILD") == []
    game.run('BUILD_READY = nil')
    _in(game, net, d, "1>healset|#|build|1|1|same=1;1:2=1")
    # done comes last: the keys to ask for are all known then.
    assert list(game.eval("BUILD").values())[-1] == "~done"
    assert _vals(game, "BUILD") == ["extra 3:7=1", "extra mine=1", "take 1:2=1", "~done"]


def test_entries_are_not_taken_in_a_world_that_does_not_compare_yet(game):
    # The answer to an ask from the world before: the names here are not final.
    net, d = _guest(game)
    d.worldLeft()
    d.tick()
    _in(game, net, d, "1>healset|#|build|1|1|1:2=1")
    _in(game, net, d, "1>healset|#|doors|1|1|a=2")
    assert _vals(game, "BUILD") == [] and _vals(game, "TAKEN") == []


def _entries(game, kind, slot=2):
    got = {}
    for f in _out(game, "healset", kind):
        assert f[-1] == "@%d" % slot
        for e in (f[5] if len(f) > 6 else "").split(";"):
            if e:
                k, v = e.split("=", 1)
                got[k] = v
    return got


def test_host_answers_with_the_entries_its_digest_folds(game):
    net, d = _drift(game, 1)
    game.run('DOORS = { ["/old"] = "2" } DOOR_AT = { ["/old"] = os.clock() }')
    game.clock += 50
    d.saw(2)
    d.tick()
    game.clock += d.SAMPLE_EVERY
    game.run('DOORS["/a"] = "2" DOORS["/b"] = "0" DOOR_AT["/a"] = os.clock() DOOR_AT["/b"] = os.clock()')
    d.tick()
    # Changing here: not answered.
    _in(game, net, d, "2>heal|#|doors")
    assert _out(game, "healset") == []
    game.clock += d.SEND_EVERY
    d.tick()
    _in(game, net, d, "2>heal|#|doors")
    got = _entries(game, "doors")
    assert got == {"/a": "2", "/b": "0"}          # not the door from before the guest came
    lua = game.lua.table_from(got)
    doors_sum = [f for f in _out(game, "sum")][-1][3]
    assert d.fold(lua) == doors_sum


def test_many_entries_go_in_parts_and_odd_characters_survive(game, tmp_path, monkeypatch):
    net, d = _drift(game, 1)
    d.saw(2)
    game.run('D.HEAL.PART = 200 for i = 1, 40 do local k = "/Game/Map/Some/Long/Door/Path.Door_" .. i DOORS[k] = "2" DOOR_AT[k] = os.clock() end '
             'DOORS["/a;b=c%d|e"] = "2" DOOR_AT["/a;b=c%d|e"] = os.clock()')
    d.tick()
    game.clock += d.SEND_EVERY
    d.tick()
    _in(game, net, d, "2>heal|#|doors")
    parts = _out(game, "healset", "doors")
    assert len(parts) > 5 and [p[3] for p in parts] == [str(i + 1) for i in range(len(parts))]
    assert all(p[4] == str(len(parts)) and len(p[5]) <= 200 for p in parts)
    # The same lines at a guest.
    from conftest import Game
    gdir = tmp_path / "guest"
    gdir.mkdir()
    monkeypatch.chdir(gdir)
    g = Game(gdir)
    gnet, gd = _guest(g)
    for p in parts:
        _in(g, gnet, gd, "1>healset|#|" + "|".join(p[2:6]))
    taken = _vals(g, "TAKEN")
    assert len(taken) == 41 and "/a;b=c%d|e=2" in taken
    assert any("repaired from the host: 41 taken" in l for l in g.eval("DRIFT_LOG").values())


def test_guest_takes_what_differs_and_hands_on_what_only_it_has(game):
    net, d = _guest(game)
    game.run('DOORS = { a = "0", c = "2", same = "2" } DOOR_AT = { a = 1, c = 1, same = 1 }')
    game.clock += d.SAMPLE_EVERY
    d.tick()
    game.clock += d.QUIET + 1
    d.tick()
    _in(game, net, d, "3>healset|#|doors|1|1|a=2;b=0;same=2")       # not from the host
    assert _vals(game, "TAKEN") == []
    _in(game, net, d, "1>healset|#|doors|1|1|a=2;b=0;same=2")
    assert _vals(game, "TAKEN") == ["a=2", "b=0"]
    assert _vals(game, "EXTRA") == ["c=2"]


def test_the_store_comes_whole_once_and_is_only_noted(game):
    # What the host changed before this game came is in the save: noted with
    # its version, not done again. No kind of the store is compared before.
    net, d = _guest(game)
    _differ(game, net, d, 1)
    assert len(_out(game, "heal", "*")) == 1
    checks = d.status().checks
    _in(game, net, d, "1>sum|#|-|-|-|" + "|".join(["7:00000007"] * len(net.STATE_KINDS)))
    assert d.status().checks == checks                           # not primed: not compared
    _in(game, net, d, "1>healset|#|doorstate|1|1|/Door.A=2~5.1|p")
    assert dict(net.stateEntries("doorstate").items()) == {"/Door.A": "2~5.1"}
    assert _vals(game, "HANDLED") == []
    # Asked again only until every kind has come.
    _differ(game, net, d, 4)
    assert len(_out(game, "heal", "*")) == 2
    for kind in net.STATE_KINDS.values():
        _in(game, net, d, "1>healset|#|%s|1|1||p" % kind)
    _differ(game, net, d, 10)
    assert len(_out(game, "heal", "*")) == 2


def test_a_store_kind_is_mended_by_the_stores_rule(game):
    net, d = _guest(game)
    for kind in net.STATE_KINDS.values():
        _in(game, net, d, "1>healset|#|%s|1|1|%s|p" % (kind, "/Door.A=2~5.1" if kind == "doorstate" else ""))
    net.send("doorstate", "/Door.B", "2")                         # this game's own word, 6.2
    mark = dict(net.stateEntries("doorstate").items())["/Door.B"].split("~")[1]
    top = net.stateTop()
    # The host has a newer word for A, an older one for B, none for C.
    net.send("doorstate", "/Door.C", "0")
    before = len(_out(game, "doorstate"))
    _in(game, net, d, "1>healset|#|doorstate|1|1|/Door.A=0~9.1;/Door.B=0~1.1")
    assert _vals(game, "HANDLED") == ["doorstate|1|/Door.A|0"]
    assert dict(net.stateEntries("doorstate").items())["/Door.A"] == "0~9.1"
    again = _out(game, "doorstate")[before:]
    assert sorted(f[2] for f in again) == ["/Door.B", "/Door.C"]
    assert all(f[-1] == "@*R" for f in again)
    assert [f for f in again if f[2] == "/Door.B"][0][4] == "~" + mark     # the version it had
    assert net.stateTop() == max(top + 1, 9)


def test_host_sends_its_whole_store_for_a_guest_that_came_later(game):
    net, d = _drift(game, 1)
    net.send("doorstate", "/Door.Old", "2")
    game.clock += 100
    d.saw(2)
    _in(game, net, d, "2>heal|#|*")
    sets = _out(game, "healset")
    assert sorted(f[2] for f in sets) == sorted(net.STATE_KINDS.values())
    assert all(f[-2] == "p" and f[-1] == "@2" for f in sets)
    assert [f[5] for f in sets if f[2] == "doorstate"] == ["/Door.Old=2~1.1"]
    # And its digest for the kind is the whole store's, with no cutoff.
    game.clock += d.SEND_EVERY
    d.tick()
    i = 2 + list(d.DOMAINS.values()).index("doorstate") + 1
    assert _out(game, "sum")[-1][i - 1].startswith("1:")


def test_blueprints_of_the_save_are_not_compared(game):
    """Each game lists those it has loaded, by where its player is: reports 20261217 to
    20270101 had the ERROR "from the save and not at the host: kept" for it."""
    net, d = _drift(game, 1)
    game.run('FABS["/a"] = { key = "k1" }')
    d.tick()
    alone = d.entries("build")
    game.run('FABS["/s"] = { key = "-9223372029066756095" } GHOSTS["-9223372029066756094"] = "/g"')
    assert dict(d.entries("build")) == dict(alone) == {"k1": "1"}
    d.saw(2)
    game.clock += d.QUIET + 1
    d.tick()
    game.clock += d.SEND_EVERY
    d.tick()
    assert _out(game, "sum")[-1][2] == d.fold(alone)
