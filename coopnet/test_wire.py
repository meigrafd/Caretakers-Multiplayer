"""State streams unreliable (P1), the frame codec and pacing (P2), and
Nagle's flag for events (P23)."""
import time
import zlib

import pytest

import session
import wire
from test_session import MemLink, Wire, _table


# --- codec ----------------------------------------------------------------

POS = b"*2pos|8812|1532.104|-10234.5|22011.7|210.3|91.5|id4400018822|132.5|-44.0|40.0|88.5|350|0|0|-|0"


def test_round_trip_with_the_dictionary():
    frame = b"\n".join([POS, POS.replace(b"*2", b"*3"), b"*1npc|90|id77|/Game/X/BP_NPC_Eel.BP_NPC_Eel_C|1|2|3|4|5|6.000|7|0"])
    coded = wire.encode(frame)
    assert coded[:1] == wire.MARK and coded[1] == 1
    assert len(coded) < len(frame) * 0.75
    assert wire.decode(coded) == frame


def test_a_frame_that_does_not_shrink_goes_raw():
    raw = bytes(range(256))
    assert wire.encode(raw) == raw


def test_unknown_dictionary_and_broken_frames_give_none():
    coded = wire.encode(POS)
    assert wire.decode(wire.MARK + b"\x09" + coded[2:]) is None
    assert wire.decode(coded[:-3]) is None
    assert wire.decode(wire.MARK + b"\x01" + b"not deflate at all") is None
    assert wire.decode(b"\x02") is None


def test_zip_bomb_is_refused():
    c = zlib.compressobj(9, zlib.DEFLATED, -15, 9, zlib.Z_DEFAULT_STRATEGY, wire.ZDICTS[1])
    bomb = wire.MARK + b"\x01" + c.compress(b"a" * (wire.OUT_MAX + 10)) + c.flush()
    assert wire.decode(bomb) is None


def test_long_frame_is_left_to_zlib():
    big = b"*1gear|1|" + b"x" * (wire.OUT_MAX + 1)
    assert wire.encode(big) == big


def test_encode_is_cheap():
    frame = b"\n".join([POS] * 10)[:1100]
    t0 = time.perf_counter()
    for _ in range(200):
        wire.encode(frame)
    # About 100 us asked for; generous for a slow test machine.
    assert (time.perf_counter() - t0) / 200 < 0.001


def test_deck_traffic_packs_at_least_twice():
    lines = []
    for i in range(10):
        lines.append(b"*%dpos|%d|%d.%03d|-1%04d.5|2%04d.7|21%d.3|9%d.5|id5500%d|13%d.5|-4%d.0|40.0|8%d.5|35%d|0|0|-|0"
                     % (2 + i % 7, 9000 + i, 1500 + i, i, i * 7, i * 3, i, i, i, i, i, i, i))
    frame = b"\n".join(lines)
    assert len(wire.encode(frame)) * 2 < len(frame)


# --- P1: which lines go unreliable -----------------------------------------

def _sent(cls_base=MemLink):
    sent = []

    class Spy(cls_base):
        def send_to(self, addr, data, reliable=True, flush=False):
            sent.append((addr, data, reliable, flush))
            super().send_to(addr, data, reliable)

    return Spy, sent


def _lines(sent):
    out = []
    for addr, data, rel, flush in sent:
        if data[:1] == wire.MARK:
            data = wire.decode(data)
        elif data[:1] == session.ZIP:
            data = session.Session._unzip(data)
        out.extend((addr, l, rel) for l in data.split(b"\n"))
    return out


@pytest.mark.parametrize("kind", sorted(k.decode() for k in session.STATE_KINDS))
def test_state_kinds_go_unreliable(kind):
    assert session.unreliable(kind.encode() + b"|5|x|1|2|3")


@pytest.mark.parametrize("kind", ["bctl", "doorpos", "doorstate", "npcs", "rest", "letgo", "weld", "gone", "amon", "hello", "pos2"])
def test_events_stay_reliable(kind):
    assert not session.unreliable(kind.encode() + b"|5|x")


def test_long_state_line_goes_reliable():
    assert not session.unreliable(b"swp|5|" + b"1=2,3,4;" * 200)


def test_guest_sure_line_goes_reliable_and_marked():
    Spy, sent = _sent()
    g = session.Session()
    g.join(Spy(Wire(), "G"), "H")
    g.from_lua(b"zap|7|a|b|c")
    g.from_lua(b"@*R|zap|8|-|-|")
    g.from_lua(b"@3R|prop|9|id1|1|2|3")
    g.flush()
    lines = _lines(sent)
    assert ("H", b"*0zap|7|a|b|c", False) in lines
    assert ("H", b"*Rzap|8|-|-|", True) in lines
    assert ("H", b"3Rprop|9|id1|1|2|3", True) in lines


