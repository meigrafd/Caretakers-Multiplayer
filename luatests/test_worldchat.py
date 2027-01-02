"""worldchat.lua and the World tab of chat.lua: text chat with everyone who
plays with this mod and has joined (user 2026-12-31). coopnet's side is played
by the test (steam|0|world lines); what the game does with the pointer and the
input shows only in the game."""
import re

import pytest

import test_chat as crew
from conftest import SCRIPTS

SETUP = crew.SETUP + r'''
local widget1 = widget
function widget(path)
    local w = widget1(path)
    function w:IsHovered() return hover == self end
    return w
end
world = require("worldchat")
world.init(fakeNet, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end)
screens, deathUp = {}, false
package.loaded.pausemenu = { screens = function() return screens end }
package.loaded.death = { screenOpen = function() return deathUp end }
Key.TAB = 9
package.loaded.chat = nil
chat = require("chat")
fakeLobby = { role = function() return role end, playerName = "Me on Steam" }
keys = {}
chat.init(fakeNet, fakeLobby, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end,
    function() return pc end, function() return clock end, function(slot) return people[slot] end)
chat.reset()
chat.here()
os.clock = function() return clock end
function line(...) return world.handle({ "steam", "0", "world", ... }) end
function joined(n) world.set(true) line("state", "on", tostring(n or 3)) sent = {} end
function wmsg(id, name, text) return line("msg", tostring(id), name, text) end
function tab() keys[9]() end
function click(w) hover = w chat.mouse({ "mouse", "0", "1" }) hover = nil end
-- Every row on the screen, world ones that take the mouse too (vis 4).
function rows()
    local out = {}
    if not hudWidget or hudWidget.removed then return "" end
    for _, w in ipairs(made) do
        if w.path == "/Script/UMG.HorizontalBox" and (w.vis == 3 or w.vis == 4) then out[#out + 1] = w.kids[1].text .. w.kids[2].text end
    end
    return table.concat(out, "; ")
end
function row(s)
    for _, w in ipairs(made) do
        if w.path == "/Script/UMG.HorizontalBox" and (w.vis == 3 or w.vis == 4) and (w.kids[1].text .. w.kids[2].text):find(s, 1, true) then return w end
    end
end
-- The clickable box a label stands on: the two are made one after the other.
function chipOf(text)
    for i, w in ipairs(made) do
        if w.text == text and w.vis == 3 and made[i - 1].path == "/Script/UMG.Border" then return made[i - 1] end
    end
end
function label(text) for _, w in ipairs(made) do if w.text and w.text:find(text, 1, true) and w.vis == 3 then return true end end return false end
'''


@pytest.fixture
def chat(game):
    game.run(SETUP)
    yield game
    game.run("chat.reset() package.loaded.chat, package.loaded.mpwindow, package.loaded.pausemenu, package.loaded.death = nil, nil, nil, nil")


# The crew's tests again, with the world chat there as in the mod (the fixture
# above takes test_chat.py's place). One is another here: alone, Enter opens World.
for _name, _test in vars(crew).items():
    if _name.startswith("test_") and _name != "test_it_opens_only_while_playing":
        globals()[_name + "_beside_the_world_chat"] = _test


# --- joining, leaving, the line to coopnet

def test_off_until_the_player_asks_and_nothing_is_sent(chat):
    chat.run("for i = 1, 5 do world.tick() clock = clock + 40 end")
    assert chat.eval("#sent") == 0 and chat.eval("world.state()") == "off"


def test_the_join_is_said_again_every_30_s_and_at_once_to_a_new_coopnet(chat):
    chat.run("world.set(true) world.tick() a = #sent clock = clock + 29 world.tick() b = #sent clock = clock + 2 world.tick() c = #sent")
    assert (chat.eval("a"), chat.eval("b"), chat.eval("c")) == (2, 2, 3) and chat.eval("sent[1]") == chat.eval("sent[3]") == "steam|world|join"
    assert chat.eval('world.handle({ "steam", "0", "me", "123" })') is False     # the others read it too
    chat.run("world.tick()")
    assert chat.eval("#sent") == 4


def test_the_choice_and_the_muted_are_kept(chat):
    chat.run('joined() world.setMuted("76561198000000001", "Bob", true)')
    assert chat.state()["worldChat"] == {"on": True, "filter": "normal", "muted": {"76561198000000001": "Bob"}}
    chat.run("sent = {} world.init(fakeNet, function() end) world.tick()")
    assert chat.eval("sent[1]") == "steam|world|join" and chat.eval('world.isMuted("76561198000000001")')
    chat.run("world.set(false)")
    assert chat.state()["worldChat"]["on"] is False and chat.eval("sent[#sent]") == "steam|world|leave"


def test_a_coopnet_that_falls_silent_is_no_longer_on(chat):
    chat.run("joined() clock = clock + 80 world.tick()")
    assert chat.eval("world.state()") == "joining"


def test_a_lost_leave_is_said_again(chat):
    chat.run('joined() world.set(false) sent = {} line("state", "on", "3")')
    assert chat.eval("sent[1]") == "steam|world|leave" and chat.eval("world.state()") == "off"


