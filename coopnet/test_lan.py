import time

import lan
import session


def _pair():
    # Two copies on one machine: separate listen ports, announcements sent
    # straight to the other's listen port instead of broadcast.
    host = lan.LanLink(game_port=47220, listen_port=47231, announce_to=("127.0.0.1", 47232))
    guest = lan.LanLink(game_port=0, listen_port=47232, announce_to=("127.0.0.1", 47231))
    return host, guest


def _until(cond, links, seconds=5):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        for l in links:
            l.tick()
        if cond():
            return True
        time.sleep(0.01)
    return False


def _close(*links):
    for l in links:
        l.close()


def test_guest_sees_host_and_traffic_flows():
    host, guest = _pair()
    try:
        host.host("testvard", "Bemno", "0.3")
        host.players = (3, 8)
        seen = []
        assert _until(lambda: seen.extend(guest.take_events()) or any("lanserver|" in s for s in seen), [host, guest])
        line = next(s for s in seen if "lanserver|" in s)
        _, _, _, addr, world, name, version, players, most = line.split("|")
        assert (world, name, version, players, most) == ("testvard", "Bemno", "0.3", "3", "8")
        assert addr.endswith(":47220")
        to_host = guest.join(addr)
        assert to_host == ("127.0.0.1", 47220)
        guest.send_to(to_host, b"*0hello|1|0.3||Gast")
        got = []
        assert _until(lambda: got.extend(host.receive()) or got, [host, guest])
        from_guest, frame = got[0]
        assert frame == b"*0hello|1|0.3||Gast"
        host.send_to(from_guest, b"*1welcome|1")
        back = []
        assert _until(lambda: back.extend(guest.receive()) or back, [host, guest])
        assert back == [(to_host, b"*1welcome|1")]
    finally:
        _close(host, guest)


def test_two_player_announcement_is_listed_with_its_version():
    host, guest = _pair()
    try:
        guest.disc.sendto(b"TLCLAN|gammal|Bemno|0.4|47020", ("127.0.0.1", 47232))
        seen = []
        assert _until(lambda: seen.extend(guest.take_events()) or seen, [guest])
        assert seen[0].endswith("|gammal|Bemno|0.4||")
    finally:
        _close(host, guest)


def test_bad_address_reports_joinfail():
    host, guest = _pair()
    try:
        assert guest.join("ingen-port") is None
        assert guest.join("namn.som.inte.finns.invalid:47020") is None
        assert sum("joinfail|" in e for e in guest.take_events()) == 2
    finally:
        _close(host, guest)


def test_host_twice_keeps_socket_and_guests():
    host, guest = _pair()
    try:
        host.host("w", "H", "0.3")
        sock = host.sock
        to_host = guest.join("127.0.0.1:47220")
        guest.send_to(to_host, b"x")
        assert _until(lambda: host.receive(), [host, guest])
        host.host("w2", "H", "0.3")     # the mod repeats it while hosting
        assert host.sock is sock and host.hosting[0] == "w2"
        assert len(host.channels) == 1
    finally:
        _close(host, guest)


def test_leave_stops_announcing_and_closes():
    host, guest = _pair()
    try:
        host.host("w", "H", "0.3")
        host.leave()
        assert host.sock is None and host.channels == {}
        time.sleep(0.1)
        guest.tick()  # announcements already on the way are drained first
        guest.take_events()
        assert not _until(lambda: any("lanserver|" in s for s in guest.take_events()), [host, guest], seconds=2.5)
    finally:
        _close(host, guest)


def test_session_over_lan_lets_several_guests_in():
    host, g1 = _pair()
    g2 = lan.LanLink(game_port=0, listen_port=47233, announce_to=("127.0.0.1", 47299))
    stranger = lan.LanLink(game_port=0, listen_port=47234, announce_to=("127.0.0.1", 47299))
    sh, s1, s2 = session.Session(), session.Session(), session.Session()
    try:
        host.host("w", "H", "0.3")
        sh.host(host, 8)
        s1.join(g1, g1.join("127.0.0.1:47220"))
        s2.join(g2, g2.join("127.0.0.1:47220"))
        got = {id(sh): [], id(s1): [], id(s2): []}

        def pump():
            for s in (sh, s1, s2):
                got[id(s)].extend(s.step())
                s.flush()
            return False

        s1.from_lua(b"hello|1|0.3||Ett")
        s2.from_lua(b"hello|1|0.3||Tva")
        assert _until(lambda: pump() or len(sh.peers) == 2, [host, g1, g2, stranger])
        # Not in the session: nothing a stranger sends reaches the mod.
        stranger.send_to(stranger.join("127.0.0.1:47220"), b"*0door|1|x")
        s1.from_lua(b"door|2|a")
        assert _until(lambda: pump() or any(l.endswith(b">door|2|a") for l in got[id(s2)]), [host, g1, g2, stranger])
        slot1 = s1.slot
        assert b"%d>door|2|a" % slot1 in got[id(sh)] and b"%d>door|2|a" % slot1 in got[id(s2)]
        assert not any(b"door|1|x" in l for l in got[id(sh)] + got[id(s1)] + got[id(s2)])
        assert not any(b"door|2|a" in l for l in got[id(s1)])
    finally:
        _close(host, g1, g2, stranger)