def test_host_sure_line_to_everyone_and_to_one():
    host, guests, lua, pump = _table(3)
    Spy, sent = _sent()
    host.link.__class__ = Spy
    host.from_lua(b"npc|1|k|c|1|2|3")
    host.from_lua(b"@*R|npc|2|k|c|1|2|3")
    host.from_lua(b"@3R|veh|3|v1|1|2|3")
    host.flush()
    lines = _lines(sent)
    for g in ("G0", "G1", "G2"):
        assert (g, b"*1npc|1|k|c|1|2|3", False) in lines
        assert (g, b"*1npc|2|k|c|1|2|3", True) in lines
    assert ("G1", b"31veh|3|v1|1|2|3", True) in lines
    assert not any(l[1].startswith(b"31veh") and l[0] != "G1" for l in lines)
    pump()
    assert b"1>npc|2|k|c|1|2|3" in lua[id(guests[0])]


def test_npc_line_unreliable_its_events_reliable():
    # P12: the slim npc line is a state stream; the list, the health on a
    # change (npchp), hits and owners are events.
    assert session.unreliable(b"npc|5|id7||10|0|0|0.0|0|100.000|100|0")
    for kind in (b"npcs", b"npchp", b"npchit", b"npcown", b"npcbite", b"npcspring"):
        assert not session.unreliable(kind + b"|5|id7|0")


def test_host_charges_per_guest_and_to_all():
    # P17: a batch for one guest goes to that guest only, unreliable; one
    # with a level fallen to 0 reliably (net.sendToSure); one for all to all.
    host, guests, lua, pump = _table(3)
    Spy, sent = _sent()
    host.link.__class__ = Spy
    host.from_lua(b"@2|charge|1|pA=0:50.0")
    host.from_lua(b"@3R|charge|2|pB=0:0.0")
    host.from_lua(b"charge|3|pC=0:70.0")
    host.flush()
    lines = _lines(sent)
    assert ("G0", b"21charge|1|pA=0:50.0", False) in lines
    assert not any(l[1].startswith(b"21charge") and l[0] != "G0" for l in lines)
    assert ("G1", b"31charge|2|pB=0:0.0", True) in lines
    for g in ("G0", "G1", "G2"):
        assert (g, b"*1charge|3|pC=0:70.0", False) in lines
    pump()
    assert b"1>charge|1|pA=0:50.0" in lua[id(guests[0])]
    assert b"1>charge|2|pB=0:0.0" in lua[id(guests[1])]


def test_relayed_lines_keep_their_class():
    host, guests, lua, pump = _table(3)
    Spy, sent = _sent()
    host.link.__class__ = Spy
    guests[0].from_lua(b"boat|5|id1|1|2|3")
    guests[0].from_lua(b"@*R|zap|6|-|-|")
    guests[0].from_lua(b"door|7|open")
    pump()
    lines = _lines(sent)
    for g in ("G1", "G2"):
        assert (g, b"*2boat|5|id1|1|2|3", False) in lines
        assert (g, b"*2zap|6|-|-|", True) in lines
        assert (g, b"*2door|7|open", True) in lines
    # The R is the guest's word to the host only: the others see slot 2.
    for g in guests[1:]:
        assert b"2>zap|6|-|-|" in lua[id(g)]


def test_older_coopnet_line_without_r_is_classed_by_kind():
    host, guests, lua, pump = _table(2)
    Spy, sent = _sent()
    host.link.__class__ = Spy
    guests[0].link.send_to("H", b"*0npc|5|k|1")       # as a build before R sends it
    pump()
    assert ("G1", b"*2npc|5|k|1", False) in _lines(sent)


# --- P2: caps, codec on the wire -------------------------------------------

def test_handshake_turns_the_codec_on_both_ways():
    host, guests, lua, pump = _table(2)
    for p in host.peers.values():
        assert p.caps == {wire.CAP}
    assert all(g.host_caps == {wire.CAP} for g in guests)
    Spy, sent = _sent()
    host.link.__class__ = Spy
    guests[0].link.__class__ = Spy
    host.from_lua(b"gear|1|" + b"BP_Item_Something_C," * 10)
    guests[0].from_lua(POS[2:])
    host.flush()
    guests[0].flush()
    assert sent and all(d[:1] == wire.MARK for _, d, _, _ in sent)
    pump()
    assert b"1>gear|1|" + b"BP_Item_Something_C," * 10 in lua[id(guests[1])]
    assert b"2>" + POS[2:] in lua[id(host)] and b"2>" + POS[2:] in lua[id(guests[1])]


