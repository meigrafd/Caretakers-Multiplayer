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
