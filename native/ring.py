"""The other side of src/ring.hpp: the shared memory as coopnet would use it."""
import ctypes
import mmap
from ctypes import wintypes

MAGIC = 0x31474E4952504F43
RING_BYTES = 1 << 20
RING_SIZE = 128 + RING_BYTES
SIZE = 64 + 2 * RING_SIZE

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.CreateEventW.restype = wintypes.HANDLE
_k32.CreateEventW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
_k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
_k32.CloseHandle.argtypes = [wintypes.HANDLE]


class Ring:
    def __init__(self, mem, offset):
        self._mem = mem
        # Counters as whole 8-byte words: one load, one store. x64 keeps the
        # order of stores, so the data is there before the new head is.
        self._words = memoryview(mem)[offset:offset + 128].cast("Q")
        self._data = offset + 128

    def close(self):
        self._words.release()

    def write(self, message):
        """All or nothing: False when there is no room for the whole message."""
        head, used = self._words[0], self._words[0] - self._words[8]
        if len(message) > RING_BYTES - used:
            return False
        start = head % RING_BYTES
        first = min(len(message), RING_BYTES - start)
        at = self._data
        self._mem[at + start:at + start + first] = message[:first]
        self._mem[at:at + len(message) - first] = message[first:]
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
        out = self._mem[at + start:at + start + first] + self._mem[at:at + size - first]
        self._words[8] = head
        return out


class Bridge:
    """Either side may start first: whoever does makes the memory."""

    def __init__(self, name="CoopSyncNative"):
        self._mem = mmap.mmap(-1, SIZE, tagname="Local\\" + name)
        self._top = memoryview(self._mem)[0:64].cast("Q")
        self._wake = _k32.CreateEventW(None, False, False, f"Local\\{name}.wake")
        self.from_game = Ring(self._mem, 64)
        self.to_game = Ring(self._mem, 64 + RING_SIZE)

    @property
    def ready(self):
        return self._top[0] == MAGIC

    @property
    def starts(self):
        """Goes up when the game starts again: its old state is gone."""
        return self._top[1]

    def wait(self, ms):
        """Sleeps until the game wrote something, `ms` at most."""
        return _k32.WaitForSingleObject(self._wake, ms) == 0

    def close(self):
        self.from_game.close()
        self.to_game.close()
        self._top.release()
        self._mem.close()
        _k32.CloseHandle(self._wake)