def test_another_players_world_line_is_nothing(chat):
    chat.run('joined() r = world.handle({ "steam", "5", "world", "msg", "76561198000000001", "Bob", "hi", from = 3 }) pass()')
    assert chat.eval("r") is False and chat.eval("rows()") == ""


def test_net_drops_a_world_line_another_game_sends(game):
    net = game.require("net")
    net.init("main")
    game.write_in("3>steam|7|world|msg|76561198000000001|Bob|hi\nsteam|0|world|state|on|2\n")
    got = net.receive()
    assert got[1][3] == "world" and got[1][4] == "state" and got[2] is None


# --- the World tab

def test_the_tab_asks_first_and_the_button_joins(chat):
    chat.run("enter() tab()")
    assert chat.eval("box.vis") == 1 and chat.eval('label("they see your Steam name")') and chat.eval("#sent") == 0
    chat.run('click(chipOf("Join world chat"))')
    assert chat.eval("sent[1]") == "steam|world|join" and chat.eval('label("Joining the world chat")')
    chat.run('line("state", "failed", "0") pass()')
    assert chat.eval('label("could not be reached")')
    chat.run('line("state", "nosteam", "0") pass()')
    assert chat.eval('label("needs Steam")')
    chat.run('box.EditableTextBox.focus = false line("state", "on", "7") pass()')
    assert chat.eval("box.vis") == 0 and chat.eval("box.EditableTextBox.focus") and chat.eval('label("In the room: 7")')


def test_a_join_can_be_called_off(chat):
    chat.run('enter() tab() click(chipOf("Join world chat")) pass(0.6) click(chipOf("Cancel"))')
    assert chat.eval("world.get()") is False and chat.eval("sent[#sent]") == "steam|world|leave"


def test_a_double_click_on_join_joins(chat):
    chat.run('enter() tab() hover = chipOf("Join world chat") for i = 1, 3 do chat.mouse({ "mouse", "0", "1" }) pass(0.2) end')
    assert chat.eval("world.get()") is True and chat.eval('table.concat(sent, "; ")') == "steam|world|join; steam|world|muted"


def test_enter_on_the_question_joins_nothing(chat):
    chat.run("enter() tab() enter()")
    assert not chat.eval("chat.isOpen()") and chat.eval("#sent") == 0


def test_tabs_by_click_and_the_choice_stays(chat):
    chat.run('joined() enter() click(chipOf("World")) typed = "hello all" enter() pass()')
    assert chat.eval("sent[1]") == "steam|world|say|1|hello all" and chat.eval("#sent") == 1
    assert "[World] Me on Steam:  hello all" in chat.eval("rows()")
    chat.run('enter() typed = "again" enter()')
    assert chat.eval("sent[2]") == "steam|world|say|2|again"
    chat.run('enter() click(chipOf("Crew")) typed = "us" enter()')
    assert chat.eval("sent[3]") == "chat|us"


def test_a_click_anywhere_keeps_the_keyboard(chat):
    chat.run("enter() box.EditableTextBox.focus = false click(nil)")
    assert chat.eval("box.EditableTextBox.focus") and chat.eval("chat.isOpen()")


def test_a_mouse_line_of_another_player_or_a_release_does_nothing(chat):
    chat.run('enter() hover = chipOf("World") chat.mouse({ "mouse", "1", "1", from = 3 }) chat.mouse({ "mouse", "0", "0" }) hover = nil')
    assert chat.eval("box.vis") == 0


def test_the_tabs_stand_over_the_box_and_the_messages_over_them(chat):
    chat.run('enter() list = nil for _, w in ipairs(made) do if w.path == "/Script/UMG.SizeBox" then list = w end end c = chipOf("Crew")')
    assert chat.eval("c.pos.Y + c.size.Y <= box.pos.Y and list.pos.Y <= c.pos.Y")
    chat.run("esc() pass()")
    assert chat.eval("list.pos.Y") == chat.eval("box.pos.Y")


# --- playing alone

def test_alone_enter_opens_world_and_there_is_no_crew(chat):
    chat.run("role = nil fakeNet.me = nil joined() enter()")
    assert chat.eval("chat.isOpen()") and chat.eval('chipOf("Crew")') is None and chat.eval("box.vis") == 0
    chat.run('tab() typed = "anyone?" enter() pass()')
    assert chat.eval("sent[1]") == "steam|world|say|1|anyone?" and "anyone?" in chat.eval("rows()")
    chat.run('role = "guest" fakeNet.me = 2 enter()')            # World alone was no choice
    assert chat.eval('chipOf("Crew")') is not None
    chat.run('typed = "crew" enter()')
    assert chat.eval("sent[2]") == "chat|crew"


def test_a_session_that_begins_with_the_line_open_has_its_crew_tab(chat):
    chat.run('role = nil fakeNet.me = nil joined() enter() role = "guest" pass() a = chipOf("Crew") fakeNet.me = 2 pass() click(chipOf("Crew")) typed = "us" enter()')
    assert chat.eval("a") is None and chat.eval("sent[1]") == "chat|us"


