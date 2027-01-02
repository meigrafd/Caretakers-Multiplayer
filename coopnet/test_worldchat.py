"""World chat against a made-up steam_api64.dll: the real SteamLink and the
real calls, no Steam. Several players share one made-up Steam."""
import ctypes
import random

import pytest

import coopnet
import guard
import steam
import worldchat as wc

A, B, C = 76561190000000001, 76561190000000002, 76561190000000003
LOBBY = 109775240000000000
SECRET = "my secret words"


class Fn:
    """A function of the DLL: takes restype and argtypes, as ctypes' own do."""

    def __init__(self, call):
        self.call = call

    def __call__(self, *args):
        types = getattr(self, "argtypes", None)
        if types is not None:       # as ctypes: the wrong number or type raises
            assert len(types) == len(args)
            for t, a in zip(types, args):
                t.from_param(a)
        return self.call(*args)


def _v(x):
    return getattr(x, "value", x)


class Net:
    """Steam's side: the lobbies and who is in them."""

    def __init__(self):
        self.clock = 1000.0
        self.lobbies = {}       # id -> {members, limit, data, kind}
        self.next = LOBBY
        self.dlls = {}
        self.names = {A: "Anna", B: "Bo", C: "Cy"}

    def lobby(self, members=1, limit=250, data=None, id=None):
        """A room of strangers."""
        self.next += 1
        i = id or self.next
        self.lobbies[i] = {"members": list(range(100, 100 + members)), "limit": limit, "kind": 3,
                           "data": {wc.KEY: wc.VALUE} if data is None else data}
        return i

    def leave(self, lobby, who):
        room = self.lobbies.get(lobby)
        if room and who in room["members"]:
            room["members"].remove(who)
            if not room["members"]:
                del self.lobbies[lobby]


class Dll:
    def __init__(self, net, me, missing=()):
        self.net, self.me, self.missing = net, me, missing
        net.dlls[me] = self
        self.queue, self.freed, self.results, self.keep = [], 0, {}, []
        self.calls = []             # names, in order
        self.found, self.filters = [], []
        self.entries = {}
        self.relations, self.unknown = {}, set()
        self.levels = {}            # Steam level; 0 for whom Steam has not asked yet
        self.answer = True          # whether calls are answered
        self.no_handle = False
        self.enter = {}             # lobby -> response, instead of letting in
        self.fail = set()           # kinds whose result is an I/O failure
        self.filter = lambda text: text
        self.distances = []
        self.counts_hidden = False
        self.handle = 0

    def __getattr__(self, name):
        if not name.startswith("SteamAPI_") or name in self.__dict__.get("missing", ()):
            raise AttributeError(name)
        short = name.removeprefix("SteamAPI_").removeprefix("ISteamMatchmaking_")
        f = getattr(type(self), "do_" + short, None)

        def call(*args):
            self.calls.append(short)
            return f(self, *args) if f else 0
        fn = Fn(call)
        setattr(self, name, fn)
        return fn

    def post(self, kind, struct):
        self.keep.append(struct)
        self.queue.append((kind, struct))

    def done(self, kind, struct, name):
        self.handle += 1
        h = self.me % 1000 * 100000 + self.handle
        self.results[h] = (kind, struct, name in self.fail)
        if self.answer:
            self.post(703, wc.CallDone(h, kind, ctypes.sizeof(struct)))
        return h

    def do_SteamUser_v023(self): return 1
    def do_SteamFriends_v018(self): return 1
    def do_SteamMatchmaking_v009(self): return 1
    def do_SteamUtils_v010(self): return 1
    def do_ISteamUser_GetSteamID(self, _): return self.me

    def do_ManualDispatch_GetNextCallback(self, pipe, msg):
        if not self.queue:
            return False
        kind, struct = self.queue.pop(0)
        m = msg._obj
        m.callback, m.param, m.size = kind, ctypes.addressof(struct), ctypes.sizeof(struct)
        return True

    def do_ManualDispatch_FreeLastCallback(self, pipe):
        self.freed += 1

    def do_ManualDispatch_GetAPICallResult(self, pipe, call, buf, size, kind, bad):
        want, struct, failed = self.results.pop(call)
        assert (kind, size) == (want, ctypes.sizeof(struct))
        ctypes.memmove(buf, ctypes.addressof(struct), size)
        bad._obj.value = failed
        return True

    def do_AddRequestLobbyListStringFilter(self, _, key, value, compare):
        assert compare == 0
        self.filters.append((key, value))

    def do_AddRequestLobbyListDistanceFilter(self, _, distance):
        self.distances.append(distance)

    def do_RequestLobbyList(self, _):
        filters, self.filters = self.filters, []
        far, self.distances = self.distances, []
        if self.no_handle:
            return 0
        assert filters and far == [3]       # without it Steam leaves far-away rooms out
        self.found = [i for i, r in self.net.lobbies.items()
                      if len(r["members"]) < r["limit"] and all(r["data"].get(k) == v for k, v in filters)]
        return self.done(510, wc.LobbyList(len(self.found)), "search")

    def do_GetLobbyByIndex(self, _, i): return self.found[i]

    def do_CreateLobby(self, _, kind, limit):
        self.net.next += 1
        i = self.net.next
        self.net.lobbies[i] = {"members": [self.me], "limit": limit, "data": {}, "kind": kind}
        return self.done(513, wc.LobbyCreated(1, i), "create")

    def do_JoinLobby(self, _, i):
        room = self.net.lobbies.get(i)
        response = self.enter.get(i) or (2 if room is None else 4 if len(room["members"]) >= room["limit"] else 1)
        if response == 1 and self.me not in room["members"]:
            room["members"].append(self.me)
        return self.done(504, wc.LobbyEnter(i, 0, False, response), "join")

    def do_LeaveLobby(self, _, i): self.net.leave(i, self.me)

    def do_GetNumLobbyMembers(self, _, i):
        room = self.net.lobbies.get(i)
        if room is None or (self.counts_hidden and self.me not in room["members"]):
            return 0
        return len(room["members"])

    def do_GetLobbyMemberLimit(self, _, i): return self.net.lobbies[i]["limit"] if i in self.net.lobbies else 0

    def do_SetLobbyData(self, _, i, key, value):
        self.net.lobbies[i]["data"][key] = value
        return True

    def do_SendLobbyChatMsg(self, _, i, data, size):
        assert len(data) == size
        for m in self.net.lobbies[i]["members"]:
            if m in self.net.dlls:
                self.net.dlls[m].hear(i, self.me, data)
        return True

    def hear(self, lobby, sender, data, kind=1):
        n = len(self.entries)
        self.entries[n] = (sender, kind, data)
        # The callback's own user is not what the message goes by.
        self.post(507, wc.LobbyMessage(lobby, 1, 1, n))

    def do_GetLobbyChatEntry(self, _, lobby, i, user, buf, size, kind):
        sender, k, data = self.entries[i]
        user._obj.value, kind._obj.value = sender, k
        data = data[:size]
        ctypes.memmove(buf, data, len(data))
        return len(data)

    def do_ISteamFriends_GetFriendRelationship(self, _, sid): return self.relations.get(sid, 0)
    def do_ISteamFriends_RequestUserInformation(self, _, sid, only): return sid in self.unknown

    def do_ISteamFriends_GetFriendSteamLevel(self, _, sid): return self.levels.get(sid, 0)

    def do_ISteamFriends_GetFriendPersonaName(self, _, sid):
        return b"[unknown]" if sid in self.unknown else self.net.names.get(sid, f"P{sid}").encode("utf-8")

    def do_ISteamUtils_FilterText(self, _, context, sid, text, out, size):
        assert context == 2 and size > len(text)
        out.value = self.filter(text)
        return 0


