"""World chat: everyone who plays this game with the mod and has switched it
on, in one hidden Steam lobby (up to LIMIT players; a full one gets a second).

Nothing about lobbies is called before the mod says join. All of it runs from
SteamLink.tick and never waits: Steam answers a call later, as a callback.

    steam|<seq>|world|join, leave, say|<nonce>|<text>            from the mod
    steam|<seq>|world|mute|<steamid>,<steamid>,...               all whom the player has muted
    steam|<seq>|world|filter|<strict/normal/off>                 for likely scams
    steam|<seq>|world|forgive|<steamid>                          undoes a mute of the guard's; without an id all
    steam|<seq>|world|muted                                   asks whom the guard has muted: answered with
                                                              "muted" lines, name "?", not to be told again
    steam|0|world|state|<off/joining/on/failed/nosteam>|<members>
    steam|0|world|msg|<steamid>|<name>|<text>                    to the mod; "|folded" behind it: a likely scam
    steam|0|world|muted|<steamid>|<name>|<seconds>|<1/0>         by the guard; 0 seconds: until the game ends. 1: tell the player
    steam|0|world|sent|<nonce>|<1/0>                             "|link", "|repeat" or "|rate" behind a 0: why not
    ("%" and "|" in a name or a text as %25 and %7C, as chat.lua has them)

Nobody is in charge of the room, so every copy keeps spam out for itself
(guard.py). In the room itself nothing is different: older versions read ours
and we read theirs.

What people write, their names and their Steam ids are never logged: the bug
reports carry coopnet.log. An error is logged by its kind only, since its text
can hold the message.

Numbers and layouts: Valve's headers (isteammatchmaking.h, isteamfriends.h,
isteamutils.h, SDK 1.64). Making, finding and talking in a lobby were tried
against Steam with one account (2026-12-31); entering another player's was not,
nor what Steam says about another player's level.
"""
import collections
import ctypes
import math
import random
import time
from ctypes import c_bool, c_char_p, c_int, c_uint8, c_uint32, c_uint64, c_void_p

import guard
import log

CB_CALL_DONE = 703              # SteamAPICallCompleted_t
CB_LOBBY_ENTER = 504            # LobbyEnter_t, JoinLobby's result
CB_LOBBY_MEMBERS = 506          # LobbyChatUpdate_t
CB_LOBBY_MESSAGE = 507          # LobbyChatMsg_t
CB_LOBBY_LIST = 510             # LobbyMatchList_t, RequestLobbyList's result
CB_LOBBY_KICKED = 512           # LobbyKicked_t (Steam lost its connection)
CB_LOBBY_CREATED = 513          # LobbyCreated_t, CreateLobby's result
CALLBACKS = (CB_CALL_DONE, CB_LOBBY_MEMBERS, CB_LOBBY_MESSAGE, CB_LOBBY_KICKED)

LOBBY_INVISIBLE = 3             # found by a search, not shown to friends
COMPARE_EQUAL = 0
DISTANCE_WORLDWIDE = 3
MEMBER_ENTERED = 1              # EChatMemberStateChange; the other bits are ways out
ENTRY_TEXT = 1                  # k_EChatEntryTypeChatMsg
RESULT_OK = 1
ENTER_OK = 1
# Why a room was not entered (EChatRoomEnterResponse) when another one may do:
# gone, not allowed, full, error, banned there, a member blocked us, we blocked
# a member. Any other reason is about this account, and every room would say the
# same: no room is given up for it.
ENTER_TRY_NEXT = (2, 3, 4, 5, 6, 10, 11)
ENTER_PASSING = (4, 5)          # of those, the ones that may be over a moment later
FILTER_CHAT = 2                 # k_ETextFilteringContextChat
# EFriendRelationship: Blocked, Ignored, IgnoredFriend.
BLOCKED = (1, 5, 6)