def test_alone_messages_are_shown_and_go(chat):
    chat.run('role = nil joined() wmsg(76561198000000001, "Bob", "hi") pass()')
    assert chat.eval("rows()") == "[World] Bob:  hi"
    chat.run("pass(13) pass()")
    assert chat.eval("rows()") == "" and chat.eval("#later") == 0


def test_alone_the_world_comes_and_goes(chat):
    chat.run("role = nil chat.alone(false) enter()")
    assert not chat.eval("chat.isOpen()")
    chat.run("chat.alone(true) enter()")
    assert chat.eval("chat.isOpen()")
    chat.run("chat.alone(false)")
    assert not chat.eval("chat.isOpen()") and chat.eval("mode()") == "game"


@pytest.mark.parametrize("why", ["pc.bShowMouseCursor = true", "windowOpen = true", "fakeNet.me = nil", "pc.Pawn = nil"])
def test_it_opens_only_while_playing(chat, why):
    chat.run(why + " enter()")
    assert not chat.eval("chat.isOpen()") and chat.eval("#modes") == 0


# --- the pointer

@pytest.mark.parametrize("menu", ["screens = { [5] = true }", "deathUp = true", "windowOpen = true"])
def test_a_menu_that_came_over_the_line_keeps_pointer_and_input(chat, menu):
    chat.run("enter() pass(1) " + menu + " pass(1)")
    assert not chat.eval("chat.isOpen()") and chat.eval("mode()") == "ui" and chat.eval("pc.bShowMouseCursor") is True


@pytest.mark.parametrize("cls", ["BP_VoyageInGameMenu_C", "VoyageBaseDialogWidget"])
def test_the_real_look_for_menus_sees_one_just_opened(chat, cls):
    """pausemenu.lua's own screens(); the menu came right after the last search."""
    chat.run("""package.loaded.pausemenu = nil package.preload.UEHelpers = function() return {} end up = false
        local m = { IsValid = function() return true end, IsVisible = function() return up end, IsInViewport = function() return false end,
            GetParent = function() return { IsValid = function() return true end } end, GetAddress = function() return 4242 end,
            GetFullName = function() return "X /Game/M.M" end }
        FindObjects = function(_, c) return c == '%s' and { m } or {} end
        package.loaded.pausemenu = require("pausemenu")
        a = next(package.loaded.pausemenu.screens()) enter() pass(1) pass(0.05) up = true b = package.loaded.pausemenu.screens()[4242] esc()""" % cls)
    assert chat.eval("a") is None and chat.eval("b") is True
    assert not chat.eval("chat.isOpen()") and chat.eval("pc.bShowMouseCursor") is True and chat.eval("mode()") == "ui"


def test_a_menu_that_was_there_before_is_none_that_came(chat):
    """The pause menu counts as open for a moment after it closed."""
    chat.run("screens = { [5] = true } enter() pass(1)")
    assert chat.eval("chat.isOpen()")
    chat.run("screens = {} pass(1) screens = { [5] = true } pass(1)")
    assert not chat.eval("chat.isOpen()")


@pytest.mark.parametrize("out", ["esc()", 'typed = "x" enter()', "enter()", "pawnId = 9 pass()", "role = nil pass()", "inViewport = false pass()",
                                 "chat.beforeTravel()", "chat.worldLeft()", "chat.reset()", "keep = pc.Pawn pc.Pawn = nil pass()"])
def test_every_way_out_takes_the_pointer_away(chat, out):
    chat.run("enter() pass(1) a = pc.bShowMouseCursor " + out)
    assert chat.eval("a") is True and chat.eval("pc.bShowMouseCursor") is False and chat.eval("mode()") == "game"


def test_an_error_takes_the_pointer_away(chat):
    chat.run('enter() pass(1) for _, w in ipairs(made) do w.SetText = function() error("no") end end from(3, "hi") pass()')
    assert not chat.eval("chat.isOpen()") and chat.eval("pc.bShowMouseCursor") is False and chat.eval("mode()") == "game"


def test_a_pointer_taken_away_later_ends_the_line(chat):
    chat.run("enter() pass(1) pass(1) pc.bShowMouseCursor = false pass()")
    assert not chat.eval("chat.isOpen()") and chat.eval("mode()") == "game"


def test_a_game_that_takes_the_pointer_at_once_leaves_the_line_open(chat):
    chat.run("enter() pass(0.3) pc.bShowMouseCursor = false pass() pass(1)")
    assert chat.eval("chat.isOpen()")
    chat.run('typed = "still" enter()')
    assert chat.eval("sent[1]") == "chat|still" and chat.eval("mode()") == "game"


def test_the_next_worlds_pointer_is_not_ours(chat):
    chat.run("""enter() pass(1) old = pc pc = nil pass()
        old.IsValid = function() return false end
        pc = { Pawn = pawn, bShowMouseCursor = true, IsValid = function() return true end } pass()""")
    assert chat.eval("pc.bShowMouseCursor") is True and chat.eval("mode()") == "ui"


