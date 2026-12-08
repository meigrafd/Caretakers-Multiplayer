import hashlib
import json
import time

import update

SETUP = b"MZ fake installer"


def release(tag, data=SETUP, digest=None):
    return {"tag_name": tag, "assets": [
        {"name": "Caretakers-Multiplayer-0.9.0-manual.zip", "browser_download_url": "zip", "digest": "sha256:00"},
        {"name": f"Caretakers-Multiplayer-Setup-{tag[1:]}.exe", "browser_download_url": "setup", "size": len(data),
         "digest": digest or "sha256:" + hashlib.sha256(data).hexdigest()},
    ]}


def fake(rel, data=SETUP):
    def fetch(url, dest=None, progress=None):
        if dest is None:
            return json.dumps(rel).encode()
        with open(dest, "wb") as f:
            f.write(data)
        progress(len(data), len(data))
    return fetch


def mod(tmp_path, version="0.2.5", enabled="1"):
    d = tmp_path / "Voyage" / "Binaries" / "Win64" / "ue4ss" / "Mods" / "CoopSync"
    d.mkdir(parents=True)
    if version:
        (d / "update.ini").write_text(f"[update]\nversion={version}\nenabled={enabled}\n")
    return d


def events(u):
    for _ in range(200):
        if not u.busy:
            break
        time.sleep(0.01)
    return [e.decode() for e in u.take_events()]


def test_newer_release_is_offered_and_downloaded(tmp_path):
    u = update.Updater(mod(tmp_path), fake(release("v0.3.0")))
    u.check()
    assert events(u) == ["update|0|available|0.3.0"]
    u.command(["get"])
    ev = events(u)
    assert ev[-1] == "update|0|ready|0.3.0" and "update|0|progress|100" in ev
    assert open(u.ready, "rb").read() == SETUP


def test_same_or_older_is_quiet(tmp_path):
    u = update.Updater(mod(tmp_path), fake(release("v0.2.5")))
    u.check()
    assert events(u) == []


def test_no_ini_means_no_check(tmp_path):
    called = []
    u = update.Updater(mod(tmp_path, version=None), lambda *a, **k: called.append(a))
    u.check()
    assert not u.enabled and called == []


def test_disabled_ini(tmp_path):
    u = update.Updater(mod(tmp_path, enabled="0"), fake(release("v9.0.0")))
    u.check()
    assert events(u) == []


def test_bad_checksum_is_refused(tmp_path):
    u = update.Updater(mod(tmp_path), fake(release("v0.3.0", digest="sha256:" + "0" * 64)))
    u.check()
    events(u)
    u.command(["get"])
    assert events(u)[-1].startswith("update|0|error|checksum")
    assert u.ready is None


def test_game_dir(tmp_path):
    assert update.game_dir(mod(tmp_path)) == tmp_path


def _zip(version):
    import io, zipfile
    buf = io.BytesIO()
    base = "Voyage/Binaries/Win64/ue4ss/Mods/CoopSync"
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(f"{base}/Scripts/main.lua", f"-- {version}")
        z.writestr(f"{base}/coopnet/coopnet.exe", b"MZ new")
        z.writestr(f"{base}/update.ini", f"[update]\nversion={version}\n")
        z.writestr("../outside.txt", "no")
    return buf.getvalue()


def wine_release(tag, data):
    return {"tag_name": tag, "assets": [
        {"name": f"Caretakers-Multiplayer-Setup-{tag[1:]}.exe", "browser_download_url": "https://x/setup.exe", "digest": "sha256:00"},
        {"name": f"Caretakers-Multiplayer-{tag[1:]}-manual.zip", "browser_download_url": f"https://x/Caretakers-Multiplayer-{tag[1:]}-manual.zip",
         "size": len(data), "digest": "sha256:" + hashlib.sha256(data).hexdigest()},
    ]}


def test_wine_installs_the_manual_zip(tmp_path, monkeypatch):
    started = []
    monkeypatch.setattr(update.os, "startfile", started.append, raising=False)
    d = mod(tmp_path)
    (d / "coopnet").mkdir()
    (d / "coopnet" / "coopnet.exe").write_bytes(b"MZ old")
    data = _zip("0.3.0")
    u = update.Updater(d, fake(wine_release("v0.3.0", data), data), wine=True)
    u.check()
    assert events(u) == ["update|0|available|0.3.0"]
    u.command(["get"])
    assert events(u)[-1] == "update|0|ready|0.3.0"
    assert u.ready.endswith("-manual.zip")
    assert u.install()
    assert (d / "coopnet" / "coopnet.exe").read_bytes() == b"MZ new"
    assert (d / "coopnet" / "coopnet.exe.old").read_bytes() == b"MZ old"
    assert "version=0.3.0" in (d / "update.ini").read_text()
    assert (d / "Scripts" / "main.lua").read_text() == "-- 0.3.0"
    assert not (tmp_path.parent / "outside.txt").exists()
    assert started == ["steam://rungameid/1783560"]
    update.Updater(d, fake(wine_release("v0.3.0", data), data), wine=True)
    assert not list(d.rglob("*.old"))


