import os
import time

import saves

SID = "76561190000000001"


def _tree(tmp_path):
    root = tmp_path / "SaveGames"
    sp = root / SID
    sp.mkdir(parents=True)
    store = tmp_path / saves.STORE
    store.mkdir()
    for n in (0, 1, 5):
        (sp / f"{SID}_{n}.sav").write_bytes(b"sp%d" % n)
    (sp / f"{SID}_AutoSave_0.sav").write_bytes(b"the player's autosave")
    backups = tmp_path / "SaveGameBackups" / SID
    backups.mkdir(parents=True)
    (backups / f"{SID}_AutoSave_0_2026-11-09_21_57_09.sav").write_bytes(b"old backup")
    (store / "a.sav").write_bytes(b"a")
    (store / "_client.sav").write_bytes(b"k")
    return saves.Saves(str(root / "Coop"))


def test_list_worlds_hides_client_copy(tmp_path):
    s = _tree(tmp_path)
    assert [name for name, _ in s.worlds()] == ["a"]


def test_list_singleplayer_slots(tmp_path):
    s = _tree(tmp_path)
    assert [n for n, _ in s.sp_slots()] == [0, 1, 5]


def test_delete_moves_world_aside(tmp_path):
    s = _tree(tmp_path)
    s.delete("a")
    assert s.worlds() == []
    kept = os.listdir(os.path.join(s.store, saves.TRASH))
    assert len(kept) == 1 and kept[0].startswith("a_")


def test_delete_refuses_client_copy_and_paths(tmp_path):
    import pytest
    s = _tree(tmp_path)
    (tmp_path / saves.STORE / "sub").mkdir()
    (tmp_path / saves.STORE / "sub" / "b.sav").write_bytes(b"b")
    for bad in ("_client", "../a", "sub\\b", "sub/b", "not-there"):
        with pytest.raises((ValueError, FileNotFoundError)):
            s.delete(bad)
    assert [n for n, _ in s.worlds()] == ["a"]
    assert (tmp_path / saves.STORE / "sub" / "b.sav").exists()


def test_rename_world(tmp_path):
    s = _tree(tmp_path)
    s.rename("a", "House")
    assert [n for n, _ in s.worlds()] == ["House"]


def test_rename_refuses_taken_and_bad_names(tmp_path):
    import pytest
    s = _tree(tmp_path)
    (tmp_path / saves.STORE / "b.sav").write_bytes(b"b")
    for old, new in (("a", "b"), ("a", "../x"), ("a", ""), ("a", "_client"), ("not-there", "c")):
        with pytest.raises((ValueError, FileNotFoundError, FileExistsError)):
            s.rename(old, new)
    assert sorted(n for n, _ in s.worlds()) == ["a", "b"]


def test_import_copies_and_leaves_original(tmp_path):
    s = _tree(tmp_path)
    name = s.import_slot(5)
    assert name.endswith("_import")
    assert (tmp_path / saves.STORE / f"{name}.sav").read_bytes() == b"sp5"
    assert (tmp_path / "SaveGames" / SID / f"{SID}_5.sav").read_bytes() == b"sp5"


def test_import_twice_same_minute_gets_new_name(tmp_path):
    s = _tree(tmp_path)
    assert s.import_slot(5) != s.import_slot(5)


def test_import_into_named_slot(tmp_path):
    # The menu's empty slot -> "use a singleplayer save" (0.3.1): straight into Slot3.
    s = _tree(tmp_path)
    assert s.import_slot(5, "Slot3") == "Slot3"
    assert (tmp_path / saves.STORE / "Slot3.sav").read_bytes() == b"sp5"
    assert (tmp_path / "SaveGames" / SID / f"{SID}_5.sav").read_bytes() == b"sp5"


def test_import_into_named_slot_refuses_taken_and_bad_names(tmp_path):
    import pytest
    s = _tree(tmp_path)
    for target in ("a", "../x", "_client", "sub/b"):
        with pytest.raises((ValueError, FileExistsError)):
            s.import_slot(5, target)
    assert (tmp_path / saves.STORE / "a.sav").read_bytes() == b"a"
    assert sorted(n for n, _ in s.worlds()) == ["a"]


