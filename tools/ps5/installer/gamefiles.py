"""The player's own game files, checked on this PC as far as that is cheap, before they go to the PS5.

What the launcher reads from the app folder (tools/ps5/launcher/launch_setup.py, game_card.py, archive_program.py,
addons.py): the base game as a game card image (.xci, "HEAD" at 0x100), the 13.0.5 update as an .nsp (an .nsz only when
its program is not compressed), prod.keys, and DLC in dlc/ (.nsp, .nsz, .zip or .7z). The console checks each of them
again, with the keys; this only catches the common mistakes early. prod.keys is read to count its keys: its values are
never shown, logged or kept.
"""
from __future__ import annotations

import os
import struct
import xml.etree.ElementTree as ET

from console import ADDON, BASE, KEYS, UPDATE, Problem, size_text

TITLE = 0x01006A800016E000          # Super Smash Bros. Ultimate (tools/ps5/patch_metadata.py)
PATCH = 0x01006A800016E800          # its updates
UPDATE_VERSION = 0x1F0000           # 13.0.5 (tools/game_version.py UPDATE_TITLE_VERSION)
VERSIONS = {0x1F0000: "13.0.5", 0x1E0000: "13.0.4"}
KEYS_LIMIT = 2 << 20
DLC_SUFFIXES = (".nsp", ".nsz", ".zip", ".7z")


def check(kind: str, path: str) -> str:
    """What the file is, in a few words; Problem when it is not what the launcher needs."""
    size = os.path.getsize(path)
    return {BASE: check_base, UPDATE: check_update, KEYS: check_keys, ADDON: check_dlc}[kind](path, size)


def check_base(path: str, size: int) -> str:
    low = path.lower()
    if low.endswith(".xcz"):
        raise Problem("This game card image is compressed (.xcz). SSU reads an .xci only: decompress it, then choose the .xci.")
    if low.endswith((".nsp", ".nsz")):
        raise Problem("SSU reads the base game from a game card image (.xci) only. Choose your .xci here. The update goes "
                      "in the next row.")
    with open(path, "rb") as f:
        f.seek(0x100)
        if f.read(4) != b"HEAD":
            raise Problem("This is not a game card image (.xci), or it was not copied whole.")
    return f"Game card image  ·  {size_text(size)}"


def package(f, size: int) -> list[tuple[str, int, int]]:
    """[(name, offset, length)] of an .nsp's files (its PFS0 table), offsets from the file's start."""
    head = f.read(16)
    if len(head) != 16 or head[:4] != b"PFS0":
        raise Problem("This is not an .nsp package, or it was not copied whole.")
    count, strings = struct.unpack_from("<II", head, 4)
    table = 24 * count + strings
    if count > 4096 or table > min(size - 16, 16 << 20):
        raise Problem("This package's file table is damaged.")
    raw = f.read(table)
    names = raw[24 * count:]
    out = []
    for i in range(count):
        off, length, at = struct.unpack_from("<QQI", raw, 24 * i)
        end = names.find(b"\0", at)
        name = names[at:end if end >= 0 else None].decode("utf-8", "replace")
        if 16 + table + off + length > size:
            raise Problem("This package is not whole: it ends before its last file. Copy it again.")
        out.append((name, 16 + table + off, length))
    return out


def check_update(path: str, size: int) -> str:
    with open(path, "rb") as f:
        files = package(f, size)
        names = [n.lower() for n, _, _ in files]
        if any(n.endswith(".ncz") for n in names):
            raise Problem("This update is compressed inside. Turn it back into a plain .nsp (for example with nsz -D) and "
                          "choose that.")
        records = [(o, n) for name, o, n in files if name.lower().endswith(".cnmt.xml") and n <= 1 << 20]
        for at, length in records:
            f.seek(at)
            try:
                root = ET.fromstring(f.read(length))
            except ET.ParseError:
                continue
            kind = root.findtext("Type")
            if kind == "AddOnContent":
                raise Problem("This is DLC, not the update. Add it under DLC.")
            if kind == "Application":
                raise Problem("This is the base game, not the update. SSU reads the base game from an .xci only.")
            if kind != "Patch":
                continue
            if int(root.findtext("OriginalId") or "0", 16) != TITLE or int(root.findtext("Id") or "0", 16) != PATCH:
                raise Problem("This update is for another game. Choose the Super Smash Bros. Ultimate 13.0.5 update.")
            version = int(root.findtext("Version") or "-1")
            if version != UPDATE_VERSION:
                name = VERSIONS.get(version, f"v{version >> 16}")
                raise Problem(f"This is the {name} update. SSU needs 13.0.5 (v31).")
            return f"Update 13.0.5  ·  {size_text(size)}"
    return f"Update  ·  {size_text(size)}  ·  the PS5 checks its version when SSU starts"


def read_keys(path: str, size: int) -> dict[str, int]:
    """{key name: length in bytes} of a prod.keys. Only names and lengths leave this function."""
    if size > KEYS_LIMIT:
        raise Problem("This file is too big to be a prod.keys.")
    with open(path, "rb") as f:
        try:
            text = f.read().decode("utf-8").lstrip("\ufeff")
        except UnicodeDecodeError:
            raise Problem("This is not a prod.keys: it is not text.") from None
    out = {}
    for line in text.splitlines():
        name, sep, value = line.partition("=")
        if sep:
            try:
                out[name.strip().lower()] = len(bytes.fromhex(value.strip()))
            except ValueError:
                continue
    return out


def check_keys(path: str, size: int) -> str:
    keys = read_keys(path, size)
    if not keys:
        raise Problem("This is not a prod.keys: it has no keys in it.")
    if keys.get("header_key") != 32:
        raise Problem("This prod.keys has no header_key. Dump the keys of your Switch again, all of them.")
    if not any(k.startswith("key_area_key_application_") for k in keys) or not any(k.startswith("titlekek_") for k in keys):
        raise Problem("This prod.keys has no key_area_key_application or titlekek keys. Dump the keys of your Switch again.")
    return f"{len(keys)} keys"


def check_dlc(path: str, size: int) -> str:
    low = path.lower()
    if not low.endswith(DLC_SUFFIXES):
        raise Problem("SSU reads DLC as .nsp, .nsz, .zip or .7z.")
    with open(path, "rb") as f:
        head = f.read(6)
    if low.endswith((".nsp", ".nsz")) and head[:4] != b"PFS0":
        raise Problem("This is not an .nsp package, or it was not copied whole.")
    if low.endswith(".zip") and head[:4] != b"PK\x03\x04":
        raise Problem("This is not a .zip archive, or it was not copied whole.")
    if low.endswith(".7z") and head != b"7z\xbc\xaf\x27\x1c":
        raise Problem("This is not a .7z archive, or it was not copied whole.")
    return f"DLC  ·  {size_text(size)}"
