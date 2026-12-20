"""mpwindow.lua: the Multiplayer window's texts and wiring (the widgets need the game)."""
from conftest import SCRIPTS


def _window(game):
    game.run('package.preload.UEHelpers = function() return {} end')
    return game.require("mpwindow")


def test_heading_upper_case_keeps_utf8_letters(game):
    w = _window(game)
    assert w.upper("Fähigkeiten & Aufwertungen") == "FÄHIGKEITEN & AUFWERTUNGEN"
    assert w.upper("Zonen-Reichweite ÷ é") == "ZONEN-REICHWEITE ÷ É"
    assert w.upper("Größe") == "GRÖßE"


def test_values_read_as_on_the_page(game):
    w = _window(game)
    T = game.require("text")
    assert w.valueText("ping", 0) == T("hs_off")
    assert w.valueText("ping", 500) == "500 ms"
    assert w.valueText("silence", 30) == "30 s"
    assert w.valueText("zone", 300) == "300 m"
    assert w.valueText("autosave", 5) == T("hs_every_min", 5)
    assert w.valueText("skills", True) == T("hs_shared")
    assert w.valueText("skills", False) == T("mp_per_player")
    assert w.valueText("max", 8) == "8"


def test_every_setting_of_the_host_has_a_row():
    win = (SCRIPTS / "mpwindow.lua").read_text(encoding="utf-8")
    hs = (SCRIPTS / "hostset.lua").read_text(encoding="utf-8")
    keys = hs.split('local KEYS = {', 1)[1].split("}", 1)[0]
    for key in [k.strip().strip('"') for k in keys.split(",")]:
        assert '{ key = "%s"' % key in win, key


def test_english_and_german_have_every_window_text():
    src = (SCRIPTS / "text.lua").read_text(encoding="utf-8")
    en = src.split("\n    en = {", 1)[1].split("\n    },", 1)[0]
    de = src.split("\n    de = {", 1)[1].split("\n    },", 1)[0]
    win = (SCRIPTS / "mpwindow.lua").read_text(encoding="utf-8") + (SCRIPTS / "titlewin.lua").read_text(encoding="utf-8")
    import re
    used = set(re.findall(r'"(mp_[a-z_]+)"', win))
    # Built keys ("mp_f_" .. state): every state friends.statusOf gives.
    prefixes = {k for k in used if k.endswith("_")}
    used -= prefixes
    states = ["host", "full", "lan", "guest", "menu", "offline", "waiting", "declined", "removed"]
    for pre in prefixes:
        used |= {pre + st for st in states}
    assert used
    for key in used:
        assert " %s = " % key in en, key
    # German has every window text except the pure number formats.
    for key in used - {"mp_ms", "mp_s", "mp_m", "mp_n", "mp_km", "mp_p_ping"}:
        assert " %s = " % key in de, key


def test_main_runs_the_esc_menu_every_tick_and_passes_clicks_on():
    main = (SCRIPTS / "main.lua").read_text(encoding="utf-8")
    assert '{ "pausemenu", function()' not in main
    assert 'faults.due("pausemenu")' in main and "pcall(mpwindow.mouse, msg)" in main
    assert "mpwindow.init(log, localPC, lobby)" in main
    # From the start of the world, not only once it has settled.
    assert main.index('faults.due("pausemenu")') < main.index("    if not settledAt then return end")


def test_distances_read_in_metres_and_kilometres(game):
    w = _window(game)
    assert w.distanceText(120.4) == "120 m"
    assert w.distanceText(2440) == "2.4 km"


def test_no_click_needs_a_second_click_in_a_hurry():
    win = (SCRIPTS / "mpwindow.lua").read_text(encoding="utf-8")
    hs = (SCRIPTS / "hostset.lua").read_text(encoding="utf-8")
    assert "KICK_CONFIRM" not in hs and "function M.click(" not in hs
    for q in ('"mp_kick_q"', '"mp_save_q"', '"mp_load_q"', '"mp_new_q"'):
        assert q in win, q


def test_the_player_limit_is_a_slider_with_a_fallback():
    # User 2026-12-09: a slider for "Max. players"; a choice when the game's
    # slider cannot be made.
    win = (SCRIPTS / "mpwindow.lua").read_text(encoding="utf-8")
    assert '{ key = "max", label = "mp_max", d = "mp_d_max", slider = true }' in win
    assert 'BP_FocusableSlider.BP_FocusableSlider_C' in win
    assert 'kind = "slider"' in win and "elseif row.toggle then" in win


