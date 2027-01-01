"""A compressed package (.nsz) made plain (.nsp) on this PC, before it goes to the PS5.

The launcher reads the base game and the update in place, a few bytes here and there (tools/ps5/launcher/game_card.py,
archive_program.py). An .nsz's program is one zstd stream from its first byte to its last, so nothing in it can be read
without all that comes before: the PS5 would have to unpack 14 GB itself, in Python, before every read. This PC does it
once instead, in minutes, with tools/nsz.py (the PC game's own reader; no keys: the section keys travel in the .nsz).

The copy goes in the setup's own folder, unpacked/. It is made when the file is first read, so not at all when the PS5
has it already (its size is known from the .nsz's tables). It stays while the setup runs, so that a transfer that stops
goes on without making it again, and is deleted when the installation is done and when the setup starts or closes. DLC
is sent as it is: the launcher reads a compressed DLC package's metadata in place.
"""
from __future__ import annotations

import functools
import os
import shutil
import struct
import sys
import threading
import time
from pathlib import Path

import desktop
from console import Cancelled, Problem, size_text

_path = list(sys.path)
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))    # tools/, from the repository; frozen, nsz is beside this
try:
    import nsz
finally:
    sys.path[:] = _path                                          # tools/ has a gamefiles.py of its own

FOLDER = desktop.HOME / "unpacked"
ROOM = 256 << 20            # left free on the PC's disk beside the copy
DAMAGED = "This compressed package is damaged, or was not copied whole. Copy it again, or choose its plain .nsp."


@functools.lru_cache(maxsize=64)
def _plain_size(path: str, stamp: str) -> int | None:
    """The size of the .nsp a package becomes, None when it is not compressed (it has no .ncz in it)."""
    try:
        with open(path, "rb") as f:
            if f.read(4) != b"PFS0" or not any(name.lower().endswith(".ncz") for name, _o, _n in nsz.pfs0(f)):
                return None
        return nsz.plain_size(path)
    except (ValueError, IndexError, struct.error, UnicodeDecodeError):
        raise Problem(DAMAGED) from None


def plain_size(path: str) -> int | None:
    return _plain_size(path, nsz.stamp_of(path))


def sent_size(path: str) -> int:
    """The size of what goes to the PS5 for this file: its plain copy's when it is compressed."""
    return plain_size(path) or os.path.getsize(path)


def note(path: str) -> str:
    """What a row says of a compressed package, "" of any other file."""
    size = plain_size(path)
    return f"  ·  compressed: unpacked on this PC first, to {size_text(size)}" if size else ""


def clear(folder: Path | None = None) -> None:
    shutil.rmtree(folder or FOLDER, ignore_errors=True)


class Plain:
    """A compressed package as the plain one it becomes, for Console.send_game_files: a file to seek and read."""

    def __init__(self, path: str, say=lambda text: None, cancel: threading.Event | None = None, folder: Path | None = None):
        self.path, self.say, self.cancel, self.folder = path, say, cancel or threading.Event(), folder or FOLDER
        self.name = os.path.splitext(os.path.basename(path))[0] + ".nsp"
        self.size = plain_size(path)
        self.copy = None

    def _watch(self):
        last = [0.0]

        def watch(done: int) -> None:
            if self.cancel.is_set():
                raise Cancelled()
            if time.monotonic() - last[0] > 0.25:
                last[0] = time.monotonic()
                self.say(f"Unpacking {os.path.basename(self.path)} on this PC: {min(99, done * 100 // self.size)}%")
        return watch

    def make(self) -> str:
        """The plain copy's path: made now, unless it is there from this very .nsz."""
        out = self.folder / self.name
        self.folder.mkdir(parents=True, exist_ok=True)
        if not out.is_file() or out.stat().st_size != self.size:
            free = shutil.disk_usage(self.folder).free
            if free < self.size + ROOM:
                raise Problem(f"Unpacking {os.path.basename(self.path)} needs {size_text(self.size + ROOM)} free on this PC "
                              f"({self.folder}), and {size_text(free)} is free. Free some space, or unpack it to an .nsp "
                              "elsewhere and choose that.")
        try:
            return nsz.plain_nsp(self.path, str(self.folder), log=lambda line: None, watch=self._watch())
        except Cancelled:
            raise
        except OSError as e:
            raise Problem(f"Unpacking {os.path.basename(self.path)} on this PC stopped ({e}).") from e
        except Exception as e:      # noqa: BLE001  (a damaged stream: zstd's error, or the tables')
            raise Problem(DAMAGED) from e
        finally:
            (self.folder / (self.name + ".partial")).unlink(missing_ok=True)
            self.say("")

    def _file(self):
        if self.copy is None:
            self.copy = open(self.make(), "rb")     # noqa: SIM115  (closed by close)
        return self.copy

    def seek(self, at: int, whence: int = 0) -> int:
        return self._file().seek(at, whence)

    def read(self, n: int = -1) -> bytes:
        return self._file().read(n)

    def close(self) -> None:
        if self.copy is not None:
            self.copy.close()
            self.copy = None