@pytest.fixture
def net():
    return Net()


@pytest.fixture
def player(net, monkeypatch, tmp_path):
    def make(me=A, missing=()):
        dll = Dll(net, me, missing)
        monkeypatch.setattr(steam.ctypes, "CDLL", lambda path: dll)
        monkeypatch.chdir(tmp_path)
        path = tmp_path / "fake.dll"
        path.write_bytes(b"")
        link = steam.SteamLink(str(path), str(tmp_path))
        link.world(["leave"])       # makes the WorldChat, no lobby call
        link.take_events()
        link.world_chat.clock = lambda: net.clock
        link.world_chat.rng = random.Random(me)
        link.fake = dll
        return link
    return make


def _run(net, links, seconds=1.0, step=0.5):
    """The lines each player's mod got."""
    out = [[] for _ in links]
    end = net.clock + seconds
    while net.clock < end:
        for link, got in zip(links, out):
            link.tick()
            got.extend(e.decode("utf-8") for e in link.take_events())
        net.clock += step
    return out


def _joined(net, *links):
    for link in links:
        link.world(["join"])
        _run(net, [link], 3)
        assert link.world_chat.state == "on"


def _msgs(lines):
    return [l.split("|")[4:] for l in lines if l.startswith("steam|0|world|msg|")]


# Joining -----------------------------------------------------------------

def test_no_lobby_call_before_join(net, player):
    a = player()
    _run(net, [a], 200)
    used = [c for c in a.fake.calls if "Lobby" in c or "Matchmaking" in c or "Filter" in c]
    assert used == []


def test_first_player_makes_a_hidden_labelled_room(net, player):
    a = player()
    a.world(["join"])
    lines, = _run(net, [a], 3)
    assert lines == ["steam|0|world|state|joining|0", "steam|0|world|state|on|1"]
    (room,) = net.lobbies.values()
    assert room["kind"] == 3 and room["limit"] == 250 and room["data"] == {wc.KEY: wc.VALUE}


def test_fullest_room_with_space_is_joined(net, player):
    net.lobby(3)
    best = net.lobby(9)
    net.lobby(250)
    net.lobby(20, data={b"other": b"1"})
    net.lobby(20, data={wc.KEY: b"2"})
    a = player()
    _joined(net, a)
    assert a.world_chat.lobby == best and a.world_chat.members == 10


def test_all_rooms_full_makes_a_new_one(net, player):
    full = net.lobby(250)
    a = player()
    _joined(net, a)
    assert a.world_chat.lobby != full and len(net.lobbies) == 2


def test_join_is_answered_again_and_does_nothing_twice(net, player):
    a = player()
    _joined(net, a)
    n = a.fake.calls.count("RequestLobbyList")
    a.world(["join"])
    assert a.take_events() == [b"steam|0|world|state|on|1"]
    a.tick()
    assert a.fake.calls.count("RequestLobbyList") == n


def test_room_that_does_not_let_in_is_passed_over(net, player):
    first, second = net.lobby(9), net.lobby(3)
    a = player()
    a.fake.enter[first] = 4
    _joined(net, a)
    assert a.world_chat.lobby == second


