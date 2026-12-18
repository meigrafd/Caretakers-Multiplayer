"""Audit #18: the guest's inventory file was written only every 20 s (and
with an unchanged rough fingerprint far less often), never when the player
left the world. inv.flush writes it at once when the guest is about to go:
the pause menu opening, the lost-host dialog's answers, a kick and following
the host, each before the game goes to the title.

INV is a small fake of the game's inventories, shared with the other inv
tests (test_inv_restore.py, test_inv.py)."""

from test_lobby import _lobby

INV = r'''
T = 100
os.clock = function() return T end
logs = {}
FName = function(s) return s end
LoadAsset = function() end
ITEMS = {}
-- An item asset; unknown paths are not loadable.
function item(path)
    local short = path:match("[^%.]+$")
    local it = { path = path, short = short }
    function it:IsValid() return true end
    function it:GetFName() return { ToString = function() return short end } end
    function it:GetFullName() return "VoyageItem " .. path end
    ITEMS[path] = it
    return it
end
IRON, CLOTH, LAMP = item("/Game/Items/Iron.Iron"), item("/Game/Items/Cloth.Cloth"), item("/Game/Items/Lamp.Lamp")
CHARACTER = { name = "Character" }
StaticFindObject = function(p)
    if p == "/Script/Engine.Character" then return CHARACTER end
    return ITEMS[p]
end
-- An inventory component: slot -> { item, count, flags, version, bytes }.
function newInv(name)
    local inv = { name = name, Type = 0, slots = {} }
    function inv:GetFName() return { ToString = function() return name end } end
    function inv:GetAddress() return name end
    function inv:IsValid() return not self.gone end
    function inv:GetAllItems()
        local l = {}
        for _, s in pairs(self.slots) do l[#l + 1] = s.item end
        return l
    end
    function inv:GetLastOccupiedSlot()
        local m = -1
        for i in pairs(self.slots) do if i > m then m = i end end
        return m
    end
    function inv:IsSlotOccupied(i) return self.slots[i] ~= nil end
    function inv:GetSlot(i, o)
        local s = self.slots[i]
        if not s then return false end
        o.OutItemData = { AssetName = { ToString = function() return s.item.short end },
            Data = { ItemCount = s.count, Flags = s.flags or 0, Version = s.version or 1, ItemData = s.bytes } }
        return true
    end
    function inv:GetTotalNumItems()
        local n = 0
        for _, s in pairs(self.slots) do n = n + s.count end
        return n
    end
    function inv:ClearItems() self.cleared = true self.slots = {} end
    function inv:RemoveSlot(i) self.slots[i] = nil end
    function inv:GetNextEmptySlot()
        if self.throwNext then error("GetNextEmptySlot") end
        if self.full then return -1 end
        local i = 0
        while self.slots[i] do i = i + 1 end
        return i
    end
    function inv:AddToSlot(it, slot, data)
        if self.refuse or slot < 0 or self.slots[slot] then return 0 end
        self.slots[slot] = { item = it, count = data.ItemCount, flags = data.Flags, version = data.Version, bytes = {} }
        return data.ItemCount
    end
    function inv:TransferSlot(from, fromSlot, toSlot, n)
        self.slots[toSlot], from.slots[fromSlot] = from.slots[fromSlot], nil
        return n
    end
    inv.Items = { ForEach = function(_, fn)
        for i, s in pairs(inv.slots) do
            fn({ get = function() return i end }, { get = function() return { Data = { ItemData = s.bytes } } end })
        end
    end }
    return inv
end
function put(inv, slot, it, n, bytes) inv.slots[slot] = { item = it, count = n, flags = 0, version = 1, bytes = bytes or {} } end
PACK, EQUIP = newInv("WeightInventory"), newInv("EquipmentComponent")
PAWN = { valid = true, isChar = true,
    PlayerModuleComponent = { GetResourceAmount = function() return 100 end } }
function PAWN:IsValid() return self.valid end
function PAWN:IsA(c) return self.isChar and c == CHARACTER end
function PAWN:K2_GetComponentsByClass()
    if COMPS_THROW then error("K2_GetComponentsByClass") end
    return { PACK, EQUIP }
end
PC = { Pawn = PAWN }
function PC:K2_GetComponentsByClass() return {} end
ROLE, KEY, NAMEKEY, ORIGIN, COPYKEYS = "guest", "k1", "n1", nil, nil
lobby = { role = function() return ROLE end, guestKey = function() return KEY end,
    guestNameKey = function() return NAMEKEY end, home = function() return "W" end,
    ownOrigin = function() return ORIGIN end, copyNameKeys = function() return COPYKEYS end }
props = { muteGone = function() end }
inv = require("inv")
inv.init(function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end, function() return PC end, lobby, "main", props)
DIR = "ue4ss/Mods/CoopSync/io/main/"
function readf(name)
    local f = io.open(DIR .. name, "r")
    if not f then return nil end
    local s = f:read("a")
    f:close()
    return s
end
function writef(name, s)
    local f = io.open(DIR .. name, "w")
    f:write(s)
    f:close()
end
function tick(dt) T = T + (dt or 1) inv.tick(T) end
'''

