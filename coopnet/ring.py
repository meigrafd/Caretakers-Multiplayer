"""coopnet's side of the shared memory CoopSync's DLL makes (native/src/ring.hpp).

The game makes the memory; coopnet only opens it, by the name the mod writes
to <io>/ring. Windows only (also under wine): elsewhere nothing is opened and
coopnet stays on the files.
"""
import ctypes
import os

MAGIC = 0x32474E4952504F43          # "COPRING2"
RING_BYTES = 1 << 20
RING_SIZE = 128 + RING_BYTES
SIZE = 64 + 2 * RING_SIZE
# The header's words (8 bytes each).
W_MAGIC, W_STARTS, W_GAME_WRITES, W_PEER_READS, W_PEER_WRITES = range(5)
# The marker: the last line a side writes to its file before the ring.
MARKER = b"ring|0|on"
NAME_FILE = "ring"

if os.name == "nt":
    from ctypes import wintypes
    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.OpenFileMappingW.restype = wintypes.HANDLE
    _k32.OpenFileMappingW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    _k32.CreateFileMappingW.restype = wintypes.HANDLE
    _k32.CreateFileMappingW.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                                        wintypes.LPCWSTR]
    _k32.MapViewOfFile.restype = ctypes.c_void_p
    _k32.MapViewOfFile.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_size_t]
    _k32.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
    _k32.OpenEventW.restype = wintypes.HANDLE
    _k32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    _k32.CreateEventW.restype = wintypes.HANDLE
    _k32.CreateEventW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    _k32.SetEvent.argtypes = [wintypes.HANDLE]
    _k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    _k32.CreateWaitableTimerExW.restype = wintypes.HANDLE
    _k32.CreateWaitableTimerExW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
    _k32.SetWaitableTimer.argtypes = [wintypes.HANDLE, ctypes.POINTER(ctypes.c_int64), wintypes.LONG, wintypes.LPVOID,
                                      wintypes.LPVOID, wintypes.BOOL]
    _k32.WaitForMultipleObjects.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE), wintypes.BOOL, wintypes.DWORD]
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
else:
    _k32 = None

FILE_MAP_ALL_ACCESS = 0xF001F
SYNCHRONIZE, EVENT_MODIFY_STATE = 0x00100000, 0x0002
INVALID_HANDLE = ctypes.c_void_p(-1).value
# A timer that keeps its time to the tenth of a millisecond (Windows 10 1803
# and later; older ones give no handle and wait() falls back).
TIMER_HIGH_RESOLUTION, TIMER_ALL_ACCESS = 0x2, 0x1F0003
# The wait's own limit behind the timer, should the timer never fire.
WAIT_SLACK_MS = 20


class Ring:
    def __init__(self, buf, offset):
        self._buf = buf
        # Counters as whole 8-byte words: one load, one store. x64 keeps the
        # order of stores, so the data is there before the new head is.
        self._words = buf[offset:offset + 128].cast("Q")
        self._data = offset + 128

    def close(self):
        self._words.release()

    def used(self):
        return self._words[0] - self._words[8]

    def write(self, message):
        """All or nothing: False when there is no room for the whole message."""
        head, used = self._words[0], self._words[0] - self._words[8]
        if len(message) > RING_BYTES - used:
            return False
        start = head % RING_BYTES
        first = min(len(message), RING_BYTES - start)
        at = self._data
        self._buf[at + start:at + start + first] = message[:first]
        self._buf[at:at + len(message) - first] = message[first:]
        self._words[0] = head + len(message)
        return True

    def read(self):
        head, tail = self._words[0], self._words[8]
        size = head - tail
        if not size:
            return b""
        start = tail % RING_BYTES
        first = min(size, RING_BYTES - start)
        at = self._data
        out = bytes(self._buf[at + start:at + start + first]) + bytes(self._buf[at:at + size - first])
        self._words[8] = head
        return out

    def skip(self):
        self._words[8] = self._words[0]