@pytest.mark.parametrize("why", [7, 9, 15])     # limited, community ban, rate limit
def test_account_that_may_not_enter_waits_instead_of_making_rooms(net, player, why):
    room = net.lobby(3)
    a = player()
    a.fake.enter[room] = why
    a.world(["join"])
    lines, = _run(net, [a], 300)        # over many retries
    assert lines == ["steam|0|world|state|joining|0", "steam|0|world|state|failed|0"]
    assert "CreateLobby" not in a.fake.calls and 3 <= a.fake.calls.count("JoinLobby") <= 12
    a.fake.enter.clear()
    _run(net, [a], 80)
    assert a.world_chat.lobby == room


@pytest.mark.parametrize("how", ["failed", 4, 5, "no answer"])
def test_one_hiccup_does_not_keep_us_out_of_the_big_room(net, player, how):
    room = net.lobby(5)
    a = player()
    a.world(["join"])
    a.tick()                    # the search is asked
    if how == "failed":
        a.fake.fail = {"join"}
    elif how == "no answer":
        a.fake.answer = False
    else:
        a.fake.enter[room] = how
    a.tick()                    # the join is asked
    if how in ("failed", "no answer"):
        net.leave(room, A)
    _run(net, [a], 31 if how == "no answer" else 1)
    a.fake.fail, a.fake.answer = set(), True
    a.fake.enter.clear()
    _run(net, [a], 25)
    assert a.world_chat.lobby == room and list(net.lobbies) == [room]


def test_a_room_that_never_answers_is_passed_over_for_another(net, player):
    bad, good = net.lobby(9), net.lobby(3)
    a = player()
    asked = []

    def join(_, i):
        asked.append(i)
        a.fake.answer = i != bad
        h = a.fake.do_JoinLobby(_, i)
        a.fake.answer = True
        return h
    a.fake.SteamAPI_ISteamMatchmaking_JoinLobby = Fn(join)
    a.world(["join"])
    _run(net, [a], 90)
    assert a.world_chat.lobby == good and asked == [bad, bad, good]


def test_a_label_that_raises_leaves_the_room(net, player):
    a = player()

    def broken(*args):
        raise OSError("access violation")
    a.fake.SteamAPI_ISteamMatchmaking_SetLobbyData = Fn(broken)
    a.world(["join"])
    lines, = _run(net, [a], 3)
    assert lines[-1] == "steam|0|world|state|failed|0"
    assert "CreateLobby" in a.fake.calls and not net.lobbies


@pytest.mark.parametrize("how", ["no handle", "failed", "no answer"])
def test_failed_search_backs_off(net, player, how):
    a = player()
    a.fake.no_handle = how == "no handle"
    a.fake.fail = {"search"} if how == "failed" else set()
    a.fake.answer = how != "no answer"
    at = []
    request = a.fake.do_RequestLobbyList
    a.fake.SteamAPI_ISteamMatchmaking_RequestLobbyList.call = lambda x: (at.append(net.clock), request(x))[1]
    a.world(["join"])
    lines, = _run(net, [a], 600)
    assert lines == ["steam|0|world|state|joining|0", "steam|0|world|state|failed|0"]
    gaps = [b - a for a, b in zip(at, at[1:])]
    assert min(gaps) >= 5 and max(gaps) <= 106 and all(g >= 45 for g in gaps[5:])
    a.fake.no_handle, a.fake.fail, a.fake.answer = False, set(), True
    lines, = _run(net, [a], 120)
    assert lines[0] == "steam|0|world|state|on|1"


def test_late_answer_to_a_given_up_call_leaves_that_room(net, player):
    room = net.lobby(3)
    a = player()
    _run(net, [a], 1)
    a.world(["join"])
    a.tick()                    # the search is asked
    a.fake.answer = False
    a.tick()                    # its answer: the join is asked, no answer
    handle = a.world_chat.call[0]
    _run(net, [a], 35)
    assert a.world_chat.state == "failed" and A in net.lobbies[room]["members"]
    a.fake.post(703, wc.CallDone(handle, 504, ctypes.sizeof(wc.LobbyEnter)))
    a.tick()
    assert A not in net.lobbies[room]["members"]


# Leaving -----------------------------------------------------------------

def test_leave_and_join_again(net, player):
    a = player()
    _joined(net, a)
    a.take_events()
    a.world(["leave"])
    assert a.take_events() == [b"steam|0|world|state|off|0"] and not net.lobbies
    n = len(a.fake.calls)
    _run(net, [a], 200)
    assert not [c for c in a.fake.calls[n:] if "Lobby" in c]
    _joined(net, a)


def test_leave_while_the_room_is_being_made(net, player):
    a = player()
    a.world(["join"])
    a.fake.answer = True
    a.tick()                    # asked for the list
    a.fake.answer = False
    a.tick()                    # nothing there: one is being made
    assert len(net.lobbies) == 1
    a.world(["leave"])
    call = a.world_chat.call
    a.fake.post(703, wc.CallDone(call[0], 513, ctypes.sizeof(wc.LobbyCreated)))
    a.tick()
    assert not net.lobbies and a.world_chat.state == "off"


def test_closing_the_game_leaves_also_a_room_on_the_way(net, player):
    room = net.lobby(3)
    a = player()
    a.fake.answer = True
    a.world(["join"])
    a.tick()
    a.fake.answer = False
    a.tick()
    assert A in net.lobbies[room]["members"]
    a.close_world()
    assert A not in net.lobbies[room]["members"]