# What the search asks for: this mod's world chat, and the format of its
# messages. Another format is another room.
KEY, VALUE = b"caretakers_multiplayer_world_chat", b"1"
PREFIX = b"1|"
LIMIT = 250                     # Steam's most in one lobby
MAX_CHARS = 160                 # chat.lua's CFG.MAX
MAX_BYTES = len(PREFIX) + 4 * MAX_CHARS
NAME_CHARS = 32                 # chat.lua's CFG.NAME

CALL_WAIT = 30.0                # Steam gives a search up after 20 s
SEARCH_GAP = 5.0                # at most one search in this time
RETRY_MAX = 60.0
SETTLED = 60.0                  # in a room this long: the next trouble starts at SEARCH_GAP again
CHECK_EVERY = 60.0              # in a room: is there one to come together with?
CHECK_FIRST = 10.0              # sooner in a room just made: another may have been made at the same time
AVOID = 600.0                   # a room that did not let us in is not tried again for this long
AVOID_SHORT = 60.0              # full, or no answer: only from the second time in AVOID on, for this long
TRIES = 5                       # rooms tried after one search
MEMBERS_EVERY = 2.0
EMPTY_WAIT = 10.0               # a room without even us in it for this long is lost
NAME_WAIT = 3.0                 # a message waits this long for its sender's name
NAME_LOOK = 0.25
ERRORS_LOGGED = 20
# Shown of all players together; of one the guard has its own limit. A little
# more of those who write little, so that a few who write a lot do not silence
# them. Against a crowd of accounts that each write little it does not help.
TOTAL_MOST, RATE_SECONDS = 20, 10.0
TOTAL_FAIR, FAIR_MOST = 25, 2   # for who wrote this much in RATE_SECONDS
TOTAL_HARD, QUIET_MOST, QUIET_SECONDS = 30, 1, 60.0
PERSONA_LEVEL = 0x2000          # k_EPersonaChangeSteamLevel
LEVEL_EVERY = 10.0              # until Steam has said the player's own level
LEVELS_MOST = 2000


class CallDone(ctypes.Structure):
    _fields_ = [("call", c_uint64), ("callback", c_int), ("size", c_uint32)]


class LobbyCreated(ctypes.Structure):
    _fields_ = [("result", c_int), ("lobby", c_uint64)]


class LobbyEnter(ctypes.Structure):
    _fields_ = [("lobby", c_uint64), ("permissions", c_uint32), ("locked", c_bool), ("response", c_uint32)]


class LobbyList(ctypes.Structure):
    _fields_ = [("count", c_uint32)]


class LobbyMembers(ctypes.Structure):
    _fields_ = [("lobby", c_uint64), ("changed", c_uint64), ("by", c_uint64), ("change", c_uint32)]


class LobbyMessage(ctypes.Structure):
    _fields_ = [("lobby", c_uint64), ("user", c_uint64), ("kind", c_uint8), ("id", c_uint32)]


class LobbyKicked(ctypes.Structure):
    _fields_ = [("lobby", c_uint64), ("by", c_uint64), ("disconnected", c_uint8)]


RESULTS = {"search": (CB_LOBBY_LIST, LobbyList), "create": (CB_LOBBY_CREATED, LobbyCreated),
           "join": (CB_LOBBY_ENTER, LobbyEnter)}

# Characters nobody sees and that turn a line around or break it: chat.lua's UNSEEN.
UNSEEN = ((0xAD, 0xAD), (0x61C, 0x61C), (0x115F, 0x1160), (0x180E, 0x180E), (0x200B, 0x200F), (0x2028, 0x202E),
          (0x2060, 0x206F), (0x3164, 0x3164), (0xFEFF, 0xFEFF), (0xFFA0, 0xFFA0), (0xE0000, 0xE007F))


def clean(text, most):
    """One line, trimmed, at most `most` characters, as chat.lua's clean: a
    line end in it would reach the mod as a line of its own."""
    out = []
    for ch in text:
        c = ord(ch)
        if c < 32 or 127 <= c <= 160 or c == 0x2800:
            ch = " "
        if (ch == " " and (not out or out[-1] == " ")) or any(a <= c <= b for a, b in UNSEEN):
            continue
        if len(out) >= most:
            break
        out.append(ch)
    return "".join(out).strip(" ")