# --- messages

def test_a_world_message_carries_its_tag_and_no_players_colour(chat):
    chat.run('joined() wmsg(76561198000000001, "Bob%7Cx", "50%25 a%7Cb") from(3, "crew") pass()')
    assert chat.eval("rows()") == "[World] Bob|x:  50% a|b; Eve:  crew"
    chat.run("w = row('Bob').kids[1].ink c = row('Eve').kids[1].ink marks = require('marks') colors = require('colors')")
    assert chat.eval("c.R == marks.linear(colors.LIST[2]).R")
    for i in range(1, 9):
        assert chat.eval(f"marks.linear(colors.LIST[{i}]).R ~= w.R or marks.linear(colors.LIST[{i}]).G ~= w.G")
    assert not chat.eval("w.R == 1 and w.G == 1 and w.B == 1")      # nor the white of the text


def test_the_box_says_who_will_read_it(chat):
    chat.run('T = require("text") joined() function hint() for _, w in ipairs(made) do if w.text == T("chat_hint") or w.text == T("wc_hint") then return w.text end end end enter() a = hint() tab() b = hint() tab() c = hint()')
    assert chat.eval("a == T('chat_hint') and b == T('wc_hint') and c == a and a ~= b")


def test_a_flood_from_the_world_leaves_the_crew_its_time(chat):
    chat.run('joined() from(3, "a") from(3, "b") for i = 1, 40 do wmsg(76561198000000000 + i, "W", "w" .. i) end pass()')
    out = chat.eval("rows()").split("; ")
    assert len(out) == 8 and out[:2] == ["Eve:  a", "Eve:  b"] and out[-1].endswith("w40")
    chat.run("pass(11)")
    assert "Eve:  a" in chat.eval("rows()")


def test_the_crew_tab_still_shows_the_crews_last_eight(chat):
    chat.run('joined() for i = 1, 8 do from(3, "c" .. i) end pass() pass(13) for i = 1, 20 do wmsg(76561198000000001, "W", "w" .. i) end enter()')
    assert chat.eval("rows()").count("Eve:  c") == 8 and "W:" not in chat.eval("rows()")
    chat.run("tab()")
    assert chat.eval("rows()").count("[World] W:") == 8


def test_limits_on_what_comes(chat):
    chat.run('joined() n = 0 world.onMessage = function() n = n + 1 end for i = 1, 50 do wmsg(76561198000000001, "A", "x") end a = n '
             'for i = 1, 100 do wmsg(76561198000000100 + i, "B", "x") end b = n clock = clock + 11 wmsg(76561198000000001, "A", "x") c = n')
    assert (chat.eval("a"), chat.eval("b"), chat.eval("c")) == (20, 40, 41)


@pytest.mark.parametrize("bad", ['line("msg")', 'line("msg", "abc", "N", "t")', 'line("msg", "76561198000000001", "N")', 'line("msg", "76561198000000001", "N", "\\xff")',
                                 'line("state", "odd", "1")', 'line("sent")', 'line("sent", "99", "0")', 'line()'])
def test_broken_lines_are_nothing(chat, bad):
    assert chat.eval("(function() joined() return " + bad + " end)()") is True
    chat.run("pass()")
    assert chat.eval("rows()") == "" and chat.eval("world.state()") == "on"


# --- muting

def test_a_click_on_a_name_mutes_and_the_note_undoes_it(chat):
    chat.run('joined() wmsg(76561198000000001, "Bob", "spam") wmsg(76561198000000002, "Ann", "hi") enter() click(row("Bob").kids[1])')
    assert "spam" not in chat.eval("rows()") and "Ann:  hi" in chat.eval("rows()") and "[World] Bob is muted. Click here to undo." in chat.eval("rows()")
    assert chat.state()["worldChat"]["muted"] == {"76561198000000001": "Bob"}
    chat.run('wmsg(76561198000000001, "Bob", "more") pass()')
    assert "more" not in chat.eval("rows()")
    chat.run('pass(0.6) click(row("is muted").kids[2])')
    out = chat.eval("rows()")
    assert "Bob:  spam" in out and "is muted" not in out and "Bob is no longer muted." in out and chat.state()["worldChat"]["muted"] in ({}, [])
    assert chat.eval("chat.isOpen()")


def test_a_double_click_on_a_name_mutes_only_that_one(chat):
    chat.run("""joined() for i, n in ipairs({ "Ann", "Bob", "Cid" }) do wmsg(76561198000000000 + i, n, "hi") end enter() tab()
        hover = row("Bob").kids[1] chat.mouse({ "mouse", "0", "1" }) pass(0.2) chat.mouse({ "mouse", "0", "1" })""")
    assert chat.state()["worldChat"]["muted"] == {"76561198000000002": "Bob"}


def test_unmute_everyone_takes_the_notes_away(chat):
    chat.run('joined() wmsg(76561198000000001, "Bob", "hi") enter() click(row("Bob").kids[1]) a = rows() world.unmuteAll() pass(1)')
    assert "is muted" in chat.eval("a") and chat.eval("rows()") == "[World] Bob:  hi"


