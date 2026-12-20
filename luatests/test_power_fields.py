"""power.lua with the DLL's field watch (native.fields): a cable made, plugged
or unplugged is read in the same tick, and one nothing was told of keeps its
last read without a game call. Mocks from test_power_kept_real.py; the watch is
a list the test fills."""

from test_power_kept_real import EXTRA
from test_power_gate import SETUP

WATCH = '''
native = require("native")
fieldsOn = true
told = { plugs = {}, rest = {}, flow = {} }
function native.fields(class, names)
    if not fieldsOn then return nil end
    -- levelmade.lua's watch of the level's builders: a list of its own.
    if names == "SpawnedId" then return "builders" end
    return names:find("bDisconnectedA", 1, true) and "plugs" or names:find("CableLength", 1, true) and "rest" or "flow"
end
function native.changed(w, fn)
    local list = told[w] or {}
    told[w] = {}
    for _, c in ipairs(list) do fn(c, false) end
end
asked = 0
for _, c in ipairs({ c1, c2, c3 }) do
    local get = c.GetSocket
    function c:GetSocket(conn) asked = asked + 1 return get(self, conn) end
end
power.reset()
players(1, { 2, 3 })
function lines(key)
    local n = 0
    for _, s in ipairs(sent) do if s[2]:find("cable|" .. key .. "|", 1, true) == 1 then n = n + 1 end end
    return n
end
'''


def _start(game):
    game.run(SETUP)
    game.run(EXTRA)
    game.run('players(1, { 2, 3 })')
    game.run(WATCH)
    game.run('poll() poll() poll()')


def test_an_end_taken_out_is_sent_in_the_same_tick(game):
    _start(game)
    # No time passes: the next pass is a second away.
    game.run('c1.socks.B = nil told.plugs = { c1 } power.pollCables()')
    assert game.eval('lines("i101")') == 1
    assert game.eval('power.CS.dirty[c1.path]') is None


def test_without_a_word_from_the_dll_nothing_is_read(game):
    _start(game)
    game.run('asked = 0 poll()')
    assert game.eval('asked') == 0


def test_every_cable_is_still_read_now_and_then(game):
    _start(game)
    game.run('asked = 0 for _ = 1, power.CS.RR do poll() end')
    assert game.eval('asked') > 0


def test_a_length_that_changed_is_read_by_the_next_pass(game):
    _start(game)
    game.run('c1.Cable.CableLength = c1.Cable.CableLength + 400 told.rest = { c1 } n = lines("i101") power.pollCables()')
    assert game.eval('lines("i101")') == game.eval('n')
    game.run('poll()')
    assert game.eval('lines("i101")') == game.eval('n') + 1


def test_while_a_copy_is_made_the_word_is_kept(game):
    _start(game)
    game.run('c1.socks.B = nil told.plugs = { c1 }')
    game.run('''
    local i = 1
    while true do
        local n, v = debug.getupvalue(power.pollCables, i)
        if n == "pendingCables" then pending = v break end
        i = i + 1
    end
    pending[1] = { key = "i900", t = clock } power.pollCables()
    ''')
    assert game.eval('lines("i101")') == 0
    assert game.eval('power.copying()') is True
    game.run('pending[1] = nil power.pollCables()')
    assert game.eval('lines("i101")') == 1
    assert game.eval('power.copying()') is False


def test_a_dll_without_the_watch_leaves_the_sweep_as_it_was(game):
    game.run(SETUP)
    game.run(EXTRA)
    game.run('players(1, { 2, 3 })')
    game.run(WATCH.replace('fieldsOn = true', 'fieldsOn = false'))
    game.run('poll() poll() c1.socks.B = nil poll()')
    assert game.eval('lines("i101")') == 1
