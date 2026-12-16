"""Save file transfer over the line-based link: the file is cut into base64
chunks that each fit one UDP datagram, and the receiver only exposes the file
once every chunk is in and the hash of the whole matches."""
import base64
import collections
import hashlib
import os
import uuid

# 780 raw bytes are 1040 in base64; with the !file header (about 80 B) a chunk
# line stays inside one rudp piece (rudp.PIECE), so on the LAN it is one
# datagram instead of two. The receiver takes the count from the header, so
# the size is the sender's choice alone.
RAW_CHUNK = 780
FINISHED_KEEP = 16


class Chunks:
    """The chunk lines of one file, made when asked for: the file is read and
    hashed once (shared by every player it goes to), and a line is only
    encoded when it is sent. Building all of them up front blocked coopnet's
    loop for about 25 ms for a large world."""

    def __init__(self, path, name, data=None):
        if data is None:
            with open(path, "rb") as f:
                data = f.read()
        self.data = data
        self.digest = hashlib.sha1(self.data).hexdigest()
        self.tid = uuid.uuid4().hex[:8]
        self.safe = os.path.basename(name.replace("\\", "/"))
        self.n = max(1, (len(self.data) + RAW_CHUNK - 1) // RAW_CHUNK)
        self.size = len(self.data)
        self._tail = f"|{self.n}|{self.digest}|{self.safe}|".encode()
        self._head = f"file|{self.tid}|".encode()

    def line(self, i):
        raw = self.data[i * RAW_CHUNK:(i + 1) * RAW_CHUNK]
        return self._head + b"%d" % i + self._tail + base64.b64encode(raw)

    def __len__(self):
        return self.n

    def __getitem__(self, i):
        if isinstance(i, slice):
            return [self.line(k) for k in range(self.n)[i]]
        if not -self.n <= i < self.n:
            raise IndexError(i)
        return self.line(i % self.n)

    def __iter__(self):
        return (self.line(i) for i in range(self.n))


def chunks(path, name):
    """The chunk lines of a file (lazy, see Chunks); list() them for a list."""
    return Chunks(path, name)


def parse(line):
    """(tid, index, count) of a chunk line, or None."""
    parts = line.split(b"|", 6)
    if len(parts) != 7 or parts[0] != b"file":
        return None
    # From another computer: a malformed line is dropped, never raised (an
    # exception here ended coopnet's loop, and the session for everyone).
    try:
        tid, i, n = parts[1].decode(), int(parts[2]), int(parts[3])
    except ValueError:
        return None
    if not 0 <= i < n:
        return None
    return tid, i, n


class Failed(Exception):
    """A transfer that came in whole but could not be taken: a broken file or
    a write that failed (disk full, the file held). The reason is short and
    names no path; the transfer is over, the player joins again."""


class Receiver:
    def __init__(self, dest_dir):
        self.dest_dir = dest_dir
        self.pending = {}
        # Transfers already finished: a late or resent chunk of one must not
        # start it over (the game would see the progress go back to 0).
        self.finished = collections.deque(maxlen=FINISHED_KEEP)

    def feed(self, line):
        parts = line.split(b"|", 6)
        if len(parts) != 7 or parts[0] != b"file":
            return None
        tid, i, n, digest, name = parts[1].decode(), int(parts[2]), int(parts[3]), parts[4].decode(), parts[5].decode()
        if tid in self.finished:
            return None
        if tid not in self.pending:
            # A guest takes one world at a time: a new transfer (the host
            # started over) ends any older one, whose chunks never come now.
            self.pending.clear()
        entry = self.pending.setdefault(tid, {"n": n, "digest": digest, "name": name, "parts": {}})
        entry["parts"][i] = base64.b64decode(parts[6])
        if len(entry["parts"]) < entry["n"]:
            return None
        del self.pending[tid]
        self.finished.append(tid)
        data = b"".join(entry["parts"][k] for k in range(entry["n"]))
        if hashlib.sha1(data).hexdigest() != entry["digest"]:
            raise Failed("world file broken")
        final = os.path.join(self.dest_dir, os.path.basename(entry["name"]))
        tmp = final + ".part"
        try:
            os.makedirs(self.dest_dir, exist_ok=True)
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, final)
        except OSError as e:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise Failed(e.strerror or "write failed") from e
        return final

    def clear(self):
        """Leaving the session: a transfer half in is never finished."""
        self.pending.clear()

    def progress(self, tid):
        entry = self.pending.get(tid)
        return (len(entry["parts"]), entry["n"]) if entry else None