@pytest.mark.parametrize("cb", [506, 512])
def test_thrown_out_comes_back(net, player, cb):
    a = player()
    _joined(net, a)
    room = a.world_chat.lobby
    net.leave(room, A)
    a.fake.post(cb, wc.LobbyMembers(room, A, A, 4) if cb == 506 else wc.LobbyKicked(room, room, 1))
    lines, = _run(net, [a], 1)
    assert lines == ["steam|0|world|state|joining|0"]
    lines, = _run(net, [a], 15)
    assert lines == ["steam|0|world|state|on|1"]


def test_someone_else_leaving_is_no_loss(net, player):
    a = player()
    _joined(net, a)
    room = a.world_chat.lobby
    a.fake.post(506, wc.LobbyMembers(room, B, B, 2))
    a.fake.post(506, wc.LobbyMembers(room, A, A, 1))
    a.fake.post(506, wc.LobbyMembers(room + 5, A, A, 2))
    a.tick()
    assert a.world_chat.lobby == room


def test_room_that_is_gone_without_a_word_is_noticed(net, player):
    a = player()
    _joined(net, a)
    net.lobbies.clear()
    lines, = _run(net, [a], 40)
    assert lines == ["steam|0|world|state|joining|0", "steam|0|world|state|on|1"]


def test_thrown_out_again_and_again_backs_off(net, player):
    a = player()
    _joined(net, a)
    n = a.fake.calls.count("RequestLobbyList")
    for _ in range(600):
        if a.world_chat.lobby:
            room = a.world_chat.lobby
            net.leave(room, A)
            a.fake.post(512, wc.LobbyKicked(room, room, 1))
        _run(net, [a], 1)
    assert a.fake.calls.count("RequestLobbyList") - n < 20


# Rooms that come together --------------------------------------------------

def test_two_rooms_made_at_once_come_together(net, player):
    a, b = player(A), player(B)
    for x in (a, b):
        x.world(["join"])
    for _ in range(3):          # both searched before either room was there
        a.tick()
        b.tick()
    assert len(net.lobbies) == 2
    low = min(net.lobbies)
    _run(net, [a, b], 30)
    assert list(net.lobbies) == [low]
    assert a.world_chat.members == b.world_chat.members == 2
    joins = a.fake.calls.count("JoinLobby") + b.fake.calls.count("JoinLobby")
    _run(net, [a, b], 600)
    assert joins == a.fake.calls.count("JoinLobby") + b.fake.calls.count("JoinLobby") == 1


def test_rooms_come_together_when_steam_hides_the_counts(net, player):
    a, b = player(A), player(B)
    for x in (a, b):
        x.fake.counts_hidden = True
        x.world(["join"])
    for _ in range(3):
        a.tick()
        b.tick()
    low = min(net.lobbies)
    _run(net, [a, b], 60)
    assert list(net.lobbies) == [low]


def test_fewer_go_to_more_whatever_the_id(net, player):
    a = player()
    _joined(net, a)
    big = net.lobby(5)
    _run(net, [a], 20)
    assert a.world_chat.lobby == big and len(net.lobbies) == 1


def test_no_move_when_not_all_of_us_fit(net, player):
    a = player()
    _joined(net, a)
    mine = a.world_chat.lobby
    net.lobbies[mine]["members"] += list(range(500, 510))
    net.lobby(245)
    _run(net, [a], 300)
    assert a.world_chat.lobby == mine


def test_a_move_that_fails_stays_and_is_not_repeated(net, player):
    a = player()
    _joined(net, a)
    mine = a.world_chat.lobby
    a.fake.enter[net.lobby(5)] = 10
    lines, = _run(net, [a], 500)
    assert a.world_chat.lobby == mine and a.fake.calls.count("JoinLobby") == 1 and lines == []


# Messages ------------------------------------------------------------------

def test_message_reaches_the_others_only(net, player):
    a, b = player(A), player(B)
    _joined(net, a, b)
    a.world(["say", "7", "100%25 a%7Cb \U0001f600"])
    got_a, got_b = _run(net, [a, b], 1)
    assert "steam|0|world|sent|7|1" in got_a and not _msgs(got_a)
    assert _msgs(got_b) == [[str(A), "Anna", "100%25 a%7Cb \U0001f600"]]


def test_a_typed_escape_stays_as_typed(net, player):
    a, b = player(A), player(B)
    _joined(net, a, b)
    a.world(["say", "1", "%257C and %2525"])        # the mod's pack of "%7C and %25"
    assert [d for _, _, d in b.fake.entries.values()] == [b"1|%7C and %25"]
    assert _msgs(_run(net, [b], 1)[0])[0][2] == "%257C and %2525"


def test_say_outside_a_room_or_empty_or_refused_is_not_sent(net, player):
    a = player()
    a.world(["say", "1", "hi"])
    assert a.take_events() == [b"steam|0|world|sent|1|0"]
    _joined(net, a)
    a.take_events()
    a.world(["say", "2", "  "])
    a.world(["say", "3"])
    a.fake.SteamAPI_ISteamMatchmaking_SendLobbyChatMsg.call = lambda *x: False
    a.world(["say", "4", "hi"])
    assert a.take_events() == [b"steam|0|world|sent|%d|0" % n for n in (2, 3, 4)]


