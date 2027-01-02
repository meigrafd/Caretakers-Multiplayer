"""Builds the release files into dist/. Run by the GitHub Actions release workflow, and by publish.py --dry.

py -3.13 package.py X.Y.Z

UE4SS is not stored in the repo: the official release is downloaded and its SHA-256 checked,
so the installer carries the exact files from github.com/UE4SS-RE/RE-UE4SS.
"""
import hashlib, os, pathlib, shutil, subprocess, sys, tempfile, urllib.request, zipfile

ROOT = pathlib.Path(__file__).resolve().parent
DIST = ROOT / "dist"
UE4SS_URL = "https://github.com/UE4SS-RE/RE-UE4SS/releases/download/v4.0.0/UE4SS_v4.0.0.zip"
UE4SS_SHA256 = "251ad0d1381a241750e036f5918cbf2b5d7ec58ebc608cb2dd09d459d0c81e45"
UE4SS_DIR = ROOT / "installer" / "ue4ss"
SCRIPTS = ROOT / "mod" / "CoopSync" / "Scripts"
COOPNET = ROOT / "mod" / "CoopSync" / "coopnet"
DLLS = ROOT / "mod" / "CoopSync" / "dlls"
FILES = ROOT / "mod" / "CoopSync" / "files.txt"
MOD = "Voyage/Binaries/Win64/ue4ss/Mods/CoopSync"
ISCC = [
    r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    r"C:\Program Files\Inno Setup 6\ISCC.exe",
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Inno Setup 6", "ISCC.exe"),
]


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def fetch_ue4ss():
    cache = pathlib.Path(tempfile.gettempdir()) / UE4SS_URL.rsplit("/", 1)[1]
    if not cache.exists() or sha256(cache) != UE4SS_SHA256:
        print("Downloading", UE4SS_URL)
        urllib.request.urlretrieve(UE4SS_URL, cache)
    if sha256(cache) != UE4SS_SHA256:
        sys.exit(f"UE4SS download does not match the pinned SHA-256: {cache}")
    shutil.rmtree(UE4SS_DIR, ignore_errors=True)
    with zipfile.ZipFile(cache) as z:
        z.extractall(UE4SS_DIR)


def build_coopnet():
    """Nuitka standalone, not PyInstaller: PyInstaller exes got the upload quarantined on Nexus."""
    work = pathlib.Path(tempfile.gettempdir()) / "coopnet-build"
    subprocess.run([sys.executable, "-m", "nuitka", "--standalone", "--assume-yes-for-downloads",
                    "--windows-console-mode=disable", f"--output-dir={work}", "--output-filename=coopnet.exe",
                    str(ROOT / "coopnet" / "coopnet.py")], check=True)
    shutil.rmtree(COOPNET, ignore_errors=True)
    shutil.copytree(work / "coopnet.dist", COOPNET)
    # The joining guest's picture (loading.lua). In this folder: the update from the host takes
    # only .lua files for Scripts, in the builds that are out as well (hostupdate.ALLOWED).
    shutil.copy2(ROOT / "coopnet" / "loading.jpg", COOPNET)
    # CI passes the bug report webhook as a secret; it is never in the repo.
    if os.environ.get("REPORT_WEBHOOK"):
        (COOPNET / "webhook.txt").write_text(os.environ["REPORT_WEBHOOK"].strip(), encoding="utf-8")


def build_native():
    """CoopSync's DLL (native/), linked against the UE4SS release just fetched."""
    sys.path.insert(0, str(ROOT / "native"))
    import build
    shutil.rmtree(DLLS, ignore_errors=True)
    build.build(UE4SS_DIR / "ue4ss" / "UE4SS.dll", DLLS)


def mod_files():
    """{path below the mod folder: the file here} of everything that makes up
    the mod. Without webhook.txt: a secret that only comes with a release."""
    files = {f"Scripts/{p.name}": p for p in SCRIPTS.glob("*.lua")}
    files.update({f"coopnet/{p.relative_to(COOPNET).as_posix()}": p for p in COOPNET.rglob("*")
                  if p.is_file() and p.name != "webhook.txt"})
    files["dlls/main.dll"] = DLLS / "main.dll"
    files["enabled.txt"] = ROOT / "installer" / "enabled.txt"
    return files