IRON40 = "WeightInventory|0|/Game/Items/Iron.Iron|40|0|1|\n"


def joined(game, text=IRON40):
    """A guest whose file holds text, restored on its first tick."""
    game.run(INV)
    game.run('writef("guest_inventory_k1.txt", %r) tick()' % text)
    if text == IRON40:
        assert game.eval('PACK.slots[0].item == IRON')


def test_removed_after_restore_is_written_at_once(game):
    joined(game)
    game.run('PACK.slots = {} ok = inv.flush("test")')
    assert game.eval('ok') is True
    assert game.eval('readf("guest_inventory_k1.txt")') == "\n"
    assert game.eval('readf("guest_inventory_n1.txt")') == "\n"


def test_swap_with_the_same_fingerprint_is_written(game):
    joined(game)
    game.run('tick(21)')
    assert game.eval('readf("guest_inventory_k1.txt")') == IRON40
    # Iron for cloth, the same count in the same slot: the rough fingerprint
    # does not change, and the tick skips the write.
    game.run('put(PACK, 0, CLOTH, 40) tick(21)')
    assert game.eval('readf("guest_inventory_k1.txt")') == IRON40
    game.run('inv.flush("test")')
    assert game.eval('readf("guest_inventory_k1.txt")') == "WeightInventory|0|/Game/Items/Cloth.Cloth|40|0|1|\n"


def test_name_copy_is_the_same(game):
    joined(game)
    game.run('put(PACK, 3, CLOTH, 2) inv.flush("test")')
    assert game.eval('readf("guest_inventory_n1.txt")') == game.eval('readf("guest_inventory_k1.txt")')
    assert "Cloth" in game.eval('readf("guest_inventory_k1.txt")')


def test_nothing_is_written_before_the_restore(game):
    game.run(INV)
    game.run('writef("guest_inventory_k1.txt", %r) put(PACK, 0, CLOTH, 1) ok = inv.flush("test")' % IRON40)
    assert game.eval('ok') is False
    assert game.eval('readf("guest_inventory_k1.txt")') == IRON40


def test_nothing_is_written_from_a_vehicle(game):
    joined(game)
    game.run('PACK.slots = {} PAWN.isChar = false ok = inv.flush("test")')
    assert game.eval('ok') is False
    assert game.eval('readf("guest_inventory_k1.txt")') == IRON40


def test_nothing_is_written_while_worn_things_wait_for_their_slot(game):
    joined(game, "EquipmentComponent|2|/Game/Items/Lamp.Lamp|1|0|1|\n")
    # The lamp is in the backpack for a moment; written now it would stay there.
    game.run('ok = inv.flush("test")')
    assert game.eval('ok') is False
    game.run('tick(2)')         # equipTick moves it to its slot
    game.run('ok = inv.flush("test")')
    assert game.eval('ok') is True
    assert game.eval('readf("guest_inventory_k1.txt")') == "EquipmentComponent|2|/Game/Items/Lamp.Lamp|1|0|1|\n"


def test_the_host_is_a_no_op(game):
    game.run(INV)
    game.run('ROLE = "host" put(PACK, 0, IRON, 1) tick(30) ok = inv.flush("test")')
    assert game.eval('ok') is False
    assert game.eval('readf("guest_inventory_k1.txt")') is None and game.eval('readf("host_inventory_W.txt")') is None


# Callers: each writes before the game goes to the title ---------------------

ORDER = '''
ORDER = {}
package.loaded.inv = { flush = function(why) ORDER[#ORDER + 1] = "flush:" .. why return true end }
package.loaded.props = { pause = function() end }
package.loaded.drops = { pause = function() end }
'''


def test_lost_host_answers_write_before_the_title(game):
    for label, want in (("host_lost_quit", "NO"), ("host_lost_wait", "YES")):
        game.run(ORDER + '''
            package.loaded.hostlost = nil
            CLICK = nil
            RegisterHook = function(path, fn) if path:find("OnConfirmButtonClicked", 1, true) then CLICK = fn end return true end
            FText = function(s) return s end
            local d = { IsValid = function() return true end, GetFullName = function() return "Dialog /Game/D.D" end,
                SetDialogButtonText = function() end }
            local gi = { ShowCommonDialog = function() return d end,
                GotoInitialState = function() ORDER[#ORDER + 1] = "title" end }
            package.loaded.UEHelpers = { GetGameInstance = function() return gi end }
            StaticFindObject = function(p) if p == "/Game/D.D" then return d end return { IsValid = function() return true end } end
            LoadAsset = function() end
            hl = require("hostlost")
            hl.init(function() end, function() return {} end,
                { role = function() return "guest" end, hostName = function() return "Vard" end,
                  rejoinFromTitle = function() end })
            hl.hostBye()
            hl.tick(true)
            local c0 = os.clock() os.clock = function() return c0 + 4 end
            CLICK({ get = function() return d end }, { get = function() return { Text = { ToString = function() return require("text")("%s") end } } end })
            hl.tick(true)
        ''' % label)
        assert list(game.eval('ORDER').values()) == ["flush:hostlost", "title"], want