@pytest.mark.parametrize("data, kind", [
    (b"2|hi", 1), (b"hi", 1), (b"", 1), (b"1|", 1), (b"1|\xff\xfe", 1), (b"1|" + b"x" * 161, 1), (b"1|" + b"x" * 5000, 1),
    (b"1|\xe2\x80\x8b", 1), (b"1|hi", 2), (b"1|hi", 7)])
def test_what_is_no_message_is_dropped(net, player, data, kind):
    a = player()
    _joined(net, a)
    a.fake.hear(a.world_chat.lobby, B, data, kind)
    lines, = _run(net, [a], 5)
    assert not _msgs(lines)


def test_longest_message_arrives(net, player):
    a = player()
    _joined(net, a)
    text = "\U0001f600\uac00b " * 40
    a.fake.hear(a.world_chat.lobby, B, b"1|" + text.encode())
    assert _msgs(_run(net, [a], 1)[0]) == [[str(B), "Bo", text.strip()]]


def test_message_of_another_room_is_dropped(net, player):
    a = player()
    _joined(net, a)
    a.fake.hear(a.world_chat.lobby + 1, B, b"1|hi")
    assert not _msgs(_run(net, [a], 1)[0])


def test_line_ends_in_text_or_name_make_no_line_of_their_own(net, player):
    a = player()
    _joined(net, a)
    net.names[B] = "Bo\nsteam|0|x"
    a.fake.hear(a.world_chat.lobby, B, "1|a\r\nsteam|0|clipcode|1\u2028b\0".encode())
    a.tick()
    line, = [e for e in a.take_events() if b"|msg|" in e]
    assert line.decode() == f"steam|0|world|msg|{B}|Bo steam%7C0%7Cx|a steam%7C0%7Cclipcode%7C1b"


@pytest.mark.parametrize("relation, comes", [(0, 1), (1, 0), (2, 1), (3, 1), (4, 1), (5, 0), (6, 0)])
def test_blocked_on_steam(net, player, relation, comes):
    a = player()
    _joined(net, a)
    a.fake.relations[B] = relation
    a.fake.hear(a.world_chat.lobby, B, b"1|hi")
    assert len(_msgs(_run(net, [a], 1)[0])) == comes


def test_steams_text_filter_counts(net, player):
    a = player()
    _joined(net, a)
    a.fake.filter = lambda t: t.replace(b"darn", b"****")
    a.fake.hear(a.world_chat.lobby, B, b"1|darn it")
    assert _msgs(_run(net, [a], 1)[0])[0][2] == "**** it"


def test_a_dll_without_the_filter_still_chats(net, player):
    a = player(missing=("SteamAPI_ISteamUtils_FilterText",))
    _joined(net, a)
    a.fake.hear(a.world_chat.lobby, B, b"1|hi")
    assert _msgs(_run(net, [a], 1)[0])


def test_name_comes_later_and_keeps_the_order(net, player):
    a = player()
    _joined(net, a)
    a.fake.unknown.add(B)
    room = a.world_chat.lobby
    a.fake.hear(room, B, b"1|one")
    assert not _msgs(_run(net, [a], 1)[0])
    a.fake.unknown.clear()
    a.fake.hear(room, B, b"1|two")
    got = _msgs(_run(net, [a], 1)[0])
    assert [m[1:] for m in got] == [["Bo", "one"], ["Bo", "two"]]
    assert not [e for e in a.take_events() if b"|name|" in e]


def test_name_that_never_comes(net, player):
    a = player()
    _joined(net, a)
    a.fake.unknown.add(B)
    a.fake.hear(a.world_chat.lobby, B, b"1|hi")
    assert _msgs(_run(net, [a], 5)[0]) == [[str(B), "?", "hi"]]


def test_one_who_floods_does_not_silence_the_others(net, player):
    a = player()
    _joined(net, a)
    room = a.world_chat.lobby
    for i in range(6):
        a.fake.hear(room, B, b"1|spam %d" % i)
    a.fake.hear(room, C, b"1|hi")
    got = _msgs(_run(net, [a], 1)[0])
    assert len(got) == guard.MOST + 1 and got[-1][1:] == ["Cy", "hi"]
    for i in range(100):
        a.fake.hear(room, 5000 + i, b"1|hi")
    assert len(_msgs(_run(net, [a], 1)[0])) == wc.TOTAL_HARD - guard.MOST - 1
    _run(net, [a], 11)
    a.fake.hear(room, B, b"1|again")
    assert len(_msgs(_run(net, [a], 1)[0])) == 1


def test_who_writes_little_is_heard_in_a_crowd(net, player):
    a = player()
    _joined(net, a)
    room = a.world_chat.lobby
    words = ["north", "river", "castle", "bridge"]
    for i in range(5):                                  # five players fill the room
        for w in words:
            a.fake.hear(room, 5000 + i, f"1|{w} {'abcde'[i]}".encode())
    a.fake.hear(room, 5000, b"1|one more")
    a.fake.hear(room, C, b"1|first")
    got = [m[1] for m in _msgs(_run(net, [a], 1)[0])]
    assert len(got) == wc.TOTAL_MOST + 1 and got[-1] == "Cy"


