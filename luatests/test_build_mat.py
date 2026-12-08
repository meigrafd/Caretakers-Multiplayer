"""build.lua, materials for another player's blueprint (audit #54): the giver
took the items out of its inventory and sent givemat with nothing coming
back. An asker that left (or crashed, or whose slot was taken again) before
the line arrived lost them, and so did a receiver that could not take them.
Now the giver keeps each handover until the receiver confirms it (gotmat,
with what it could not take, which goes back), or gives it all back when the
receiver leaves first; not when this game ends the session itself.

The real module; the inventory is a counting fake, the ghost of the asker's
blueprint is put in through debug.getupvalue."""
from conftest import table

SETUP = '''
clock = 100
logs, sent = {}, {}
local function obj(t) t = t or {} function t.IsValid() return true end return t end
items = {}
function itemOf(path)
    if not items[path] then
        items[path] = obj({ path = path })
        items[path].GetFullName = function(self) return "VoyageItem " .. self.path end
    end
    return items[path]
end
unknown = {}
StaticFindObject = function(path)
    if path:find("^/Game/Items/") and not unknown[path] then return itemOf(path) end
    if path == "/Game/L.L:Ghost_1" then return ghost end
    return nil
end
FindObjects = function() return {} end
FName = function(s) return s end
Rot = function(p, y, r) return { Pitch = p, Yaw = y, Roll = r } end
ghost = obj({ K2_GetActorLocation = function() return { X = 0, Y = 0, Z = 0 } end })
-- The inventory: counts by item path; room limits what AddItems takes.
count, room, addFails = {}, nil, false
inv = obj()
function inv:GetNumItems(item) return count[item.path] or 0 end
function inv:RemoveItem(item, n) local has = count[item.path] or 0 local k = math.min(has, n) count[item.path] = has - k return k end
function inv:AddItems(t)
    if addFails then error("AddItems kaputt") end
    for item, n in pairs(t) do
        local k = room and math.min(room, n) or n
        if room then room = room - k end
        count[item.path] = (count[item.path] or 0) + k
    end
end
noInv = false
pawn = obj({ K2_GetActorLocation = function() return { X = 100, Y = 0, Z = 0 } end })
pc = { Pawn = pawn }
function pc:GetInventoryComponent() if noInv then return nil end return inv end
net = { HOST = 1, me = 2 }
function net.send(...) sent[#sent + 1] = table.concat({ "all", ... }, "|") end
function net.sendTo(slot, ...) sent[#sent + 1] = table.concat({ slot, ... }, "|") end
leaves = {}
peersFake = { onLeave = function(fn) leaves[#leaves + 1] = fn end, onPuppet = function() end, each = function() end }
function leave(slot) for _, fn in ipairs(leaves) do fn(slot) end end
props = { isHost = false }
build = require("build")
build.peers = peersFake
build.init(net, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end, function() return clock end, props,
    function() end, function() return pc end)
build.tick()
function upval(fn, name)
    local i = 1
    while true do
        local n, v = debug.getupvalue(fn, i)
        if not n then return nil end
        if n == name then return v end
        if type(v) == "function" then
            local found = upval(v, name)
            if found then return found end
        end
        i = i + 1
    end
end
-- The asker's blueprint is shown here as a ghost.
upval(build.handle, "ghosts")["K1"] = "/Game/L.L:Ghost_1"
PLATE, BOLT = "/Game/Items/Plate.Plate", "/Game/Items/Bolt.Bolt"
function need(from, parts) build.handle({ "needmat", "1", "K1", parts, "", from = from }) end
function lastSent() return sent[#sent] end
'''


def _start(game):
    game.run(SETUP)


def _give(game, frm=4):
    game.run('count[PLATE], count[BOLT] = 5, 3')
    game.run(f'need({frm}, PLATE .. "=4;" .. BOLT .. "=1")')
    line = game.eval('lastSent()')
    f = line.split("|")
    assert f[:3] == [str(frm), "givemat", "K1"]
    assert f[3] == "/Game/Items/Plate.Plate=4;/Game/Items/Bolt.Bolt=1"
    assert game.eval('count[PLATE]') == 1 and game.eval('count[BOLT]') == 2
    return f[4]                                    # the handover's id


def test_the_giver_gives_everything_back_when_the_asker_leaves_first(game):
    _start(game)
    _give(game)
    game.run('leave(4)')
    assert game.eval('count[PLATE]') == 5 and game.eval('count[BOLT]') == 3
    assert any("tillbaka" in l for l in table(game.eval('logs')))


