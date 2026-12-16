"""drift.lua: ledger digests, sent by the host, compared by each guest (needle idea 7, detection only)."""
from conftest import SCRIPTS


def _drift(game, slot, ids_ready=True):
    net = game.require("net")
    net.init("main")
    game.write_in("steam|0|slot|%d|8\n" % slot)
    net.receive()
    game.run('''
        FABS, GHOSTS = {}, {}
        DOORS, DOOR_AT = {}, {}
        OWNER, OWNER_KEY, OWNER_AT = {}, {}, {}
        IDS_READY = %s
        DRIFT_LOG = {}
        NOTES = {}
        package.loaded.bugreport = { note = function(s) NOTES[#NOTES + 1] = s end }
        D = require("drift")
        D.init(package.loaded.net, function(fmt, ...) DRIFT_LOG[#DRIFT_LOG + 1] = string.format(fmt, ...) end, {
            build = function() return FABS, GHOSTS end,
            doors = function() return DOORS, DOOR_AT end,
            machines = function() return OWNER, OWNER_KEY, OWNER_AT end,
            idsReady = function() return IDS_READY end,
        })
    ''' % ("true" if ids_ready else "false"))
    return net, game.require("drift")


def _sums(game, slot=None):
    out = []
    for line in game.out_lines():
        f = line.split("|")
        if f[0].startswith("@") and f[1] == "sum" and (slot is None or f[0] == "@%d" % slot):
            out.append(f)
    return out


def _log(game):
    return list(game.eval("DRIFT_LOG").values())


def _door(game, path, state, at=None):
    game.run('DOORS["%s"] = %s DOOR_AT["%s"] = %r' % (path, '"%s"' % state, path, game.clock if at is None else at))


def _feed(game, net, drift, fields, seq=[100]):
    seq[0] += 1
    game.write_in("1>sum|%d|%s\n" % (seq[0], "|".join(fields)))
    for m in net.receive().values():
        if m[1] == "sum":
            drift.apply(m)


def test_fnv_and_digest_ignore_order(game):
    _, d = _drift(game, 1)
    # FNV-1a 32-bit reference values.
    assert d.fnv("") == 0x811c9dc5
    assert d.fnv("a") == 0xe40c292c
    assert d.fnv("foobar") == 0xbf9cf968
    d.saw(2)
    game.run('DOORS = { a = "1", b = "0", c = "2" } DOOR_AT = { a = 1e9, b = 1e9, c = 1e9 }')
    game.clock += d.QUIET + 1
    d.tick()
    first = _sums(game, 2)[-1][4]
    assert first == "3:%08x" % (d.fnv("a=1") ^ d.fnv("b=0") ^ d.fnv("c=2"))
    # The same entries put in another order: the same digest.
    game.run('DOORS = {} DOORS.c = "2" DOORS.a = "1" DOORS.b = "0"')
    game.clock += d.SEND_EVERY
    d.tick()
    assert _sums(game, 2)[-1][4] == first


def test_host_sends_per_guest_with_its_join_cutoff(game):
    net, d = _drift(game, 1)
    _door(game, "/Game/A.Door1", "1", at=game.clock - 50)   # before the guest came
    d.saw(2)
    game.clock += 1
    _door(game, "/Game/A.Door2", "0")
    game.run('OWNER["/Game/A.Recycler"] = 3 OWNER_KEY["/Game/A.Recycler"] = "g3x1_-77" OWNER_AT["/Game/A.Recycler"] = %r' % game.clock)
    game.clock += d.QUIET + 1
    d.tick()
    sums = _sums(game, 2)
    assert len(sums) == 1
    # After these come the digests of net.lua's store, one per kind.
    _, kind, _, b, doors, machines = sums[0][:6]
    assert b == "0:00000000"
    # Door1 was last changed before slot 2 joined: its save has it, its ledger not.
    assert doors == "1:%08x" % d.fnv("/Game/A.Door2=0")
    # By wire id, not by path (a machine built this session has a path of its own in each game).
    assert machines == "1:%08x" % d.fnv("g3x1_-77=3")
    # A guest that comes now has both doors from the save: none of them counts.
    d.saw(3)
    game.clock += d.SEND_EVERY
    d.tick()
    assert _sums(game, 3)[-1][4] == "0:00000000" and _sums(game, 3)[-1][5] == "0:00000000"
    assert _sums(game, 2)[-1][4] == doors


