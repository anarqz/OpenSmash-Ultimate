"""SmashMP's PS5 app as players get it: SmashMP-PS5-PPSA96505.zip, the PPSA96505/ folder of tools/ps5/build_launcher.py --out.

It holds none of the game: the console builds the game from the player's own files on first launch. This refuses a zip
with anything of the game in it (Switch packages, programs, keys, romfs/exefs content) or anything build_launcher.py
puts only in private builds (startup-check.img, game objects). The setup checks every zip it installs with it, and the
release checks the zip it attaches:

    python tools/ps5/installer/playerzip.py ZIP             says what is wrong with a player zip; exit 1 then
    python tools/ps5/installer/playerzip.py --make OUT ZIP  ZIP from OUT/PPSA96505 (build_launcher.py's --out), checked
"""
from __future__ import annotations

import hashlib
import json
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

try:
    from console import Problem
except ImportError:         # run as a script from elsewhere
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from console import Problem

TITLE = "PPSA96505"
ASSET = f"SmashMP-PS5-{TITLE}.zip"
NEEDED = ("eboot.bin", "sce_sys/param.json")
# The game's own files, by name: packages, programs, keys and tickets, its resource archive; and archives, which could
# hold any of them
GAME_SUFFIXES = (".nca", ".ncz", ".nsp", ".nsz", ".xci", ".xcz", ".nso", ".nro", ".nrr", ".npdm", ".keys", ".tik",
                 ".arc", ".zip", ".7z", ".rar")
GAME_FOLDERS = ("romfs", "exefs")
# What build_launcher.py makes only for a private build: the local execution test, game objects linked in, their list
PRIVATE = ("startup-check.img", "linked-roster.json")
ALLOWED_OBJECTS = ("ssu-interface.o",)      # the console build's interface tables, made from the runtime (no game code)
# The game's own files, by their first bytes (offset, bytes, what)
MAGIC = ((0, b"NSO0", "a Switch program"), (0x10, b"NRO0", "a Switch program"), (0, b"PFS0", "a Switch package"),
         (0, b"HFS0", "a game card partition"), (0x100, b"HEAD", "a game card image"), (0, b"NCA3", "a Switch content archive"),
         (0, b"PK\x03\x04", "an archive"), (0, b"7z\xbc\xaf\x27\x1c", "an archive"), (0, b"Rar!", "an archive"))


@dataclass(frozen=True)
class Entry:
    path: str               # under PPSA96505/
    size: int
    crc: int
    info: zipfile.ZipInfo


def name_problem(path: str) -> str | None:
    """Why a file of this name can't be in the player zip, None when it can."""
    p = PurePosixPath(path)
    low = [part.lower() for part in p.parts]
    name = low[-1]
    if any(part in GAME_FOLDERS for part in low):
        return "game content (romfs/exefs)"
    if name.endswith(GAME_SUFFIXES):
        return "a file of the game, or an archive that could hold one"
    if name in PRIVATE:
        return "only for private builds"
    if name.endswith(".o") and path not in ALLOWED_OBJECTS:
        return "a compiled object: private builds link the game's objects"
    return None


def problems(path) -> list[str]:
    """What is wrong with a player zip, [] for nothing."""
    out = []
    try:
        z = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as e:
        return [f"not a zip ({e})"]
    with z:
        names = set()
        for info in z.infolist():
            n = info.filename
            if n.startswith("/") or "\\" in n or ".." in PurePosixPath(n).parts or not n.startswith(TITLE + "/"):
                out.append(f"{n}: outside {TITLE}/")
                continue
            if info.is_dir():
                continue
            rel = n[len(TITLE) + 1:]
            names.add(rel)
            if why := name_problem(rel):
                out.append(f"{n}: {why}")
                continue
            with z.open(info) as f:
                head = f.read(0x104)
            for at, magic, what in MAGIC:
                if head[at:at + len(magic)] == magic:
                    out.append(f"{n}: {what}")
                    break
        out += [f"{TITLE}/{n}: missing" for n in NEEDED if n not in names]
    return out


class PlayerZip:
    """A checked player zip: its files, opened one by one to send them."""

    def __init__(self, path):
        self.path = Path(path)
        if bad := problems(self.path):
            raise Problem("The downloaded PS5 app is not what it should be, so it is not installed:\n  " + "\n  ".join(bad[:5])
                          + "\nPlease report it.")
        self.zip = zipfile.ZipFile(self.path)
        self.entries = [Entry(i.filename[len(TITLE) + 1:], i.file_size, i.CRC, i) for i in self.zip.infolist() if not i.is_dir()]

    def close(self) -> None:
        self.zip.close()

    def open(self, entry: Entry):
        """The file, to read and seek in (a transfer goes on from where it stopped)."""
        return self.zip.open(entry.info)

    def title(self) -> tuple[str, str]:
        """(the home screen's name, the app's version) from its param.json."""
        try:
            p = json.loads(self.zip.read(f"{TITLE}/sce_sys/param.json"))
            return p["localizedParameters"]["en-US"]["titleName"], p.get("contentVersion", "")
        except (KeyError, ValueError, TypeError):
            return "SmashStation Ultimate", ""


def make(out: Path, dst: Path) -> str:
    """The player zip from build_launcher.py's output folder, the same bytes for the same files; checked. Returns its
    SHA256SUMS line."""
    folder = Path(out) / TITLE
    if not (folder / "eboot.bin").is_file():
        raise SystemExit(f"no {folder / 'eboot.bin'}: build with tools/ps5/build_launcher.py --out {out} first")
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(dst.name + ".part")
    with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in sorted(p for p in folder.rglob("*") if p.is_file()):
            info = zipfile.ZipInfo(f"{TITLE}/{f.relative_to(folder).as_posix()}", (1980, 1, 1, 0, 0, 0))
            info.compress_type, info.external_attr = zipfile.ZIP_DEFLATED, 0o644 << 16
            z.writestr(info, f.read_bytes())
    if bad := problems(part):
        part.unlink()
        raise SystemExit("not made, it would hold what players must not get:\n  " + "\n  ".join(bad))
    part.replace(dst)
    return f"{hashlib.sha256(dst.read_bytes()).hexdigest()}  {dst.name}"


def main(argv: list[str]) -> int:
    if argv[:1] == ["--make"] and len(argv) == 3:
        print(make(Path(argv[1]), Path(argv[2])))
        return 0
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    bad = problems(argv[0])
    for line in bad:
        print(line, file=sys.stderr)
    print(f"{argv[0]}: {'refused' if bad else 'fine'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