def test_coopnet_is_told_who_is_muted(chat):
    chat.run('joined() world.setMuted("22", "B", true) world.setMuted("11", "A", true)')
    assert chat.eval("sent[1]") == "steam|world|mute|22" and chat.eval("sent[2]") == "steam|world|mute|11,22"
    chat.run('sent = {} clock = clock + 31 world.tick()')          # it may have started anew
    assert chat.eval('table.concat(sent, "; ")') == "steam|world|join; steam|world|mute|11,22"
    chat.run("sent = {} world.unmuteAll()")
    assert chat.eval('table.concat(sent, "; ")') == "steam|world|mute|"
    chat.run('world.set(false) sent = {} world.setMuted("11", "A", true)')
    assert chat.eval("#sent") == 0


def test_names_take_the_mouse_only_with_the_line_open_and_crew_never(chat):
    chat.run('joined() wmsg(76561198000000001, "Bob", "hi") from(3, "yo") pass() a = row("Bob").vis enter() b, c = row("Bob").vis, row("Eve").vis '
             'click(row("Eve").kids[1]) esc() pass() d = row("Bob").vis')
    assert [chat.eval(x) for x in "abcd"] == [3, 4, 3, 3] and chat.eval("world.mutedCount()") == 0


# --- own messages

def test_an_own_message_that_failed_comes_back_to_the_player(chat):
    chat.run('joined() enter() tab() typed = "a|b" enter() line("sent", "1", "0") pass()')
    assert chat.eval("sent[1]") == "steam|world|say|1|a%7Cb"
    assert chat.eval("rows()") == "[World] Not sent: a|b"


def test_one_nobody_answers_for_is_said_too_and_a_good_one_is_not(chat):
    chat.run('joined() enter() tab() typed = "one" enter() enter() typed = "two" enter() line("sent", "1", "1") clock = clock + 16 world.tick() pass()')
    assert "maybe not sent: two" in chat.eval("rows()") and "not sent: one" not in chat.eval("rows()")


def test_a_text_typed_when_the_room_goes_is_kept(chat):
    chat.run('joined() enter() tab() typed = "long text" line("state", "joining", "0") enter()')
    assert chat.eval("chat.isOpen()") and chat.eval("typed") == "long text" and chat.eval("#sent") == 0
    chat.run('line("state", "on", "2") pass() enter()')
    assert chat.eval("sent[1]") == "steam|world|say|1|long text"


def test_the_line_waits_for_coopnets_word(chat):
    chat.run('joined() enter() tab() typed = "one" enter() a = chat.isOpen() clock = clock + 0.3 keys[13]() pass() b = #sent line("sent", "1", "1")')
    assert chat.eval("a") is True and chat.eval("b") == 1 and not chat.eval("chat.isOpen()")
    assert chat.eval("mode()") == "game" and chat.eval("rows()") == "[World] Me on Steam:  one"


def test_the_line_does_not_wait_for_ever(chat):
    chat.run('joined() enter() tab() typed = "one" enter() pass(0.5) a = chat.isOpen() pass(0.6)')
    assert chat.eval("a") is True and not chat.eval("chat.isOpen()")
    # Coopnet's word comes after all: with the text, which is no longer in the line.
    chat.run('line("sent", "1", "0", "link") pass()')
    assert chat.eval("rows()") == "[World] Not sent: one"


@pytest.mark.parametrize("why, says", [("link", "links are not allowed"), ("repeat", "you have just said that"), ("rate", "a lot at once")])
def test_what_others_would_not_see_stays_in_the_line_and_one_note_says_why(chat, why, says):
    chat.run('joined() enter() tab() typed = "my text" enter() line("sent", "1", "0", "%s") pass(2)' % why)
    assert chat.eval("chat.isOpen()") and chat.eval("typed") == "my text"
    assert says in chat.eval("rows()") and "Me on Steam" not in chat.eval("rows()")
    chat.run('enter() line("sent", "2", "0", "%s") pass()' % why)
    assert chat.eval("rows()").count(says) == 1
    chat.run('typed = "better" enter() line("sent", "3", "1") pass()')
    assert chat.eval("rows()") == "[World] Me on Steam:  better" and not chat.eval("chat.isOpen()")


def test_the_crews_own_limit_is_not_the_worlds(chat):
    """How fast one may write to the world coopnet says; the crew's is as before."""
    chat.run('joined() enter() tab() for i = 1, 9 do typed = "w" .. i enter() line("sent", tostring(i), "1") enter() end '
             'click(chipOf("Crew")) esc() n = #sent chat.CFG.BURST_SECONDS = 100 for i = 1, 7 do enter() typed = "m" .. i enter() end')
    assert chat.eval("n") == 9 and chat.eval("#sent") == 15 and chat.eval("chat.isOpen()") and chat.eval("typed") == "m7"


# --- what coopnet takes for spam (its rules: coopnet/test_guard.py)