def test_host_marks_a_moving_domain(game):
    _, d = _drift(game, 1)
    d.saw(2)
    game.clock += d.QUIET + 1
    d.tick()                     # first sample: nothing changed yet
    assert _sums(game, 2)[-1][4] == "0:00000000"
    _door(game, "/Game/A.Door1", "1")
    game.clock += d.SEND_EVERY
    d.tick()                     # the sample sees the change: doors are moving
    assert _sums(game, 2)[-1][4] == "-"
    assert _sums(game, 2)[-1][3] == "0:00000000"
    game.clock += d.SEND_EVERY
    d.tick()
    assert _sums(game, 2)[-1][4] == "1:%08x" % d.fnv("/Game/A.Door1=1")


def _armed_guest(game, slot=2):
    net, d = _drift(game, slot)
    d.tick()                     # the first tick in a settled world arms it
    game.clock += d.ARM_DELAY + d.QUIET + 1
    d.tick()
    return net, d


def test_guest_counts_drift_only_after_consecutive_mismatches(game):
    net, d = _armed_guest(game)
    _door(game, "/Game/A.Door1", "1", at=0)
    game.clock += d.QUIET + 1
    d.tick()
    game.clock += d.QUIET + 1
    d.tick()
    same = "1:%08x" % d.fnv("/Game/A.Door1=1")
    other = "1:%08x" % d.fnv("/Game/A.Door1=0")
    _feed(game, net, d, ["0:00000000", same, "0:00000000"])
    assert d.status()["state"] == "ok"
    for i in range(d.CONFIRM - 1):
        _feed(game, net, d, ["0:00000000", other, "0:00000000"])
        assert d.status()["state"] == "ok"
    assert d.hint() is None
    _feed(game, net, d, ["0:00000000", other, "0:00000000"])
    st = d.status()
    assert st["state"] == "drift" and list(st["drifting"].values()) == ["doors"] and st["episodes"] == 1
    assert d.hint() == "doors"
    assert any("has drifted apart from host" in l for l in _log(game))
    assert list(game.eval("NOTES").values()) == ["doors has drifted apart from the host"]
    assert "DRIFTED" in d.describe()
    # The hint is a setting; the status is not.
    d.hints = False
    assert d.hint() is None and d.status()["state"] == "drift"
    d.hints = True
    # A match ends it.
    _feed(game, net, d, ["0:00000000", same, "0:00000000"])
    assert d.status()["state"] == "ok" and d.hint() is None
    assert any("matches host again" in l for l in _log(game))


def test_a_match_between_mismatches_starts_the_count_over(game):
    net, d = _armed_guest(game)
    other = "1:00000001"
    for _ in range(d.CONFIRM - 1):
        _feed(game, net, d, [other, "0:00000000", "0:00000000"])
    _feed(game, net, d, ["0:00000000", "0:00000000", "0:00000000"])
    for _ in range(d.CONFIRM - 1):
        _feed(game, net, d, [other, "0:00000000", "0:00000000"])
    assert d.status()["state"] == "ok"


def test_guest_skips_while_its_own_ledger_moves_or_the_host_says_dash(game):
    net, d = _armed_guest(game)
    other = "1:00000001"
    for _ in range(d.CONFIRM + 2):
        _feed(game, net, d, ["0:00000000", "-", "0:00000000"])
    assert d.status()["checks"] == 2 * (d.CONFIRM + 2)
    # Its own door changed: doors are not compared for QUIET s.
    _door(game, "/Game/A.Door9", "1")
    for _ in range(d.CONFIRM + 2):
        _feed(game, net, d, ["0:00000000", other, "0:00000000"])
    assert d.status()["state"] == "ok" and d.status()["mismatches"] == 0
    game.clock += d.QUIET + 1
    _feed(game, net, d, ["0:00000000", other, "0:00000000"])
    assert d.status()["mismatches"] == 1


