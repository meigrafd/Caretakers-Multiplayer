import os
import time

import coopnet
import modpack
from test_bridge import _in, _lua, _run, _session


def _mod(mods, name="CoolMod"):
    base = mods / name
    (base / "Scripts").mkdir(parents=True, exist_ok=True)
    (base / "enabled.txt").write_text("", encoding="utf-8")
    (base / "Scripts" / "main.lua").write_text("return 1\n", encoding="utf-8")


def _wire(bridges, tmp_path):
    """Every bridge looks at its own ue4ss/Mods, as in a real install; the
    first one (the host) has CoolMod."""
    dirs = []
    for n, bridge in enumerate(bridges):
        mods = tmp_path / f"mods_{n}"
        mods.mkdir(exist_ok=True)
        if n == 0:
            _mod(mods)
        bridge.mods_dir = str(mods)
        bridge.mod_stage = os.path.join(str(mods), modpack.DOWNLOAD)
        dirs.append(mods)
    return dirs


def _steps(bridges, until, seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        for x in bridges:
            x.step()
        if until():
            return True
        time.sleep(0.002)
    return False


def _third(tmp_path, a):
    """A second guest (slot 3) joins a's session."""
    d = tmp_path / "c"
    d.mkdir()
    c = coopnet.Bridge(str(d), coopnet.UdpLink(47103, "127.0.0.1:47101"), str(tmp_path / "save_c"))
    _lua(c, "steam|1|join|udp")
    _lua(c, "hello|2|0.5||Tredje")
    return c


def test_mod_pack_is_dropped_until_the_guest_says_yes(tmp_path):
    a, b = _session(tmp_path)
    _, guest_mods = _wire([a, b], tmp_path)
    _lua(a, "@2|modpack|6|pack|CoolMod")
    # Acknowledged and dropped: the host is done with it, nothing is written.
    assert _run(a, b, lambda: "modpack|0|sent|2" in _in(a), seconds=10)
    assert not os.path.exists(os.path.join(str(guest_mods), modpack.DOWNLOAD))
    assert not (guest_mods / "CoolMod").exists()
    assert "modpack|0|received" not in _in(b)
    a.link.sock.close()
    b.link.sock.close()


def test_the_guest_gets_and_installs_the_pack(tmp_path):
    a, b = _session(tmp_path)
    _, guest_mods = _wire([a, b], tmp_path)
    _lua(b, "modpack|5|want")            # the click in the menu
    assert _run(a, b, lambda: "modpack|0|wanted" in _in(b), seconds=5)
    _lua(a, "@2|modpack|6|pack|CoolMod")    # the host answers modget from slot 2
    assert _run(a, b, lambda: "modpack|0|packed|" in _in(a), seconds=10)
    packed = [l for l in _in(a).splitlines() if l.startswith("modpack|0|packed|")][-1]
    digest, slot = packed.split("|")[3], packed.split("|")[5]
    assert slot == "2"
    assert _run(a, b, lambda: "modpack|0|received|" in _in(b), seconds=20)
    _lua(b, f"modpack|7|install|{digest}")
    assert _run(a, b, lambda: "modpack|0|installed|1|CoolMod" in _in(b), seconds=10)
    assert (guest_mods / "CoolMod" / "Scripts" / "main.lua").read_text(encoding="utf-8") == "return 1\n"
    # The host hears it went, not as a world (lobby.lua counts filesent as one).
    assert _run(a, b, lambda: "modpack|0|sent|2" in _in(a), seconds=5)
    assert "filesent|" not in _in(a)
    a.link.sock.close()
    b.link.sock.close()


def test_pack_for_a_player_who_is_not_there(tmp_path):
    a, b = _session(tmp_path)
    _wire([a, b], tmp_path)
    _lua(a, "@5|modpack|6|pack|CoolMod")
    _lua(a, "modpack|7|pack|CoolMod")       # no slot: nobody to send it to
    a.step()
    assert "modpack|0|packerror|5|" in _in(a) and "modpack|0|packerror|*|" in _in(a)
    assert a.outgoing == []
    a.link.sock.close()
    b.link.sock.close()


def test_two_guests_one_yes_one_no(tmp_path):
    """Each guest answers for itself: the one who said yes gets the pack,
    the one who did not writes nothing, and a world to it is not held up."""
    a, b = _session(tmp_path)
    c = _third(tmp_path, a)
    try:
        assert _steps([a, b, c], lambda: "3>hello|2|0.5||Tredje" in _in(a) and "steam|0|slot|3|" in _in(c))
        _, b_mods, c_mods = _wire([a, b, c], tmp_path)
        _lua(c, "modpack|5|want")
        assert _steps([a, b, c], lambda: "modpack|0|wanted" in _in(c), seconds=5)
        _lua(a, "@3|modpack|6|pack|CoolMod")
        _lua(a, "@2|modpack|7|pack|CoolMod")
        world = os.path.join(a.saves.coop, "Huset.sav")
        os.makedirs(a.saves.coop, exist_ok=True)
        with open(world, "wb") as f:
            f.write(os.urandom(20_000))
        _lua(a, "@2|sendfile|8|Huset.sav|_klient.sav")
        assert _steps([a, b, c], lambda: "modpack|0|received|" in _in(c) and "savefile|0|" in _in(b)
                      and "modpack|0|sent|2" in _in(a) and "modpack|0|sent|3" in _in(a)
                      and "filesent|0|_klient.sav|2" in _in(a), seconds=20)
        assert "modpack|0|received" not in _in(b)
        assert not os.path.exists(os.path.join(str(b_mods), modpack.DOWNLOAD))
        assert "filesent|0|_klient.sav|2" in _in(a)
        packed = sorted(l.split("|")[5] for l in _in(a).splitlines() if l.startswith("modpack|0|packed|"))
        assert packed == ["2", "3"]
        assert c_mods.exists()
    finally:
        for x in (a, b, c):
            x.link.sock.close()


def test_leaving_drops_an_accepted_pack(tmp_path):
    a, b = _session(tmp_path)
    _wire([a, b], tmp_path)
    _lua(b, "modpack|5|want")
    b.step()
    assert b.rx_mods is not None
    _lua(b, "steam|6|leave")
    b.step()
    assert b.rx_mods is None and b.mod_received is None
    a.link.sock.close()
    b.link.sock.close()
