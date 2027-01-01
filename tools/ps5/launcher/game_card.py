"""Open Smash's base RomFS in the player's own backup: a game-card image (.xci) or a package (.nsp)."""
from io import BytesIO
from contextlib import contextmanager
import struct

from launch_io import native, reader
from partition_table import partition_files
from patch_metadata import TITLE, package_entries

# A game-card image is looked for first, as it was before packages were read.
BASE_SUFFIXES = (".xci", ".nsp", ".nsz")
READABLE = ("card", "package")
_NOT_A_BASE = (ValueError, IndexError, struct.error, SystemExit, NotImplementedError, OverflowError)


def card_partition(stream, start, size):
    stream.seek(start)
    header = stream.read(16)
    if len(header) != 16 or header[:4] != b"HFS0":
        raise ValueError("Invalid game-card partition header")
    count, strings = struct.unpack_from("<II", header, 4)
    length = count * 64 + strings
    if length > min(16 << 20, size - 16):
        raise ValueError("Game-card partition directory exceeds its bounds")
    table = stream.read(length)
    if len(table) != length:
        raise ValueError("Incomplete game-card partition directory")
    entries = {}
    for name, off, amount in partition_files(BytesIO(header + table), 0, True):
        if not name or name in entries or off + amount > size:
            raise ValueError("Invalid game-card partition entry")
        entries[name] = (start + off, amount)
    return entries


def secure_files(stream):
    size = stream.seek(0, 2)
    stream.seek(0)
    header = stream.read(0x200)
    if len(header) != 0x200 or header[0x100:0x104] != b"HEAD":
        raise ValueError("The selected file is not a game-card image")
    root = struct.unpack_from("<Q", header, 0x130)[0]
    if root < len(header) or root + 16 > size:
        raise ValueError("Invalid game-card root offset")
    partitions = card_partition(stream, root, size - root)
    if "secure" not in partitions:
        raise ValueError("Game card has no secure content partition")
    return card_partition(stream, *partitions["secure"])


def content_files(stream):
    """[(name, offset, size)] of a backup's contents: a game card's secure partition or a package's table."""
    stream.seek(0)
    if stream.read(4) == b"PFS0":
        return package_entries(stream, stream.seek(0, 2))
    return [(name, off, size) for name, (off, size) in secure_files(stream).items()]


def base_kind(path, stream, load_keys):
    """"card" or "package" for a readable base game, "compressed" for a package to unpack first,
    "invalid" for an .xci without a card header, None for any other package."""
    if path.lower().endswith(".xci"):
        stream.seek(0x100)
        return "card" if stream.read(4) == b"HEAD" else "invalid"
    stream.seek(0)
    if stream.read(4) != b"PFS0":
        return None
    from nca import Nca
    entries = package_entries(stream, stream.seek(0, 2))
    for name, off, size in entries:
        # An update's program names the base title too. Only the content metadata tells them apart.
        if name.lower().endswith(".cnmt.nca") and size >= 0xc00:
            nca = Nca(path, offset=off, stream=stream, prod=load_keys())
            if nca.content_type == 1 and nca.title_id == TITLE:
                packed = any(item[0].lower().endswith(".ncz") for item in entries)
                return "compressed" if packed else "package"
    return None


def base_paths(paths):
    return [path for suffix in BASE_SUFFIXES for path in paths if path.lower().endswith(suffix)]


def card_filesystem(stream, keys):
    from archive_program import package_tickets
    from game_assets import filesystem_header
    from nca import Nca
    files = content_files(stream)
    # A package's program is opened with its own ticket. A game card has none.
    tickets = package_tickets(stream, files)
    # Check the large program first. A backup may also include smaller update and control NCAs.
    candidates = sorted(((off, length) for name, off, length in files
                         if name.lower().endswith(".nca") and length >= 0xc00),
                        key=lambda pair: pair[1], reverse=True)
    for off, length in candidates:
        try:
            nca = Nca(stream.name, offset=off, stream=stream, prod=keys, title_keys=tickets)
        except SystemExit as error:
            raise ValueError(str(error)) from None
        if nca.content_type != 0 or nca.title_id != TITLE:
            continue
        fs = nca.section(0)
        if (not 0xc00 <= nca.size <= length or fs is None or not 0xc00 <= fs.start < fs.end <= nca.size
                or fs.data_size < 80 or fs.data_off + fs.data_size > fs.end - fs.start):
            raise ValueError("Invalid Smash base program filesystem")
        raw, _ = filesystem_header(fs, fs.data_size)
        metadata = {"entries": len(files), "size": fs.data_size, "header": raw}
        return fs, metadata
    raise ValueError("The selected game backup does not contain the Smash base program")


def base_filesystem(stream, keys, update=None):
    from game_assets import resource_archive
    fs, metadata = card_filesystem(stream, keys)
    if update is not None:
        native.progress("Reading the updated game's resource archive")
        metadata["assets"] = resource_archive(fs, update, native, stream)
    return metadata


@contextmanager
def open_card(paths, keys=None):
    """The base game's .xci or .nsp, open for direct reads, or None. A package is told by its metadata, with the keys."""
    for path in base_paths(paths):
        try:
            stream = reader(path)
        except (OSError, ValueError):
            continue
        with stream:
            try:
                kind = base_kind(path, stream, lambda: keys or {})
            except _NOT_A_BASE:
                continue
            if kind not in READABLE:
                continue
            stream.seek(0)
            yield stream
            return
    yield None


def open_base(paths, keys, update=None):
    with open_card(paths, keys) as stream:
        if stream is not None:
            return base_filesystem(stream, keys, update)
        return None
