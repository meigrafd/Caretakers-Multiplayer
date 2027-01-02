"""boxes.lua: the container at the committees' terminal goes to the others as
any container does (what is filled in there is sent to a committee; user
2026-12-19). It is the console's CommitteeInventory, not one found by class."""
import pytest

pytest.importorskip("lupa.lua54")

from test_boxes_events import _game
from test_boxes_rebase import X

CONSOLE = f'''
function owner:GetClass()
    return {{ GetFName = function() return {{ ToString = function() return "BP_Committee_Concole_C" end }} end }}
end
owner.IsClosed, owner.InitialLootSpawned = nil, nil
owner.CommitteeInventory = OWN and box or nil
function owner:GetComponentByClass() error("not looked for by its class") end
boxes.reset() for _ = 1, 30 do tick() end
outbox = {{}} box.c["{X}"] = 1 for _ = 1, 30 do tick() end
'''


def test_the_consoles_container_is_shared():
    lua = _game()
    lua.execute("OWN = true " + CONSOLE)
    assert lua.eval('sent("boxs")') >= 1


def test_a_console_without_one_is_left_alone():
    lua = _game()
    lua.execute("OWN = false " + CONSOLE)
    assert lua.eval('sent("boxs")') == 0


ROCKET = f'''
CLASS, FLOWN = "BP_Rocket_Functional_C", false
function owner:GetClass() return {{ GetFName = function() return {{ ToString = function() return CLASS end }} end }} end
owner.IsClosed, owner.InitialLootSpawned = nil, nil
owner.VoyageInventoryWeightLimited = box
owner.VoyageRocketState = {{ HasLaunched = function() return FLOWN end }}
-- The storage is 31 m above the rocket's own place, and the player stands at it.
function owner:K2_GetActorLocation() return {{ X = 0, Y = 0, Z = -3100 }} end
owner.ItemsContainer_InteractArea = {{ IsValid = function() return true end, K2_GetComponentLocation = function() return {{ X = 0, Y = 0, Z = 0 }} end }}
boxes.reset() for _ = 1, 30 do tick() end
outbox = {{}} box.c["{X}"] = 1 for _ = 1, 30 do tick() end
'''


def test_the_rockets_storage_is_shared_and_its_launch_is_no_change():
    lua = _game()
    lua.execute(ROCKET)
    assert lua.eval('sent("boxs")') >= 1
    lua.execute(f'outbox = {{}} FLOWN = true box.c["{X}"] = nil for _ = 1, 30 do tick() end FLOWN = false for _ = 1, 30 do tick() end')
    assert lua.eval('sent("boxs")') == 0


def test_a_crate_of_the_reward_platform_is_shared():
    lua = _game()
    lua.execute(ROCKET.replace("BP_Rocket_Functional_C", "BP_RocketReward_InventoryBox_C").replace("-3100", "0"))
    assert lua.eval('sent("boxs")') >= 1