def write_files_list(build_id, version):
    """files.txt: what a host may hand to a guest of another build, and what
    the guest checks it against (coopnet/hostupdate.py)."""
    sys.path.insert(0, str(ROOT / "coopnet"))
    import hostupdate
    text = hostupdate.write_list(build_id, version, sha256(UE4SS_DIR / "ue4ss" / "UE4SS.dll"),
                                 {name: sha256(p) for name, p in mod_files().items()})
    FILES.write_text(text, encoding="utf-8", newline="\n")


def build_installer(version):
    iscc = next((p for p in ISCC if os.path.exists(p)), None)
    if not iscc:
        sys.exit("Inno Setup (ISCC.exe) not found")
    subprocess.run([iscc, f"/DAppVersion={version}", str(ROOT / "installer" / "caretakerz.iss")], check=True)
    return DIST / f"Caretakers-Multiplayer-Setup-{version}.exe"


def write_mod(z):
    for p in SCRIPTS.glob("*.lua"):
        z.write(p, f"{MOD}/Scripts/{p.name}")
    for p in COOPNET.rglob("*"):
        if p.is_file():
            z.write(p, f"{MOD}/coopnet/{p.relative_to(COOPNET).as_posix()}")
    z.write(DLLS / "main.dll", f"{MOD}/dlls/main.dll")
    z.write(FILES, f"{MOD}/files.txt")
    z.write(ROOT / "installer" / "enabled.txt", f"{MOD}/enabled.txt")


def build_zip(version):
    """The mod only, laid out to extract into the game folder. UE4SS is installed separately from its official release."""
    path = DIST / f"Caretakers-Multiplayer-{version}-manual.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        write_mod(z)
        # Turns on the in-game updater; the Nexus zip leaves it out (Nexus forbids updaters).
        z.writestr(f"{MOD}/update.ini", f"[update]\nversion={version}\n")
    return path


def build_nexus_zip(version):
    path = DIST / f"Caretakers-Multiplayer-{version}-nexus.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        write_mod(z)
    return path


def build_setup_zip(setup):
    """The installer in a zip, for sharing where a bare .exe is blocked. Not a release asset."""
    path = setup.with_suffix(".zip")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(setup, setup.name)
    return path


def write_sums(files):
    path = DIST / "SHA256SUMS.txt"
    path.write_text("".join(f"{sha256(f)}  {f.name}\n" for f in files), encoding="ascii")
    return path


def main(version):
    DIST.mkdir(exist_ok=True)
    # Shown on the Multiplayer page.
    (SCRIPTS / "release.lua").write_text(f'return "{version}"\n', encoding="ascii")
    # Which build this is (lobby.lua refuses a guest of another one): the
    # version, every script as it is shipped, and the sources of coopnet and
    # of the DLL (the built files differ from one build run to the next).
    h = hashlib.sha256(version.encode("ascii"))
    root = pathlib.Path(__file__).resolve().parent
    parts = [f for f in sorted(SCRIPTS.glob("*.lua")) if f.name != "buildid.lua"]
    parts += [f for f in sorted((root / "coopnet").glob("*.py")) if not f.name.startswith(("test_", "conftest"))]
    parts += sorted(f for f in (root / "native" / "src").iterdir() if f.is_file())
    for f in parts:
        h.update(f.name.encode("ascii") + b"\0" + f.read_bytes().replace(b"\r\n", b"\n"))
    build_id = h.hexdigest()[:12]
    (SCRIPTS / "buildid.lua").write_text(f'return "{build_id}"\n', encoding="ascii")
    fetch_ue4ss()
    build_native()
    build_coopnet()
    write_files_list(build_id, version)
    files = [build_installer(version), build_zip(version)]
    files.append(write_sums(files))
    nexus = build_nexus_zip(version)
    setup_zip = build_setup_zip(files[0])
    for f in files + [nexus, setup_zip]:
        print("Built:", f)
    return files


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
