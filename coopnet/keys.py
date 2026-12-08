"""Keys typed while the mod's bug report box is open, read here and sent to the mod.

Players typed into the box and nothing came (reports 2-5/12): the box had the
focus at each click but lost it every tick to something in the game, so the
game's own text input never got the keys (report efbd 2026-12-05, host at the
boat's wheel). The mod uses these only when the box itself stays empty.

GetAsyncKeyState reads the whole desktop, so keys are read only while the
game's own window is in front, and only for LEASE seconds after the mod's last
typing|1: the mod renews it every second while the report page is open, and
any way out of the world (title screen, session end, a hung game) ends it
without a typing|0 having to come.
"""
import ctypes

BACKSPACE = 0x08
LEASE = 3.0
SKIP = {0x10, 0x11, 0x12, 0x14, 0x1B, 0x0D, 0x09, 0x5B, 0x5C, 0x5D, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5}


class Typing:
    def __init__(self, user32=None, pid_fn=None):
        self.on = False
        self.until = 0.0
        self.down = set()
        self.u = user32
        self.pid_fn = pid_fn        # the game's process id, or None
        self.pid = None
        self.pid_logged = False

    def set(self, on, now):
        if not on:
            self.on = False
            return
        if not self.on or now >= self.until:
            # A new lease: no key counts as held, and the game's process is
            # looked up again (the game may have been started anew).
            self.down = set()
            self.pid = self._game_pid()
        self.on, self.until = True, now + LEASE

    def _game_pid(self):
        try:
            pid = self.pid_fn() if self.pid_fn else None
        except (OSError, ValueError, IndexError):
            pid = None
        if pid is None and not self.pid_logged:
            self.pid_logged = True
            print("coopnet: tangentläsaren hittar inte spelets process, läser inga tangenter", flush=True)
        return pid

    def _user32(self):
        if self.u is None:
            u = ctypes.WinDLL("user32")
            vp, ui = ctypes.c_void_p, ctypes.c_uint
            u.GetForegroundWindow.restype = vp
            u.GetWindowThreadProcessId.argtypes = [vp, vp]
            u.GetKeyboardLayout.restype = vp
            u.GetKeyboardLayout.argtypes = [ctypes.c_ulong]
            u.MapVirtualKeyExW.argtypes = [ui, ui, vp]
            u.ToUnicodeEx.argtypes = [ui, ui, vp, ctypes.c_wchar_p, ctypes.c_int, ui, vp]
            self.u = u
        return self.u

    def poll(self, now):
        """Code points of keys pressed since the last poll (8 = backspace)."""
        if self.on and now >= self.until:
            self.on = False
        if not self.on or self.pid is None:
            return []
        u = self._user32()
        front = ctypes.c_ulong()
        tid = u.GetWindowThreadProcessId(u.GetForegroundWindow(), ctypes.byref(front))
        if front.value != self.pid:
            # Another program in front: nothing read. down is kept, so a key
            # still held when the game is back is not sent again.
            return []
        pressed = {vk for vk in range(0x08, 0xFF) if vk not in SKIP and u.GetAsyncKeyState(vk) & 0x8000}
        new = pressed - self.down
        self.down = pressed
        if not new:
            return []
        state = (ctypes.c_ubyte * 256)()
        for vk in (0x10, 0x11, 0x12, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5):
            if u.GetAsyncKeyState(vk) & 0x8000:
                state[vk] = 0x80
        if u.GetKeyState(0x14) & 1:
            state[0x14] = 0x01
        ctrl_only = state[0x11] and not state[0x12]
        hkl = u.GetKeyboardLayout(tid)
        out = []
        for vk in sorted(new):
            if vk == BACKSPACE:
                out.append(BACKSPACE)
                continue
            if ctrl_only:
                continue
            buf = ctypes.create_unicode_buffer(8)
            scan = u.MapVirtualKeyExW(vk, 0, hkl)
            # Flag 4: leaves the keyboard's dead-key state alone for the game.
            n = u.ToUnicodeEx(vk, scan, state, buf, 8, 4, hkl)
            if n > 0:
                out.extend(ord(c) for c in buf.value[:n] if ord(c) >= 0x20)
        return out