def test_a_confirmed_handover_is_not_given_back(game):
    _start(game)
    hid = _give(game)
    game.run(f'build.handle({{ "gotmat", "1", "K1", "{hid}", "", from = 4 }})')
    game.run('leave(4)')
    assert game.eval('count[PLATE]') == 1 and game.eval('count[BOLT]') == 2


def test_what_the_receiver_could_not_take_comes_back(game):
    _start(game)
    hid = _give(game)
    game.run(f'build.handle({{ "gotmat", "1", "K1", "{hid}", PLATE .. "=3", from = 4 }})')
    assert game.eval('count[PLATE]') == 4 and game.eval('count[BOLT]') == 2
    game.run('leave(4)')
    assert game.eval('count[PLATE]') == 4
    # A rest above what was given is capped at it.
    game.run("clock = clock + 5")
    hid = _give(game)
    game.run(f'build.handle({{ "gotmat", "1", "K1", "{hid}", BOLT .. "=50", from = 4 }})')
    assert game.eval('count[BOLT]') == 3 and game.eval('count[PLATE]') == 1


def test_a_confirmation_from_another_player_is_ignored(game):
    _start(game)
    hid = _give(game)
    game.run(f'build.handle({{ "gotmat", "1", "K1", "{hid}", "", from = 6 }})')
    game.run('leave(6)')
    assert game.eval('count[PLATE]') == 1
    game.run('leave(4)')
    assert game.eval('count[PLATE]') == 5 and game.eval('count[BOLT]') == 3


def test_ending_the_session_itself_gives_nothing_back(game):
    # The others keep what they got: given back here as well, the items
    # would be in two games.
    _start(game)
    _give(game)
    game.run('net.me = nil leave(4)')
    assert game.eval('count[PLATE]') == 1 and game.eval('count[BOLT]') == 2


def test_a_new_world_drops_the_open_handovers(game):
    _start(game)
    _give(game)
    game.run('build.reset() leave(4)')
    assert game.eval('count[PLATE]') == 1


def test_only_the_handovers_of_the_player_who_left_go_back(game):
    _start(game)
    _give(game, 4)
    game.run('count[PLATE], count[BOLT] = 5, 3 clock = clock + 5')
    _give(game, 6)
    game.run('leave(6)')
    assert game.eval('count[PLATE]') == 5 and game.eval('count[BOLT]') == 3


def test_an_unconfirmed_handover_is_forgotten_after_a_while(game):
    # The asker is still there, its gotmat was lost: after a minute the
    # items count as given (no refund when it leaves much later).
    _start(game)
    _give(game)
    game.run('clock = clock + 120 need(4, "") leave(4)')
    assert game.eval('count[PLATE]') == 1


RECV = 'build.handle({ "givemat", "1", "K1", %s, %s, from = 3 })'


def _receive(game, text, hid='"7"'):
    game.run('sent = {}')
    game.run(RECV % (text, hid))
    return table(game.eval('sent'))


def test_the_receiver_confirms_what_it_took(game):
    _start(game)
    assert _receive(game, 'PLATE .. "=4"') == ["3|gotmat|K1|7|"]
    assert game.eval('count[PLATE]') == 4


def test_the_receiver_sends_back_what_did_not_fit(game):
    _start(game)
    game.run('room = 3')
    assert _receive(game, 'PLATE .. "=4;" .. BOLT .. "=2"') == \
        ["3|gotmat|K1|7|/Game/Items/Plate.Plate=1;/Game/Items/Bolt.Bolt=2"]
    assert game.eval("count[PLATE]") == 3 and not game.eval("count[BOLT]")


def test_the_receiver_confirms_on_every_failure(game):
    _start(game)
    game.run('noInv = true')
    assert _receive(game, 'PLATE .. "=4"') == ["3|gotmat|K1|7|/Game/Items/Plate.Plate=4"]
    game.run('noInv = false addFails = true')
    assert _receive(game, 'PLATE .. "=4"') == ["3|gotmat|K1|7|/Game/Items/Plate.Plate=4"]
    # A path not found here goes back as it came.
    game.run('addFails = false unknown["/Game/Items/Odd.Odd"] = true')
    assert _receive(game, '"/Game/Items/Odd.Odd=2;" .. PLATE .. "=1"') == ["3|gotmat|K1|7|/Game/Items/Odd.Odd=2"]


def test_a_givemat_without_a_handover_id_gets_no_answer(game):
    _start(game)
    assert _receive(game, 'PLATE .. "=4"', hid='nil') == []
    assert game.eval('count[PLATE]') == 4