def test_wine_without_ini_reads_release_lua(tmp_path):
    d = mod(tmp_path, version=None)
    (d / "Scripts").mkdir()
    (d / "Scripts" / "release.lua").write_text('return "0.2.30"\n')
    assert update.Updater(d, fake(release("v0.3.0")), wine=True).version == (0, 2, 30)
    assert not update.Updater(d, fake(release("v0.3.0")), wine=False).enabled


def _ready(tmp_path, monkeypatch, wine=False):
    """A downloaded and verified update, with %TEMP% inside tmp_path."""
    import tempfile
    tmp = tmp_path / "temp"
    tmp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp))
    d = mod(tmp_path)
    if wine:
        data = _zip("0.3.0")
        u = update.Updater(d, fake(wine_release("v0.3.0", data), data), wine=True)
    else:
        u = update.Updater(d, fake(release("v0.3.0")), wine=False)
    u.check()
    events(u)
    u.command(["get"])
    assert events(u)[-1] == "update|0|ready|0.3.0"
    return u, d, tmp


class FakeShell:
    def __init__(self):
        self.calls = []

    def ShellExecuteW(self, *args):
        self.calls.append(args)
        return 42


def _fake_windll(monkeypatch):
    import ctypes
    import types
    shell = FakeShell()
    monkeypatch.setattr(ctypes, "windll", types.SimpleNamespace(shell32=shell), raising=False)
    return shell


def test_download_goes_to_a_private_folder(tmp_path, monkeypatch):
    import os
    u, _, tmp = _ready(tmp_path, monkeypatch)
    parent = os.path.dirname(u.ready)
    assert os.path.normcase(parent) != os.path.normcase(str(tmp))
    assert os.path.normcase(os.path.dirname(parent)) == os.path.normcase(str(tmp))
    assert os.path.basename(parent).startswith("CaretakersMP-")


def test_installer_changed_after_download_is_not_started(tmp_path, monkeypatch):
    shell = _fake_windll(monkeypatch)
    u, _, _ = _ready(tmp_path, monkeypatch)
    with open(u.ready, "wb") as f:
        f.write(b"MZ something else")
    assert u.install() is False
    assert shell.calls == [] and u.ready is None


def test_unchanged_installer_is_started_once(tmp_path, monkeypatch):
    shell = _fake_windll(monkeypatch)
    u, _, _ = _ready(tmp_path, monkeypatch)
    path = u.ready
    assert u.install() is True
    assert len(shell.calls) == 1 and shell.calls[0][1] == "runas" and shell.calls[0][2] == path


def test_a_later_check_does_not_change_the_verified_hash(tmp_path, monkeypatch):
    shell = _fake_windll(monkeypatch)
    u, _, _ = _ready(tmp_path, monkeypatch)
    u.fetch = fake(release("v0.3.1", data=b"MZ other build"))
    u.check()
    events(u)
    assert u.install() is True and len(shell.calls) == 1


def test_deleted_installer_gives_false_without_an_exception(tmp_path, monkeypatch):
    import os
    shell = _fake_windll(monkeypatch)
    u, _, _ = _ready(tmp_path, monkeypatch)
    os.remove(u.ready)
    assert u.install() is False and shell.calls == []


def test_wine_zip_changed_after_download_is_not_unpacked(tmp_path, monkeypatch):
    started = []
    monkeypatch.setattr(update.os, "startfile", started.append, raising=False)
    u, d, _ = _ready(tmp_path, monkeypatch, wine=True)
    with open(u.ready, "wb") as f:
        f.write(_zip("6.6.6"))
    assert u.install() is False
    assert (d / "update.ini").read_text() == "[update]\nversion=0.2.5\nenabled=1\n"
    assert not (d / "Scripts").exists() and started == []


def test_wine_deleted_zip_gives_false(tmp_path, monkeypatch):
    import os
    u, d, _ = _ready(tmp_path, monkeypatch, wine=True)
    os.remove(u.ready)
    assert u.install() is False