class Shared:
    """The memory, opened (coopnet) or made (create=True: the tests, as the DLL)."""

    def __init__(self, name, create=False):
        if _k32 is None:
            raise OSError("no shared memory here")
        full = "Local\\" + name
        if create:
            self._map = _k32.CreateFileMappingW(INVALID_HANDLE, None, 0x04, 0, SIZE, full)  # PAGE_READWRITE
            self._wake = _k32.CreateEventW(None, False, False, full + ".wake")
        else:
            self._map = _k32.OpenFileMappingW(FILE_MAP_ALL_ACCESS, False, full)
            self._wake = _k32.OpenEventW(SYNCHRONIZE | EVENT_MODIFY_STATE, False, full + ".wake") if self._map else None
        self._view = _k32.MapViewOfFile(self._map, FILE_MAP_ALL_ACCESS, 0, 0, SIZE) if self._map and self._wake else None
        if not self._view:
            err = ctypes.get_last_error()
            for h in (self._map, self._wake):
                if h:
                    _k32.CloseHandle(h)
            raise OSError(f"shared memory {name} not opened (error {err})")
        self._timer = _k32.CreateWaitableTimerExW(None, None, TIMER_HIGH_RESOLUTION, TIMER_ALL_ACCESS)
        self._both = (wintypes.HANDLE * 2)(self._wake, self._timer) if self._timer else None
        self.name = name
        self._buf = memoryview((ctypes.c_char * SIZE).from_address(self._view)).cast("B")
        self._top = self._buf[0:64].cast("Q")
        self.to_peer = Ring(self._buf, 64)
        self.to_game = Ring(self._buf, 64 + RING_SIZE)

    def word(self, i):
        return self._top[i]

    def set_word(self, i, value):
        self._top[i] = value

    @property
    def ready(self):
        return self._top[W_MAGIC] == MAGIC

    def wait(self, ms):
        """Sleeps until the game wrote something, `ms` at most."""
        # A plain wait with a limit of 2 ms came back after 15.4 ms (p50,
        # measured 2026-12-15): a wait's limit counts in the system's clock
        # ticks of 15.6 ms. It ended early only when the game wrote, so all
        # that came from the network (lines to pass on, acknowledgements,
        # the next pieces of a world) waited 7.7 ms on average for each hop
        # in place of the 2 ms the loop is meant to have. The limit is now a
        # timer of high resolution beside the game's signal: 2.1 ms (p50).
        if self._timer:
            due = ctypes.c_int64(-int(ms * 10000))
            if _k32.SetWaitableTimer(self._timer, ctypes.byref(due), 0, None, None, False):
                return _k32.WaitForMultipleObjects(2, self._both, False, int(ms) + WAIT_SLACK_MS) == 0
        return _k32.WaitForSingleObject(self._wake, int(ms)) == 0

    def wake(self):
        _k32.SetEvent(self._wake)

    def close(self):
        self.to_peer.close()
        self.to_game.close()
        self._top.release()
        self._buf.release()
        _k32.UnmapViewOfFile(self._view)
        _k32.CloseHandle(self._map)
        _k32.CloseHandle(self._wake)
        if self._timer:
            _k32.CloseHandle(self._timer)


def read_name(io_dir):
    try:
        with open(os.path.join(io_dir, NAME_FILE), encoding="ascii") as f:
            name = f.read().strip()
    except (OSError, ValueError):
        return None
    return name if name.startswith("CoopSync.") and len(name) < 80 else None


def game_pid(name):
    """The process that made the memory: the DLL puts the game's number into
    the name (CoopSync.<pid>.<tag>). None for a name of another form."""
    parts = (name or "").split(".")
    return int(parts[1]) if len(parts) > 2 and parts[1].isdigit() else None


def split_lines(data, most):
    """Whole lines in pieces of at most `most` bytes (a longer line alone)."""
    pieces, start = [], 0
    while start < len(data):
        end = start + most
        if end >= len(data):
            pieces.append(data[start:])
            break
        cut = data.rfind(b"\n", start, end)
        if cut < 0:
            cut = data.find(b"\n", end)
            if cut < 0:
                cut = len(data) - 1
        pieces.append(data[start:cut + 1])
        start = cut + 1
    return pieces
