"""A buoy two players stood on was not there for the one steering the boat
(user 2026-12-10): that game's hull had pushed its copy away. The host sends
where its buoys are; a guest's copy far off is put there."""
from test_boxes_rebase import Player

BUOY = '''
local l = { X = 0, Y = 0, Z = 0 }
moved = nil
function owner:K2_GetActorLocation() return l end
function owner:K2_GetActorRotation() return { Pitch = 0, Yaw = 90, Roll = 0 } end
function owner:K2_SetActorLocationAndRotation(nl) moved = nl l = nl end
function owner:GetClass()
    return { GetFName = function() return { ToString = function() return "BP_Inventory_Container_Buoy_Small_C" end } end }
end
FName = function(s) return s end
function setAt(x) l = { X = x, Y = 0, Z = 0 } end
'''


def positions(p):
    return [f for d, k, f in p.drain() if k == "boxpos"]


def test_the_host_sends_a_moved_buoy_and_a_far_copy_is_put_there():
    host, guest = Player(1, {}, {}, 100), Player(2, {}, {}, 100)
    for p in (host, guest):
        p.run(BUOY)
    host.run("setAt(500)")
    for _ in range(3):
        host.tick()
    sent = positions(host)
    assert sent and sent[0][1:4] == ["500", "0", "0"]
    # Still: nothing more until AGAIN has passed.
    host.tick()
    assert positions(host) == []
    # The guest's copy, 500 cm off, goes to the host's place; a near one stays.
    msg = {"from": 1, 1: "boxpos", 2: "", **{i + 3: v for i, v in enumerate(sent[0])}}
    g = guest.lua.globals()
    t = guest.lua.table_from({k: v for k, v in msg.items()})
    g.boxes.handle(t)
    assert guest.lua.eval("moved and moved.X") == 500
    guest.run("moved = nil setAt(450)")
    g.boxes.handle(t)
    assert guest.lua.eval("moved") is None


NEW = BUOY + '''
function owner:GetClass()
    return { GetFName = function() return { ToString = function() return "BP_Inventory_Container_Buoy_Small_C" end } end,
        GetFullName = function() return "BlueprintGeneratedClass /Game/B.Buoy_C" end }
end
zone = ""
function owner:GetFullName() return "Buoy_C /Game/L.L:PersistentLevel.Buoy_C-7" end
function owner:GetComponentByClass()
    return { IsValid = function() return true end, PersistentUniqueId = -7,
        LastStoredZoneId = { ToString = function() return zone end } }
end
function props.markOwn(id) marked = id end
function props.wire(id) return (marked == id and "h" or "") .. id end
function props.missUnsure() return false end
function props.alias(w, id) alias = w .. "=" .. id end
package.loaded.ocean = { follow = function(w) followed = w end }
package.loaded.persist = { keepOut = function() kept = true end }
package.loaded.assets = { want = function() return { IsValid = function() return true end } end }
made = 0
hull = { GetCollisionEnabled = function() return 3 end, SetCollisionEnabled = function(_, v) collision = v end }
copy = { IsValid = function() return true end, RootComponent = { SetSimulatePhysics = function(_, v) physics = v end } }
copy.GetComponentByClass = function() return { IsValid = function() return true end, PersistentUniqueId = -9 } end
copy.K2_GetComponentsByClass = function() return { hull } end
require("native").first = function() return { IsValid = function() return true end, GetOuter = function() end,
    SpawnRuntimeActorFromClass = function(_, _, _, _, tf) made = made + 1 at = tf.Translation.X return copy end } end
'''


def test_a_buoy_the_hosts_game_made_is_made_at_a_guest_near_it():
    host, guest = (Player(s, {}, {}, 100) for s in (1, 2))
    for p in (host, guest):
        p.run(NEW)
    host.run("setAt(500)")
    for _ in range(3):
        host.tick()
    sent = positions(host)
    assert sent[0][0] == "h-7" and sent[0][7] == "/Game/B.Buoy_C"
    assert host.lua.eval("followed") == "h-7"
    guest.handle(1, "boxpos", sent[0])
    assert guest.lua.eval("made") == 0                  # may only not be listed yet
    guest.run("clock = clock + 10")
    guest.handle(2, "boxpos", sent[0])                  # the host's word only
    assert guest.lua.eval("made") == 0
    guest.handle(1, "boxpos", sent[0])
    assert guest.lua.eval("made") == 1 and guest.lua.eval("at") == 500
    assert guest.lua.eval("alias") == "h-7=-9" and guest.lua.eval("kept") is True
    assert guest.lua.eval("physics") is False and guest.lua.eval("collision") == 1
    far = list(sent[0])
    far[1] = "900000"
    guest.handle(1, "boxpos", far)
    assert guest.lua.eval("made") == 1                  # the sea there is not loaded
    # One of the save goes out as before, with no class: no guest makes it.
    saved = Player(1, {}, {}, 100)
    saved.run(NEW + 'zone = "Z1"')
    for _ in range(3):
        saved.tick()
    assert positions(saved)[0][7] == "" and saved.lua.eval("followed") is None