def test_a_likely_scam_is_folded_until_a_click(chat):
    chat.run('joined() line("msg", "76561198000000001", "Bob", "free skins", "folded") line("msg", "76561198000000002", "Ann", "hi") pass() a = rows() '
             'v = row("Possible").kids[2].vis enter() click(row("Possible").kids[2]) pass()')
    assert chat.eval("a") == "[World] Bob:  Possible scam, click to show; [World] Ann:  hi"
    assert chat.eval("rows()") == "[World] Bob:  free skins; [World] Ann:  hi"
    assert chat.eval("v") == 0 and chat.eval('row("free skins").kids[2].vis') == 3 and chat.eval("world.mutedCount()") == 0


def test_a_click_on_the_name_of_a_folded_line_mutes(chat):
    chat.run('joined() line("msg", "76561198000000001", "Bob", "free skins", "folded") enter() click(row("Possible").kids[1])')
    assert "Bob is muted" in chat.eval("rows()") and "free skins" not in chat.eval("rows()")


def test_a_double_click_unfolds_only_one(chat):
    chat.run("""joined() for i = 1, 2 do line("msg", "7656119800000000" .. i, "Bob", "free skins " .. i, "folded") end enter() tab()
        hover = row("Possible").kids[2] chat.mouse({ "mouse", "0", "1" }) hover = row("Possible").kids[2] pass(0.2) chat.mouse({ "mouse", "0", "1" })""")
    assert chat.eval("rows()").count("Possible scam") == 1


def test_a_mute_for_spam_is_said_and_undone_by_a_click(chat):
    chat.run('joined() wmsg(76561198000000001, "Bob", "hi") line("muted", "76561198000000001", "Bob", "600", "1") pass() a, n = rows(), world.mutedCount() '
             'enter() click(row("for a while").kids[2])')
    assert chat.eval("a") == "[World] Bob:  hi; [World] Bob was muted for a while: spam. Click here to undo."
    assert chat.eval("n") == 1 and chat.eval("world.mutedCount()") == 0
    assert chat.eval("sent[1]") == "steam|world|forgive|76561198000000001" and chat.eval("#sent") == 1
    assert chat.eval("rows()") == "[World] Bob:  hi; [World] Bob is no longer muted."
    assert chat.state()["worldChat"]["muted"] in ({}, [])           # never kept


def test_a_mute_to_the_end_and_one_that_is_not_said(chat):
    chat.run('joined() line("muted", "11", "Bob", "0", "1") line("muted", "12", "Cid", "600", "0") pass() n = world.mutedCount() clock = clock + 601')
    assert chat.eval("n") == 2 and chat.eval("world.mutedCount()") == 1
    chat.run("enter() tab()")
    assert chat.eval("rows()") == "[World] Bob was muted until you close the game: spam. Click here to undo."


def test_unmute_everyone_undoes_both_kinds(chat):
    chat.run('joined() world.setMuted("11", "Ann", true) line("muted", "12", "Bob", "0", "1") line("muted", "11", "Ann", "0", "0") sent = {} n = world.unmuteAll() pass()')
    assert chat.eval("n") == 2 and chat.eval("world.mutedCount()") == 0 and chat.eval("rows()") == ""
    assert chat.eval('table.concat(sent, "; ")') == "steam|world|mute|; steam|world|forgive"
    # Also out of the room: coopnet keeps them until the game ends.
    chat.run('line("muted", "12", "Bob", "0", "1") world.set(false) sent = {} world.unmuteAll()')
    assert chat.eval('table.concat(sent, "; ")') == "steam|world|forgive"


def test_after_a_reload_coopnet_is_asked_who_is_muted_for_spam(chat):
    """It goes on hiding them, and without this "Unmute everyone" was greyed out."""
    chat.run('joined() line("muted", "12", "Bob", "0", "1") world.init(fakeNet, function() end) a = world.mutedCount() sent = {} world.tick() '
             'b = table.concat(sent, "; ") line("muted", "12", "?", "0", "0") pass() n = world.mutedCount() clock = clock + 31 sent = {} world.tick() '
             'c = table.concat(sent, "; ") sent = {} world.unmuteAll()')
    assert chat.eval("a") == 0 and chat.eval("b") == "steam|world|join; steam|world|muted" and chat.eval("n") == 1
    assert chat.eval("c") == "steam|world|join"                     # once is enough
    assert chat.eval('table.concat(sent, "; ")') == "steam|world|forgive" and "?" not in chat.eval("rows()")


@pytest.mark.parametrize("bad", ['line("muted")', 'line("muted", "x", "Bob", "600", "1")', 'line("muted", "11", "Bob", "soon", "1")', 'line("muted", "11", "Bob", "-1", "1")'])
def test_broken_mutes_are_nothing(chat, bad):
    chat.run("joined() " + bad + " pass()")
    assert chat.eval("rows()") == "" and chat.eval("world.mutedCount()") == 0


