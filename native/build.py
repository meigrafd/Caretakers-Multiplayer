"""Builds the CoopSyncNative test mod into out/CoopSyncNative.

    py -3 build.py <path to the installed UE4SS.dll>

Needs the MSVC build tools, nothing else. The DLL links against names listed in
src/ue4ss.def; every one of them must be in the given UE4SS.dll.
"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
MOD = OUT / "CoopSyncNative"
FLAGS = "/nologo /std:c++latest /O2 /MD /EHsc /W4 /wd4324 /utf-8 /DNDEBUG /DNOMINMAX /DWIN32_LEAN_AND_MEAN".split()


def msvc_env():
    where = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft Visual Studio/Installer/vswhere.exe"
    root = subprocess.check_output([where, "-latest", "-products", "*", "-property", "installationPath"], text=True).strip()
    vcvars = Path(root) / "VC/Auxiliary/Build/vcvars64.bat"
    env = dict(os.environ, PATH=f"{where.parent};{os.environ['PATH']}")  # vcvars64 looks for vswhere
    out = subprocess.check_output(f'"{vcvars}" >nul && set', shell=True, text=True, errors="replace", env=env)
    return dict(line.split("=", 1) for line in out.splitlines() if "=" in line)


ENV = msvc_env()


def run(*args, cwd=OUT):
    tool = shutil.which(args[0], path=ENV.get("Path") or ENV.get("PATH"))
    done = subprocess.run([tool, *map(str, args[1:])], cwd=cwd, env=ENV, capture_output=True, text=True, errors="replace")
    if done.returncode:
        sys.exit(done.stdout + done.stderr)
    return done.stdout


def exports(dll):
    return set(re.findall(r"^\s+\d+\s+[0-9A-F]+\s+[0-9A-F]{8}\s+(\S+)", run("dumpbin", "/nologo", "/exports", dll), re.M))


def wanted():
    return (HERE / "src/ue4ss.def").read_text().split("EXPORTS")[1].split()


def build(ue4ss_dll):
    OUT.mkdir(exist_ok=True)
    missing = set(wanted()) - exports(ue4ss_dll)
    if missing:
        sys.exit("This UE4SS.dll lacks:\n" + "\n".join(sorted(missing)))
    run("lib", "/nologo", "/machine:x64", f"/def:{HERE / 'src/ue4ss.def'}", "/out:ue4ss.lib")
    run("cl", *FLAGS, "/LD", HERE / "src/main.cpp", "/Fe:main.dll", "/link", "ue4ss.lib")
    shutil.rmtree(MOD, ignore_errors=True)
    shutil.copytree(HERE / "probe", MOD, ignore=shutil.ignore_patterns("__pycache__"))
    (MOD / "dlls").mkdir()
    shutil.copy(OUT / "main.dll", MOD / "dlls")
    shutil.copy(HERE / "ring.py", MOD)
    (MOD / "enabled.txt").touch()
    print(f"Built {MOD}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    build(Path(sys.argv[1]).resolve())