def test_kick_writes_before_the_title(game):
    lobby, net = _lobby(game)
    game.run(ORDER + 'later(0) package.loaded.UEHelpers.GetGameInstance().GotoInitialState = '
             'function() ORDER[#ORDER + 1] = "title" end')
    lobby.join("76561190000000001")
    game.write_in("steam|0|slot|2|8\n1>welcome|1|%s||Vard|2|8|@WIRE@\n" % lobby.VERSION)
    game.run("pump()")
    game.run('LEVEL = "VoyageWorld2"')
    game.run("pump() later(30) pump()")
    game.write_in("steam|0|kicked\n")
    game.run("pump()")
    assert list(game.eval('ORDER').values()) == ["flush:kicked", "title"]


def test_following_the_host_writes_before_the_title(game):
    lobby, net = _lobby(game)
    game.run(ORDER + 'later(0) package.loaded.UEHelpers.GetGameInstance().GotoInitialState = '
             'function() ORDER[#ORDER + 1] = "title" end')
    lobby.join("76561190000000001")
    game.write_in("steam|0|slot|2|8\n1>welcome|1|%s||Vard|2|8|@WIRE@\n" % lobby.VERSION)
    game.run("pump()")
    game.run('LEVEL = "VoyageWorld2"')
    game.run("pump() later(30) pump()")
    game.write_in("1>hostmove|2\n")
    game.run("pump() later(11) pump()")
    assert list(game.eval('ORDER').values()) == ["flush:followhost", "title"]


def test_leaving_from_a_seat_writes_the_body_s_things(game):
    # The pawn is the vehicle then; the body the tick last saw is read.
    joined(game)
    game.run('tick(21)')
    game.run('PACK.slots = {} tick(5)')              # the iron goes into a crate
    game.run('PAWN.isChar = false tick(600)')        # at the wheel
    game.run('BODY = PAWN SEAT = { IsValid = function() return true end, IsA = function() return false end }')
    game.run('BODY.isChar = true PC.Pawn = SEAT ok = inv.flush("pausemenu")')
    assert game.eval('ok') is True
    assert "Iron" not in game.eval('readf("guest_inventory_k1.txt")')


def test_no_body_seen_or_a_body_that_is_gone_writes_nothing_from_a_seat(game):
    joined(game)
    game.run('tick(21)')
    game.run('PACK.slots = {} SEAT = { IsValid = function() return true end, IsA = function() return false end }')
    game.run('PC.Pawn = SEAT PAWN.valid = false ok = inv.flush("pausemenu")')
    assert game.eval('ok') is False
    assert game.eval('readf("guest_inventory_k1.txt")') == IRON40


# 2026-12-17: a write from the wrong world took a guest's whole inventory with
# nothing to give back. The file as it was when the world was entered is kept
# once per world, before the first write, in .bak1 to .bak5.

def test_the_file_is_kept_once_before_the_first_write(game):
    joined(game)
    game.run('PACK.slots = {} inv.flush("test")')
    assert game.eval('readf("guest_inventory_k1.txt")') == "\n"
    assert game.eval('readf("guest_inventory_k1.txt.bak1")') == IRON40
    game.run('put(PACK, 0, CLOTH, 2) inv.flush("test")')     # the second write keeps no new copy
    assert game.eval('readf("guest_inventory_k1.txt.bak1")') == IRON40
    assert game.eval('readf("guest_inventory_k1.txt.bak2")') is None


def test_a_write_under_another_key_keeps_that_file_too(game):
    joined(game)
    game.run('inv.flush("test")')
    game.run('writef("guest_inventory_k2.txt", "WeightInventory|0|/Game/Items/Lamp.Lamp|1|0|1|\\n")')
    game.run('KEY = "k2" PACK.slots = {} inv.flush("followhost")')
    assert game.eval('readf("guest_inventory_k2.txt.bak1")') == "WeightInventory|0|/Game/Items/Lamp.Lamp|1|0|1|\n"


def test_each_world_entered_shifts_the_copies_and_keeps_five(game):
    joined(game)
    for n in range(1, 8):
        line = "WeightInventory|0|/Game/Items/Iron.Iron|%d|0|1|\n" % n
        game.run('PACK.slots = {} writef("guest_inventory_k1.txt", %r) inv.reset() tick()' % line)
        assert game.eval('PACK.slots[0].count') == n
        game.run('inv.flush("test")')
    for k in range(1, 6):
        assert game.eval('readf("guest_inventory_k1.txt.bak%d")' % k) == "WeightInventory|0|/Game/Items/Iron.Iron|%d|0|1|\n" % (8 - k)
    assert game.eval('readf("guest_inventory_k1.txt.bak6")') is None
