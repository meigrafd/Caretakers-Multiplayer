"""Multiplayer worlds, imports from singleplayer slots, and the guard that keeps
a multiplayer session from changing singleplayer files.

Between sessions the worlds live in Saved/CoopWorlds, outside SaveGames, so
singleplayer never sees them: the game's "last save" (Continue) picked the
multiplayer client copy (2026-11-19). A session moves them into SaveGames/Coop,
where the game loads and saves them as slot "Coop/<name>", and its end moves
them out again, with the backups the game made of them.

The game's autosave writes <steamid>/<steamid>_AutoSave_N.sav and rotates
SaveGameBackups/<steamid>/, and its save menu writes the numbered singleplayer
slots. The guard copies all those files to CoopWorlds/.guard when a session
starts and puts them back whenever they change. The copy lives on disk so a
crash mid-session can be undone the next time coopnet starts.

Until 0.3.30 the folders and the client copy had Swedish names (OLD_NAMES);
what is found under an old name is moved to the new one at every start."""
import json
import os
import re
import shutil
import time
import log

CLIENT = "_client"
VAULT = ".guard"
TRASH = ".deleted"
BACKUPS = ".backups"
# new name -> the name until 0.3.30
OLD_NAMES = {VAULT: ".vakt", TRASH: ".borttagna", BACKUPS: ".kopior", CLIENT + ".sav": "_klient.sav"}
STORE = "CoopWorlds"
# The mod's periodic saves: Auto-<world>-<yyyymmdd>-<hhmmss> (lobby.lua).
AUTO = re.compile(r"Auto-.+-\d{8}-\d{6}$")
# The game's account save (VoyageAccountSave) is not a world: it holds what follows
# the player between worlds and is written during multiplayer too. The guard put it
# back over and over in Steam players' sessions (reports 2026-12-02..07), undoing
# that progress. It and the game's backups of it are left alone.
ACCOUNT = re.compile(r"Account(_[\d_-]+)?\.sav$", re.I)


def _account(path):
    return bool(ACCOUNT.match(os.path.basename(path)))


def _move_all(src, dst, skip=()):
    """Moves everything in src into dst, replacing files of the same name."""
    if not os.path.isdir(src):
        return
    os.makedirs(dst, exist_ok=True)
    # On the test bench both games' coopnet share the folder; the other one may
    # have moved it away between the check and the listing.
    try:
        names = os.listdir(src)
    except FileNotFoundError:
        return
    for f in names:
        if f in skip:
            continue
        a, b = os.path.join(src, f), os.path.join(dst, f)
        if os.path.isdir(a):
            _move_all(a, b)
            shutil.rmtree(a, ignore_errors=True)
        else:
            # Moved by the other coopnet in the meantime (both start together on
            # the bench and in split screen; one died here, 2026-11-21).
            try:
                os.replace(a, b)
            except FileNotFoundError:
                pass


