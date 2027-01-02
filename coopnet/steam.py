"""Steam transport for coopnet: SteamNetworkingMessages through Valve's relay
network (no port forwarding), friend list and game invites. Uses the game's
own steam_api64.dll through the flat API with manual callback dispatch."""
import base64
import ctypes
import os
import time
from ctypes import c_bool, c_char_p, c_float, c_int, c_int64, c_size_t, c_uint32, c_uint64, c_void_p

from rudp import LIMIT, OK, LinkStatus
import log
import worldchat

APP_ID = "1783560"
CODE_PREFIX = "TLC-"

CB_SESSION_REQUEST = 1251
CB_SESSION_FAILED = 1252        # SteamNetworkingMessagesSessionFailed_t
CB_PERSONA_CHANGE = 304
CB_JOIN_REQUESTED = 337
FRIEND_CHANNEL = 1
PEER_QUIET = 10.0
SEND_UNRELIABLE = 0
SEND_NO_NAGLE = 1
SEND_RELIABLE = 8
SEND_AUTO_RESTART = 32
IDENTITY_STEAMID = 16
STATE_NONE = 0
STATE_CONNECTED = 3
# How long a link_status answer is used again: the session asks for every
# peer on every loop (2.5 ms), and the numbers change on Steam's own beat.
STATUS_CACHE = 0.010
CONFIG_SEND_BUFFER_SIZE = 9     # k_ESteamNetworkingConfig_SendBufferSize
CONFIG_SEND_RATE_MIN = 10       # k_ESteamNetworkingConfig_SendRateMin
CONFIG_SEND_RATE_MAX = 11       # k_ESteamNetworkingConfig_SendRateMax
CONFIG_SCOPE_GLOBAL = 1
CONFIG_TYPE_INT32 = 1
# Steam's own cap per link is 256 KB/s: a world went no faster to a guest
# whatever the host's upload (2026-12-04). Steam's bandwidth estimate still
# finds what the line takes below this; coopnet's file pump slows the
# transfers once game lines queue (coopnet.py, FILE_*).
SEND_RATE_MAX = 4 * 1024 * 1024
# Raising the maximum alone changed nothing: Steam does not estimate here, it
# sends at SendRateMin, 262144 B/s by default. Every link's status said "rate
# 262144 B/s" and every world went at 165-168 KB/s whoever got it, with no
# resend and no cut (reports 20261214: 21 s for a world of 3.5 MB). So the
# minimum is what sets the speed. 2 MB/s: a world of 4-6 MB in about 3 s.
# A slow uplink is not flooded by this: the file pump hands Steam no new
# chunk while 160 KB to a player are unacknowledged (coopnet.IN_FLIGHT_BYTES),
# so a transfer goes as fast as the acknowledgements come back, as it did at
# 256 KB/s on a line slower than that. Game lines are a few KB/s and do not
# come near either rate.
SEND_RATE_MIN = 2 * 1024 * 1024
PERSONA_OFFLINE = 0
FRIEND_RELATIONSHIP = 3   # k_EFriendRelationshipFriend
FRIEND_FLAG_IMMEDIATE = 4


class SteamUnavailable(Exception):
    pass


def encode_code(steam_id):
    raw = int(steam_id).to_bytes(8, "big")
    return CODE_PREFIX + base64.b32encode(raw).decode().rstrip("=").lower()


def decode_code(text):
    text = (text or "").strip().upper()
    if not text.startswith(CODE_PREFIX):
        return None
    body = text[len(CODE_PREFIX):]
    try:
        raw = base64.b32decode(body + "=" * (-len(body) % 8))
    except (ValueError, base64.binascii.Error):
        return None
    if len(raw) != 8:
        return None
    return int.from_bytes(raw, "big")


class Identity(ctypes.Structure):
    _fields_ = [("type", c_int), ("size", c_int), ("steam_id", c_uint64), ("_rest", ctypes.c_byte * 120)]

    @classmethod
    def of(cls, steam_id):
        return cls(IDENTITY_STEAMID, 8, steam_id)


class RealTimeStatus(ctypes.Structure):
    """SteamNetConnectionRealTimeStatus_t (steamnetworkingtypes.h, SDK 1.64)."""
    _fields_ = [("state", c_int), ("ping", c_int), ("quality_local", c_float), ("quality_remote", c_float),
                ("out_pps", c_float), ("out_bps", c_float), ("in_pps", c_float), ("in_bps", c_float),
                ("send_rate", c_int), ("pending_unreliable", c_int), ("pending_reliable", c_int),
                ("sent_unacked_reliable", c_int), ("queue_time", c_int64), ("_reserved", c_uint32 * 16)]