def test_guest_waits_for_the_world_and_the_id_map(game):
    net, d = _drift(game, 2, ids_ready=False)
    _feed(game, net, d, ["1:00000001", "0:00000000", "0:00000000"])
    assert d.status()["checks"] == 0
    d.tick()
    game.clock += d.ARM_DELAY + 1
    for _ in range(d.CONFIRM + 1):
        _feed(game, net, d, ["1:00000001", "0:00000000", "0:00000000"])
    assert d.status()["checks"] == 0 and d.status()["state"] == "wait"
    game.run("IDS_READY = true")
    for _ in range(d.CONFIRM):
        _feed(game, net, d, ["1:00000001", "0:00000000", "0:00000000"])
    assert d.status()["state"] == "drift"
    assert d.hint() == "blueprints"
    # Only the host's line counts.
    d.worldLeft()
    assert d.status()["state"] == "none" and d.hint() is None


def test_digests_agree_between_host_and_guest_for_the_same_ledgers(game):
    # The same ledgers in two shapes: the host's own blueprint and a ghost
    # here, the guest's real copy; a door state as hook text and as wire text.
    net, d = _drift(game, 1)
    game.run('''
        FABS["/Game/P.Fab_1"] = { key = "h-100" }
        GHOSTS["g2x5_-200"] = "/Game/P.Ghost_7"
        DOORS["/Game/P.Door"] = tostring(1)
        DOOR_AT["/Game/P.Door"] = 0
        OWNER["/Game/P.Mill"] = 2 OWNER_KEY["/Game/P.Mill"] = "-300" OWNER_AT["/Game/P.Mill"] = 0
    ''')
    d.saw(2)
    # Changed after the guest came, so the cutoff keeps them.
    game.run("DOOR_AT['/Game/P.Door'] = os.clock() OWNER_AT['/Game/P.Mill'] = os.clock()")
    d.tick()
    game.clock += d.QUIET + 1
    d.tick()
    game.clock += d.SEND_EVERY
    d.tick()
    host = _sums(game, 2)[-1][3:]
    assert "-" not in host and host[0].startswith("2:") and host[1].startswith("1:") and host[2].startswith("1:")
    # The guest's world, in its shapes.
    game.run('''
        FABS = { ["/Game/P.Fab_C_99"] = { key = "g2x5_-200" }, ["/Game/P.Fab_C_3"] = { key = "h-100", copy = true } }
        GHOSTS = {}
        DOORS = { ["/Game/P.Door"] = "1" }
        OWNER = { ["/Game/P.Mill_C_55"] = 2 } OWNER_KEY = { ["/Game/P.Mill_C_55"] = "-300" }
        D.reset()
    ''')
    game.write_in("steam|0|slot|2|8\n")
    net.receive()
    assert not net.isHost()
    d.tick()
    game.clock += d.ARM_DELAY + d.QUIET + 1
    d.tick()
    for _ in range(d.CONFIRM + 1):
        _feed(game, net, d, host)
    st = d.status()
    assert st["state"] == "ok" and st["mismatches"] == 0 and st["checks"] == 3 * (d.CONFIRM + 1)   # the store's kinds wait for the host's store


def test_build_counts_a_key_once_and_machines_name_an_own_early_claim(game):
    _, d = _drift(game, 1)
    game.run('''
        FABS["/a"] = { key = "k1" } FABS["/b"] = { key = "k1" } FABS["/c"] = { key = "" }
        GHOSTS["k1"] = "/g" GHOSTS["k2"] = "/h"
        OWNER["/m"] = "me"
    ''')
    d.saw(2)
    game.clock += d.QUIET + 1
    game.run("OWNER_AT['/m'] = os.clock()")
    d.tick()
    f = _sums(game, 2)[-1]
    # Folded as entries ("key=1"), so the repair can send them (M.fold).
    assert f[3] == "2:%08x" % (d.fnv("k1=1") ^ d.fnv("k2=1"))
    assert f[3] == d.fold(d.entries("build"))
    # The slot when known; the path when the wire id is not.
    assert f[5] == "1:%08x" % d.fnv("/m=1")


