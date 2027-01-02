"""ocean.lua (audit #52): the host owns the loose loot of the world. A guest
stops its own trash areas, keeps what was there at load or is linked to a
copy, and removes what its own game made after a grace; the host sends new
loot as a drop once it stayed unlinked a while. Egg sack places (sackp) are
taken from the host only, and the guest's copy follows them without physics."""
from conftest import table

SETUP = '''
clock = 100
logs, sent, gone = {}, {}, {}
local function obj(t) function t:IsValid() return true end return t end
persistCls = obj({})
StaticFindObject = function(path)
    if path == "/Script/Voyage.VoyagePersistentActorComponent" then return persistCls end
    return nil
end
RotP = function(r) return r.Pitch end
items, areas = {}, {}
FindObjects = function(_, cls)
    if cls == "VoyageDynamicMeshActor" then return items end
    if cls == "VoyageOceanTrashArea" then return areas end
    return {}
end
local nextAddr = 1000
function loot(id, x)
    nextAddr = nextAddr + 1
    local it = obj({ name = "DA_Tyre" })
    function it:GetFName() return { ToString = function() return self.name end } end
    function it:GetFullName() return "DA_ItemLoot /Game/Items/DA_Tyre.DA_Tyre" end
    local a = obj({ addr = nextAddr, id = id, CurrentVisualizeItem = it, at = { X = x or 50000, Y = 0, Z = 0 } })
    function a:GetAddress() return self.addr end
    -- zone: the zone the save stored it in (nil: made this session, the game's "None").
    function a:GetComponentByClass(c)
        if c ~= persistCls then return nil end
        local zone = self.zone or "None"
        return obj({ PersistentUniqueId = self.id, LastStoredZoneId = { ToString = function() return zone end } })
    end
    function a:GetFName() return { ToString = function() return self.fname or ("Loot_" .. self.id) end } end
    function a:GetClass() return { GetFName = function() return { ToString = function() return "BP_Loot_C" end } end } end
    function a:GetFullName() return "BP_Loot_C /Game/L.L:PersistentLevel.Loot_" .. self.id end
    function a:K2_GetActorLocation() return self.at end
    function a:K2_GetActorRotation() return { Pitch = 0, Yaw = 0, Roll = 0 } end
    function a:K2_DestroyActor() gone[#gone + 1] = self.id end
    items[#items + 1] = a
    return a
end
copies, byId = {}, {}
props = { sentDrops = {}, claimedPaths = {} }
function props.isCopy(id) return copies[tonumber(id)] == true end
function props.suppressGone() end
-- A name of its own once marked, as props.lua gives it.
marked = {}
function props.markOwn(id) marked[tostring(id)] = true end
function props.wire(id) return (marked[tostring(id)] and "w" or "") .. id end
function props.findById(id) return byId[id] end
net = { HOST = 1 }
function net.send(...) sent[#sent + 1] = table.concat({ ... }, "|") end
me = obj({ K2_GetActorLocation = function() return { X = 0, Y = 0, Z = 0 } end })
ocean = require("ocean")
function start(host)
    ocean.reset()
    ocean.init(net, function(fmt, ...) logs[#logs + 1] = string.format(fmt, ...) end, function() return { Pawn = me } end,
        function() return clock end, props, host)
end
function run(s, step) local t = clock + s while clock < t do clock = clock + (step or 1) ocean.tick() end end
-- A sack copy of the guest: its root and where it was put.
function sack(id)
    local root = obj({ physics = true })
    function root:SetSimulatePhysics(on) self.physics = on end
    function root:K2_SetWorldLocation(l) self.at = { X = l.X, Y = l.Y, Z = l.Z } end
    byId[id] = obj({ GetOwner = function() return obj({ RootComponent = root }) end })
    return root
end
function sackp(text, from) return ocean.handle({ "sackp", "1", text, from = from or 1 }) end
'''


def _start(game, host):
    game.run(SETUP)
    game.run(f'start({"true" if host else "false"})')


def test_a_guest_removes_only_its_own_new_loot_after_the_grace(game):
    _start(game, False)
    game.run('loot(1) ocean.tick()')                  # there at load
    game.run('run(61)')                               # the load grace is over
    game.run('loot(2) loot(3) copies[3] = true loot(4, 100)')   # 4 lies at this player's feet
    game.run('run(4)')
    assert table(game.eval('gone')) == []
    game.run('run(4)')
    assert table(game.eval('gone')) == [2]
    assert game.eval('#sent') == 0                    # a guest sends no loot


def test_a_guest_keeps_what_it_built_far_from_itself(game):
    _start(game, False)
    game.run('run(61) loot(5) loot(6) props.sentDrops[tostring(5)] = true run(8)')     # 5: told by build.lua
    assert table(game.eval('gone')) == [6]


def test_a_guest_stops_its_own_trash_areas(game):
    _start(game, False)
    game.run('''area = { MaxToSpawnActive = 5 } function area:IsValid() return true end
        function area:GetFName() return { ToString = function() return "Area1" end } end
        areas[1] = area ocean.tick()''')
    assert game.eval('area.MaxToSpawnActive') == 0