def test_guard_restores_autosave_and_backups(tmp_path):
    s = _tree(tmp_path)
    s.guard_on()
    sp = tmp_path / "SaveGames" / SID
    backups = tmp_path / "SaveGameBackups" / SID
    time.sleep(0.05)
    (sp / f"{SID}_AutoSave_0.sav").write_bytes(b"coop wrote here")
    (sp / f"{SID}_AutoSave_1.sav").write_bytes(b"new autosave")
    old_backup = backups / f"{SID}_AutoSave_0_2026-11-09_21_57_09.sav"
    old_backup.unlink()
    (backups / f"{SID}_AutoSave_0_2026-11-10_19_05_28.sav").write_bytes(b"new backup")
    restored = s.guard_check()
    assert restored
    assert (sp / f"{SID}_AutoSave_0.sav").read_bytes() == b"the player's autosave"
    assert not (sp / f"{SID}_AutoSave_1.sav").exists()
    assert old_backup.read_bytes() == b"old backup"
    assert sorted(os.listdir(backups)) == [old_backup.name]
    assert (sp / f"{SID}_1.sav").read_bytes() == b"sp1"


def test_guard_restores_singleplayer_slots_saved_from_the_game_menu(tmp_path):
    s = _tree(tmp_path)
    s.guard_on()
    sp = tmp_path / "SaveGames" / SID
    time.sleep(0.05)
    (sp / f"{SID}_1.sav").write_bytes(b"the coop world over the player's slot")
    (sp / f"{SID}_4.sav").write_bytes(b"new slot from coop")
    s.guard_check()
    assert (sp / f"{SID}_1.sav").read_bytes() == b"sp1"
    assert not (sp / f"{SID}_4.sav").exists()


def test_guard_sets_aside_what_it_replaces_or_removes(tmp_path):
    s = _tree(tmp_path)
    s.guard_on()
    sp = tmp_path / "SaveGames" / SID
    time.sleep(0.05)
    (sp / f"{SID}_1.sav").write_bytes(b"newer singleplayer")
    (sp / f"{SID}_7.sav").write_bytes(b"new singleplayer slot")
    saves.Saves(str(tmp_path / "SaveGames" / "Coop")).recover_leftover()
    aside = tmp_path / saves.STORE / saves.TRASH / "singleplayer"
    kept = sorted(p.read_bytes() for p in aside.iterdir())
    assert kept == [b"new singleplayer slot", b"newer singleplayer"]


def test_guard_leaves_account_save_alone(tmp_path):
    s = _tree(tmp_path)
    sp = tmp_path / "SaveGames" / SID
    backups = tmp_path / "SaveGameBackups" / SID
    (sp / "Account.sav").write_bytes(b"account before")
    s.guard_on()
    time.sleep(0.05)
    (sp / "Account.sav").write_bytes(b"account after coop")
    (backups / "Account_2026-12-07_15_25_38.sav").write_bytes(b"the game's backup")
    assert s.guard_check() == []
    s.guard_off()
    assert (sp / "Account.sav").read_bytes() == b"account after coop"
    assert (backups / "Account_2026-12-07_15_25_38.sav").exists()


def test_guard_keeps_account_save_created_in_session(tmp_path):
    s = _tree(tmp_path)
    sp = tmp_path / "SaveGames" / SID
    s.guard_on()
    time.sleep(0.05)
    (sp / "Account.sav").write_bytes(b"new account")
    assert s.guard_check() == []
    assert (sp / "Account.sav").read_bytes() == b"new account"