def pack(s):
    return s.replace("%", "%25").replace("|", "%7C")


def unpack(s):
    return s.replace("%7C", "|").replace("%25", "%")


def without_steam(args):
    """The answers where there is no Steam (LAN only, the bench)."""
    cmd = args[0] if args else ""
    if cmd == "join":
        return ["steam|0|world|state|nosteam|0"]
    if cmd == "leave":
        return ["steam|0|world|state|off|0"]
    if cmd == "say" and len(args) > 1:
        return [f"steam|0|world|sent|{args[1]}|0"]
    return []


class Unavailable(Exception):
    """This steam_api64.dll has no lobbies as they are used here."""


class Api:
    """The calls into Steam, with their types."""

    def __init__(self, dll, pipe, me, friends):
        self.dll, self.pipe, self.me, self.friends = dll, pipe, me, friends
        lobby = "SteamAPI_ISteamMatchmaking_"
        self.matchmaking = c_void_p(self._fn("SteamAPI_SteamMatchmaking_v009", c_void_p)())
        if not self.matchmaking:
            raise Unavailable()
        self._result = self._fn("SteamAPI_ManualDispatch_GetAPICallResult", c_bool, c_int, c_uint64, c_void_p, c_int, c_int,
                                ctypes.POINTER(c_bool))
        self._filter_text = self._fn(lobby + "AddRequestLobbyListStringFilter", None, c_void_p, c_char_p, c_char_p, c_int)
        self._filter_distance = self._fn(lobby + "AddRequestLobbyListDistanceFilter", None, c_void_p, c_int)
        self._request = self._fn(lobby + "RequestLobbyList", c_uint64, c_void_p)
        self._by_index = self._fn(lobby + "GetLobbyByIndex", c_uint64, c_void_p, c_int)
        self._create = self._fn(lobby + "CreateLobby", c_uint64, c_void_p, c_int, c_int)
        self._join = self._fn(lobby + "JoinLobby", c_uint64, c_void_p, c_uint64)
        self._leave = self._fn(lobby + "LeaveLobby", None, c_void_p, c_uint64)
        self._members = self._fn(lobby + "GetNumLobbyMembers", c_int, c_void_p, c_uint64)
        self._limit = self._fn(lobby + "GetLobbyMemberLimit", c_int, c_void_p, c_uint64)
        self._set_data = self._fn(lobby + "SetLobbyData", c_bool, c_void_p, c_uint64, c_char_p, c_char_p)
        self._send = self._fn(lobby + "SendLobbyChatMsg", c_bool, c_void_p, c_uint64, c_void_p, c_int)
        self._entry = self._fn(lobby + "GetLobbyChatEntry", c_int, c_void_p, c_uint64, c_int, ctypes.POINTER(c_uint64), c_void_p,
                               c_int, ctypes.POINTER(c_int))
        self._relation = self._fn("SteamAPI_ISteamFriends_GetFriendRelationship", c_int, c_void_p, c_uint64)
        self._name = self._fn("SteamAPI_ISteamFriends_GetFriendPersonaName", c_char_p, c_void_p, c_uint64)
        self._ask_name = self._fn("SteamAPI_ISteamFriends_RequestUserInformation", c_bool, c_void_p, c_uint64, c_bool)
        self.utils = self._text_filter()
        try:
            self._level = self._fn("SteamAPI_ISteamFriends_GetFriendSteamLevel", c_int, c_void_p, c_uint64)
        except Unavailable:
            self._level = None

    def _fn(self, name, result, *args):
        f = getattr(self.dll, name, None)
        if f is None:
            raise Unavailable()
        f.restype, f.argtypes = result, list(args)
        return f

    def _text_filter(self):
        """Steam's text filter, which follows the player's own Steam setting;
        None when this DLL has none. Only the versions whose FilterText has
        this signature (SDK 1.64 has v010, 1.65 v011)."""
        for version in ("v011", "v010"):
            try:
                utils = c_void_p(self._fn(f"SteamAPI_SteamUtils_{version}", c_void_p)())
                self._filter = self._fn("SteamAPI_ISteamUtils_FilterText", c_int, c_void_p, c_int, c_uint64, c_char_p, c_void_p, c_uint32)
                start = self._fn("SteamAPI_ISteamUtils_InitFilterText", c_bool, c_void_p, c_uint32)
            except Unavailable:
                continue
            if utils:
                # False: no word list for this language, FilterText passes the text on.
                start(utils, 0)
                return utils
        return None

    def result(self, call, kind, size):
        """The answer to a call (this frees it at Steam), or None when it
        failed. size: how big Steam says it is."""
        callback, struct = RESULTS[kind]
        buf, bad = ctypes.create_string_buffer(max(size, ctypes.sizeof(struct))), c_bool()
        ok = self._result(self.pipe, call, buf, size, callback, ctypes.byref(bad))
        return struct.from_buffer_copy(buf) if ok and not bad.value and size >= ctypes.sizeof(struct) else None

    def search(self):
        # The filters count for one search only.
        self._filter_text(self.matchmaking, KEY, VALUE, COMPARE_EQUAL)
        self._filter_distance(self.matchmaking, DISTANCE_WORLDWIDE)
        return self._request(self.matchmaking)

    def rooms(self, count):
        """[(lobby, members, limit)] of the search just answered."""
        ids = [self._by_index(self.matchmaking, i) for i in range(count)]
        return [(i, self.members(i), self._limit(self.matchmaking, i) or LIMIT) for i in ids if i]

    def create(self):
        return self._create(self.matchmaking, LOBBY_INVISIBLE, LIMIT)

    def label(self, lobby):
        return self._set_data(self.matchmaking, lobby, KEY, VALUE)

    def join(self, lobby):
        return self._join(self.matchmaking, lobby)

    def leave(self, lobby):
        self._leave(self.matchmaking, lobby)

    def members(self, lobby):
        return self._members(self.matchmaking, lobby)

    def send(self, lobby, data):
        return bool(self._send(self.matchmaking, lobby, data, len(data)))

    def entry(self, lobby, index):
        """(sender, kind, bytes) of a message, all from Steam."""
        user, kind, buf = c_uint64(), c_int(), ctypes.create_string_buffer(4096)
        n = self._entry(self.matchmaking, lobby, index, ctypes.byref(user), buf, len(buf), ctypes.byref(kind))
        return user.value, kind.value, buf.raw[:max(0, n)]

    def blocked(self, sid):
        return self._relation(self.friends, sid) in BLOCKED

    def ask_name(self, sid):
        self._ask_name(self.friends, sid, True)

    def name(self, sid):
        name = (self._name(self.friends, sid) or b"").decode("utf-8", "replace")
        return "" if name == "[unknown]" else clean(name, NAME_CHARS)

    def level(self, sid):
        """0 also when Steam has yet to ask for it; a persona change tells then."""
        return self._level(self.friends, sid) if self._level else None

    def filtered(self, sid, text):
        if self.utils is None:
            return text
        data = text.encode("utf-8")
        out = ctypes.create_string_buffer(len(data) * 4 + 1)
        self._filter(self.utils, FILTER_CHAT, sid, data, out, len(out))
        # Steam writes the text there also when it changed nothing: an empty
        # answer is no answer.
        return clean(out.value.decode("utf-8", "replace"), MAX_CHARS) or text