def test_peer_without_caps_never_gets_a_coded_frame():
    host, guests, lua, pump = _table(2)
    old = host.peers["G0"]
    old.caps = set()
    Spy, sent = _sent()
    host.link.__class__ = Spy
    host.from_lua(POS[2:])
    host.from_lua(b"gear|1|" + b"BP_Item_Something_C," * 40)
    host.flush()
    to_old = [d for a, d, _, _ in sent if a == "G0"]
    assert to_old and all(d[:1] != wire.MARK for d in to_old)
    assert any(d[:1] == wire.MARK for a, d, _, _ in sent if a == "G1")


def test_hello_again_drops_caps_until_announced():
    host, guests, lua, pump = _table(1)
    g = guests[0]
    g.from_lua(b"hello|9|0.7||G0")
    g.flush()
    host.step()
    assert host.peers["G0"].caps == set()
    # Meanwhile the host sends plain frames.
    Spy, sent = _sent()
    host.link.__class__ = Spy
    host.from_lua(POS[2:])
    host.flush()
    assert all(d[:1] != wire.MARK for _, d, _, _ in sent)
    pump()
    assert host.peers["G0"].caps == {wire.CAP}


def test_repeated_hello_loses_no_coded_line_of_the_guest():
    host, guests, lua, pump = _table(1)
    g = guests[0]
    g.from_lua(b"hello|9|0.7||G0")
    g.flush()
    host.step()                         # the host forgets the guest's caps
    g.from_lua(b"door|10|" + b"a" * 200)
    g.flush()                           # the guest still codes its frames
    pump()
    assert b"2>door|10|" + b"a" * 200 in lua[id(host)]


def test_broken_coded_frame_is_dropped_and_counted():
    host, guests, lua, pump = _table(1)
    guests[0].link.send_to("H", wire.MARK + b"\x01garbage")
    guests[0].from_lua(b"door|2|ok")
    pump()
    assert b"2>door|2|ok" in lua[id(host)]
    assert host.stats["badzip"] == 1


def test_stranger_coded_frame_is_not_unpacked():
    host, guests, lua, pump = _table(1)
    stranger = host.link.wire.link("X")
    stranger.send_to("H", wire.encode(b"*0hello|1|0.7||X" + b" " * 100))
    host.step()
    host.flush()
    assert "X" not in host.peers
    assert (b"H", b"!who") in [(b"H", d) for _, d in stranger.inbox]


def test_handshake_lines_stay_plain_with_caps():
    host, guests, lua, pump = _table(1)
    Spy, sent = _sent()
    host.link.__class__ = Spy
    host.from_lua(b"@2|welcome|3|0.5-mp8|" + b"SomeMod:1," * 80)
    host.flush()
    assert sent and all(d[:1] not in (wire.MARK, session.ZIP) for _, d, _, _ in sent)


def test_byte_counters_show_the_ratio():
    host, guests, lua, pump = _table(1)
    for _ in range(20):
        host.from_lua(POS[2:])
    host.flush()
    assert host.bytes_raw > host.bytes_wire > 0


# --- P2: pacing -------------------------------------------------------------

