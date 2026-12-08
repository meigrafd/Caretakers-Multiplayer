from types import SimpleNamespace

import clip


def test_read_returns_none_when_the_lock_fails(monkeypatch):
    calls = []
    monkeypatch.setattr(clip, "user32", SimpleNamespace(
        OpenClipboard=lambda hwnd: 1,
        GetClipboardData=lambda fmt: 5,
        CloseClipboard=lambda: calls.append("close")))
    monkeypatch.setattr(clip, "kernel32", SimpleNamespace(
        GlobalLock=lambda h: None,
        GlobalUnlock=lambda h: calls.append("unlock")))
    assert clip.read() is None
    # Nothing was locked, so nothing is unlocked; the clipboard is still closed.
    assert calls == ["close"]