def test_the_window_closes_before_every_world_change():
    # A load of the current slot from the window crashed the game: the open
    # window's timer reached into the world being torn down (2026-12-09).
    for name in ("lobby.lua", "hostlost.lua", "resync.lua"):
        src = (SCRIPTS / name).read_text(encoding="utf-8")
        assert src.count(":GotoInitialState()") == src.count('require("mpwindow").beforeTravel()'), name


def test_before_travel_closes_an_open_window(game):
    w = _window(game)
    game.run('W_closed = nil')
    assert w.beforeTravel() is None  # nothing open: nothing happens


def test_the_report_is_the_box_text_alone():
    # The game types into the box itself, as in its own Feedback dialog:
    # coopnet's key reader is gone (user 2026-12-09, after "nn" for n).
    root = SCRIPTS.parent.parent.parent
    win = (SCRIPTS / "mpwindow.lua").read_text(encoding="utf-8")
    assert '"typing"' not in win and "function M.key(" not in win
    assert not (root / "coopnet" / "keys.py").exists()
    main = (SCRIPTS / "main.lua").read_text(encoding="utf-8")
    assert 'msg[1] == "key"' not in main


def test_every_save_into_a_slot_asks_once():
    # User 2026-12-09: no question came for the played slot or an empty one.
    win = (SCRIPTS / "mpwindow.lua").read_text(encoding="utf-8")
    for q in ('"mp_save_here_q"', '"mp_save_q"', '"mp_save_new_q"'):
        assert q in win, q
    assert win.count("doSave()") == 1  # only its definition: never called unasked


def test_a_world_is_deleted_after_one_question_never_the_played_one():
    # User 2026-12-09: a new world could only go into an empty slot.
    win = (SCRIPTS / "mpwindow.lua").read_text(encoding="utf-8")
    assert '"mp_delete_q"' in win and "lobby.deleteWorld(d.name)" in win
    assert "if not (d and d.name) or isPlayed(d.name) then return end" in win
    assert "enable(S.btn.delete, d ~= nil and d.name ~= nil and not isPlayed(d.name))" in win


def test_the_friends_page_is_wired():
    win = (SCRIPTS / "mpwindow.lua").read_text(encoding="utf-8")
    main = (SCRIPTS / "main.lua").read_text(encoding="utf-8")
    fr = (SCRIPTS / "friends.lua").read_text(encoding="utf-8")
    assert '{ id = "friends"' in win and 'net.send("steam", "invite", e.id)' in win
    assert '"mp_unfriend_q"' in win
    assert "friends.setActive(mpwindow.friendsOpen())" in main
    assert 'what == "invited"' in fr
    # Refresh on both screens (user 2026-12-11).
    assert win.count('action = "frefresh"') == 2 and "friendsMod().refresh()" in win
    # Without a Decline button, Remove declines a request on both screens.
    assert 'if d and d.kind == "req" then' in win


def test_coopnet_answers_an_invite_as_friends_lua_reads_it():
    root = SCRIPTS.parent.parent.parent
    py = (root / "coopnet" / "coopnet.py").read_text(encoding="utf-8")
    assert 'return [f"steam|0|invited|{args[1]}|{1 if ok else 0}"]' in py


def test_title_menu_opens_the_window_in_title_mode():
    # The title screen's "Multiplayer" opens the window (user 2026-12-09); the
    # old pages of buttons are gone, the join and mod question stay on the menu.
    menu = (SCRIPTS / "menu.lua").read_text(encoding="utf-8")
    assert 'mpwindow.open(menu, nil, "title")' in menu
    for gone in ('page == "host"', 'page == "friendlist"', 'page == "report"', 'page == "archive"', 'page == "joinip"', 'page == "playername"'):
        assert gone not in menu, gone
    assert 'page == "modsync"' in menu and "lobby.isConnecting()" in menu
    # Closed by the player: back to the main page; closed to join or host: the
    # page stays, so a join that ends opens the window again.
    assert 'why == "close" or why == "esc"' in menu
    assert "if windowFailed or lobby.isConnecting() then return end" in menu
    # Not while a role is left over from the world just left (user 2026-12-14).
    assert "if lobby.role() then" in menu