def test_the_scam_filter_is_kept_and_told(chat):
    chat.run('joined() r = #world.setMany({ scamfilter = "strict" }) a = sent[1] world.init(fakeNet, function() end) sent = {} world.tick()')
    assert chat.eval("r") == 1 and chat.eval("a") == "steam|world|filter|strict" and chat.state()["worldChat"]["filter"] == "strict"
    assert chat.eval('table.concat(sent, "; ")') == "steam|world|join; steam|world|filter|strict; steam|world|muted"
    chat.run('sent = {} world.setMany({ scamfilter = "normal" }) world.setMany({ scamfilter = "odd" })')
    assert chat.eval('table.concat(sent, "; ")') == "steam|world|filter|normal" and chat.eval('world.get("scamfilter")') == "normal"


def test_the_crew_chat_is_never_filtered(chat):
    """People the player chose: no folding, no mutes, and coopnet's guard sees none of it."""
    chat.run('joined() from(3, "free skins at example.com, add me now") pass() enter() typed = "see example.com" enter() pass()')
    assert chat.eval("rows()").startswith("Eve:  free skins at example.com, add me now; ") and chat.eval("rows()").endswith("see example.com")
    assert chat.eval("sent[#sent]") == "chat|see example.com"
    users = [p.name for p in (SCRIPTS.parents[2] / "coopnet").glob("*.py")
             if not p.name.startswith("test_") and re.search(r"^(import|from) guard\b", p.read_text(encoding="utf-8"), re.M)]
    assert users == ["worldchat.py"]


def test_leaving_takes_the_worlds_messages_away(chat):
    chat.run('joined() wmsg(76561198000000001, "Bob", "hi") from(3, "yo") world.set(false) pass()')
    assert chat.eval("rows()") == "Eve:  yo"


def test_nothing_of_it_is_logged(chat):
    chat.run('joined() wmsg(76561198000000001, "Bobby", "hush-hush") enter() click(row("Bobby").kids[1]) tab() typed = "own-secret" enter() '
             'line("sent", "1", "0", "link") line("muted", "76561198000000002", "Bobby2", "0", "1") line("msg", "76561198000000003", "Bobby3", "hush", "folded") pass() world.unmuteAll()')
    text = chat.eval('table.concat(logs, " ") .. chat.describe()')
    assert not re.search("hush|Bobby|7656|own-secret", text)


# --- wiring, texts, settings

def test_main_hands_it_over_before_it_asks_for_a_role():
    main = (SCRIPTS / "main.lua").read_text(encoding="utf-8")
    body = main.split("local function handle(msg, inWorld)", 1)[1]
    assert body.index('require("worldchat").handle(msg)') < body.index("if not role then return end")
    assert 'pcall(require("chat").mouse, msg)' in body
    tick = main.split("local function tick()", 1)[1]
    assert tick.index('require("worldchat").tick') < tick.index("if not role then")
    alone = tick.split("if not role then", 1)[1].split("return", 1)[0]
    assert 'timed("chat", require("chat").alone, curLevel ~= "Empty")' in alone      # else nothing opens or is drawn alone
    assert main.index('require("worldchat").init(net, log)') < main.index('require("chat").init(')


def test_every_language_has_every_word():
    src = (SCRIPTS / "text.lua").read_text(encoding="utf-8")
    langs = re.split(r"\n    (?=\w\w = \{\n)", src)[1:]
    assert len(langs) == 13
    keys = set(re.findall(r'"(wc_[a-z_]+)"', (SCRIPTS / "chat.lua").read_text(encoding="utf-8")))
    keys |= {"mp_sec_worldchat", "mp_worldchat", "mp_d_worldchat", "mp_unmute", "mp_unmute_n", "mp_d_unmute", "mp_unmuted",
             "mp_scamfilter", "mp_d_scamfilter", "mp_filter_strict", "mp_filter_normal"}
    assert len(keys) == 30
    english = {k: re.search(r'\b%s = "((?:[^"\\]|\\.)*)"' % k, langs[0]).group(1) for k in keys}
    for lang in langs:
        for k in keys:
            m = re.search(r'\b%s = "((?:[^"\\]|\\.)*)"' % k, lang)
            assert m, (lang[:2], k)
            assert re.findall("%.", m.group(1)) == re.findall("%.", english[k]), (lang[:2], k)


WINDOW = r'''
package.preload.UEHelpers = function() return {} end
FText, FName = function(s) return s end, function(s) return s end
FindAllOf = function() return {} end
StaticFindObject = function() return nil end
local n = 0
local function any(t)
    n = n + 1
    local a = 1000 + n
    return setmetatable(t or {}, { __index = function(_, k)
        if k == "GetAddress" then return function() return a end end
        if k == "IsValid" then return function() return true end end
        return function() end
    end })
end
shownText = {}
ui = { section = function() end, help = function() end, buttons = function(defs)
        for _, d in ipairs(defs) do if d.keep then S.btn[d.keep] = any() end end
    end,
    toggle = function(_, label, on) local w = any({ on = on }) w.IsChecked = function(s) return s.on end
        w.SetIsChecked = function(s, v) s.on = v end return w end,
    choice = function(_, _, _, i) local w = any({ i = i }) w.GetSelectedIndex = function(s) return s.i end
        w.SetSelectedIndexK2 = function(s, v) s.i = v end return w end,
    slider = function() end, entry = function() return any() end,
    button = function(_, label, action) local w = any({ label = label, enabled = true })
        w.SetText = function(s, v) s.label = v end w.SetIsEnabled = function(s, v) s.enabled = v end return w end }
ui.choiceWithPreview = function(...) return ui.choice(...), any() end
store = require("store") store.init("main", function() end)
sent = {}
world = require("worldchat")
world.init({ send = function(...) sent[#sent + 1] = table.concat({ ... }, "|") end }, function() end)
world.setMuted("76561198000000001", "Bob", true)
'''