def test_forget_reset_and_host_status(game):
    _, d = _drift(game, 1)
    d.saw(2)
    d.saw(3)
    d.saw(1)    # the host is no guest
    d.saw(9)
    st = d.status()
    assert st["state"] == "host" and st["guests"] == 2
    d.forget(3)
    assert d.status()["guests"] == 1
    d.tick()
    assert "host, sending totals to 1 guests" in d.describe()
    d.reset()
    assert d.status()["guests"] == 0


def _machines_host(game):
    """machines.lua on the host with one fake recycler (wire id "-300")."""
    game.run('''
        local function name(s) return { ToString = function() return s end } end
        MILL = { IsValid = function() return true end,
                 GetFullName = function() return "BP_Recycler_C /Game/P.Mill" end,
                 GetFName = function() return name("Mill") end }
        local comp = { IsValid = function() return true end, GetOwner = function() return MILL end }
        SENT = {}
        local fakeNet = setmetatable({ send = function(...) SENT[#SENT + 1] = { ... } end }, { __index = package.loaded.net })
        MACH = require("machines")
        MACH.init(fakeNet, function() end, function() return nil end, os.clock,
            { findById = function(id) if id == "-300" then return comp end end, wire = function(id) return id end,
              parkIfUnsure = function() return false end },
            { idOfActor = function() return "-300" end }, true)
        D.init(package.loaded.net, function() end, {
            build = function() return {}, {} end, doors = function() return {}, {} end,
            machines = MACH.ledger, idsReady = function() return true end,
        })
    ''')
    return game.require("machines")


def test_a_reclaim_by_the_same_owner_after_a_join_counts_for_that_guest(game):
    # Guest 3 took the mill before guest 2 came; it takes it again after. The
    # host's owner does not change, but guest 2 gets that claim (and the
    # host's mown) and now has the entry: the host's digest for it must too.
    _, d = _drift(game, 1)
    m = _machines_host(game)
    m.handle(game.eval('{ "recin", 1, "-300", from = 3 }'))
    game.clock += 5
    d.saw(2)
    game.clock += d.QUIET + 1
    d.tick()
    assert _sums(game, 2)[-1][5] == "0:00000000"     # in guest 2's save, not its ledger
    game.clock += 1
    m.handle(game.eval('{ "recin", 2, "-300", from = 3 }'))
    assert game.eval('SENT[#SENT][1]') == "mown"       # every guest hears it again
    game.clock += d.SEND_EVERY
    d.tick()
    assert _sums(game, 2)[-1][5] == "1:%08x" % d.fnv("-300=3")


def test_a_guest_back_after_a_world_change_gets_a_new_cutoff(game):
    _, d = _drift(game, 1)
    d.saw(2)
    d.hello(2)                    # a first join: no save yet, the moment it came stays
    game.clock += 1
    _door(game, "/Game/A.Door1", "1")
    d.savedFor(2)
    d.hello(2)                    # a late copy of the hellos that led to the save
    game.clock += d.QUIET + 1
    d.tick()
    assert _sums(game, 2)[-1][4] == "1:%08x" % d.fnv("/Game/A.Door1=1")
    # The host changes world; the guest dropped its ledgers on the way out and
    # comes back from the title screen: no leave, no new peer, only a hello.
    game.clock += 60
    d.saw(2)                      # setPlayer's onPlayer again: no change
    d.hello(2)
    game.clock += d.SEND_EVERY
    d.tick()
    assert _sums(game, 2)[-1][4] == "0:00000000"
    game.clock += 1
    _door(game, "/Game/A.Door2", "0")
    game.clock += d.SEND_EVERY
    d.tick()
    game.clock += d.SEND_EVERY
    d.tick()
    assert _sums(game, 2)[-1][4] == "1:%08x" % d.fnv("/Game/A.Door2=0")
    # Once per round: the next hello without a new save changes nothing.
    game.clock += 60
    d.hello(2)
    game.clock += d.SEND_EVERY
    d.tick()
    assert _sums(game, 2)[-1][4] == "1:%08x" % d.fnv("/Game/A.Door2=0")