def test_title_window_pages_and_their_buttons():
    NL = chr(10)
    win = (SCRIPTS / "mpwindow.lua").read_text(encoding="utf-8")
    tw = (SCRIPTS / "titlewin.lua").read_text(encoding="utf-8")
    assert "tw.JOIN, tw.HOST" in win
    pages = win.split("function M.titlePages()", 1)[1].split(NL + "end", 1)[0]
    for page in ('id = "friends"', 'id = "settings"', 'id = "help"'):
        assert page in pages, page
    # No player name and no log language in the window (user 2026-12-09).
    assert "playername" not in win and "loglang" not in win and "loglang" not in tw
    # Join: "Join by IP" goes while a Steam host is selected.
    assert 'K.showButton(S.btn.joinip, not (d and d.kind == "friend"))' in tw
    # The description: world, players, Steam or LAN, ping when known.
    for key in ("mp_j_players", "mp_j_via_lan", "mp_j_via_steam", "mp_j_ping"):
        assert key in tw, key
    # Every travel from the window closes it first (beforeTravel's reason).
    for call in ("lobby.join(d.id)", 'lobby.join("lan:" .. d.addr)', "lobby.host(d.name, action)", "lobby.newWorld(", "lobby.joinIp(text)"):
        before = NL.join(tw.split(call, 1)[0].rsplit(NL, 3)[1:])
        assert 'K.close("start")' in before or 'K.close("host")' in before, call
    assert 'M.close("start")' + NL + "        lobby.join(e.id)" in win
    # A line to type: text box with OK in place of the page's buttons.
    assert '"textok"' in win and "askText(S" in win


def test_title_menu_shows_no_fallback_row_around_the_window():
    # The "mp" page's rows (Back) only when the window cannot be built; a host
    # start keeps the menu hidden; back from a world is the main page
    # (user 2026-12-09: "Back" showed for a moment around the window).
    menu = (SCRIPTS / "menu.lua").read_text(encoding="utf-8")
    win = (SCRIPTS / "mpwindow.lua").read_text(encoding="utf-8")
    assert "if not windowFailed then return e end" in menu
    assert 'require("mpwindow").onTitleClose = function(why)' in menu
    assert 'why ~= "host"' in win and "M.onTitleClose" in win
    stale = menu.split("if os.clock() - menuSeenAt > MENU_STALE then")[-1].split("menuSeenAt = os.clock()", 1)[0]
    assert 'page = "main"' in stale


def test_a_host_of_another_version_can_be_joined(game):
    """A guest on 0.3.35 could not join a host on 0.3.36: Join was off for a
    host of another protocol version, so the host's own copy, offered with
    the refusal (hostupdate.lua), could never be asked for (user 2026-12-20).
    Room and a known LAN host still count."""
    game.require("titlewin")
    can = lambda row: game.eval('require("titlewin").canJoin(%s)' % row)
    assert can('{ kind = "friend", version = "0.0.1-other" }') is True
    assert can('{ kind = "friend", version = "" }') is True
    assert can('{ kind = "lan", version = "0.0.1-other" }') is True
    assert can('{ kind = "friend", version = "0.0.1-other", full = true }') is False
    assert can('{ kind = "lan", version = "0.0.1-other", unknown = true }') is False
    assert can('{ kind = "lan", version = "?" }') is False


def test_no_button_of_the_window_asks_for_the_same_version():
    win = (SCRIPTS / "mpwindow.lua").read_text(encoding="utf-8")
    tw = (SCRIPTS / "titlewin.lua").read_text(encoding="utf-8")
    join = win.split("local function joinableFriend(S)", 1)[1].split("\nend", 1)[0]
    invite = win.split("local function invitable(S)", 1)[1].split("\nend", 1)[0]
    action = tw.split("local function joinAction(S, lobby)", 1)[1].split("\nend", 1)[0]
    for body in (join, invite, action):
        assert "VersionOk" not in body and "sameVersion" not in body
    assert 'return "join", M.canJoin(d)' in action
    # The row and its help say which release the host runs and what joining does.
    assert 'T("mp_j_release", r.release, lobby.release())' in tw