def _upvalues(game, title):
    """The Settings page's own functions, reached through the page's table."""
    game.run(WINDOW + "title = " + title + r'''
win = require("mpwindow")
hostset = require("hostset")
hostset.get = function(k) return hostset.DEFAULTS[k] end
win.init(function() end, function() end, { role = function() return not title and "guest" or nil end, players = {}, nameOf = function() end })
function up(fn, name)
    for i = 1, 200 do local k, v = debug.getupvalue(fn, i) if not k then return nil end if k == name then return v end end
end
for _, p in ipairs(win.PAGES) do if p.id == "settings" then page = p end end
S = { title = title, set = {}, btn = {}, info = {}, infoText = {}, preview = {}, sliders = {}, ui = ui, det = { HeaderTB = { SetText = function() end },
    DescriptionTB = { SetText = function(_, s) shownText[#shownText + 1] = s end } }, defs = { page }, tab = 1, tabs = {}, tabText = { "Settings" }, tabLines = {} }
page.build(S, ui, {})
act = up(win.mouse, "act")
''')


@pytest.mark.parametrize("title", ["true", "false"])
def test_the_settings_page_has_the_same_switch_for_everyone(game, title):
    _upvalues(game, title)
    assert game.eval("S.set.worldchat.kind") == "toggle" and game.eval("S.set.worldchat.w.on") is False
    game.run("S.set.worldchat.w.on = true")
    assert game.eval("#sent") == 0                                  # only with Apply
    game.run('act(S, "apply")')
    assert game.eval("sent[1]") == "steam|world|join" and game.eval("world.get()") is True
    game.run('act(S, "reset") a = world.get() act(S, "apply")')
    assert game.eval("a") is True and game.eval("world.get()") is False and game.eval("sent[#sent]") == "steam|world|leave"


@pytest.mark.parametrize("title", ["true", "false"])
def test_the_settings_page_has_the_scam_filter_for_everyone(game, title):
    _upvalues(game, title)
    assert game.eval("S.set.scamfilter.kind") == "choice" and game.eval("S.set.scamfilter.texts") == "strict\nnormal\noff"
    assert game.eval("S.set.scamfilter.w.i") == 1
    game.run('S.set.scamfilter.w.i = 2 act(S, "apply")')
    assert game.eval('world.get("scamfilter")') == "off" and game.eval("world.get()") is False and game.eval("#sent") == 0
    game.run('act(S, "reset") act(S, "apply")')
    assert game.eval('world.get("scamfilter")') == "normal"


@pytest.mark.parametrize("title", ["true", "false"])
def test_the_settings_page_unmutes_everyone(game, title):
    _upvalues(game, title)
    assert game.eval("S.btn.unmute.label") == "Unmute everyone (1)"
    game.run('act(S, "unmute") page.refresh(S)')
    assert game.eval("world.mutedCount()") == 0 and game.eval("shownText[#shownText]") == "No longer muted: 1"
    assert game.eval("S.btn.unmute.label") == "Unmute everyone (0)" and game.eval("S.btn.unmute.enabled") is False


@pytest.mark.parametrize("percent", [80, 100, 125, 150])
def test_the_open_chat_has_one_size_on_both_tabs_and_with_any_messages(chat, percent):
    """User 2026-12-31: as large as the Join panel makes it, always."""
    from test_chat import frame
    chat.run('require("chatview").setMany({ chatsize = %d }) enter()' % percent)
    top = frame(chat, "w.pos.Y - w.height")
    wide, edge = frame(chat, "w.width"), chat.eval("boxEdge()")
    assert frame(chat, "w.vis") == 4 and wide == chat.eval("box.size.X") and frame(chat, "w.kids[1].valign") == 3
    chat.run('for i = 1, 8 do from(3, "a" .. i) end pass()')
    assert frame(chat, "w.pos.Y - w.height") == top and chat.eval("boxEdge()") == edge
    chat.run("keys[9]() pass()")
    back = "(function() for _, w in ipairs(made) do if w.path == '/Script/UMG.Border' and w.vis == 3 and w.size and w.size.Y > 100 then return %s end end end)()"
    assert chat.eval(back % "w.size.X") == wide and chat.eval(back % "w.pos.Y + w.size.Y") == edge
    assert frame(chat, "w.pos.Y - w.height") == top
    # Closed: only as high as its messages.
    chat.run('esc() from(3, "b") pass()')
    assert frame(chat, "w.height") is None and frame(chat, "w.vis") == 4
