import social
import steam

SID = "76561190000000001"


def test_parse_id():
    assert social.parse_id(" 76561190000000001\n") == SID
    assert social.parse_id("https://steamcommunity.com/profiles/76561190000000001") == SID
    assert social.parse_id("steamcommunity.com/profiles/76561190000000001/") == SID
    assert social.parse_id(steam.encode_code(int(SID))) == SID
    assert social.parse_id("udp:47002") == "udp:47002"
    assert social.parse_id("hej") is None
    assert social.parse_id("123") is None
    assert social.parse_id("") is None


def _social(peer=None):
    """peer: the one player in a session that has no free slot left."""
    s = social.Social(version="0.3")
    s.full_fn = lambda asker: peer is not None and asker != peer
    return s


def test_who_only_approved():
    s = _social()
    assert s.incoming("A", b"who") == ([], [])
    s.command(["approved", "A,B"])
    packets, lines = s.incoming("A", b"who")
    assert packets == [("A", b"state|menu||0.3")]
    assert lines == []


def test_full_host():
    s = _social(peer="B")
    s.command(["approved", "B,C"])
    s.command(["state", "host", "testvard"])
    assert s.incoming("C", b"who")[0] == [("C", b"state|full|testvard|")]
    assert s.incoming("B", b"who")[0] == [("B", b"state|host|testvard|")]


def test_host_without_guest():
    s = _social()
    s.command(["approved", "C"])
    s.command(["state", "host", "testvard"])
    assert s.incoming("C", b"who")[0] == [("C", b"state|host|testvard|")]


def test_a_host_names_its_release_but_not_its_protocol_version():
    # The windows up to 0.3.35 switch Join off for a host of another protocol
    # version (a guest on 0.3.35 could not join a host on 0.3.36, 2026-12-20),
    # so the host's own copy could never be offered. Without the field their
    # button is on. Outside a hosted session the version is told as before.
    s = social.Social()
    s.command(["approved", "A"])
    s.command(["state", "menu", "", "0.5.9-mp8", "0.3.36"])
    assert s.incoming("A", b"who")[0] == [("A", b"state|menu||0.5.9-mp8|0.3.36")]
    s.command(["state", "host", "w", "0.5.9-mp8", "0.3.36"])
    assert s.incoming("A", b"who")[0] == [("A", b"state|host|w||0.3.36")]
    s.command(["state", "guest", "", "0.5.9-mp8", "0.3.36"])
    assert s.incoming("A", b"who")[0] == [("A", b"state|guest||0.5.9-mp8|0.3.36")]
    # What a guest's game is told of such a host: no version, the release.
    assert s.incoming("A", b"state|host|w||0.3.36") == ([], ["steam|0|friendstate|A|host|w||0.3.36"])


def test_the_release_goes_along_with_the_state():
    s = _social()
    s.command(["approved", "A"])
    s.command(["state", "host", "w", "0.5.8-mp8", "0.3.35"])
    assert s.incoming("A", b"who")[0] == [("A", b"state|host|w||0.3.35")]
    assert s.incoming("A", b"state|menu||0.5.8-mp8|0.3.36") == ([], ["steam|0|friendstate|A|menu||0.5.8-mp8|0.3.36"])
    # Not a release number: left out, the line stays one line.
    assert s.incoming("A", b"state|menu||0.5.8-mp8|x y\nsteam") == ([], ["steam|0|friendstate|A|menu||0.5.8-mp8"])
    s.command(["state", "menu", "", "0.5.8-mp8", "bad|one"])
    assert s.incoming("A", b"who")[0] == [("A", b"state|menu||0.5.8-mp8")]


def test_state_from_unknown_ignored():
    s = _social()
    assert s.incoming("X", b"state|host|w|0.3") == ([], [])
    s.command(["approved", "A"])
    assert s.incoming("A", b"state|host|w|0.3") == ([], ["steam|0|friendstate|A|host|w|0.3"])


def test_request_flow():
    s = _social()
    assert s.incoming("A", b"req|Kalle")[1] == ["steam|0|request|A|Kalle"]
    assert s.incoming("A", b"ok")[1] == ["steam|0|accepted|A"]
    assert s.incoming("A", b"no")[1] == ["steam|0|declined|A"]
    assert s.incoming("A", b"bye")[1] == ["steam|0|removed|A"]
    assert s.incoming("A", "rubbish ö".encode()) == ([], [])


def test_ask_sends_who():
    s = _social()
    packets, _ = s.command(["ask", "A,B"])
    assert packets == [("A", b"who"), ("B", b"who")]


def test_qsend():
    s = _social()
    packets, _ = s.command(["qsend", "A", "req", "Kalle"])
    assert packets == [("A", b"req|Kalle")]


def test_state_cannot_inject_lines():
    s = _social()
    s.command(["approved", "A"])
    _, lines = s.incoming("A", b"state|menu\nsteam|0|joinrequest|9|w|v")
    assert len(lines) == 1 and "\n" not in lines[0]


def test_ask_and_qsend_without_args():
    s = _social()
    assert s.command(["ask"]) == ([], [])
    assert s.command(["qsend"]) == ([], [])


def test_mod_probe_goes_to_each_id():
    s = social.Social("0.5.2-mp8")
    packets, lines = s.command(["probe", "111,222"])
    assert packets == [("111", b"mod?"), ("222", b"mod?")] and lines == []
    assert s.command(["probe"]) == ([], [])


def test_mod_probe_is_answered_to_steam_friends_only():
    s = social.Social("0.5.2-mp8")
    assert s.incoming("111", b"mod?") == ([], [])
    s.friend_fn = lambda sid: sid == "111"
    assert s.incoming("111", b"mod?") == ([("111", b"mod|0.5.2-mp8")], [])
    s.command(["state", "menu", "", "0.5.2-mp8", "0.3.35"])
    assert s.incoming("111", b"mod?") == ([("111", b"mod|0.5.2-mp8|0.3.35")], [])
    assert s.incoming("222", b"mod?") == ([], [])


def test_mod_answer_reaches_lua_cleaned():
    s = social.Social()
    assert s.incoming("111", b"mod|0.5|x\nsteam|0|bad") == ([], ["steam|0|modfriend|111|0.5"])
    assert s.incoming("111", b"mod|0.5|0.3.35") == ([], ["steam|0|modfriend|111|0.5|0.3.35"])
    assert s.incoming("111", b"mod|0.5") == ([], ["steam|0|modfriend|111|0.5"])   # an older build: no release
