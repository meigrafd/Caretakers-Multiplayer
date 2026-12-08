import os
import random

import pytest

import transfer


def _make(tmp_path, size=2_500_000):
    src = tmp_path / "src.sav"
    src.write_bytes(os.urandom(size))
    return src


def _receive(tmp_path, lines):
    dest_dir = tmp_path / "in"
    rx = transfer.Receiver(str(dest_dir))
    done = None
    for line in lines:
        done = rx.feed(line) or done
    return done, dest_dir


def test_roundtrip(tmp_path):
    src = _make(tmp_path)
    done, _ = _receive(tmp_path, transfer.chunks(str(src), "_klient.sav"))
    assert done is not None
    assert open(done, "rb").read() == src.read_bytes()
    assert os.path.basename(done) == "_klient.sav"


def test_shuffled(tmp_path):
    src = _make(tmp_path)
    lines = list(transfer.chunks(str(src), "_klient.sav"))
    random.Random(1).shuffle(lines)
    done, _ = _receive(tmp_path, lines)
    assert open(done, "rb").read() == src.read_bytes()


def test_bad_hash(tmp_path):
    src = _make(tmp_path, 50_000)
    lines = list(transfer.chunks(str(src), "_klient.sav"))
    head, data = lines[3].rsplit(b"|", 1)
    lines[3] = head + b"|" + (b"A" if data[:1] != b"A" else b"B") + data[1:]
    with pytest.raises(transfer.Failed):
        _receive(tmp_path, lines)
    dest_dir = tmp_path / "in"
    assert not (dest_dir / "_klient.sav").exists()


def test_incomplete_keeps_old(tmp_path):
    src = _make(tmp_path, 50_000)
    dest_dir = tmp_path / "in"
    dest_dir.mkdir()
    (dest_dir / "_klient.sav").write_bytes(b"gammal")
    lines = transfer.chunks(str(src), "_klient.sav")
    done, _ = _receive(tmp_path, lines[: len(lines) // 2])
    assert done is None
    assert (dest_dir / "_klient.sav").read_bytes() == b"gammal"


def test_chunk_size_fits_udp(tmp_path):
    src = _make(tmp_path, 50_000)
    assert all(len(line) <= 1400 for line in transfer.chunks(str(src), "_klient.sav"))


def test_rejects_path_in_name(tmp_path):
    src = _make(tmp_path, 1000)
    done, dest_dir = _receive(tmp_path, transfer.chunks(str(src), "..\\..\\evil.sav"))
    assert done is not None
    assert os.path.dirname(os.path.abspath(done)) == os.path.abspath(dest_dir)


def test_write_error_fails_and_leaves_no_part(tmp_path, monkeypatch):
    src = _make(tmp_path, 50_000)
    lines = list(transfer.chunks(str(src), "_klient.sav"))

    def held(a, b):
        raise PermissionError(13, "Access is denied", b)

    monkeypatch.setattr(transfer.os, "replace", held)
    rx = transfer.Receiver(str(tmp_path / "in"))
    for line in lines[:-1]:
        assert rx.feed(line) is None
    with pytest.raises(transfer.Failed) as e:
        rx.feed(lines[-1])
    assert str(e.value) == "Access is denied"       # no path in the reason
    assert os.listdir(tmp_path / "in") == []        # no _klient.sav.part left
    assert not rx.pending


def test_new_transfer_drops_an_older_one(tmp_path):
    src = _make(tmp_path, 50_000)
    old = list(transfer.chunks(str(src), "_klient.sav"))
    new = list(transfer.chunks(str(src), "_klient.sav"))
    rx = transfer.Receiver(str(tmp_path / "in"))
    for line in old[:3]:
        rx.feed(line)
    rx.feed(new[0])
    assert list(rx.pending) == [new[0].split(b"|")[1].decode()]
    rx.clear()
    assert not rx.pending


def _guest_bridge(tmp_path):
    import coopnet
    from test_session import Wire
    d = tmp_path / "io"
    d.mkdir()
    link = Wire().link("G")
    b = coopnet.Bridge(str(d), link, str(tmp_path / "save"))
    b.session.join(link, "H")
    return b


def test_bridge_tells_the_game_when_the_world_cannot_be_taken(tmp_path):
    b = _guest_bridge(tmp_path)
    src = _make(tmp_path, 50_000)
    lines = list(transfer.chunks(str(src), "_klient.sav"))
    head, data = lines[3].rsplit(b"|", 1)
    lines[3] = head + b"|" + (b"A" if data[:1] != b"A" else b"B") + data[1:]
    for line in lines:
        b.file_packet("H", line)
    errors = [l for l in b.file_lua if l.startswith(b"fileerror|")]
    assert errors == [b"fileerror|0|world file broken"]
    assert not any(l.startswith(b"savefile|") for l in b.file_lua)
    assert not b.rx.pending


def test_bridge_leave_forgets_a_transfer_half_in(tmp_path):
    b = _guest_bridge(tmp_path)
    src = _make(tmp_path, 50_000)
    lines = list(transfer.chunks(str(src), "_klient.sav"))
    for line in lines[:5]:
        b.file_packet("H", line)
    assert b.rx.pending
    b.control(["leave"])
    assert not b.rx.pending


def test_bridge_tells_the_game_when_the_world_cannot_be_written(tmp_path, monkeypatch):
    # Audit #47 (e): every chunk is acknowledged before feed, so the host
    # counts the file as sent; the guest's game must hear of the write error.
    b = _guest_bridge(tmp_path)
    acks = []
    monkeypatch.setattr(b.session, "send_control", lambda addr, line, reliable=True: acks.append((addr, line)))

    def held(a, c):
        raise PermissionError(13, "Access is denied", c)
    monkeypatch.setattr(transfer.os, "replace", held)
    src = _make(tmp_path, 50_000)
    lines = list(transfer.chunks(str(src), "_klient.sav"))
    for line in lines:
        b.file_packet("H", line)
    assert len(acks) == len(lines) and all(a == "H" and l.startswith(b"fileack|") for a, l in acks)
    errors = [l for l in b.file_lua if l.startswith(b"fileerror|")]
    assert errors == [b"fileerror|0|Access is denied"]
    assert not any(l.startswith(b"savefile|") for l in b.file_lua)
    assert not b.rx.pending and not os.listdir(tmp_path / "save")
