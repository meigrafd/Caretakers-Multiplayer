import coopnet
import keys

GAME = 7


class FakeUser32:
    def __init__(self):
        self.held = set()
        self.front = GAME           # process id of the foreground window

    def GetAsyncKeyState(self, vk):
        return 0x8000 if vk in self.held else 0

    def GetKeyState(self, vk):
        return 0

    def GetForegroundWindow(self):
        return 1

    def GetWindowThreadProcessId(self, hwnd, pid):
        if pid is not None:
            pid._obj.value = self.front
        return 1

    def GetKeyboardLayout(self, tid):
        return 0x0409

    def MapVirtualKeyExW(self, vk, kind, hkl):
        return 0

    def ToUnicodeEx(self, vk, scan, state, buf, size, flags, hkl):
        c = chr(vk) if state[0x10] else chr(vk).lower()
        buf.value = c
        return 1


def _typing(u, pid=GAME):
    return keys.Typing(u, pid_fn=lambda: pid)


def test_typed_keys_once_per_press_with_shift_and_backspace():
    u = FakeUser32()
    t = _typing(u)
    u.held = {0x41}
    assert t.poll(0) == []          # off until the mod asks
    t.set(True, 0)
    assert t.poll(0) == [ord("a")]
    assert t.poll(0) == []          # held, not repeated
    u.held = {0x10, 0x42}
    assert t.poll(0) == [ord("B")]
    u.held = {0x08}
    assert t.poll(0) == [8]
    u.held = {0x11, 0x43}
    assert t.poll(0) == []          # ctrl+c is no text


def test_lease_ends_by_itself_after_three_seconds():
    u = FakeUser32()
    t = _typing(u)
    t.set(True, 10.0)
    u.held = {0x41}
    assert t.poll(12.9) == [ord("a")]
    u.held = {0x42}
    assert t.poll(13.0) == []       # no typing|0 came: the lease is over
    assert not t.on


def test_renewal_extends_without_repeating_a_held_key():
    u = FakeUser32()
    t = _typing(u)
    t.set(True, 0.0)
    u.held = {0x41}
    assert t.poll(0.5) == [ord("a")]
    for now in (1.0, 2.0, 3.0, 4.0):
        t.set(True, now)
        assert t.poll(now + 0.5) == []   # still held: not sent again
    u.held = {0x42}
    assert t.poll(5.0) == [ord("b")]     # the lease from 4.0 still runs


def test_other_window_in_front_reads_nothing():
    u = FakeUser32()
    t = _typing(u)
    t.set(True, 0.0)
    u.held = {0x41}
    assert t.poll(0.1) == [ord("a")]
    u.front = 99                     # Alt+Tab to the browser
    u.held = {0x41, 0x42}
    assert t.poll(0.2) == []
    u.front = GAME
    u.held = {0x41}                  # still held from before: kept, not sent again
    assert t.poll(0.3) == []


def test_unknown_game_process_reads_nothing_and_logs_once(capsys):
    u = FakeUser32()
    t = _typing(u, pid=None)
    t.set(True, 0.0)
    u.held = {0x41}
    assert t.poll(0.1) == []
    t.set(False, 0.2)
    t.set(True, 0.3)
    assert t.poll(0.4) == []
    assert capsys.readouterr().out.count("tangentläsaren") == 1


def test_process_looked_up_again_at_a_new_lease():
    u = FakeUser32()
    pids = [5, GAME]
    t = keys.Typing(u, pid_fn=lambda: pids.pop(0))
    t.set(True, 0.0)
    u.held = {0x41}
    assert t.poll(0.1) == []         # the game was restarted: an old process id
    t.set(True, 1.0)                 # a renewal keeps the lease's process
    assert t.poll(1.1) == []
    t.set(True, 10.0)                # a new lease after the old one ended
    assert t.poll(10.1) == [ord("a")]


def test_keys_reach_lua_while_typing(tmp_path, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(coopnet.time, "monotonic", lambda: clock[0])
    d = tmp_path / "k"
    d.mkdir()
    b = coopnet.Bridge(str(d), coopnet.UdpLink(47141, "127.0.0.1:47142"), str(tmp_path / "save"))
    b.mouse_down = lambda: False
    u = FakeUser32()
    b.typing = _typing(u)
    with open(b.out_path, "ab") as f:
        f.write(b"typing|1|1\n")
    u.held = {0x48}
    b.step()
    with open(b.in_path, "rb") as f:
        assert f.read().decode().splitlines() == ["key|0|104"]
    clock[0] = 103.0                 # no renewal from the mod: the lease is over
    u.held = {0x49}
    b.step()
    with open(b.in_path, "rb") as f:
        assert f.read().decode().splitlines() == ["key|0|104"]
    b.link.sock.close()