def test_guard_ignores_account_save_in_old_vault(tmp_path):
    sp = tmp_path / "SaveGames" / SID
    s = _tree(tmp_path)
    (sp / "Account.sav").write_bytes(b"account before")
    os.makedirs(s.vault)
    import json
    copy = os.path.join(s.vault, "0.sav")
    with open(copy, "wb") as f:
        f.write(b"account before")
    acc = str(sp / "Account.sav")
    with open(os.path.join(s.vault, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump({acc: {"copy": copy, "size": 1, "mtime": 0}, "_dirs": []}, f)
    (sp / "Account.sav").write_bytes(b"account after the crash")
    s.recover_leftover()
    assert (sp / "Account.sav").read_bytes() == b"account after the crash"


def test_guard_leaves_untouched_files_alone(tmp_path):
    s = _tree(tmp_path)
    s.guard_on()
    assert s.guard_check() == []


def test_guard_survives_restart_and_off_cleans_up(tmp_path):
    s = _tree(tmp_path)
    s.guard_on()
    sp = tmp_path / "SaveGames" / SID
    (sp / f"{SID}_AutoSave_0.sav").write_bytes(b"coop wrote here")
    s2 = saves.Saves(str(tmp_path / "SaveGames" / "Coop"))
    assert s2.recover_leftover()
    assert (sp / f"{SID}_AutoSave_0.sav").read_bytes() == b"the player's autosave"
    assert not (tmp_path / saves.STORE / ".guard").exists()
    assert s2.recover_leftover() == []


def test_worlds_are_outside_savegames_between_sessions(tmp_path):
    s = _tree(tmp_path)
    coop = tmp_path / "SaveGames" / "Coop"
    assert not coop.exists()
    # The guest receives a new client copy before the session starts.
    coop.mkdir()
    (coop / "_client.sav").write_bytes(b"new copy")
    s.guard_on()
    assert (coop / "a.sav").read_bytes() == b"a"
    assert (coop / "_client.sav").read_bytes() == b"new copy"
    assert [n for n, _ in s.worlds()] == ["a"]
    (coop / "a.sav").write_bytes(b"a saved")
    backups = tmp_path / "SaveGameBackups" / "Coop"
    backups.mkdir(parents=True)
    (backups / "a_2026.sav").write_bytes(b"the game's copy")
    s.guard_off()
    assert not coop.exists()
    assert not backups.exists()
    store = tmp_path / saves.STORE
    assert (store / "a.sav").read_bytes() == b"a saved"
    assert (store / "_client.sav").read_bytes() == b"new copy"
    assert (store / saves.BACKUPS / "a_2026.sav").exists()
    assert [n for n, _ in s.worlds()] == ["a"]


def test_leftover_session_moves_worlds_out_and_old_vault_along(tmp_path):
    s = _tree(tmp_path)
    s.guard_on()
    sp = tmp_path / "SaveGames" / SID
    (sp / f"{SID}_1.sav").write_bytes(b"written in coop")
    s2 = saves.Saves(str(tmp_path / "SaveGames" / "Coop"))
    s2.recover_leftover()
    assert (sp / f"{SID}_1.sav").read_bytes() == b"sp1"
    assert not (tmp_path / "SaveGames" / "Coop").exists()
    assert (tmp_path / saves.STORE / "a.sav").exists()


def test_move_all_skips_a_file_the_other_coopnet_moved(tmp_path, monkeypatch):
    src, dst = tmp_path / "src", tmp_path / "dst"
    src.mkdir()
    (src / "a.sav").write_text("a")
    (src / "b.sav").write_text("b")
    real = os.replace

    def racing(a, b):
        if a.endswith("a.sav"):
            os.remove(a)
            raise FileNotFoundError(a)
        real(a, b)

    monkeypatch.setattr(saves.os, "replace", racing)
    saves._move_all(str(src), str(dst))
    assert (dst / "b.sav").read_text() == "b"


def test_guard_on_full_disk_leaves_no_half_vault(tmp_path, monkeypatch):
    s = _tree(tmp_path)
    real = saves.shutil.copy2
    calls = []

    def copy2(src, dst, *a, **k):
        calls.append(src)
        if len(calls) == 2:
            raise OSError(28, "No space left on device")
        return real(src, dst, *a, **k)

    monkeypatch.setattr(saves.shutil, "copy2", copy2)
    try:
        s.guard_on()
        assert False, "guard_on should raise"
    except OSError:
        pass
    assert not os.path.exists(s.vault)
    assert not s.in_session


def test_prune_keeps_newest_autosaves_of_all_worlds(tmp_path):
    s = _tree(tmp_path)
    store = tmp_path / saves.STORE
    backups = store / saves.BACKUPS
    backups.mkdir()
    names = [f"Auto-Slot{i % 2 + 1}-20261130-1800{i:02d}" for i in range(7)]
    for i, n in enumerate(names):
        p = store / f"{n}.sav"
        p.write_bytes(b"x")
        os.utime(p, (1000 + i, 1000 + i))
        (backups / f"{n}_2026-11-30_18_00_00.sav").write_bytes(b"b")
    (backups / "Slot1_2026-11-30_18_00_00.sav").write_bytes(b"b")
    gone = s.prune_autosaves(5)
    assert sorted(gone) == sorted(names[:2])
    left = [n for n, _ in s.worlds()]
    assert "a" in left and all(n in left for n in names[2:])
    assert sorted(os.listdir(backups)) == sorted([f"{n}_2026-11-30_18_00_00.sav" for n in names[2:]] + ["Slot1_2026-11-30_18_00_00.sav"])


def _vaults_aside(tmp_path):
    trash = tmp_path / saves.STORE / saves.TRASH
    return sorted(p.name for p in trash.iterdir() if p.name.startswith("guard_")) if trash.exists() else []


def test_broken_manifest_sets_the_vault_aside(tmp_path):
    for i, broken in enumerate((b"", b'{"C:/x": {"copy": "C:/', b"[]", b'{"a": 1}', b'{"_dirs": 5}')):
        base = tmp_path / str(i)
        base.mkdir()
        s = _tree(base)
        s.guard_on()
        (base / saves.STORE / saves.VAULT / "manifest.json").write_bytes(broken)
        s2 = saves.Saves(str(base / "SaveGames" / "Coop"))
        assert s2.guard_check() == []
        assert not (base / saves.STORE / saves.VAULT).exists()
        aside = _vaults_aside(base)
        assert len(aside) == 1
        assert (base / saves.STORE / saves.TRASH / aside[0] / "manifest.json").read_bytes() == broken
        assert s2.recover_leftover() == []


def test_guard_on_builds_a_fresh_vault_after_a_broken_one(tmp_path):
    s = _tree(tmp_path)
    s.guard_on()
    (tmp_path / saves.STORE / saves.VAULT / "manifest.json").write_bytes(b'{"_dirs": [')
    s2 = saves.Saves(str(tmp_path / "SaveGames" / "Coop"))
    s2.guard_on()
    assert len(_vaults_aside(tmp_path)) == 1
    sp = tmp_path / "SaveGames" / SID
    time.sleep(0.05)
    (sp / f"{SID}_AutoSave_0.sav").write_bytes(b"coop wrote here")
    assert s2.guard_check()
    assert (sp / f"{SID}_AutoSave_0.sav").read_bytes() == b"the player's autosave"


def test_manifest_cut_mid_write_is_never_left(tmp_path, monkeypatch):
    # As a crash or power loss while writing: the half manifest must not be
    # the vault's (the clean-up after the error never runs then).
    s = _tree(tmp_path)

    def dump(obj, f):
        f.write('{"C:/x": {"co')
        raise OSError(5, "I/O error")
    monkeypatch.setattr(saves.json, "dump", dump)
    monkeypatch.setattr(saves.shutil, "rmtree", lambda *a, **k: None)
    try:
        s.guard_on()
        assert False, "guard_on should raise"
    except OSError:
        pass
    assert not (tmp_path / saves.STORE / saves.VAULT / "manifest.json").exists()


def test_guard_on_with_a_vault_and_a_file_held_open(tmp_path, monkeypatch):
    s = _tree(tmp_path)
    s.guard_on()
    s2 = saves.Saves(str(tmp_path / "SaveGames" / "Coop"))

    def held():
        raise PermissionError(32, "The process cannot access the file")
    monkeypatch.setattr(s2, "guard_check", held)
    s2.guard_on()       # the periodic check tries again
    assert s2.in_session


def _game_writes_during_copy(monkeypatch, times):
    """copy2 that lets the game rewrite the source right after copying it,
    the first `times` copies of the autosave."""
    real = saves.shutil.copy2
    left = [times]

    def copy2(src, dst, *a, **k):
        out = real(src, dst, *a, **k)
        if left[0] > 0 and src.endswith("_AutoSave_0.sav"):
            left[0] -= 1
            with open(src, "wb") as f:
                f.write(b"the game wrote again %d" % left[0])
            t = os.stat(src).st_mtime + 10 + left[0]
            os.utime(src, (t, t))
        return out

    monkeypatch.setattr(saves.shutil, "copy2", copy2)


def test_guard_on_copies_again_when_the_game_writes_during_the_copy(tmp_path, monkeypatch):
    s = _tree(tmp_path)
    _game_writes_during_copy(monkeypatch, 1)
    s.guard_on()
    monkeypatch.undo()
    auto = tmp_path / "SaveGames" / SID / f"{SID}_AutoSave_0.sav"
    # The vault holds what the manifest describes: a later change is undone
    # to the state the session started with, not to a torn or older copy.
    assert s.guard_check() == []
    auto.write_bytes(b"coop wrote here")
    assert s.guard_check() == [str(auto)]
    assert auto.read_bytes() == b"the game wrote again 0"


def test_guard_on_refuses_a_file_that_never_settles(tmp_path, monkeypatch):
    import pytest
    s = _tree(tmp_path)
    _game_writes_during_copy(monkeypatch, 100)
    with pytest.raises(OSError):
        s.guard_on()
    assert not os.path.exists(s.vault)
    assert not s.in_session


def _gone(monkeypatch, word):
    """getmtime as if the file named with `word` vanished after listdir."""
    real = saves.os.path.getmtime

    def getmtime(path):
        if word in os.path.basename(path):
            raise FileNotFoundError(2, "gone", path)
        return real(path)

    monkeypatch.setattr(saves.os.path, "getmtime", getmtime)


def test_worlds_skip_a_file_removed_while_listing(tmp_path, monkeypatch):
    s = _tree(tmp_path)
    (tmp_path / saves.STORE / "b.sav").write_bytes(b"b")
    _gone(monkeypatch, "b.sav")
    assert [n for n, _ in s.worlds()] == ["a"]


def test_sp_slots_skip_a_file_removed_while_listing(tmp_path, monkeypatch):
    s = _tree(tmp_path)
    _gone(monkeypatch, f"{SID}_1.sav")
    assert [n for n, _ in s.sp_slots()] == [0, 5]


def test_sp_slots_skip_a_folder_removed_while_listing(tmp_path, monkeypatch):
    s = _tree(tmp_path)
    real = saves.os.listdir

    def listdir(path):
        if os.path.basename(path) == SID:
            raise FileNotFoundError(2, "gone", path)
        return real(path)

    monkeypatch.setattr(saves.os, "listdir", listdir)
    assert s.sp_slots() == []


def test_old_folder_names_are_moved_to_the_new_ones(tmp_path):
    # Folders from before 0.3.31 keep their contents when they get the new name.
    s = _tree(tmp_path)
    store = tmp_path / saves.STORE
    (store / ".borttagna").mkdir()
    (store / ".borttagna" / "a_20261101_120000.sav").write_bytes(b"deleted world")
    (store / ".kopior").mkdir()
    (store / ".kopior" / "a_20261102_130000.sav").write_bytes(b"game backup")
    saves.Saves(str(tmp_path / "SaveGames" / "Coop"))
    assert not (store / ".borttagna").exists()
    assert not (store / ".kopior").exists()
    assert (store / saves.TRASH / "a_20261101_120000.sav").read_bytes() == b"deleted world"
    assert (store / saves.BACKUPS / "a_20261102_130000.sav").read_bytes() == b"game backup"


def test_old_and_new_folder_together_end_up_in_the_new_folder(tmp_path):
    s = _tree(tmp_path)
    store = tmp_path / saves.STORE
    (store / ".borttagna").mkdir()
    (store / ".borttagna" / "old.sav").write_bytes(b"from the old folder")
    (store / saves.TRASH).mkdir()
    (store / saves.TRASH / "new.sav").write_bytes(b"from the new folder")
    saves.Saves(str(tmp_path / "SaveGames" / "Coop"))
    assert not (store / ".borttagna").exists()
    assert (store / saves.TRASH / "old.sav").read_bytes() == b"from the old folder"
    assert (store / saves.TRASH / "new.sav").read_bytes() == b"from the new folder"


def test_old_client_copy_moves_to_the_new_name_or_loses_to_it(tmp_path):
    # "_klient.sav" becomes the new client name when that one is free...
    base = tmp_path / "a"
    store = base / saves.STORE
    store.mkdir(parents=True)
    (store / "_klient.sav").write_bytes(b"old client copy")
    saves.Saves(str(base / "SaveGames" / "Coop"))
    assert not (store / "_klient.sav").exists()
    assert (store / (saves.CLIENT + ".sav")).read_bytes() == b"old client copy"
    # ...but a copy already under the new name keeps its content.
    base = tmp_path / "b"
    store = base / saves.STORE
    store.mkdir(parents=True)
    (store / "_klient.sav").write_bytes(b"old client copy")
    (store / (saves.CLIENT + ".sav")).write_bytes(b"new client copy")
    saves.Saves(str(base / "SaveGames" / "Coop"))
    assert (store / (saves.CLIENT + ".sav")).read_bytes() == b"new client copy"


def test_vault_under_the_old_name_still_undoes_a_cut_off_session(tmp_path):
    import json
    s = _tree(tmp_path)
    sp = tmp_path / "SaveGames" / SID
    store = tmp_path / saves.STORE
    # A vault built by hand under the old name, in the shape guard_on writes:
    # the manifest's "copy" holds the old absolute path inside ".vakt".
    old_vault = store / ".vakt"
    old_vault.mkdir()
    copy = old_vault / "0.sav"
    copy.write_bytes(b"slot 1 before the cut off session")
    slot = sp / f"{SID}_1.sav"
    st = os.stat(copy)
    manifest = {str(slot): {"copy": str(copy), "size": st.st_size, "mtime": st.st_mtime}, "_dirs": []}
    (old_vault / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    time.sleep(0.05)
    slot.write_bytes(b"written after the session was cut off")
    s2 = saves.Saves(str(tmp_path / "SaveGames" / "Coop"))
    assert s2.recover_leftover()
    assert slot.read_bytes() == b"slot 1 before the cut off session"
    assert not (store / ".vakt").exists()
    assert not (store / saves.VAULT).exists()