# A wrong layout would read garbage as the gate's numbers: checked at import.
assert ctypes.sizeof(RealTimeStatus) == 120
assert RealTimeStatus.send_rate.offset == 32 and RealTimeStatus.pending_unreliable.offset == 36
assert RealTimeStatus.pending_reliable.offset == 40 and RealTimeStatus.queue_time.offset == 48


class CallbackMsg(ctypes.Structure):
    _fields_ = [("user", c_int), ("callback", c_int), ("param", c_void_p), ("size", c_int)]


# Only the fields we read; the struct is released by the API.
class NetMessage(ctypes.Structure):
    _fields_ = [("data", c_void_p), ("size", c_int), ("conn", c_uint32), ("peer", Identity)]


class PersonaChange(ctypes.Structure):
    _fields_ = [("steam_id", c_uint64), ("flags", c_int)]


class JoinRequested(ctypes.Structure):
    _fields_ = [("friend", c_uint64), ("connect", ctypes.c_char * 256)]


class SteamLink:
    def __init__(self, dll_path, work_dir):
        if not dll_path or not os.path.isfile(dll_path):
            raise SteamUnavailable(f"cannot find {dll_path}")
        # SteamAPI_Init reads the app id from steam_appid.txt in the working directory.
        os.makedirs(work_dir, exist_ok=True)
        with open(os.path.join(work_dir, "steam_appid.txt"), "w") as f:
            f.write(APP_ID)
        os.chdir(work_dir)
        try:
            dll = ctypes.CDLL(dll_path)
        except OSError as e:
            raise SteamUnavailable(str(e))
        self.dll = dll
        self._prototypes()
        err = ctypes.create_string_buffer(1024)
        if dll.SteamAPI_InitFlat(err) != 0:
            raise SteamUnavailable(err.value.decode(errors="replace") or "SteamAPI_InitFlat failed")
        dll.SteamAPI_ManualDispatch_Init()
        self.pipe = dll.SteamAPI_GetHSteamPipe()
        self.user = c_void_p(dll.SteamAPI_SteamUser_v023())
        self.friends_if = c_void_p(dll.SteamAPI_SteamFriends_v018())
        self.msgs = c_void_p(dll.SteamAPI_SteamNetworkingMessages_SteamAPI_v002())
        dll.SteamAPI_ISteamNetworkingUtils_InitRelayNetworkAccess(c_void_p(dll.SteamAPI_SteamNetworkingUtils_SteamAPI_v004()))
        self.me = dll.SteamAPI_ISteamUser_GetSteamID(self.user)
        self.my_id = str(self.me)
        self.utils = c_void_p(dll.SteamAPI_SteamNetworkingUtils_SteamAPI_v004())
        self.events = []
        self.world_chat = None      # worldchat.WorldChat, once the mod has named it
        self.q = []
        self.names_wanted = set()
        self.lost = []              # Steam ids whose session failed (CB_SESSION_FAILED)
        self.status_cache = {}      # addr -> [read at, LinkStatus, bytes sent since]
        self.has_status = hasattr(dll, "SteamAPI_ISteamNetworkingMessages_GetSessionConnectionInfo")
        self.set_global_int(CONFIG_SEND_RATE_MAX, SEND_RATE_MAX)
        self.set_global_int(CONFIG_SEND_RATE_MIN, SEND_RATE_MIN)
        # The first real session shows whether the 512 KB send buffer (the
        # documented default) holds for the game's DLL.
        log.info(f"Steam SendBufferSize {self.send_buffer_size()}, "
              f"SendRateMin {self.get_global_int(CONFIG_SEND_RATE_MIN)}, "
              f"SendRateMax {self.get_global_int(CONFIG_SEND_RATE_MAX)}")
        # One buffer for both receive calls: they run in the 2 ms loop, and a new
        # 64-pointer array each time was a thousand allocations a second.
        self.buf = (ctypes.POINTER(NetMessage) * 64)()

    def _prototypes(self):
        d = self.dll
        d.SteamAPI_InitFlat.restype = c_int
        d.SteamAPI_GetHSteamPipe.restype = c_int
        d.SteamAPI_ManualDispatch_RunFrame.argtypes = [c_int]
        d.SteamAPI_ManualDispatch_GetNextCallback.argtypes = [c_int, ctypes.POINTER(CallbackMsg)]
        d.SteamAPI_ManualDispatch_GetNextCallback.restype = c_bool
        d.SteamAPI_ManualDispatch_FreeLastCallback.argtypes = [c_int]
        for name in ("SteamAPI_SteamUser_v023", "SteamAPI_SteamFriends_v018",
                     "SteamAPI_SteamNetworkingMessages_SteamAPI_v002", "SteamAPI_SteamNetworkingUtils_SteamAPI_v004"):
            getattr(d, name).restype = c_void_p
        d.SteamAPI_ISteamNetworkingUtils_InitRelayNetworkAccess.argtypes = [c_void_p]
        d.SteamAPI_ISteamUser_GetSteamID.argtypes = [c_void_p]
        d.SteamAPI_ISteamUser_GetSteamID.restype = c_uint64
        d.SteamAPI_ISteamFriends_GetFriendCount.argtypes = [c_void_p, c_int]
        d.SteamAPI_ISteamFriends_GetFriendByIndex.argtypes = [c_void_p, c_int, c_int]
        d.SteamAPI_ISteamFriends_GetFriendByIndex.restype = c_uint64
        d.SteamAPI_ISteamFriends_GetFriendPersonaName.argtypes = [c_void_p, c_uint64]
        d.SteamAPI_ISteamFriends_GetFriendPersonaName.restype = c_char_p
        d.SteamAPI_ISteamFriends_GetFriendPersonaState.argtypes = [c_void_p, c_uint64]
        d.SteamAPI_ISteamFriends_GetFriendRelationship.argtypes = [c_void_p, c_uint64]
        d.SteamAPI_ISteamFriends_GetFriendRelationship.restype = c_int
        d.SteamAPI_ISteamFriends_InviteUserToGame.argtypes = [c_void_p, c_uint64, c_char_p]
        d.SteamAPI_ISteamFriends_InviteUserToGame.restype = c_bool
        d.SteamAPI_ISteamNetworkingMessages_SendMessageToUser.argtypes = [c_void_p, ctypes.POINTER(Identity), c_void_p, c_uint32, c_int, c_int]
        d.SteamAPI_ISteamNetworkingMessages_SendMessageToUser.restype = c_int
        # Both checked in the game's Steamworks v164 DLL; still optional here,
        # so an older DLL only loses the backpressure, not the link.
        if hasattr(d, "SteamAPI_ISteamNetworkingMessages_GetSessionConnectionInfo"):
            f = d.SteamAPI_ISteamNetworkingMessages_GetSessionConnectionInfo
            f.argtypes = [c_void_p, ctypes.POINTER(Identity), c_void_p, ctypes.POINTER(RealTimeStatus)]
            f.restype = c_int
        if hasattr(d, "SteamAPI_ISteamNetworkingUtils_GetConfigValue"):
            f = d.SteamAPI_ISteamNetworkingUtils_GetConfigValue
            f.argtypes = [c_void_p, c_int, c_int, ctypes.c_ssize_t, ctypes.POINTER(c_int), c_void_p, ctypes.POINTER(c_size_t)]
            f.restype = c_int
        if hasattr(d, "SteamAPI_ISteamNetworkingUtils_SetConfigValue"):
            f = d.SteamAPI_ISteamNetworkingUtils_SetConfigValue
            f.argtypes = [c_void_p, c_int, c_int, ctypes.c_ssize_t, c_int, c_void_p]
            f.restype = c_bool
        d.SteamAPI_ISteamNetworkingMessages_ReceiveMessagesOnChannel.argtypes = [c_void_p, c_int, ctypes.POINTER(ctypes.POINTER(NetMessage)), c_int]
        d.SteamAPI_ISteamNetworkingMessages_AcceptSessionWithUser.argtypes = [c_void_p, c_void_p]
        d.SteamAPI_ISteamNetworkingMessages_AcceptSessionWithUser.restype = c_bool
        d.SteamAPI_SteamNetworkingMessage_t_Release.argtypes = [ctypes.POINTER(NetMessage)]
        d.SteamAPI_ISteamFriends_RequestUserInformation.argtypes = [c_void_p, c_uint64, c_bool]
        d.SteamAPI_ISteamFriends_RequestUserInformation.restype = c_bool
        d.SteamAPI_ISteamFriends_SetRichPresence.argtypes = [c_void_p, c_char_p, c_char_p]
        d.SteamAPI_ISteamFriends_SetRichPresence.restype = c_bool
        d.SteamAPI_ISteamFriends_ClearRichPresence.argtypes = [c_void_p]

    def hello_lines(self):
        return [f"steam|0|me|{self.me}|{encode_code(self.me)}".encode()]

    def friends(self):
        d, out = self.dll, []
        for i in range(d.SteamAPI_ISteamFriends_GetFriendCount(self.friends_if, FRIEND_FLAG_IMMEDIATE)):
            fid = d.SteamAPI_ISteamFriends_GetFriendByIndex(self.friends_if, i, FRIEND_FLAG_IMMEDIATE)
            if d.SteamAPI_ISteamFriends_GetFriendPersonaState(self.friends_if, fid) == PERSONA_OFFLINE:
                continue
            name = (d.SteamAPI_ISteamFriends_GetFriendPersonaName(self.friends_if, fid) or b"?").decode("utf-8", "replace")
            out.append((fid, name))
        return out

    def is_friend(self, sid):
        """Whether a Steam id is on this player's Steam friend list
        (k_EFriendRelationshipFriend)."""
        try:
            return self.dll.SteamAPI_ISteamFriends_GetFriendRelationship(self.friends_if, int(sid)) == FRIEND_RELATIONSHIP
        except (ValueError, OSError):
            return False

    def status(self, sid):
        """Name and whether a (friend) Steam user is online right now."""
        d = self.dll
        name = (d.SteamAPI_ISteamFriends_GetFriendPersonaName(self.friends_if, sid) or b"?").decode("utf-8", "replace")
        return name, d.SteamAPI_ISteamFriends_GetFriendPersonaState(self.friends_if, sid) != PERSONA_OFFLINE

    def addr_id(self, addr):
        return str(addr)

    def name(self, sid):
        """Steam's name for an id now; for a stranger Steam is asked and the
        name comes later as an event."""
        d, sid = self.dll, int(sid)
        if d.SteamAPI_ISteamFriends_RequestUserInformation(self.friends_if, sid, True):
            self.names_wanted.add(sid)
            return ""
        name = (d.SteamAPI_ISteamFriends_GetFriendPersonaName(self.friends_if, sid) or b"").decode("utf-8", "replace")
        return "" if name in ("", "[unknown]") else name

    def presence(self, mode, world):
        d = self.dll
        if mode in ("", "menu"):
            d.SteamAPI_ISteamFriends_ClearRichPresence(self.friends_if)
            return
        status = f"Co-op: {mode} {world}".strip()
        d.SteamAPI_ISteamFriends_SetRichPresence(self.friends_if, b"status", status.encode("utf-8")[:255])
        if mode == "host":
            d.SteamAPI_ISteamFriends_SetRichPresence(self.friends_if, b"connect", f"-coopJoin={self.me}".encode())
        else:
            d.SteamAPI_ISteamFriends_SetRichPresence(self.friends_if, b"connect", b"")

    def send_q(self, to_id, data):
        try:
            ident = Identity.of(int(to_id))
        except ValueError:
            return None
        return self.dll.SteamAPI_ISteamNetworkingMessages_SendMessageToUser(
            self.msgs, ctypes.byref(ident), data, len(data), SEND_RELIABLE | SEND_AUTO_RESTART, FRIEND_CHANNEL)

    def receive_q(self):
        buf = self.buf
        while True:
            n = self.dll.SteamAPI_ISteamNetworkingMessages_ReceiveMessagesOnChannel(self.msgs, FRIEND_CHANNEL, buf, 64)
            for i in range(n):
                m = buf[i].contents
                self.q.append((str(m.peer.steam_id), ctypes.string_at(m.data, m.size)))
                self.dll.SteamAPI_SteamNetworkingMessage_t_Release(buf[i])
            if n < 64:
                break
        q, self.q = self.q, []
        return q

    def invite(self, friend_id, connect):
        return self.dll.SteamAPI_ISteamFriends_InviteUserToGame(self.friends_if, int(friend_id), connect.encode())

    def send_to(self, addr, data, reliable=True, flush=False):
        """Game traffic (channel 0) to one Steam id. Steam resends and orders
        reliable messages itself; who may take part is the session's call.
        flush: a reliable message someone waits for (an event) goes without
        Nagle's wait, and takes what waits before it along.
        Returns Steam's EResult: OK (1), LIMIT (25) when the send buffer to
        that player is full and the message was NOT taken."""
        if not addr:
            return None
        if reliable:
            flags = SEND_RELIABLE | (SEND_NO_NAGLE if flush else 0)
        else:
            flags = SEND_UNRELIABLE | SEND_NO_NAGLE
        flags |= SEND_AUTO_RESTART
        ident = Identity.of(int(addr))
        result = self.dll.SteamAPI_ISteamNetworkingMessages_SendMessageToUser(self.msgs, ctypes.byref(ident), data, len(data), flags, 0)
        if result == OK:
            # Until the next real reading, what went out since counts as
            # still queued: a cached status would otherwise let the file
            # pump fill the buffer on the strength of an old number.
            entry = self.status_cache.get(addr)
            if entry is not None:
                entry[2] += len(data)
        return result

    def send_raw(self, addr, data):
        self.send_to(addr, data, True)

    def link_status(self, addr):
        """The session's outgoing side to one player, from Steam's own
        numbers (GetSessionConnectionInfo), read at most every STATUS_CACHE."""
        if not self.has_status or not addr:
            return LinkStatus()
        now = time.monotonic()
        entry = self.status_cache.get(addr)
        if entry is None or now - entry[0] >= STATUS_CACHE:
            st = RealTimeStatus()
            ident = Identity.of(int(addr))
            state = self.dll.SteamAPI_ISteamNetworkingMessages_GetSessionConnectionInfo(
                self.msgs, ctypes.byref(ident), None, ctypes.byref(st))
            if state == STATE_NONE:
                # No session (yet, or Steam closed an idle one): a send
                # starts one (SEND_AUTO_RESTART), so it is not a reason to wait.
                ls = LinkStatus(connected=True, state=state)
            else:
                queued = max(0, st.pending_reliable) + max(0, st.pending_unreliable)
                ls = LinkStatus(connected=state == STATE_CONNECTED, state=state,
                                pending=queued + max(0, st.sent_unacked_reliable), queued=queued,
                                queue_time=max(0, st.queue_time) / 1e6, send_rate=st.send_rate or None)
            entry = self.status_cache[addr] = [now, ls, 0]
        ls, extra = entry[1], entry[2]
        if not extra:
            return ls
        return LinkStatus(ls.connected, ls.state, ls.pending + extra, ls.queued + extra, ls.queue_time, ls.send_rate)

    def fresh_status(self, addr):
        """link_status read from Steam now. For the file pump: with the cache
        it sent one burst up to FILE_QUEUED (15 chunks) and then saw its own
        bytes as still queued until the cache ran out 10 ms later, while
        Steam had sent them long before: about 1.1 MB/s where the link took
        1.4 (tried against a model of the link, 2026-12-15). One call into
        Steam per loop and joiner."""
        self.status_cache.pop(addr, None)
        return self.link_status(addr)

    def pending(self, addr):
        """Bytes to addr not acknowledged yet."""
        return self.link_status(addr).pending

    def queue_time(self, addr):
        return self.link_status(addr).queue_time

    def forget(self, addr):
        self.status_cache.pop(addr, None)

    def send_buffer_size(self):
        """Steam's global SendBufferSize in bytes, or None when it cannot be read."""
        return self.get_global_int(CONFIG_SEND_BUFFER_SIZE)

    def get_global_int(self, key):
        """A global Int32 setting of Steam's networking, or None."""
        f = getattr(self.dll, "SteamAPI_ISteamNetworkingUtils_GetConfigValue", None)
        if f is None:
            return None
        kind, value, size = c_int(CONFIG_TYPE_INT32), c_int(0), c_size_t(4)
        try:
            res = f(self.utils, key, CONFIG_SCOPE_GLOBAL, 0, ctypes.byref(kind), ctypes.byref(value), ctypes.byref(size))
        except OSError:
            return None
        return value.value if res > 0 else None

    def set_global_int(self, key, value):
        """Sets a global Int32 setting before any session: whether it took."""
        f = getattr(self.dll, "SteamAPI_ISteamNetworkingUtils_SetConfigValue", None)
        if f is None:
            return False
        v = c_int(value)
        try:
            return bool(f(self.utils, key, CONFIG_SCOPE_GLOBAL, 0, CONFIG_TYPE_INT32, ctypes.byref(v)))
        except OSError:
            return False

    def diag(self, addr):
        """One line for the coopnet log: the numbers the gates go by."""
        if not self.has_status:
            return "no GetSessionConnectionInfo"
        st = RealTimeStatus()
        ident = Identity.of(int(addr))
        state = self.dll.SteamAPI_ISteamNetworkingMessages_GetSessionConnectionInfo(self.msgs, ctypes.byref(ident), None, ctypes.byref(st))
        return (f"state {state}, ping {st.ping} ms, rate {st.send_rate} B/s, waiting {st.pending_reliable}+{st.pending_unreliable} B, "
                f"unacked {st.sent_unacked_reliable} B, queue time {st.queue_time / 1000:.0f} ms, out {st.out_bps:.0f} B/s")

    def world(self, args):
        """steam|<seq>|world|... from Lua (worldchat.py). The answers come as events."""
        if self.world_chat is None:
            self.world_chat = worldchat.WorldChat(
                lambda: worldchat.Api(self.dll, self.pipe, self.me, self.friends_if), lambda line: self.events.append(line))
        self.world_chat.command(args)
        return []

    def close_world(self):
        if self.world_chat is not None:
            self.world_chat.close()

    def take_lost(self):
        lost, self.lost = self.lost, []
        return lost

    def receive(self):
        """[(steam id, frame)] from anyone: the session picks its players."""
        out = []
        buf = self.buf
        while True:
            n = self.dll.SteamAPI_ISteamNetworkingMessages_ReceiveMessagesOnChannel(self.msgs, 0, buf, 64)
            for i in range(n):
                m = buf[i].contents
                out.append((m.peer.steam_id, ctypes.string_at(m.data, m.size)))
                self.dll.SteamAPI_SteamNetworkingMessage_t_Release(buf[i])
            if n < 64:
                return out

    def tick(self):
        d = self.dll
        d.SteamAPI_ManualDispatch_RunFrame(self.pipe)
        msg = CallbackMsg()
        while d.SteamAPI_ManualDispatch_GetNextCallback(self.pipe, ctypes.byref(msg)):
            try:
                if msg.callback == CB_SESSION_REQUEST:
                    # Accepted from anyone: friend-list traffic (channel 1)
                    # comes from many. Game traffic (channel 0) only counts
                    # from players the session has let in (session.py).
                    d.SteamAPI_ISteamNetworkingMessages_AcceptSessionWithUser(self.msgs, msg.param)
                elif msg.callback == CB_SESSION_FAILED:
                    # SteamNetConnectionInfo_t starts with the remote identity.
                    sid = Identity.from_address(msg.param).steam_id
                    self.status_cache.pop(sid, None)
                    self.lost.append(sid)
                    log.warn(f"the Steam session with {sid} broke")
                elif msg.callback == CB_PERSONA_CHANGE:
                    change = PersonaChange.from_address(msg.param)
                    sid = change.steam_id
                    if self.world_chat is not None:
                        self.world_chat.persona(sid, change.flags)
                    if sid in self.names_wanted:
                        self.names_wanted.discard(sid)
                        name = (d.SteamAPI_ISteamFriends_GetFriendPersonaName(self.friends_if, sid) or b"").decode("utf-8", "replace")
                        if name not in ("", "[unknown]"):
                            self.events.append(f"steam|0|name|{sid}|{name.replace('|', '/')}".encode("utf-8"))
                elif msg.callback == CB_JOIN_REQUESTED:
                    connect = JoinRequested.from_address(msg.param).connect.decode("utf-8", "replace")
                    if connect.startswith("-coopJoin="):
                        self.events.append(f"steam|0|joinrequest|{connect.split('=', 1)[1].strip()}".encode())
                elif self.world_chat is not None and msg.callback in worldchat.CALLBACKS:
                    self.world_chat.callback(msg.callback, msg.param)
            finally:
                d.SteamAPI_ManualDispatch_FreeLastCallback(self.pipe)
        if self.world_chat is not None:
            self.world_chat.tick()

    def take_events(self):
        ev, self.events = self.events, []
        return ev
