"""boxes.lua: a crate's name, colour and icons go to the others when a player
changes them (boxlook); before, they were seen only after joining again."""

LOOK = '''
clock = 100
sent, words = {}, {}
FText = function(s) return { ToString = function() return s end } end
function inventory()
    local inv = { Color = { R = 1, G = 0.5, B = 0, A = 1 }, PrimaryIconIndex = -1, SecondaryIconIndex = 2, Name = FText(""), calls = 0 }
    function inv:SetInventoryColor(c) self.Color = c self.calls = self.calls + 1 end
    function inv:SetPrimaryIconIndex(n) self.PrimaryIconIndex = n self.calls = self.calls + 1 end
    function inv:SetSecondaryIconIndex(n) self.SecondaryIconIndex = n self.calls = self.calls + 1 end
    function inv:SetInventoryName(t) self.Name = t self.calls = self.calls + 1 end
    return inv
end
boxes = require("boxes")
boxes.init({ HOST = 1, send = function(...) sent[#sent + 1] = { ... } end, stateValue = function(_, key) return words[key] end },
    function() end, function() end, function() return clock end, { wire = function(id) return "h" .. id end }, true)
a, b, k = inventory(), inventory(), {}
function look() clock = clock + 1 boxes.watchLook("7", a, k) end
'''


def test_a_change_is_told_and_gives_the_other_crate_the_same_look(game):
    game.run(LOOK + 'look() look()')
    assert game.eval("#sent") == 0
    game.run('a.Name = FText("Öl | 50 %") a.PrimaryIconIndex = 4 look() look()')
    assert game.eval("#sent") == 1                          # once
    assert (game.eval("sent[1][1]"), game.eval("sent[1][2]")) == ("boxlook", "h7")
    assert "|" not in game.eval("sent[1][3]")
    assert game.eval("boxes.setLook(b, sent[1][3])")
    assert (game.eval("b.Name:ToString()"), game.eval("b.PrimaryIconIndex"), game.eval("b.calls")) == ("Öl | 50 %", 4, 2)
    assert not game.eval("boxes.setLook(b, sent[1][3])")    # nothing left to set
    assert game.eval("b.calls") == 2


def test_a_crate_loaded_later_takes_the_word_that_counts(game):
    game.run(LOOK + 'b.Name = FText("Ammo") words["h7"] = boxes.lookOf(b) look() look()')
    assert game.eval("a.Name:ToString()") == "Ammo" and game.eval("#sent") == 0


def test_a_line_that_is_no_look_changes_nothing(game):
    game.run(LOOK)
    for bad in ("", "1,1,1,1,x,2,name", "a,b,c,d,1,2,name"):
        assert not game.eval(f"boxes.setLook(b, '{bad}')")
    assert game.eval("b.calls") == 0