def test_who_was_quiet_for_a_minute_is_heard_longest(net, player):
    """Between TOTAL_FAIR and TOTAL_HARD only those with at most QUIET_MOST in QUIET_SECONDS."""
    a = player()
    _joined(net, a)
    room = a.world_chat.lobby
    for t in "first", "second":
        a.fake.hear(room, B, b"1|" + t.encode())
    a.fake.hear(room, C, b"1|first")
    assert len(_msgs(_run(net, [a], 11)[0])) == 3
    words = ["north", "river", "castle", "bridge"]

    def crowd(names):
        for i in names:
            a.fake.hear(room, 5000 + i, f"1|{words[i % 4]} {'abcdefghijklmnopqrstuvwxyz'[i]}".encode())
        return len(_msgs(_run(net, [a], 0.5)[0]))
    assert crowd(range(wc.TOTAL_FAIR - 1)) == wc.TOTAL_FAIR - 1
    a.fake.hear(room, B, b"1|third")                    # one place below it he still has
    a.fake.hear(room, B, b"1|fourth")
    a.fake.hear(room, C, b"1|second")
    a.fake.hear(room, C, b"1|third")
    got = [m[1:] for m in _msgs(_run(net, [a], 0.5)[0])]
    assert got == [["Bo", "third"], ["Cy", "second"]]


def test_the_muted_use_up_nobodys_room(net, player):
    a = player()
    _joined(net, a)
    room = a.world_chat.lobby
    a.world(["mute", "5001,5002,5003,nonsense,"])

    def flood():
        for s in (5001, 5002, 5003):
            for i in range(5):
                a.fake.hear(room, s, b"1|spam %d" % i)
        a.fake.hear(room, C, b"1|hi")
        return [m[1] for m in _msgs(_run(net, [a], 1)[0])]
    assert flood() == ["Cy"]
    a.world(["mute", ""])                           # everyone is heard again
    _run(net, [a], 11)
    assert flood().count("P5001") == 5


# The guard against spam (its rules: test_guard.py) ------------------------------

def _hear(net, a, *texts, who=B, seconds=1):
    for t in texts:
        a.fake.hear(a.world_chat.lobby, who, b"1|" + t.encode())
    return [l.removeprefix("steam|0|world|") for l in _run(net, [a], seconds)[0]]


def test_links_are_hidden_and_likely_scams_folded(net, player):
    a = player()
    _joined(net, a)
    assert _hear(net, a, "see example.com") == []
    assert _hear(net, a, "please vote for my team") == [f"msg|{B}|Bo|please vote for my team|folded"]
    assert _hear(net, a, "WHERE IS THE WATER PUMP IN THIS TOWN", who=C) == [f"msg|{C}|Cy|Where is the water pump in this town"]


def test_the_scam_filter_can_be_stricter_or_off(net, player):
    a = player()
    a.world(["filter", "strict"])                       # before the room, as the mod sends it
    _joined(net, a)
    assert _hear(net, a, "free skins for everyone")[0].endswith("|folded")
    a.world(["filter", "off"])
    a.world(["filter", "nonsense"])
    a.world(["filter"])
    assert not _hear(net, a, "please vote for my team", who=C)[0].endswith("|folded")
    assert _hear(net, a, "see example.com", who=C) == []


def test_a_mute_is_told_and_can_be_undone(net, player):
    a = player()
    _joined(net, a)
    assert _hear(net, a, "see example.com", "see example.net", "hello") == [f"muted|{B}|Bo|600|1"]
    assert _hear(net, a, "hello") == []
    a.world(["leave"])                                  # no way around it
    _joined(net, a)
    assert _hear(net, a, "hello") == []
    a.world(["forgive", str(B)])
    assert _hear(net, a, "hello") == [f"msg|{B}|Bo|hello"]
    _hear(net, a, "see example.com", "see example.net")
    a.world(["forgive", "nonsense"])
    assert _hear(net, a, "hello again") == []
    a.world(["forgive"])
    _run(net, [a], 11)
    assert _hear(net, a, "hello again") == [f"msg|{B}|Bo|hello again"]


def test_a_second_mute_lasts_and_ten_minutes_pass(net, player):
    a = player()
    _joined(net, a)
    _hear(net, a, "see example.com", "see example.net")
    _run(net, [a], 600, 5)
    assert _hear(net, a, "sorry") == [f"msg|{B}|Bo|sorry"]
    assert _hear(net, a, "see example.com", "see example.net") == [f"muted|{B}|Bo|0|1"]
    _run(net, [a], 7200, 10)
    assert _hear(net, a, "hello") == []


def test_a_mod_that_starts_anew_is_told_who_is_muted(net, player):
    a = player()
    _joined(net, a)
    _hear(net, a, "see example.com", "see example.net")
    _run(net, [a], 598.5, 0.5)
    a.world(["muted"])                                  # a part of a second left is not "for ever"
    assert a.take_events() == [b"steam|0|world|muted|%d|?|1|0" % B]
    _run(net, [a], 2)
    a.world(["muted"])                                  # over
    assert a.take_events() == []
    _hear(net, a, "see example.com", "see example.net")
    a.world(["muted"])
    assert a.take_events() == [b"steam|0|world|muted|%d|?|0|0" % B]
    a.world(["forgive"])
    a.world(["muted"])
    assert a.take_events() == []


def test_the_mute_waits_for_the_name(net, player):
    a = player()
    _joined(net, a)
    a.fake.unknown.add(B)
    assert _hear(net, a, "hello", "see example.com", "see example.net") == []
    a.fake.unknown.clear()
    assert _hear(net, a) == [f"msg|{B}|Bo|hello", f"muted|{B}|Bo|600|1"]


