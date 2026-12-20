"""Friend list traffic between coopnet instances (channel 1, apart from the game).

Status (`who` -> `state`) is only answered for ids the mod has approved; friend
requests (`req`, `ok`, `no`, `bye`) are passed to the mod from anyone, since
that is how two players become friends. Nothing here ever chooses the game peer.

`mod?` -> `mod|<version>` tells a Steam friend that CoopSync runs here and
which version, nothing more (no world, no state): the Multiplayer window lists
Steam friends with the mod, so they can be added without an invite code (user
2026-12-09). Answered only to ids on this player's Steam friend list.
"""
import re

import steam

_STEAM_ID = re.compile(r"^\d{17}$")
_PROFILE = re.compile(r"steamcommunity\.com/profiles/(\d{17})/?$", re.IGNORECASE)
_UDP = re.compile(r"^udp:\d{1,5}$")


def parse_id(text):
    text = (text or "").strip()
    if _STEAM_ID.match(text) or _UDP.match(text):
        return text
    m = _PROFILE.search(text)
    if m:
        return m.group(1)
    sid = steam.decode_code(text)
    return str(sid) if sid else None


def _clean(s):
    return (s or "").replace("|", "/").replace("\n", " ").replace("\r", " ")


def _release(s):
    """A release number as the mod names it (0.3.35, dev), or nothing."""
    return s if s and len(s) <= 24 and all(c.isalnum() or c in ".-" for c in s) else ""


def _with(line, release):
    """The line with the release as one more field; unchanged without one (as older builds write it)."""
    return f"{line}|{release}" if release else line


class Social:
    def __init__(self, version=""):
        self.version = version
        # The release the player runs (0.3.35): shown in the friends' lists
        # next to the protocol version, which only says who fits whom.
        self.release = ""
        self.mode, self.world = "menu", ""
        self.approved = set()
        # Whether a hosted session has no room for this asker (coopnet sets it).
        self.full_fn = lambda asker: False
        # Whether an id is a Steam friend of this player (coopnet sets it from
        # the Steam link); nobody else learns that the mod runs here.
        self.friend_fn = lambda sid: False

    def command(self, args):
        """Lua commands; returns (packets [(to_id, bytes)], lines for Lua)."""
        cmd = args[0]
        if cmd == "approved":
            self.approved = set(filter(None, (args[1] if len(args) > 1 else "").split(",")))
            return [], []
        if cmd == "state":
            self.mode = args[1] if len(args) > 1 and args[1] else "menu"
            self.world = args[2] if len(args) > 2 else ""
            if len(args) > 3 and args[3]:
                self.version = args[3]
            if len(args) > 4:
                self.release = _release(args[4])
            return [], []
        if cmd in ("ask", "qsend") and len(args) < (2 if cmd == "ask" else 3):
            return [], []
        if cmd == "ask":
            return [(i, b"who") for i in filter(None, args[1].split(","))], []
        if cmd == "probe":
            return [(i, b"mod?") for i in filter(None, (args[1] if len(args) > 1 else "").split(","))], []
        if cmd == "qsend":
            return [(args[1], "|".join(args[2:]).encode("utf-8"))], []
        return [], [f"steam|0|error|unknown command {cmd}"]

    def _state(self, asker):
        mode = self.mode
        if mode == "host" and self.full_fn(asker):
            mode = "full"
        # A host names its release only, not the protocol version: the
        # windows up to 0.3.35 switch Join off for a host of another protocol
        # version, so that host could never offer them its own copy
        # (hostupdate). Without the field their button is on; the join itself
        # settles who fits (hello, refused), and says so.
        version = "" if mode in ("host", "full") else _clean(self.version)
        return _with(f"state|{mode}|{_clean(self.world)}|{version}", self.release).encode("utf-8")

    def incoming(self, sender, data):
        parts = data.decode("utf-8", "replace").split("|")
        kind = parts[0]
        if kind == "who":
            return ([(sender, self._state(sender))], []) if sender in self.approved else ([], [])
        if kind == "state":
            if sender not in self.approved:
                return [], []
            mode, world, version = (_clean(p) for p in (parts[1:] + ["", "", ""])[:3])
            return [], [_with(f"steam|0|friendstate|{sender}|{mode}|{world}|{version}", _release(parts[4] if len(parts) > 4 else ""))]
        if kind == "mod?":
            return ([(sender, _with(f"mod|{_clean(self.version)}", self.release).encode("utf-8"))], []) if self.friend_fn(sender) else ([], [])
        if kind == "mod":
            return [], [_with(f"steam|0|modfriend|{sender}|{_clean(parts[1] if len(parts) > 1 else '')}", _release(parts[2] if len(parts) > 2 else ""))]
        if kind == "req":
            return [], [f"steam|0|request|{sender}|{_clean(parts[1] if len(parts) > 1 else '')}"]
        if kind == "ok":
            return [], [f"steam|0|accepted|{sender}"]
        if kind == "no":
            return [], [f"steam|0|declined|{sender}"]
        if kind == "bye":
            return [], [f"steam|0|removed|{sender}"]
        return [], []