def test_lobby_tells_drift_of_saves_and_hellos():
    lobby = (SCRIPTS / "lobby.lua").read_text(encoding="utf-8")
    assert 'require("drift").savedFor(id)' in lobby
    assert 'require("drift").hello(from)' in lobby


def test_every_language_has_the_drift_texts():
    src = (SCRIPTS / "text.lua").read_text(encoding="utf-8")
    langs = src.count("player_n = ")
    assert langs >= 13
    for key in ("drift_hint", "drift_mark", "drift_build", "drift_doors", "drift_machines"):
        assert src.count(key + " = ") == langs, key


def test_main_and_the_ledgers_are_wired():
    main = (SCRIPTS / "main.lua").read_text(encoding="utf-8")
    inbox = (SCRIPTS / "inbox.lua").read_text(encoding="utf-8")
    early = inbox[inbox.index("local EARLY_SKIP"):inbox.index("}", inbox.index("local EARLY_SKIP"))]
    assert "sum = true" in early
    counted = next(l for l in inbox.splitlines() if l.startswith("local COUNTED"))
    assert "sum = true" in counted
    frame = next(l for l in inbox.splitlines() if l.startswith("local FRAME_KINDS"))
    assert "sum" not in frame
    assert 'if msg[1] == "sum" then drift.apply(msg) return end' in main
    for call in ("drift.saw(id)", "drift.forget(id)", "drift.reset()", "drift.worldLeft()", 'timed("drift", drift.tick)',
                 "build = build.ledger, machines = machines.ledger", "heal = { build = build.heal, machines = machines.heal }",
                 'if msg[1] == "heal" then drift.healAsked(msg) return end', 'if msg[1] == "healset" then drift.healSet(msg) return end'):
        assert call in main, call
    # The settle gate comes first: a guest still loading compares nothing.
    assert main.index('if role == "guest" and not guestSettled(inWorld)') < main.index('if msg[1] == "sum"')
    assert 'addState("drift", drift.describe)' in (SCRIPTS / "reportstate.lua").read_text(encoding="utf-8")
    for name in ("build.lua", "doors.lua", "machines.lua"):
        assert "function M.ledger()" in (SCRIPTS / name).read_text(encoding="utf-8"), name
    # Not a state stream: reliable and in order with the changes it sums up.
    session = (SCRIPTS.parent.parent.parent / "coopnet" / "session.py").read_text(encoding="utf-8")
    assert 'b"sum"' not in session


def test_own_overview_row_says_out_of_sync(game):
    net, d = _armed_guest(game, 2)
    game.require("latency")
    game.run('''
        package.loaded.latency.init(package.loaded.net, function() end)
        FAKE_LOBBY = { players = { [1] = { name = "Hanna" }, [2] = { name = "Anna" } },
            nameOf = function(slot) local p = FAKE_LOBBY.players[slot] return p and p.name end }
        OV = require("overview")
        OV.init(package.loaded.net, FAKE_LOBBY, function() return 0 end)
    ''')
    ov = game.require("overview")
    assert "out of sync" not in ov.row(2)
    for _ in range(d.CONFIRM):
        _feed(game, net, d, ["0:00000000", "0:00000000", "1:00000001"])
    game.clock += ov.REFRESH + 0.1
    assert ov.row(2).endswith("out of sync")
    assert "out of sync" not in ov.row(1)
    assert d.hint() == "machines"