class Rate:
    """At most `most` in RATE_SECONDS."""

    def __init__(self, most):
        self.most, self.times = most, collections.deque()

    def room(self, now):
        while self.times and now - self.times[0] >= RATE_SECONDS:
            self.times.popleft()
        return len(self.times) < self.most

    def note(self, now):
        self.times.append(now)


class WorldChat:
    def __init__(self, open_api, emit, clock=time.monotonic, rng=None):
        self.open_api = open_api    # makes the Api, at the first join
        self.emit = emit            # takes a line (bytes) for the mod
        self.clock = clock
        self.rng = rng or random.Random()
        self.api = None
        self.wanted = False
        self.state, self.members = "off", 0
        self.told = None
        self.lobby = None           # the room we are in
        self.joined_at = self.seen_at = self.members_at = 0.0
        self.call = None            # (handle, kind, lobby, until) being answered: one at a time
        self.late = {}              # handle -> kind of calls given up on; one may still put us in a room
        self.rooms = []             # rooms still to try after a search
        self.avoid = {}             # lobby -> until
        self.trouble = {}           # lobby -> until: failed once in a way that may pass
        self.muted = set()          # Steam ids, as the mod last said
        self.fails = 0
        self.errors = 0
        self.next_at = 0.0          # the next search
        self.searched_at = float("-inf")
        # Kept as long as coopnet runs: leaving and coming back undoes no mute.
        self.guard = guard.Guard()      # for what comes in
        self.own = guard.Guard()        # for what the player sends
        self.total = Rate(TOTAL_MOST)
        self.shown = collections.deque()    # (at, sender), QUIET_SECONDS
        self.waiting = []           # [sender, make, until]: lines waiting for a name
        self.look_at = 0.0
        self.levels = set()         # Steam ids whose level Steam has looked up
        self.own_level = None
        self.level_at = 0.0

    # From the mod --------------------------------------------------------

    def command(self, args):
        cmd = args[0] if args else ""
        try:
            if cmd == "join":
                self._join_wanted()
            elif cmd == "leave":
                self._leave()
                self._tell(True)
            elif cmd == "mute":
                self.muted = {int(i) for i in (args[1] if len(args) > 1 else "").split(",") if i.isdecimal()}
            elif cmd == "filter" and len(args) > 1:
                if args[1] in (guard.STRICT, guard.NORMAL, guard.OFF):
                    self.guard.filter = args[1]
            elif cmd == "forgive":
                if len(args) < 2:
                    self.guard.forgive_all()
                elif args[1].isdecimal():
                    self.guard.forgive(int(args[1]))
            elif cmd == "muted":
                self._tell_muted(self.clock())
            elif cmd == "say" and len(args) > 1:
                answer = "0"
                try:
                    answer = self._say(args[2] if len(args) > 2 else "")
                finally:
                    self._line(f"sent|{args[1]}|{answer}")
        except Exception as e:
            self._broke(e, cmd != "say")

    def _join_wanted(self):
        if not self.wanted:
            if self.api is None:
                try:
                    self.api = self.open_api()
                except (Unavailable, OSError):
                    self.state = "nosteam"
                    self._tell(True)
                    return
            self.wanted = True
            self.state = "joining"
            self.next_at = max(self.clock(), self.searched_at + SEARCH_GAP)
        self._tell(True)

    def _leave(self):
        """Out of the room. A call still being answered stays: its answer may
        put us in a room, which is then left (_answer)."""
        self.wanted = False
        self.state, self.members = "off", 0
        self.rooms, self.waiting = [], []
        lobby, self.lobby = self.lobby, None
        if lobby:
            self.api.leave(lobby)

    def _say(self, packed):
        text = clean(unpack(packed), MAX_CHARS)
        if self.lobby is None or not text:
            return "0"
        # What the others' copies would hide is not sent: the player learns why.
        v = self.own.own(text, self.clock(), self.own_level == 0)
        if v.show == guard.HIDE:
            return f"0|{v.why}"
        ok = False
        try:
            ok = self.api.send(self.lobby, PREFIX + text.encode("utf-8"))
        finally:
            if not ok:
                self.own.own_failed(text)
        return "1" if ok else "0"

    def close(self):
        """The game has closed: out of the room, also one we are on the way into."""
        try:
            self._leave()
            if self.call and self.call[1] == "join":
                self.api.leave(self.call[2])
        except Exception as e:
            self._broke(e)

    # To the mod ----------------------------------------------------------

    def _line(self, text):
        self.emit(f"steam|0|world|{text}".encode("utf-8"))

    def _tell_muted(self, now):
        """For a mod that has started anew: it no longer knows them, and could not
        undo their mutes."""
        for sid, m in self.guard.mutes.items():
            if now < m.until:
                # Rounded up: 0 is until the game ends.
                left = 0 if m.until == math.inf else math.ceil(m.until - now)
                self._line(f"muted|{sid}|?|{left}|0")

    def _tell(self, always=False):
        now = (self.state, self.members)
        if always or now != self.told:
            if self.told is None or self.told[0] != self.state:
                log.info(f"world chat: {self.state}" + (f", {self.members} in the room" if self.lobby else ""))
            self.told = now
            self._line(f"state|{self.state}|{self.members}")

    # From SteamLink.tick -------------------------------------------------

    def callback(self, kind, param):
        """One of CALLBACKS. A message that cannot be read costs only itself."""
        try:
            if kind == CB_CALL_DONE:
                done = CallDone.from_address(param)
                self._done(done.call, done.size)
            elif kind == CB_LOBBY_MESSAGE:
                m = LobbyMessage.from_address(param)
                if self.wanted and self.lobby and m.lobby == self.lobby:
                    self._message(m.lobby, m.id)
            elif kind == CB_LOBBY_MEMBERS:
                m = LobbyMembers.from_address(param)
                if self.lobby and m.lobby == self.lobby and m.changed == self.api.me and m.change & ~MEMBER_ENTERED:
                    self._lost()
            elif kind == CB_LOBBY_KICKED:
                if self.lobby and LobbyKicked.from_address(param).lobby == self.lobby:
                    self._lost()
        except Exception as e:
            self._broke(e, kind != CB_LOBBY_MESSAGE)

    def persona(self, sid, flags):
        """Steam has news of a player. Of many: the friends, all in the room."""
        if flags & PERSONA_LEVEL and self.wanted:
            if len(self.levels) >= LEVELS_MOST:
                self.levels.clear()
            self.levels.add(sid)

    def _level(self, sid):
        """A player's Steam level, None while it is not known."""
        level = self.api.level(sid)
        return level if level or sid in self.levels else None

    def tick(self):
        try:
            self._tick(self.clock())
        except Exception as e:
            self._broke(e)

    def _tick(self, now):
        if self.call and now >= self.call[3]:
            handle, kind, lobby, _ = self.call
            self.call = None
            self.late[handle] = kind
            if lobby:
                self._pass_over(lobby, True)
            self._failed()
        if not self.wanted:
            return
        if self.waiting and now >= self.look_at:
            self.look_at = now + NAME_LOOK
            self._names(now)
        if self.lobby and self.own_level is None and now >= self.level_at:
            self.level_at = now + LEVEL_EVERY
            self.own_level = self._level(self.api.me)
        if self.lobby and now >= self.members_at:
            self.members_at = now + MEMBERS_EVERY
            n = self.api.members(self.lobby)
            if n > 0:
                self.seen_at, self.members = now, n
                self._tell()
            elif now - self.seen_at >= EMPTY_WAIT:
                self._lost()
            if self.lobby and now - self.joined_at >= SETTLED:
                self.fails = 0
        if self.call is None and now >= self.next_at:
            self.searched_at = now
            # Set again by the answer; here in case nothing else does.
            self.next_at = now + CHECK_EVERY
            self._start("search", self.api.search())

    # Rooms ---------------------------------------------------------------

    def _start(self, kind, handle, lobby=None):
        if handle:
            self.call = (handle, kind, lobby, self.clock() + CALL_WAIT)
        else:
            self._failed()

    def _broke(self, e, start_over=True):
        """An error in here must not end coopnet, and says only its kind."""
        self.errors += 1
        if self.errors <= ERRORS_LOGGED:
            log.error(f"world chat: {type(e).__name__}")
        if not start_over:
            return
        if self.call:
            self.late[self.call[0]] = self.call[1]
        lobby, self.lobby, self.call = self.lobby, None, None
        self._failed()
        if lobby:
            try:
                self.api.leave(lobby)
            except Exception:
                pass        # said above; the next search starts afresh

    def _pass_over(self, lobby, passing):
        """This room did not let us in. For what may be over a moment later it
        stays in the next search: else one hiccup keeps us out of the room
        everyone is in, alone in one of our own."""
        now = self.clock()
        if not passing:
            self.avoid[lobby] = now + AVOID
        elif self.trouble.get(lobby, now) > now:
            self.avoid[lobby] = now + AVOID_SHORT
        else:
            self.trouble[lobby] = now + AVOID

    def _failed(self):
        """Tried again later: 5 s, then twice as long each time, up to 60 s."""
        now = self.clock()
        self.rooms = []
        if not self.wanted:
            return
        if self.lobby:
            self.next_at = now + self._about(CHECK_EVERY)
            return
        self.fails += 1
        self._later(now)
        # Stays "failed" while it is tried again, until it works.
        self.state, self.members = "failed", 0
        self._tell()

    def _later(self, now):
        wait = min(RETRY_MAX, SEARCH_GAP * 2 ** min(self.fails - 1, 10))
        self.next_at = now + max(SEARCH_GAP, self._about(wait))

    def _about(self, seconds):
        """Not all at the same moment: games that lost Steam together would
        search together, and two rooms would check on each other in step."""
        return seconds * self.rng.uniform(0.75, 1.25)

    def _lost(self):
        """Out of the room without having asked for it (Steam went away)."""
        lobby, self.lobby, self.members = self.lobby, None, 0
        self.fails += 1
        self._later(self.clock())
        self.state = "joining"
        self._tell()
        self.api.leave(lobby)

    def _done(self, handle, size):
        if self.call and self.call[0] == handle:
            _, kind, lobby, _ = self.call
            self.call = None
            self._answer(kind, lobby, self.api.result(handle, kind, size))
        elif handle in self.late:
            kind = self.late.pop(handle)
            entered = self._entered(kind, self.api.result(handle, kind, size))
            # In a room after all, after we had gone on without it. Not when
            # we are in it, or on the way into it, by a later call.
            if entered and entered != self.lobby and not (self.call and self.call[2] == entered):
                self.api.leave(entered)

    @staticmethod
    def _entered(kind, r):
        if r is None:
            return None
        if kind == "create" and r.result == RESULT_OK or kind == "join" and r.response == ENTER_OK:
            return r.lobby
        return None

    def _answer(self, kind, lobby, r):
        entered = self._entered(kind, r)
        if not self.wanted:
            if entered:
                self.api.leave(entered)
            return
        if kind == "search":
            if r is None:
                self._failed()
            else:
                self._found(self.api.rooms(r.count))
        elif kind == "create":
            labelled = False
            try:
                labelled = bool(entered and self.api.label(entered))
            finally:
                # Without its label nobody would ever find the room. Also when
                # the call raised: nothing else knows of this room yet.
                if entered and not labelled:
                    self.api.leave(entered)
            if labelled:
                self._enter(entered, CHECK_FIRST)
            else:
                self._failed()
        elif entered:
            self._enter(entered, CHECK_EVERY)
        else:
            if r is None or r.response in ENTER_TRY_NEXT:
                self._pass_over(lobby, r is None or r.response in ENTER_PASSING)
            if r is None or r.response not in ENTER_TRY_NEXT:
                self._failed()
            else:
                self._try_next()

    def _enter(self, lobby, check):
        now = self.clock()
        old, self.lobby = self.lobby, lobby
        # Into the new room before out of the old one (Steam allows two hidden
        # ones), so a move that fails leaves us where we were.
        if old and old != lobby:
            self.api.leave(old)
        self.rooms = []
        self.joined_at = self.seen_at = now
        self.members_at = now + MEMBERS_EVERY
        self.next_at = now + self._about(check)
        self.state, self.members = "on", max(1, self.api.members(lobby))
        self._tell()

    def _found(self, rooms):
        now = self.clock()
        self.avoid = {k: t for k, t in self.avoid.items() if t > now}
        self.trouble = {k: t for k, t in self.trouble.items() if t > now}
        rooms = [r for r in rooms if r[0] != self.lobby and r[0] not in self.avoid and r[1] < r[2]]
        # The fullest first; of equal ones the lowest id, so that everyone picks the same.
        rooms.sort(key=lambda r: (-r[1], r[0]))
        if self.lobby is None:
            self.rooms = [r[0] for r in rooms[:TRIES]]
            self._try_next()
            return
        self.next_at = now + self._about(CHECK_EVERY)
        mine = max(1, self.api.members(self.lobby))
        self.rooms = [r[0] for r in rooms if self._better(r, mine)][:1]
        if self.rooms:
            self._try_next()

    def _better(self, room, mine):
        """Whether our room moves over to this one. Both rooms go by the same
        rule, so only one of them moves: more members wins, of equal ones the
        lower id. Only when all of ours fit, else a full room would take one
        of us at a time forever."""
        lobby, members, limit = room
        if members + mine > limit:
            return False
        # 0: Steam did not say how many are in it. The other side then sees 0
        # for ours, and the id alone decides.
        if members in (0, mine):
            return lobby < self.lobby
        return members > mine

    def _try_next(self):
        if self.rooms:
            lobby = self.rooms.pop(0)
            self._start("join", self.api.join(lobby), lobby)
        elif self.lobby is None:
            # No room, all full, or none let us in: one of our own.
            self._start("create", self.api.create())

    # Messages ------------------------------------------------------------

    def _message(self, lobby, index):
        sender, kind, data = self.api.entry(lobby, index)
        # Our own come back too.
        if kind != ENTRY_TEXT or not sender or sender == self.api.me:
            return
        if not data.startswith(PREFIX) or len(data) > MAX_BYTES:
            return
        try:
            text = data[len(PREFIX):].decode("utf-8")
        except UnicodeDecodeError:
            return
        if len(text) > MAX_CHARS:
            return
        text = clean(text, MAX_CHARS)
        now = self.clock()
        # Before the limits: one who is not heard takes no room from the others.
        if not text or sender in self.muted or self.guard.muted(sender, now) or self.api.blocked(sender):
            return
        # The sender's own limit first, in the guard: one who floods does not
        # use up the room the others have in the total.
        name = self.api.name(sender)
        v = self.guard.judge(sender, name, text, now, self._level(sender))
        if v.muted:
            self._named(sender, name, lambda n: f"muted|{sender}|{n}|{v.mute_seconds:.0f}|{int(v.tell)}")
        if v.show == guard.HIDE or not self._room_for(sender, now):
            return
        text = pack(self.api.filtered(sender, v.text))
        folded = "|folded" if v.show == guard.FOLDED else ""
        self._named(sender, name, lambda n: f"msg|{sender}|{n}|{text}{folded}")

    def _room_for(self, sender, now):
        """Whether there is room for one more of his among all the others' messages."""
        while self.shown and now - self.shown[0][0] >= QUIET_SECONDS:
            self.shown.popleft()
        if not self.total.room(now):
            n = len(self.total.times)
            if n >= TOTAL_HARD or self.guard.recent(sender, now) > FAIR_MOST:
                return False
            if n >= TOTAL_FAIR and sum(1 for _, s in self.shown if s == sender) > QUIET_MOST:
                return False
        self.total.note(now)
        self.shown.append((now, sender))
        return True

    def _named(self, sender, name, make):
        """A line with the player's name in it, as soon as that is known."""
        # Behind an earlier one of the same player that still waits.
        if name and all(w[0] != sender for w in self.waiting):
            self._pass_on(sender, name, make)
            return
        self.waiting.append([sender, make, self.clock() + NAME_WAIT])
        self.api.ask_name(sender)

    def _names(self, now):
        waiting, self.waiting = self.waiting, []
        for sender, make, until in waiting:
            name = self.api.name(sender)
            if name or now >= until:
                self._pass_on(sender, name or "?", make)
            else:
                self.waiting.append([sender, make, until])

    def _pass_on(self, sender, name, make):
        # A name can be an advert itself.
        self._line(make(pack(guard.safe_name(sender, name))))
