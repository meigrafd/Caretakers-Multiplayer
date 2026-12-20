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
