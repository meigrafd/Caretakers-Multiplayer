"""coopnet.rename_old_inventories: the mod's inventory files by their names
until 0.3.28 get their English names at coopnet's start."""
import coopnet


def test_old_inventory_files_get_their_new_names(tmp_path):
    files = {
        "spelare_Slot3.txt": "host",
        "spelare_Slot3.txt.bak": "bak",
        "spelare_2026-12-03_1343_import.txt": "import",
        "inv_76561190000000007_World1.txt": "guest",
        "inv_76561190000000007_World1.saknas.txt": "missing",
        "inv_k2.txt": "old",
        "guest_inventory_k2.txt": "new",            # already there: the old one stays
        "in.log": "x", "state.json": "{}", "inv_.txt": "odd",
    }
    for name, text in files.items():
        (tmp_path / name).write_text(text)
    assert coopnet.rename_old_inventories(str(tmp_path)) == 5
    left = {p.name: p.read_text() for p in tmp_path.iterdir()}
    assert left == {
        "host_inventory_Slot3.txt": "host",
        "host_inventory_Slot3.txt.bak": "bak",
        "host_inventory_2026-12-03_1343_import.txt": "import",
        "guest_inventory_76561190000000007_World1.txt": "guest",
        "guest_inventory_76561190000000007_World1.missing.txt": "missing",
        "inv_k2.txt": "old", "guest_inventory_k2.txt": "new",
        "in.log": "x", "state.json": "{}", "inv_.txt": "odd",
    }
    assert coopnet.rename_old_inventories(str(tmp_path)) == 0
    assert coopnet.rename_old_inventories(str(tmp_path / "missing")) == 0


def test_files_under_the_old_name_key_get_the_new_spelling(tmp_path):
    # Until 0.3.30 the key by the host's player name began with namn_.
    files = {
        "guest_inventory_namn_Al_W_1.txt": "guest",
        "guest_inventory_namn_Al_W_1.missing.txt": "missing",
        "inv_namn_Bo_W_2.txt": "older",
        "inv_namn_Bo_W_2.saknas.txt": "older missing",
        "guest_inventory_namn_Cy_W.txt": "old", "guest_inventory_name_Cy_W.txt": "new",
    }
    for name, text in files.items():
        (tmp_path / name).write_text(text)
    assert coopnet.rename_old_inventories(str(tmp_path)) == 4
    left = {p.name: p.read_text() for p in tmp_path.iterdir()}
    assert left == {
        "guest_inventory_name_Al_W_1.txt": "guest",
        "guest_inventory_name_Al_W_1.missing.txt": "missing",
        "guest_inventory_name_Bo_W_2.txt": "older",
        "guest_inventory_name_Bo_W_2.missing.txt": "older missing",
        "guest_inventory_namn_Cy_W.txt": "old", "guest_inventory_name_Cy_W.txt": "new",
    }