def test_a_name_that_advertises_is_not_shown(net, player):
    a = player()
    _joined(net, a)
    net.names[B] = "www.example.com"
    assert _hear(net, a, "hello") == [f"msg|{B}|Player {B % 10000:04d}|hello"]
    a.fake.unknown.add(C)                               # also one that comes late
    net.names[C] = "free nitro discord exampleuser"
    _hear(net, a, "hello", who=C)
    a.fake.unknown.clear()
    assert _hear(net, a) == [f"msg|{C}|Player {C % 10000:04d}|hello"]


def test_the_players_mute_and_steams_block_come_before_the_guard(net, player):
    a = player()
    _joined(net, a)
    a.world(["mute", str(B)])
    a.fake.relations[C] = 5
    for who in B, C:
        assert _hear(net, a, *["see example.com"] * 9, who=who) == []
    assert not a.world_chat.guard.senders and not a.world_chat.guard.mutes


def test_steams_filter_sees_the_calmed_text(net, player):
    a = player()
    _joined(net, a)
    seen = []
    a.fake.filter = lambda t: seen.append(t) or t
    _hear(net, a, "see example.com", "nooooooooooooo")
    assert seen == [b"nooo"]


def test_own_message_others_would_hide_is_not_sent(net, player):
    a, b = player(A), player(B)
    _joined(net, a, b)
    said = ["see example.com", "where is the pump", "where is the pump", "one", "two", "three", "four", "five"]
    for i, s in enumerate(said):
        a.world(["say", str(i), s])
    got_a, got_b = _run(net, [a, b], 1)
    sent = [l.removeprefix("steam|0|world|sent|") for l in got_a if "|sent|" in l]
    assert sent == ["0|0|link", "1|1", "2|0|repeat", "3|1", "4|1", "5|1", "6|1", "7|0|rate"]
    assert [m[2] for m in _msgs(got_b)] == ["where is the pump", "one", "two", "three", "four"]
    assert not a.world_chat.own.mutes and not b.world_chat.guard.strikes(A, net.clock)


def test_what_steam_did_not_take_may_be_said_again(net, player):
    a = player()
    _joined(net, a)
    send = a.fake.SteamAPI_ISteamMatchmaking_SendLobbyChatMsg
    good = send.call
    send.call = lambda *x: False
    a.world(["say", "1", "where is the pump"])
    send.call = good
    a.world(["say", "2", "where is the pump"])
    assert [e for e in a.take_events() if b"|sent|" in e] == [b"steam|0|world|sent|1|0", b"steam|0|world|sent|2|1"]


def test_steam_level_zero_counts_only_once_steam_has_looked(net, player):
    a = player()
    _joined(net, a)
    assert len(_hear(net, a, "one", "two")) == 2        # 0: not asked yet
    a.fake.post(304, steam.PersonaChange(C, 1))         # a name, no level
    a.fake.post(304, steam.PersonaChange(B, 0x2000))
    _run(net, [a], 11)
    assert len(_hear(net, a, "three", "four")) == 1
    assert len(_hear(net, a, "one", "two", who=C)) == 2
    a.fake.levels[C] = 12
    a.fake.post(304, steam.PersonaChange(C, 0x2000))
    _run(net, [a], 11)
    assert len(_hear(net, a, "three", "four", who=C)) == 2


def test_own_level_zero_holds_back(net, player):
    a = player()
    a.world(["join"])
    a.fake.post(304, steam.PersonaChange(A, 0x2000))
    _run(net, [a], 12)
    a.world(["say", "1", "one"])
    a.world(["say", "2", "two"])
    assert [e for e in a.take_events() if b"|sent|" in e] == [b"steam|0|world|sent|1|1", b"steam|0|world|sent|2|0|rate"]


def test_a_dll_without_levels_still_chats(net, player):
    a = player(missing=("SteamAPI_ISteamFriends_GetFriendSteamLevel",))
    _joined(net, a)
    a.fake.post(304, steam.PersonaChange(B, 0x2000))
    a.world(["say", "1", "one"])
    assert [l for l in _hear(net, a, "one", "two") if l.startswith("msg")] == [f"msg|{B}|Bo|one", f"msg|{B}|Bo|two"]


def test_old_and_new_versions_understand_each_other(net, player):
    """What goes through the room is as in the version before."""
    a, b = player(A), player(B)
    _joined(net, a, b)
    a.world(["say", "1", "please vote for my team"])
    assert [d for _, _, d in b.fake.entries.values()] == [b"1|please vote for my team"]
    # An old version lets six out in 10 s: five are shown, and nobody is muted.
    _run(net, [b], 11)
    got = [l for l in _hear(net, b, "a", "b", "c", "d", "e", "f", who=A)]
    assert [l.split("|")[0] for l in got] == ["msg"] * 5


# Around it -------------------------------------------------------------------

@pytest.mark.parametrize("gone", ["SteamAPI_SteamMatchmaking_v009", "SteamAPI_ISteamMatchmaking_GetLobbyChatEntry",
                                  "SteamAPI_ManualDispatch_GetAPICallResult"])
def test_older_dll_has_no_world_chat(net, player, gone):
    a = player(missing=(gone,))
    a.world(["join"])
    a.world(["say", "1", "hi"])
    lines, = _run(net, [a], 5)
    assert lines == ["steam|0|world|state|nosteam|0", "steam|0|world|sent|1|0"]


