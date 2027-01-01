"""Makes what players get, in build/ps5-setup/dist (the repository's one build folder):

    python tools/ps5/installer/make.py                      SmashMP-PS5-Setup.exe and SmashMP-PS5-Setup.AppImage (from
                                                            Windows the AppImage is made in WSL, with podman there)
    python tools/ps5/installer/make.py --windows            the .exe alone; --linux: the .AppImage alone
    python tools/ps5/installer/make.py --tag vX.Y.Z         setups that install that release, not the latest one
    python tools/ps5/installer/make.py --player-zip OUT     SmashMP-PS5-PPSA96505.zip from tools/ps5/build_launcher.py's
                                                            OUT/PPSA96505, checked (playerzip.py); prints its SHA256SUMS line
    python tools/ps5/installer/make.py --check-zip ZIP      says whether a player zip may be attached to a release

The setups hold no PS5 app and nothing of the game: they download the app from the release and check it against the
release's SHA256SUMS. They do hold tools/nsz.py and what it needs (pycryptodomex, zstandard: requirements.txt), to unpack
a player's compressed package (unpack.py). The .exe needs `pip install pyinstaller`; image/make_appimage.sh brings its own.
"""
import argparse
import hashlib
import shutil
import struct
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OUT = ROOT / "build/ps5-setup"
WORK, DIST = OUT / "work", OUT / "dist"
ICON = ROOT / "tools/ps5/launcher/branding/icon0.png"
MODULES = ("app", "console", "desktop", "gamefiles", "playerzip", "release", "unpack")
TOOLS = ("nsz", "aes_ctr", "objcache", "patient")       # tools/nsz.py and the modules of tools/ it imports
sys.path.insert(0, str(HERE))
import playerzip  # noqa: E402


def release_file(tag: str | None) -> Path | None:
    """release.txt, which the setup reads for the release to install; none: the latest."""
    f = WORK / "release.txt"
    f.unlink(missing_ok=True)
    if tag:
        WORK.mkdir(parents=True, exist_ok=True)
        f.write_text(tag + "\n", encoding="utf-8")
        return f
    return None


def icon() -> Path:
    """A Windows icon holding the PS5 app's own 512-pixel PNG (Windows reads PNG icons since Vista)."""
    png = ICON.read_bytes()
    width, height = struct.unpack(">II", png[16:24])
    dst = WORK / "smashmp.ico"
    dst.write_bytes(struct.pack("<HHH", 0, 1, 1) + struct.pack("<BBBBHHII", width % 256, height % 256, 0, 0, 1, 32, len(png), 22) + png)
    return dst


def windows(tag: str | None) -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    data = [(ICON, "art"), (ROOT / "LICENSE", ".")]
    if f := release_file(tag):
        data.append((f, "."))
    lib = WORK / "tools"        # copies: tools/ itself has a gamefiles.py, which must not take the setup's place
    lib.mkdir(exist_ok=True)
    for m in TOOLS:
        shutil.copy2(ROOT / "tools" / f"{m}.py", lib)
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--log-level", "WARN", "--onefile", "--windowed",
                    "--name", "SmashMP-PS5-Setup", "--icon", str(icon()), "--exclude-module", "PIL", "--exclude-module", "numpy",
                    "--paths", str(lib), *(x for m in TOOLS for x in ("--hidden-import", m)),
                    *(x for f, to in data for x in ("--add-data", f"{f};{to}")),
                    "--distpath", str(DIST), "--workpath", str(WORK), "--specpath", str(WORK), str(HERE / "app.py")], check=True)


def linux(tag: str | None) -> None:
    release_file(tag)
    script = HERE / "image/make_appimage.sh"
    if sys.platform == "win32":
        path = subprocess.run(["wsl.exe", "-u", "root", "-e", "wslpath", "-a", script.as_posix()], check=True,
                              stdout=subprocess.PIPE).stdout.decode().strip()
        subprocess.run(["wsl.exe", "-u", "root", "-e", "bash", path], check=True)
    else:
        subprocess.run(["bash", str(script)], check=True)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--windows", action="store_true")
    p.add_argument("--linux", action="store_true")
    p.add_argument("--tag", help="the release the setups install (default: the latest)")
    p.add_argument("--player-zip", type=Path, metavar="OUT", help="build_launcher.py's --out folder")
    p.add_argument("--check-zip", type=Path, metavar="ZIP")
    a = p.parse_args()
    if a.check_zip:
        sys.exit(playerzip.main([str(a.check_zip)]))
    if a.player_zip:
        print(playerzip.make(a.player_zip, DIST / playerzip.ASSET))
        return
    if not a.linux:
        windows(a.tag)
    if not a.windows:
        linux(a.tag)
    shutil.rmtree(WORK / "SmashMP-PS5-Setup", ignore_errors=True)       # PyInstaller's intermediates: dist/ is what counts
    for f in sorted(DIST.glob("SmashMP-PS5-Setup.*")):
        print(f"{f}: {f.stat().st_size / 1e6:.1f} MB, sha256 {hashlib.sha256(f.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    main()