class Saves:
    def __init__(self, coop_dir, store_dir=None):
        self.coop = coop_dir
        self.root = os.path.dirname(coop_dir)
        saved = os.path.dirname(self.root)
        self.backup_root = os.path.join(saved, "SaveGameBackups")
        self.store = store_dir or os.path.join(saved, STORE)
        self.vault = os.path.join(self.store, VAULT)
        self.in_session = False
        os.makedirs(self.store, exist_ok=True)
        # The guard's copy lived in Coop/ before the worlds moved out.
        for name in (VAULT, OLD_NAMES[VAULT]):
            old_vault = os.path.join(coop_dir, name)
            if os.path.isdir(old_vault) and not os.path.isdir(self.vault):
                shutil.move(old_vault, self.vault)
        self._rename_old()

    def _rename_old(self):
        """Moves what still has a name from before 0.3.31 to its new name: the
        guard's vault (a session cut off under the old version is still undone
        from it), the deleted worlds, the game's backups and the client copy.
        Nothing is deleted; what cannot be moved now stays for the next start."""
        for d in (self.store, self.coop):
            for new, old in OLD_NAMES.items():
                a, b = os.path.join(d, old), os.path.join(d, new)
                try:
                    if os.path.isdir(a):
                        if new == VAULT and os.path.isdir(b):
                            continue    # two vaults: the new one counts, the old one is kept as it is
                        _move_all(a, b)
                        shutil.rmtree(a, ignore_errors=True)
                    elif os.path.isfile(a) and not os.path.exists(b):
                        os.replace(a, b)
                except OSError as e:
                    log.warn(f"{a} could not be renamed to {new}: {e}")

    def cur(self):
        """Where the worlds are now: SaveGames/Coop during a session, else the store."""
        return self.coop if self.in_session else self.store

    def _ids(self):
        if not os.path.isdir(self.root):
            return []
        return [d for d in os.listdir(self.root) if d.isdigit() and os.path.isdir(os.path.join(self.root, d))]

    def worlds(self):
        out = []
        d = self.cur()
        for f in os.listdir(d) if os.path.isdir(d) else []:
            name, ext = os.path.splitext(f)
            if ext == ".sav" and name != CLIENT:
                # Removed or moved since listdir (the game, the other coopnet):
                # an error here ended coopnet.
                try:
                    out.append((name, os.path.getmtime(os.path.join(d, f))))
                except OSError:
                    continue
        return sorted(out, key=lambda w: -w[1])

    def sp_slots(self):
        out = []
        for sid in self._ids():
            try:
                names = os.listdir(os.path.join(self.root, sid))
            except OSError:
                continue
            for f in names:
                m = re.fullmatch(re.escape(sid) + r"_(\d+)\.sav", f)
                if m:
                    try:
                        out.append((int(m.group(1)), os.path.getmtime(os.path.join(self.root, sid, f))))
                    except OSError:
                        continue
        return sorted(out)

    def import_slot(self, index, target=None):
        """Copies singleplayer slot `index` into the coop worlds. With `target`
        (a coop slot such as Slot3, picked in the menu) under that name, which
        must not exist yet; otherwise under a dated name."""
        for sid in self._ids():
            src = os.path.join(self.root, sid, f"{sid}_{index}.sav")
            if os.path.isfile(src):
                if target:
                    dst = self._path(target.strip())
                    if os.path.exists(dst):
                        raise FileExistsError(f"{target.strip()} already exists")
                    shutil.copy2(src, dst)
                    return target.strip()
                base = time.strftime("%Y-%m-%d_%H%M") + "_import"
                name, n = base, 2
                while os.path.exists(os.path.join(self.cur(), name + ".sav")):
                    name, n = f"{base}{n}", n + 1
                shutil.copy2(src, os.path.join(self.cur(), name + ".sav"))
                return name
        raise FileNotFoundError(f"slot {index} does not exist")

    def _path(self, name):
        """The file of a world, after checking the name cannot leave Coop/."""
        if name == CLIENT or not re.fullmatch(r'[^\\/:*?"<>|.][^\\/:*?"<>|]*', name):
            raise ValueError(f"invalid name {name!r}")
        return os.path.join(self.cur(), name + ".sav")

    def _existing(self, name):
        path = self._path(name)
        if not os.path.isfile(path):
            raise FileNotFoundError(f"{name} does not exist")
        return path

    def rename(self, old, new):
        src, dst = self._existing(old), self._path(new.strip())
        if os.path.exists(dst):
            raise FileExistsError(f"{new} already exists")
        os.rename(src, dst)

    def delete(self, name):
        """Moves a world to CoopWorlds/.deleted instead of erasing it, so a wrong
        click can be undone by hand."""
        src = self._existing(name)
        trash = os.path.join(self.store, TRASH)
        os.makedirs(trash, exist_ok=True)
        shutil.move(src, os.path.join(trash, f"{name}_{time.strftime('%Y%m%d_%H%M%S')}.sav"))

    def prune_autosaves(self, keep):
        """Keeps the newest `keep` autosaves of all worlds together (user 2026-11-30);
        older ones go, with the game's backups of them. Returns the names removed."""
        autos = [(n, t) for n, t in self.worlds() if AUTO.match(n)]
        gone = [n for n, _ in autos[keep:]]
        for name in gone:
            os.remove(os.path.join(self.cur(), name + ".sav"))
            for d in (os.path.join(self.backup_root, "Coop"), os.path.join(self.store, BACKUPS)):
                if os.path.isdir(d):
                    for f in os.listdir(d):
                        if f.startswith(name + "_"):
                            os.remove(os.path.join(d, f))
        return gone

    # --- guard -----------------------------------------------------------

    def _watched(self):
        """Absolute paths of every file the guard protects, as they are now."""
        files = []
        for sid in self._ids():
            d = os.path.join(self.root, sid)
            # Every singleplayer file: the game's own save menu writes numbered
            # slots, and the autosave always goes to AutoSave_N.
            files += [os.path.join(d, f) for f in os.listdir(d) if f.endswith(".sav")]
            b = os.path.join(self.backup_root, sid)
            if os.path.isdir(b):
                files += [os.path.join(b, f) for f in os.listdir(b)]
        return [f for f in files if not _account(f)]

    def _watched_dirs(self):
        dirs = []
        for sid in self._ids():
            dirs.append((os.path.join(self.root, sid), ".sav"))
            dirs.append((os.path.join(self.backup_root, sid), ""))
        return dirs

    def guard_on(self):
        mpath = os.path.join(self.vault, "manifest.json")
        if os.path.exists(mpath):
            try:
                self.guard_check()
            except OSError as e:
                # A file held open (a virus scanner, a cloud client): the
                # guard stays on and its periodic check gets it.
                log.info(f"guard waiting: {e}")
        if not os.path.exists(mpath):
            # None yet, or a broken one guard_check set aside.
            os.makedirs(self.vault, exist_ok=True)
            manifest = {}
            try:
                for i, path in enumerate(self._watched()):
                    copy = os.path.join(self.vault, f"{i}.sav")
                    st = self._settled_copy(path, copy)
                    manifest[path] = {"copy": copy, "size": st.st_size, "mtime": st.st_mtime}
                manifest["_dirs"] = self._watched_dirs()
                # Written whole or not at all: a manifest cut short by a crash
                # or a power loss stopped every later start.
                tmp = mpath + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(manifest, f)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp, mpath)
            except OSError:
                # A half vault without its manifest would only fill the disk further
                # (full disk, WinError 112, user report 2026-11-26).
                shutil.rmtree(self.vault, ignore_errors=True)
                raise
        # The client copy is not moved in: the guest has just received a new one.
        _move_all(self.store, self.coop, skip=(VAULT, TRASH, BACKUPS, CLIENT + ".sav"))
        self.in_session = True

    @staticmethod
    def _settled_copy(path, copy, tries=3):
        """Copies `path` to `copy` and returns its stat, the same before and
        after the copy. The game writing the file meanwhile left a vault copy
        older (or torn) than the manifest, and a later check put that back.
        A file that never settles raises OSError: the session is refused
        rather than the file left out (the check would then set it aside)."""
        for _ in range(tries):
            before = os.stat(path)
            shutil.copy2(path, copy)
            after = os.stat(path)
            if (before.st_size, before.st_mtime) == (after.st_size, after.st_mtime):
                return after
        raise OSError(f"{path} changed while being copied")

    def _set_aside(self, path):
        """Nothing the guard replaces or removes is deleted: a vault left by a killed
        session (test bench) once erased a singleplayer save made after it on the
        next start (2026-11-24). It goes to CoopWorlds/.deleted/singleplayer."""
        dst = os.path.join(self.store, TRASH, "singleplayer")
        os.makedirs(dst, exist_ok=True)
        os.replace(path, os.path.join(dst, f"{time.strftime('%Y%m%d_%H%M%S')}_{os.path.basename(path)}"))

    @staticmethod
    def _sound(manifest):
        """Whether a manifest has the shape guard_on writes."""
        if not isinstance(manifest, dict) or not isinstance(manifest.get("_dirs"), list):
            return False
        if not all(isinstance(d, list) and len(d) == 2 and all(isinstance(x, str) for x in d) for d in manifest["_dirs"]):
            return False
        return all(isinstance(info, dict) and isinstance(info.get("copy"), str)
                   and isinstance(info.get("size"), int) and isinstance(info.get("mtime"), (int, float))
                   for path, info in manifest.items() if path != "_dirs")

    def _manifest(self):
        """The vault's manifest, None without one. One that cannot be read
        whole (cut short before writes were atomic, or changed by hand) would
        stop every start: its vault goes to .deleted/guard_<time>, nothing
        is deleted, and the next guard_on builds a fresh one."""
        mpath = os.path.join(self.vault, "manifest.json")
        if not os.path.exists(mpath):
            return None
        try:
            with open(mpath, encoding="utf-8") as f:
                manifest = json.load(f)
        except ValueError:      # not JSON, or not UTF-8
            manifest = None
        if self._sound(manifest):
            return manifest
        trash = os.path.join(self.store, TRASH)
        os.makedirs(trash, exist_ok=True)
        dst, n = os.path.join(trash, f"guard_{time.strftime('%Y%m%d_%H%M%S')}"), 2
        while os.path.exists(dst):
            dst, n = os.path.join(trash, f"guard_{time.strftime('%Y%m%d_%H%M%S')}_{n}"), n + 1
        os.rename(self.vault, dst)
        log.error(f"the guard's manifest could not be read, the vault moved to {dst}")
        return None

    def guard_check(self):
        """Puts protected files back; returns the paths it touched."""
        manifest = self._manifest()
        if manifest is None:
            return []
        dirs = manifest.pop("_dirs")
        touched = []
        for path, info in manifest.items():
            # A vault written before the account save was left alone.
            if _account(path):
                continue
            if os.path.exists(path):
                st = os.stat(path)
                if st.st_size == info["size"] and st.st_mtime == info["mtime"]:
                    continue
                self._set_aside(path)
            # In the vault as it is now: the folder may have been renamed or
            # moved since the manifest was written.
            shutil.copy2(os.path.join(self.vault, os.path.basename(info["copy"])), path)
            touched.append(path)
        for d, marker in dirs:
            if not os.path.isdir(d):
                continue
            for f in os.listdir(d):
                path = os.path.join(d, f)
                if marker in f and path not in manifest and not _account(f):
                    self._set_aside(path)
                    touched.append(path)
        return touched

    def guard_off(self):
        """Ends a session: the worlds, the client copy and the game's backups of them
        leave SaveGames, and the singleplayer guard is dropped."""
        _move_all(self.coop, self.store)
        shutil.rmtree(self.coop, ignore_errors=True)
        _move_all(os.path.join(self.backup_root, "Coop"), os.path.join(self.store, BACKUPS))
        shutil.rmtree(os.path.join(self.backup_root, "Coop"), ignore_errors=True)
        shutil.rmtree(self.vault, ignore_errors=True)
        self.in_session = False

    def recover_leftover(self):
        touched = self.guard_check()
        self.guard_off()
        return touched