def test_other_callbacks_are_as_before_and_all_are_freed(net, player):
    a = player()
    _joined(net, a)
    freed, n = a.fake.freed, a.fake.calls.count("ManualDispatch_GetAPICallResult")
    a.fake.post(337, steam.JoinRequested(B, b"-coopJoin=77"))
    a.fake.post(703, wc.CallDone(424242, 1, 4))      # somebody else's call
    a.fake.hear(a.world_chat.lobby, B, b"1|\xff")
    a.tick()
    assert b"steam|0|joinrequest|77" in a.take_events()
    assert a.fake.freed == freed + 3
    assert a.fake.calls.count("ManualDispatch_GetAPICallResult") == n and not a.fake.results


def test_nothing_of_the_chat_is_logged(net, player, capsys):
    a, b = player(A), player(B)
    _joined(net, a, b)
    a.world(["say", "1", SECRET])
    _run(net, [a, b], 2)

    def broken(*args):
        raise ValueError(SECRET)
    a.fake.SteamAPI_ISteamMatchmaking_SendLobbyChatMsg.call = broken
    a.world(["say", "2", SECRET + " too"])
    assert b"steam|0|world|sent|2|0" in a.take_events()
    b.fake.SteamAPI_ISteamUtils_FilterText.call = broken
    b.fake.hear(b.world_chat.lobby, A, b"1|" + SECRET.encode())
    b.tick()
    b.fake.SteamAPI_ISteamUtils_FilterText.call = lambda *x: 0
    for s in (" one", " example.com", " example.net"):      # hidden, and the sender muted
        b.fake.hear(b.world_chat.lobby, C, b"1|" + SECRET.encode() + s.encode())
    b.tick()
    assert b.world_chat.guard.mutes
    assert a.world_chat.state == b.world_chat.state == "on"      # it cost the message only
    out = capsys.readouterr().out
    assert "world chat: on" in out and "world chat: ValueError" in out
    for word in (SECRET, "Anna", "Bo", "Cy", "example", str(A), str(B), str(C)):
        assert word not in out


def test_an_error_among_the_rooms_starts_over(net, player):
    a = player()
    _joined(net, a)
    members = a.fake.SteamAPI_ISteamMatchmaking_GetNumLobbyMembers
    good = members.call

    def broken(*args):
        raise OSError("access violation")
    members.call = broken
    lines, = _run(net, [a], 5)
    assert lines == ["steam|0|world|state|failed|0"] and not net.lobbies
    members.call = good
    lines, = _run(net, [a], 20)
    assert lines == ["steam|0|world|state|on|1"]


# The bridge ------------------------------------------------------------------

def _bridge(tmp_path, link):
    io = tmp_path / "io"
    io.mkdir()
    b = coopnet.Bridge(str(io), link, str(tmp_path / "save"))
    b.mouse_down = lambda: False
    return b


def _in(b):
    return open(b.in_path, "rb").read().decode("utf-8").splitlines()


def _lua(b, line):
    with open(b.out_path, "ab") as f:
        f.write(line.encode("utf-8") + b"\n")


def test_through_the_bridge(net, player, tmp_path):
    a = player()
    b = _bridge(tmp_path, a)
    _lua(b, "steam|1|world|join")
    for _ in range(4):
        b.step()
    _lua(b, "steam|2|world|say|5|hi")
    b.step()
    assert _in(b) == ["steam|0|world|state|joining|0", "steam|0|world|state|on|1", "steam|0|world|sent|5|1"]


@pytest.mark.parametrize("kind", ["none", "udp"])
def test_without_steam(tmp_path, kind):
    link = coopnet.NoSteamLink("no client") if kind == "none" else coopnet.UdpLink(47191)
    b = _bridge(tmp_path, link)
    for line in ("steam|1|world|join", "steam|2|world|say|5|hi", "steam|3|world|leave", "steam|4|world", "steam|5|world|say"):
        _lua(b, line)
    b.step()
    assert _in(b) == ["steam|0|world|state|nosteam|0", "steam|0|world|sent|5|0", "steam|0|world|state|off|0"]


@pytest.mark.parametrize("line", [f"steam|1|world|say|5|{SECRET}", f"chat|1|{SECRET}"])
def test_bridge_does_not_log_a_chat_line_it_trips_over(tmp_path, capsys, monkeypatch, line):
    link = coopnet.NoSteamLink("no client")

    def world(args):
        raise ValueError(SECRET)
    b = _bridge(tmp_path, link)
    monkeypatch.setattr(b, "from_lua", world)
    _lua(b, line)
    b.step()
    out = capsys.readouterr().out
    assert "ValueError" in out and SECRET not in out


def test_the_game_closing_leaves_the_room(net, player, tmp_path, monkeypatch):
    a = player()
    _joined(net, a)
    b = _bridge(tmp_path, a)

    class Stop(Exception):
        pass

    def goodbye():
        raise Stop
    monkeypatch.setattr(b, "goodbye", goodbye)
    with pytest.raises(Stop):
        coopnet.game_closed(b, 0)
    assert not net.lobbies


def test_layouts():
    """Valve's structs with 8-byte packing (VALVE_CALLBACK_PACK_LARGE, Windows)."""
    s = ctypes.sizeof
    assert [s(x) for x in (wc.CallDone, wc.LobbyCreated, wc.LobbyEnter, wc.LobbyList, wc.LobbyMembers, wc.LobbyMessage,
                           wc.LobbyKicked)] == [16, 16, 24, 4, 32, 24, 24]
    assert wc.LobbyMessage.id.offset == 20 and wc.LobbyEnter.response.offset == 16
