"""menu.lua: what is only read in the title menu stands in one text panel,
only what can be pressed is a button (user 2026-12-19: on the update page all six
rows looked like buttons, two were)."""

SETUP = """
local addr = 100
local function widget(class)
    addr = addr + 1
    local w = { class = class, addr = addr, kids = {} }
    function w:IsValid() return true end
    function w:GetAddress() return self.addr end
    function w:GetAllChildren() return self.kids end
    function w:AddChild(k) self.kids[#self.kids + 1] = k k.parent = self return widget("Slot") end
    w.AddChildToVerticalBox = w.AddChild
    function w:RemoveChild(k) for i, x in ipairs(self.kids) do if x == k then table.remove(self.kids, i) return end end end
    function w:RemoveFromParent() self.parent:RemoveChild(self) end
    function w:SetText(t) self.text = t end
    function w:GetVisibility() return 0 end
    function w:SetColorAndOpacity(c) self.colour = c.SpecifiedColor end
    for _, k in ipairs({ "SetVisibility", "SetPadding", "SetHorizontalAlignment", "SetVerticalAlignment", "SetSize",
        "SetBrushColor", "SetWidthOverride", "SetFont", "SetFontSize", "SetAutoWrapText" }) do w[k] = function() end end
    w.Slot = {}
    return w
end
FText = function(s) return s end
NAMES = {}
FName = function(s) return s end
StaticFindObject = function(path)
    if path:find("WidgetBlueprintLibrary") then return { Create = function() return widget("Button") end } end
    return { path = path }
end
StaticConstructObject = function(class, tree, name)
    if BROKEN then error("refused") end
    assert(not NAMES[name], "name used twice") NAMES[name] = true
    return widget(class.path:match("[^.]+$"))
end
package.preload.UEHelpers = function() return {} end
package.loaded.menu = nil
menu = require("menu")
logged = {}
menu.init({ isConnecting = function() return true end, nameOf = function() end }, function(f, ...) logged[#logged + 1] = string.format(f, ...) end,
    function() return {} end, { setActive = function() end })
T = require("text")
screen = { WidgetTree = {}, root = widget("VerticalBox") }
for _, k in ipairs({ "NewBtn", "OptionsBtn", "ExitBtn" }) do screen[k] = widget("Button") screen.root:AddChild(screen[k]) end
screen.NewBtn.GetParent = function() return screen.root end
function list(percent)
    return { { text = percent, fn = false, sig = "upd1" }, { text = "Get it?", fn = false }, { text = T("mods_warn1"), fn = false },
        { text = "Install", fn = function() end }, { text = "No", fn = function() end } }
end
function classes()
    local out = {}
    for _, w in ipairs(screen.root.kids) do out[#out + 1] = w.class end
    return table.concat(out, " ")
end
function lines() return screen.root.kids[2].kids[1].kids[1].kids end
"""


def test_text_in_one_panel_and_only_two_buttons(game):
    game.run(SETUP)
    game.run('menu.render(screen, list("0 %"))')
    # New game, the panel, the two answers, then the game's own from Options down.
    assert game.eval("classes()") == "Button Border Button Button Button Button"
    assert [game.eval("lines()[%d].text" % i) for i in (1, 2)] == ["0 %", "Get it?"] and game.eval("#lines()") == 3
    assert game.eval("lines()[3].colour.G ~= lines()[1].colour.G") is True
    # Drawn again: the old panel is gone, no name is used twice.
    game.run('menu.render(screen, list("0 %"))')
    assert game.eval("classes()") == "Button Border Button Button Button Button"


def test_a_line_that_counts_is_written_in_place(game):
    game.run(SETUP)
    game.run('menu.render(screen, list("0 %")) before = screen.root.kids[2] menu.updateLive(screen, list("25 %"))')
    assert game.eval("screen.root.kids[2] == before") is True and game.eval("lines()[1].text") == "25 %"
    assert game.eval("lines()[2].text") == "Get it?"


def test_without_the_panel_the_lines_are_still_shown(game):
    game.run(SETUP)
    game.run('BROKEN = true menu.render(screen, list("0 %"))')
    assert game.eval("classes()") == " ".join(["Button"] * 8)
    assert game.eval("screen.root.kids[2].text") == "0 %"
