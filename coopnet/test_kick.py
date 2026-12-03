"""The host's kick (needle idea 8, no bans): !kicked, the grace before the
drop, the block on a quick rejoin, and a lowered player limit."""
import itertools

import coopnet
import session
from test_session import _table


def _clock(monkeypatch):
    t = [1000.0]
    monkeypatch.setattr(session.time, "monotonic", lambda: t[0])
    return t


def test_kicked_guest_hears_it_and_is_dropped_after_the_grace(monkeypatch):
    t = _clock(monkeypatch)
    host, guests, lua, pump = _table(3)
    assert host.kick(3)
    pump(1)
    assert b"steam|0|kicked" in lua[id(guests[1])] and guests[1].slot is None
    assert not any(b"kicked" in l for g in (guests[0], guests[2]) for l in lua[id(g)])
    # Within the grace: still a peer, but nothing it says goes on.
    guests[1].from_lua(b"door|5|open")
    pump()
    assert not any(b"door|5|open" in l for s in [host, guests[0], guests[2]] for l in lua[id(s)])
    assert host.player_count() == 4
    t[0] += session.KICK_GRACE
    pump(1)
    assert b"steam|0|peerleft|3|kicked" in lua[id(host)]
    assert host.player_count() == 3


def test_kicked_guest_cannot_rejoin_at_once_but_later(monkeypatch):
    t = _clock(monkeypatch)
    host, guests, lua, pump = _table(2)
    host.kick(2)
    pump(1)
    t[0] += session.KICK_GRACE
    pump(1)
    g = guests[0]
    n = lua[id(g)].count(b"steam|0|kicked")
    t[0] += 2
    g.from_lua(b"hello|2|0.5||G0")
    pump()
    assert g.slot is None and host.player_count() == 2
    assert lua[id(g)].count(b"steam|0|kicked") > n          # told again, no slot
    assert not any(l.startswith(b"steam|0|slot") for l in lua[id(g)][-3:])
    t[0] += session.KICK_BLOCK
    g.from_lua(b"hello|3|0.5||G0")
    pump()
    assert g.slot is not None and host.player_count() == 3


def test_kick_of_nobody_or_the_host_or_as_guest_is_refused():
    host, guests, lua, pump = _table(1)
    assert not host.kick(1) and not host.kick(5) and not host.kick("x")
    assert not guests[0].kick(2)
    assert host.player_count() == 2


def test_a_new_session_forgets_the_kicks(monkeypatch):
    _clock(monkeypatch)
    host, guests, lua, pump = _table(1)
    host.kick(2)
    assert host.kicked
    host.leave()
    assert host.kicked == {}


def test_lowered_limit_lets_nobody_in_though_a_low_slot_is_free(monkeypatch):
    t = _clock(monkeypatch)
    host, guests, lua, pump = _table(3)                     # slots 2, 3, 4
    guests[0].leave()                                       # slot 2 free
    pump()
    host.host(host.link, 3)                                 # the host lowers its limit mid-session
    late = session.Session()
    late.join(host.link.wire.link("late"), "H")
    late.from_lua(b"hello|1|0.5||Sen")
    got = []
    for _ in range(4):
        got.extend(late.step())
        late.flush()
        pump(1)
    assert late.slot is None and b"steam|0|joinfull" in got
    assert host.player_count() == 3                         # the ones in stay


def test_lowered_limit_drops_no_quiet_guest_for_a_stranger(monkeypatch):
    t = _clock(monkeypatch)
    host, guests, lua, pump = _table(4)                     # slots 2..5
    host.host(host.link, 3)                                 # lowered below the 5 in
    t[0] += session.PEER_QUIET + 5
    for p in list(host.peers.values())[:2]:                 # two had a Wi-Fi hiccup
        p.heard = t[0] - session.PEER_QUIET - 5
    for p in list(host.peers.values())[2:]:
        p.heard = t[0]
    late = session.Session()
    late.join(host.link.wire.link("late"), "H")
    late.from_lua(b"hello|1|0.5||Sen")
    got = []
    for _ in range(3):                                      # only the host and the stranger speak
        got.extend(late.step())
        late.flush()
        lua[id(host)].extend(host.step())
        host.flush()
    assert late.slot is None and b"steam|0|joinfull" in got
    assert not any(b"peerleft" in l for l in lua[id(host)])
    assert host.player_count() == 5


def test_quiet_guest_still_makes_room_at_the_limit(monkeypatch):
    t = _clock(monkeypatch)
    host, guests, lua, pump = _table(2, most=3)             # slots 2, 3: full
    t[0] += session.PEER_QUIET + 5
    quiet = list(host.peers.values())[0]
    quiet.heard = t[0] - session.PEER_QUIET - 5
    for p in list(host.peers.values())[1:]:
        p.heard = t[0]
    late = session.Session()
    late.join(host.link.wire.link("late"), "H")
    late.from_lua(b"hello|1|0.5||Sen")
    for _ in range(3):
        late.step()
        late.flush()
        lua[id(host)].extend(host.step())
        host.flush()
    assert late.slot == quiet.slot
    assert sum(b"peerleft" in l for l in lua[id(host)]) == 1


_ports = itertools.count(47460)


def test_control_kick_reaches_the_session(tmp_path):
    d = tmp_path / "io"
    d.mkdir()
    b = coopnet.Bridge(str(d), coopnet.UdpLink(next(_ports)), str(tmp_path / "save"))
    calls = []
    b.session.kick = lambda slot: calls.append(slot) or False
    assert b.control(["kick", "4"]) == []
    assert b.control(["kick"]) == []
    assert calls == ["4", ""]