def _grid_t():
    """A time just past a line of the shared PACE grid (session._due)."""
    return (int((time.monotonic() + 1.0) // session.PACE) + 1) * session.PACE + 0.0001


def _paced(n):
    host, guests, lua, pump = _table(n)
    Spy, sent = _sent()
    host.link.__class__ = Spy
    return host, guests, sent


@pytest.mark.pacing
def test_two_players_are_not_paced():
    host, guests, sent = _paced(1)
    t = time.monotonic() + 1.0
    for i in range(3):
        host.from_lua(b"door|%d|x" % i)
        host.flush(now=t + i * 0.001)
    assert len(sent) == 3


@pytest.mark.pacing
def test_three_players_paced_per_guest():
    host, guests, sent = _paced(2)
    t = _grid_t()
    host.from_lua(b"door|1|x")
    host.flush(now=t)
    assert len(sent) == 2                       # nothing sent lately: at once
    host.from_lua(b"door|2|x")
    host.flush(now=t + 0.005)
    host.from_lua(b"door|3|x")
    host.flush(now=t + 0.010)
    assert len(sent) == 2                       # waiting for the next 1/60 s
    host.flush(now=t + session.PACE + 0.001)
    assert len(sent) == 4                       # both lines in one frame each
    lines = _lines(sent[2:])
    assert [l for a, l, _ in lines if a == "G0"] == [b"*1door|2|x", b"*1door|3|x"]


@pytest.mark.pacing
def test_full_frame_and_coopnet_lines_are_not_paced():
    host, guests, sent = _paced(2)
    t = time.monotonic() + 1.0
    host.from_lua(b"door|1|x")
    host.flush(now=t)
    n = len(sent)
    for i in range(30):
        host.from_lua(b"door|%d|" % (i + 2) + b"y" * 40)
    host.flush(now=t + 0.001)
    assert len(sent) > n                        # over MAX_FRAME: out now
    n = len(sent)
    host._queue("G0", b"!slot|2|8", True)
    host.flush(now=t + 0.002)
    assert any(a == "G0" for a, _, _, _ in sent[n:])


@pytest.mark.pacing
def test_leave_sends_what_waits():
    host, guests, sent = _paced(2)
    t = time.monotonic()
    host.from_lua(b"door|1|x")
    host.flush(now=t)
    host.from_lua(b"hostbye|2|x")
    host.flush(now=t + 0.001)
    n = len(sent)
    host.leave()
    assert len(sent) == n + 2


@pytest.mark.pacing
def test_paced_lines_keep_their_order():
    host, guests, sent = _paced(3)
    t = _grid_t()
    host.flush(now=t)
    for i in range(40):
        host.from_lua(b"door|%d|z" % i)
        host.flush(now=t + 0.001 * (i + 1))
    host.flush(now=t + 1.0)
    for g in ("G0", "G1", "G2"):
        got = [l for a, l, _ in _lines(sent) if a == g and b"door|" in l]
        assert got == [b"*1door|%d|z" % i for i in range(40)]
    # Not one frame per line: at most one per 1/60 s per guest (plus the first).
    assert len([1 for a, _, _, _ in sent if a == "G0"]) <= 5


@pytest.mark.pacing
def test_early_flush_rejoins_the_shared_grid():
    # A coopnet line to one guest goes at once, off the grid; at the next
    # grid line both guests' frames go out together again (one encode).
    host, guests, sent = _paced(2)
    t = _grid_t()
    host.from_lua(b"door|1|x")
    host.flush(now=t)
    host._queue("G0", b"!caps|z1", True)
    host.flush(now=t + 0.008)                   # urgent: G0 alone
    n = len(sent)
    host.from_lua(b"door|2|x")
    host.flush(now=t + 0.012)
    assert len(sent) == n                       # both wait for the grid line
    host.flush(now=t + session.PACE + 0.0001)
    assert sorted(a for a, _, _, _ in sent[n:]) == ["G0", "G1"]


# --- P23: Nagle ---------------------------------------------------------------

def test_event_frames_skip_nagle_state_frames_do_not():
    Spy, sent = _sent()
    g = session.Session()
    g.join(Spy(Wire(), "G"), "H")
    assert g.flush_hint
    g.from_lua(b"@*R|npc|1|k|1")
    g.flush()
    g.from_lua(b"door|2|open")
    g.flush()
    g.from_lua(b"@*R|prop|3|id|1")
    g.from_lua(b"amon|4|/Game/A.A|1.000")
    g.flush()
    g.from_lua(b"npc|5|k|1")
    g.flush()
    assert [(rel, flush) for _, _, rel, flush in sent] == [(True, False), (True, True), (True, True), (False, False)]


def test_link_without_the_flag_is_called_as_before():
    sent = []

    class Old(MemLink):
        def send_to(self, addr, data, reliable=True):
            sent.append(data)

    g = session.Session()
    g.join(Old(Wire(), "G"), "H")
    assert not g.flush_hint
    g.from_lua(b"door|1|x")
    g.flush()
    assert sent == [b"*0door|1|x"]


# --- the mod and coopnet agree ------------------------------------------------

SCRIPTS = __import__("pathlib").Path(__file__).resolve().parent.parent / "mod" / "CoopSync" / "Scripts"


def _lua(name):
    return (SCRIPTS / name).read_text(encoding="utf-8")


def test_net_lua_guards_the_keyed_state_kinds():
    import re
    body = re.search(r"local GUARD_KEY = \{([^}]*)\}", _lua("net.lua")).group(1)
    guarded = {k.encode() for k in re.findall(r"(\w+) = \d", body)}
    # pos is ordered by its stamp (peers.lua); swp/cflow/charge are batches.
    assert guarded == set(session.STATE_KINDS) - {b"pos", b"swp", b"cflow", b"charge"}


def test_streams_that_end_once_end_reliably():
    zap = _lua("zap.lua")
    # The end of a shot (zap|0, P15's compact line) only ever goes sure.
    assert 'net.send("zap", "0")' not in zap and zap.count('net.sendSure("zap", "0")') == 2
    # So does the empty flow set that ends a game's cflow stream (P15).
    assert 'net.sendSure("cflow", FLOW.snap, "1/1", "")' in _lua("power.lua")
    # Every rest after a pose: the pose goes sure.
    import re
    for name in ("props.lua", "drops.lua"):
        src = _lua(name)
        for m in re.finditer(r"\n([^\n]*sendProp\([^\n]*)\n[^\n]*net\.send\(\"rest\"", src):
            assert "true)" in m.group(1), (name, m.group(1))
