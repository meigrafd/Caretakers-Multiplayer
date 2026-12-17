"""Bug reports kept by the host for development (report_dir.txt): its own are
saved in the folder, its guests send theirs there as a file, and without the
file everything goes to Discord as before."""
import io
import os
import time
import zipfile

import coopnet
import report
import session
from test_bridge import LossyLink, _in, _lua, _run
from test_report import SEND, FakePost, _game


def _sender(tmp_path, post, local_dir=None, to_host=False):
    s = report.Sender("https://discord.test/hook", _game(tmp_path, "one"), time.time() - 60, post=post,
                      spawn=lambda f: f(), local_dir=local_dir)
    s.to_host = lambda: to_host
    return s


def test_no_file_no_folder(tmp_path):
    assert report.load_local_dir(str(tmp_path)) is None
    (tmp_path / report.LOCAL_FILE).write_text("  \n")
    assert report.load_local_dir(str(tmp_path)) is None


def test_the_folder_is_made(tmp_path):
    want = tmp_path / "reports" / "dev"
    (tmp_path / report.LOCAL_FILE).write_text(f'"{want}"\n', encoding="utf-8-sig")
    assert report.load_local_dir(str(tmp_path)) == str(want) and want.is_dir()


def test_a_report_is_saved_in_the_folder_with_its_message(tmp_path):
    post, folder = FakePost(), tmp_path / "reports"
    folder.mkdir()
    s = _sender(tmp_path, post, local_dir=str(folder))
    s.command(SEND)
    assert s.take_events() == [b"report|0|sent|20261123-101500-ab12"]
    assert post.calls == []
    z = zipfile.ZipFile(folder / "report-20261123-101500-ab12-host.zip")
    message = z.read("message.txt").decode("utf-8")
    assert "the boat flew" in message and "role=host" in message
    assert not list(folder.glob("*.part"))


def test_a_guest_of_such_a_host_hands_its_report_over(tmp_path):
    post = FakePost()
    s = _sender(tmp_path, post, to_host=True)
    s.command(SEND)
    assert post.calls == [] and s.take_events() == [b"report|0|sent|20261123-101500-ab12"]
    files = s.take_files()
    assert [n for n, _ in files] == ["report-20261123-101500-ab12-host.zip"]
    assert "message.txt" in zipfile.ZipFile(io.BytesIO(files[0][1])).namelist()
    assert s.take_files() == []


def test_without_folder_and_host_it_goes_to_discord(tmp_path):
    post = FakePost()
    s = _sender(tmp_path, post)
    s.command(SEND)
    assert len(post.calls) == 1 and s.take_files() == []


def test_no_webhook_but_a_folder_is_enabled(tmp_path):
    s = report.Sender(None, _game(tmp_path, "one"), time.time(), local_dir=str(tmp_path))
    assert s.enabled()
    s.local_dir = None
    assert not s.enabled()


def _io(root):
    d = root / "CoopSync" / "io" / "main"
    d.mkdir(parents=True)
    return d


def test_a_guests_report_reaches_the_hosts_folder(tmp_path):
    folder = tmp_path / "reports"
    host_io, guest_io = _io(tmp_path / "host"), _io(tmp_path / "guest")
    (tmp_path / "host" / "CoopSync" / report.LOCAL_FILE).write_text(str(folder))
    a = coopnet.Bridge(str(host_io), LossyLink(47511, "127.0.0.1:47512", 0), str(tmp_path / "save_a"))
    b = coopnet.Bridge(str(guest_io), LossyLink(47512, "127.0.0.1:47511", 0), str(tmp_path / "save_b"))
    a.mouse_down = b.mouse_down = lambda: False
    try:
        assert session.REPORT_CAP in a.session.own_caps and session.REPORT_CAP not in b.session.own_caps
        _lua(a, "steam|1|host|8|0.5")
        _lua(b, "steam|1|join|udp")
        _lua(b, "hello|2|0.5||Gast")
        assert _run(a, b, lambda: "steam|0|slot|2|8" in _in(b) and b.reporter.to_host())
        data = os.urandom(5000)     # a few chunks, none compressible
        with b.reporter.lock:
            b.reporter.files.append(("report-20261213-1-guest.zip", data))
        kept = folder / "report-20261213-1-guest-p2.zip"
        assert _run(a, b, lambda: kept.exists() and not b.outgoing)
        assert kept.read_bytes() == data
        # The guest's game hears nothing of the file (no filesent/fileerror).
        assert "filesent" not in _in(b) and "fileerror" not in _in(b)
    finally:
        a.link.sock.close()
        b.link.sock.close()


def test_a_host_without_the_folder_takes_no_report_file(tmp_path):
    host_io, guest_io = _io(tmp_path / "host"), _io(tmp_path / "guest")
    a = coopnet.Bridge(str(host_io), LossyLink(47521, "127.0.0.1:47522", 0), str(tmp_path / "save_a"))
    b = coopnet.Bridge(str(guest_io), LossyLink(47522, "127.0.0.1:47521", 0), str(tmp_path / "save_b"))
    a.mouse_down = b.mouse_down = lambda: False
    try:
        _lua(a, "steam|1|host|8|0.5")
        _lua(b, "steam|1|join|udp")
        _lua(b, "hello|2|0.5||Gast")
        assert _run(a, b, lambda: "steam|0|slot|2|8" in _in(b))
        assert not _run(a, b, lambda: b.reporter.to_host(), seconds=0.5)
    finally:
        a.link.sock.close()
        b.link.sock.close()


def test_a_guest_without_webhook_is_told_when_its_host_keeps_reports(tmp_path):
    # A build without webhook.txt: the guest's game was told "disabled" at the
    # start and kept its send button off for the whole session (2026-12-17).
    folder = tmp_path / "reports"
    host_io, guest_io = _io(tmp_path / "host"), _io(tmp_path / "guest")
    (tmp_path / "host" / "CoopSync" / report.LOCAL_FILE).write_text(str(folder))
    a = coopnet.Bridge(str(host_io), LossyLink(47531, "127.0.0.1:47532", 0), str(tmp_path / "save_a"))
    b = coopnet.Bridge(str(guest_io), LossyLink(47532, "127.0.0.1:47531", 0), str(tmp_path / "save_b"))
    a.mouse_down = b.mouse_down = lambda: False
    b.reporter.webhook = None
    try:
        assert not b.reporter.enabled()
        _run(a, b, lambda: False, seconds=0.2)
        assert "report|0|" not in _in(b)       # the start is told by main(), not again here
        _lua(a, "steam|1|host|8|0.5")
        _lua(b, "steam|1|join|udp")
        _lua(b, "hello|2|0.5||Gast")
        assert _run(a, b, lambda: "report|0|enabled" in _in(b))
        # Nothing changed for the host: its game hears nothing more.
        assert "report|0|" not in _in(a)
    finally:
        a.link.sock.close()
        b.link.sock.close()