def test_the_host_sends_new_loot_once_it_stayed_unlinked(game):
    _start(game, True)
    game.run('loot(1) ocean.tick() run(61)')
    game.run('loot(2) loot(3) run(2)')
    assert game.eval('#sent') == 0
    game.run('copies[3] = true run(4)')               # 3 was a guest's drop, linked meanwhile
    assert table(game.eval('sent')) == ["drop|w2|/Game/Items/DA_Tyre.DA_Tyre|50000.0|0.0|0.0|0.0|0.0|0.0|1|w"]
    game.run('run(10)')
    assert game.eval('#sent') == 1
    assert table(game.eval('gone')) == []             # the host removes nothing


def test_new_loot_is_named_as_its_end_will_be(game):
    # Named before it was marked: its end came as another thing's, and the
    # others kept what had been taken (2026-12-21 to 2027-01-01).
    _start(game, True)
    game.run('run(61) loot(2) run(20)')
    assert game.eval('sent[1]').split("|")[1] == game.eval('props.wire("2")') == "w2"


def test_loot_from_the_save_streaming_in_later_is_not_new(game):
    # Upstream 0.2.54: the save's loot streams in whenever a player comes near,
    # long after the load grace. The host sent it as new and the guests, which
    # streamed in the same items, got copies on top and removed their own.
    _start(game, True)
    game.run('loot(1) ocean.tick() run(61)')
    game.run('loot(2).zone = "Zone_12" loot(3).fname = "BP_Loot_C_UAID_0123" loot(4) run(10)')
    assert table(game.eval('sent')) == ["drop|w4|/Game/Items/DA_Tyre.DA_Tyre|50000.0|0.0|0.0|0.0|0.0|0.0|1|w"]


def test_a_guest_keeps_loot_from_the_save_that_streams_in_later(game):
    _start(game, False)
    game.run('loot(1) ocean.tick() run(61)')
    game.run('loot(2).zone = "Zone_12" loot(3).fname = "BP_Loot_C_UAID_0123" loot(4) run(30)')
    assert table(game.eval('gone')) == [4]


def test_a_guest_follows_the_hosts_sack_places_only(game):
    _start(game, False)
    game.run('root = sack("w7")')
    assert game.eval('sackp("w7:10.0:20.0:30.0", 3)') is True    # another guest's: ignored
    assert game.eval('root.at') is None
    game.run('sackp("w7:10.0:20.0:30.0")')
    assert game.eval('root.physics') is False
    assert game.eval('root.at.X') == 10.0
    # The next place is eased to over a second.
    game.run('clock = clock + 0.01 sackp("w7:110.0:20.0:30.0")')
    game.run('clock = clock + 0.5 ocean.tick()')
    assert abs(game.eval('root.at.X') - 60.0) < 1.0
    game.run('clock = clock + 0.6 ocean.tick()')
    assert game.eval('root.at.X') == 110.0


def test_the_host_takes_no_sack_places(game):
    _start(game, True)
    game.run('root = sack("w7") sackp("w7:10.0:20.0:30.0")')
    assert game.eval('root.at') is None


def test_the_host_leaves_new_loot_in_another_zone_to_its_leader(game):
    # User 2026-12-08: the host's game, which loads a far zone's world too,
    # sent the loot it found there as new.
    _start(game, True)
    game.run('package.loaded.zone = { ownsAt = function() return false end }')
    game.run('loot(1) ocean.tick() run(61)')
    game.run('loot(2) run(10)')
    assert game.eval('#sent') == 0
    game.run('area = { MaxToSpawnActive = 5 } function area:IsValid() return true end '
             'function area:GetFName() return { ToString = function() return "Area1" end } end '
             'function area:K2_GetActorLocation() return { X = 0, Y = 0, Z = 0 } end areas[1] = area run(10)')
    assert game.eval('area.MaxToSpawnActive') == 0          # another zone's area: stopped
    game.run('package.loaded.zone = { ownsAt = function() return true end } run(10)')
    assert game.eval('area.MaxToSpawnActive') == 5          # its own again
    game.run('package.loaded.zone = nil')


MINE = """function mine(id, x) local a = loot(id, x) function a:GetClass() return { GetFName = function() return { ToString = function() return "BP_SeaMine_C" end } end } end return a end
OURS = true package.loaded.zone = { ownsAt = function() return OURS end, leader = function() return 1 end } """


def test_sea_mines_are_the_hosts_from_the_first_minute_on(game):
    """The sea lays them out anew in every game: taken for the save's, each kept its own."""
    _start(game, True)
    game.run(MINE + "mine(7) loot(8) saved = mine(9) saved.zone = '3:4' run(20)")
    assert [s.split("|")[1] for s in table(game.eval("sent"))] == ["w7"]        # the tyre was there at load: the save's
    _start(game, False)
    game.run(MINE + "mine(7) loot(8) saved = mine(9) saved.zone = '3:4' copies[10] = true mine(10) run(20)")
    assert table(game.eval("gone")) == [7]
    game.run("package.loaded.zone = nil")


def test_mines_at_anothers_place_are_told_once_the_place_is_this_games(game):
    _start(game, True)
    game.run(MINE + "run(70) OURS = false mine(7) run(40)")
    assert game.eval("#sent") == 0
    game.run("OURS = true run(30)")
    assert [s.split("|")[1] for s in table(game.eval("sent"))] == ["w7"]
    game.run("package.loaded.zone = nil")
