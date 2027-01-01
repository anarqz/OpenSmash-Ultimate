"""The setup without a PS5, GitHub or a window:

    deps/venv/Scripts/python -m unittest discover -s tools/ps5/installer/tests
"""
import ftplib
import hashlib
import io
import json
import os
import struct
import sys
import tempfile
import threading
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]
import app  # noqa: E402
import console  # noqa: E402
import fake_ps5  # noqa: E402
import gamefiles  # noqa: E402
import playerzip  # noqa: E402
import release  # noqa: E402
import unpack  # noqa: E402
from console import ADDON, BASE, KEYS, UPDATE, Cancelled, Console, Problem, Send, ShadowMount  # noqa: E402
from fake_ps5 import FakePs5  # noqa: E402
from playerzip import PlayerZip  # noqa: E402

BIG = bytes(range(256)) * 12000         # 3 MB
KEY = "9f" * 32                         # a made-up key: it must show up nowhere
PARAM = {"titleId": "PPSA96505", "contentVersion": "01.000.008", "localizedParameters": {"en-US": {"titleName": "SmashStation Ultimate"}}}


def quiet(*_a):
    pass


class Quick(threading.Event):
    """A cancel event whose waits don't wait."""

    def wait(self, timeout=None):
        return super().wait(0)


def app_files(eboot: bytes = b"E" * 5000, **more) -> dict:
    return {"eboot.bin": eboot, "sce_sys/param.json": json.dumps(PARAM).encode(), "ssu-interface.o": b"\x7fELF" + bytes(60),
            "opensmash-player.a": b"!<arch>\n" + bytes(2000), "licenses/GPL-3.0.txt": b"GPL", "fonts_open/empty.txt": b"",
            "dlc/SSU - DLC.txt": b"Put your DLC here", **more}


def make_zip(path: Path, files: dict, top: str = "PPSA96505") -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(f"{top}/{name}" if top else name, data)
    return path


def nsp(files: dict) -> bytes:
    """An .nsp: a PFS0 table and its files."""
    names = b"".join(n.encode() + b"\0" for n in files)
    table, at, off = b"", 0, 0
    for n, data in files.items():
        table += struct.pack("<QQII", off, len(data), at, 0)
        at += len(n.encode()) + 1
        off += len(data)
    return b"PFS0" + struct.pack("<II", len(files), len(names)) + bytes(4) + table + names + b"".join(files.values())


def cnmt(kind="Patch", version=0x1F0000, title="0x01006a800016e800", original="0x01006a800016e000") -> bytes:
    return (f"<?xml version='1.0'?><ContentMeta><Type>{kind}</Type><Id>{title}</Id><Version>{version}</Version>"
            f"<OriginalId>{original}</OriginalId></ContentMeta>").encode()


def xci(size=0x4000) -> bytes:
    return (bytes(0x100) + b"HEAD").ljust(size, b"\x11")


NCA = b"NCA3" + bytes(0x3FFC) + bytes((i * 7 + (i >> 9)) & 0xFF for i in range(0x20000))      # a made-up header, then a plain body
BASE_XML = cnmt("Application", 0, "0x01006a800016e000")


def ncz(nca: bytes = NCA) -> bytes:
    """An NCA as an .ncz, in the form players' files have: its header, its one section, its body as one zstd stream."""
    try:
        from compression.zstd import compress
    except ImportError:
        import zstandard
        compress = zstandard.ZstdCompressor().compress
    section = struct.pack("<QQQQ", 0x4000, len(nca) - 0x4000, 1, 0) + bytes(32)
    return nca[:0x4000] + struct.pack("<8sQ", b"NCZSECTN", 1) + section + compress(nca[0x4000:])


def nsz(xml: bytes = BASE_XML) -> bytes:
    return nsp({"t.tik": b"T" * 704, "program.ncz": ncz(), "meta.cnmt.nca": b"M" * 3584, "meta.cnmt.xml": xml})


def files_of(package: bytes) -> dict:
    """{name: contents} of an .nsp."""
    count, strings = struct.unpack_from("<II", package, 4)
    data, out = 16 + 24 * count + strings, {}
    for i in range(count):
        off, size, at = struct.unpack_from("<QQI", package, 16 + 24 * i)
        name = package[16 + 24 * count + at:package.index(b"\0", 16 + 24 * count + at)].decode()
        out[name] = package[data + off:data + off + size]
    return out


PLAIN = {"t.tik": b"T" * 704, "program.nca": NCA, "meta.cnmt.nca": b"M" * 3584, "meta.cnmt.xml": BASE_XML}


KEYS_TEXT = f"header_key = {KEY}\nkey_area_key_application_00 = {'01' * 16}\ntitlekek_00 = {'02' * 16}\n".encode()


class WithPs5(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)       # last: after the zips are closed
        self.root = Path(self.dir.name)
        self.ps5 = FakePs5(self.root / "ps5")
        self.addCleanup(self.ps5.close)
        self.console = Console("127.0.0.1", self.ps5.ftp_port, api=ShadowMount("127.0.0.1", self.ps5.api_port), sleep=quiet)
        self.app = self.ps5.app
        self.cancel = threading.Event()

    def zipped(self, name="app.zip", **files) -> PlayerZip:
        z = PlayerZip(make_zip(self.root / name, app_files(**files)))
        self.addCleanup(z.close)
        return z

    def install(self, z: PlayerZip, tag="v1", say=quiet, cancel=None, notes=None) -> list:
        ready = self.console.send_app(z, quiet, cancel or self.cancel)
        self.console.put_app(z, ready, {"product": "SmashMP", "tag": tag}, say, cancel or self.cancel,
                             quiet if notes is None else notes.append)
        return ready

    def game(self, **kinds) -> list[Send]:
        """Sends of made-up game files: base=bytes, update=bytes, keys=bytes, dlc={name: bytes}."""
        out = []
        for kind, name in ((KEYS, "prod.keys"), (UPDATE, "Smash 13.0.5.nsp"), (BASE, "Smash.xci")):
            if kind in kinds:
                out.append(Send(kind, io.BytesIO(kinds[kind]), name, len(kinds[kind])))
        for name, data in kinds.get(ADDON, {}).items():
            out.append(Send(ADDON, io.BytesIO(data), name, len(data)))
        return out

    def leftovers(self) -> list[str]:
        return [p.name for p in self.root.joinpath("ps5").rglob("*") if p.name.endswith(".part")]

    def test_a_new_ps5(self):
        s = self.console.status()
        self.assertEqual((s.homebrew, s.shadowmount, s.app, s.registered, s.other_install), (True, "1.7", False, False, False))
        self.assertEqual(s.installed_text(), "Not installed yet")
        self.assertEqual(s.free, 300 << 30)
        seen = []
        sent = self.console.send_game_files(self.game(base=BIG, update=b"U" * 3000, keys=KEYS_TEXT, dlc={"Fighter Pass.nsp": b"D" * 900}),
                                            lambda d, t: seen.append((d, t)), self.cancel)
        self.assertEqual(sent, ["prod.keys", "Smash 13.0.5.nsp", "Smash.xci", "Fighter Pass.nsp"])
        self.assertEqual(seen[-1][0], seen[-1][1])
        self.assertEqual((self.app / "Smash.xci").read_bytes(), BIG)
        self.assertEqual((self.app / "prod.keys").read_bytes(), KEYS_TEXT)
        self.assertEqual((self.app / "dlc/Fighter Pass.nsp").read_bytes(), b"D" * 900)
        z = self.zipped()
        self.install(z)
        self.assertTrue(self.console.register(self.cancel))
        for e in z.entries:
            self.assertEqual((self.app / e.path).read_bytes(), z.zip.read(e.info), e.path)
        s = self.console.status()
        self.assertEqual((s.app, s.registered, s.other_install, s.installed_text()), (True, True, False, "SmashMP v1"))
        self.assertEqual(([r.name for r in s.game.base], [r.name for r in s.game.update], s.game.keys.name, [r.name for r in s.game.dlc]),
                         (["Smash.xci"], ["Smash 13.0.5.nsp"], "prod.keys", ["Fighter Pass.nsp"]))
        self.assertEqual(self.leftovers(), [])

    def test_nothing_is_sent_twice(self):
        z = self.zipped()
        self.console.send_game_files(self.game(base=BIG, keys=KEYS_TEXT), quiet, self.cancel)
        self.install(z)
        self.ps5.stored.clear()
        self.assertEqual(self.console.send_game_files(self.game(base=BIG, keys=KEYS_TEXT), quiet, self.cancel), [])
        self.assertEqual(self.install(z), [])
        self.assertEqual(self.ps5.stored, [console.RECORD])

    def test_an_update_keeps_the_players_files(self):
        self.install(self.zipped("v1.zip", **{"old.txt": b"gone in v2"}))
        mine = {"SSU Log/launch.log": b"log", "opensmash-paths.json": b"{}", "opensmash-build.json": b"{}", "dlc/mine.nsp": b"D",
                "Smash.xci": xci(), "prod.keys": KEYS_TEXT, "exefs/main": b"NSO0"}
        for name, data in mine.items():
            (self.app / name).parent.mkdir(parents=True, exist_ok=True)
            (self.app / name).write_bytes(data)
        z = self.zipped("v2.zip", eboot=b"F" * 6000)
        self.install(z, "v2")
        for name, data in mine.items():
            self.assertEqual((self.app / name).read_bytes(), data, name)
        self.assertEqual((self.app / "eboot.bin").read_bytes(), b"F" * 6000)
        self.assertFalse((self.app / "old.txt").exists())
        record = json.loads((self.app / "smashmp-setup.json").read_bytes())
        self.assertEqual((record["tag"], sorted(record["files"])), ("v2", sorted(e.path for e in z.entries)))

    def test_another_install_takes_its_place(self):
        """SmashStation Ultimate's own app, the same title: it is replaced; the player's files stay."""
        (self.app / "sce_sys").mkdir(parents=True)
        (self.app / "eboot.bin").write_bytes(b"SSU")
        (self.app / "sce_sys/param.json").write_text(json.dumps(PARAM))
        (self.app / "their.xci").write_bytes(xci())
        s = self.console.status()
        self.assertTrue(s.other_install)
        self.assertIn("SmashStation Ultimate 01.000.008 is installed", s.installed_text())
        self.install(self.zipped())
        self.assertEqual((self.app / "eboot.bin").read_bytes(), b"E" * 5000)
        self.assertEqual((self.app / "their.xci").read_bytes(), xci())
        self.assertFalse(self.console.status().other_install)

    def test_a_changed_app_is_not_trusted(self):
        z = self.zipped()
        self.install(z)
        (self.app / "eboot.bin").write_bytes(b"put there by hand")
        self.assertEqual(self.console.status().record, {})
        self.assertEqual(len(self.install(z)), len(z.entries))

    def test_a_package_install_is_set_aside(self):
        (self.app.parent / "PPSA96505.ffpkg").write_bytes(b"pkg")
        self.assertTrue(self.console.status().other_install)
        notes = []
        self.install(self.zipped(), notes=notes)
        self.assertEqual((self.app.parent / "PPSA96505.ffpkg.old").read_bytes(), b"pkg")
        self.assertIn("PPSA96505.ffpkg.old", notes[0])

    def test_it_waits_for_the_game_to_be_closed(self):
        self.install(self.zipped("v1.zip"))
        self.ps5.running = 2
        said = []

        def say(t):
            said.append(t)
            self.assertEqual((self.app / "eboot.bin").read_bytes(), b"E" * 5000)     # not touched while it runs
        self.install(self.zipped("v2.zip", eboot=b"F" * 10), say=say, cancel=Quick())
        self.assertIn("Close it there", said[0])
        self.assertEqual(said[-1], "")
        self.assertEqual((self.app / "eboot.bin").read_bytes(), b"F" * 10)

    def test_a_broken_connection_goes_on_where_it_stopped(self):
        self.ps5.cut_after = 1 << 20
        starts = []
        real = console.Ftp.send

        def send(ftp, src, path, offset, *a):
            starts.append(offset)
            return real(ftp, src, path, offset, *a)
        with mock.patch.object(console.Ftp, "send", send):
            self.console.send_game_files(self.game(base=BIG), quiet, self.cancel)
        self.assertEqual((self.app / "Smash.xci").read_bytes(), BIG)
        self.assertEqual(starts[0], 0)
        self.assertGreaterEqual(starts[1], 1 << 20)

    def test_ps5_programs_are_sent_as_they_are(self):
        """ftpsrv shows a SELF (eboot.bin, a .prx) as the bigger ELF inside it unless it is told not to: the upload of
        SmashMP's eboot.bin went round and round, every copy whole and every SIZE 138,074,424 of 133,088,629 bytes."""
        program = fake_ps5.SELF_MAGIC + BIG
        z = self.zipped(eboot=program, **{"sce_module/libc.prx": fake_ps5.SELF_MAGIC + b"P" * 3000})
        self.ps5.cut_after = 1 << 20        # and one that stops in the middle goes on where it stopped
        self.install(z)
        self.assertEqual((self.app / "eboot.bin").read_bytes(), program)
        self.assertEqual((self.app / "sce_module/libc.prx").read_bytes(), fake_ps5.SELF_MAGIC + b"P" * 3000)
        self.assertEqual(self.ps5.stored.count(f"{console.APP}/eboot.bin.{z.entries[0].crc:08x}.part"), 2)
        self.assertEqual(self.console.status().installed_text(), "SmashMP v1")     # eboot.bin's size is the record's
        self.assertEqual(self.leftovers(), [])

    def test_sizes_that_never_add_up_stop(self):
        """A server that shows more than was sent, a lot more: that is no progress, and it stops after some tries."""
        def as_it_shows(host, port):            # one that doesn't turn ftpsrv's SELF view off
            ftp = ftplib.FTP()
            ftp.connect(host, port, timeout=5)
            ftp.login()
            return console.Ftp(ftp)
        self.ps5.self_growth = 100 << 20
        c = Console("127.0.0.1", self.ps5.ftp_port, connect=as_it_shows, api=self.console.api, sleep=quiet)
        cancel, sends = Quick(), []
        real = console.Ftp.send

        def send(*a):
            sends.append(1)
            if len(sends) > 8:
                cancel.set()                    # round and round: it would never stop by itself
            return real(*a)
        with mock.patch.object(console.Ftp, "send", send), self.assertRaisesRegex(Problem, "keeps stopping"):
            c.send_app(self.zipped(eboot=fake_ps5.SELF_MAGIC + b"E" * 5000), quiet, cancel)
        self.assertLessEqual(len(sends), 4)

    def test_another_base_is_kept_aside(self):
        self.app.mkdir(parents=True)
        (self.app / "older.xci").write_bytes(b"1.0")
        (self.app / "Smash 13.0.4.nsp").write_bytes(b"13.0.4")
        notes = []
        self.console.send_game_files(self.game(base=BIG, update=b"13.0.5 update"), quiet, self.cancel, notes.append)
        self.assertEqual(sorted(p.name for p in self.app.iterdir()),
                         ["Smash 13.0.4.nsp.old", "Smash 13.0.5.nsp", "Smash.xci", "older.xci.old"])
        self.assertEqual((self.app / "older.xci.old").read_bytes(), b"1.0")
        self.assertTrue(any("older.xci.old" in n for n in notes))

    def test_keys_by_their_contents(self):
        self.app.mkdir(parents=True)
        (self.app / "prod.keys").write_bytes(KEYS_TEXT)
        self.assertEqual(self.console.send_game_files(self.game(keys=KEYS_TEXT), quiet, self.cancel), [])
        other = KEYS_TEXT.replace(b"9f", b"8e")
        notes = []
        self.assertEqual(self.console.send_game_files(self.game(keys=other), quiet, self.cancel, notes.append), ["prod.keys"])
        self.assertEqual(((self.app / "prod.keys").read_bytes(), (self.app / "prod.keys.old").read_bytes()), (other, KEYS_TEXT))
        self.assertNotIn(KEY, " ".join(notes))

    def test_unfinished_copies_of_another_release_go(self):
        (self.app / "sce_sys").mkdir(parents=True)
        for name in ("eboot.bin.deadbeef.part", "sce_sys/param.json.0badc0de.part", "Smash.xci.part"):
            (self.app / name).write_bytes(b"x")
        self.install(self.zipped())
        self.assertEqual(self.leftovers(), ["Smash.xci.part"])      # the game file's: it goes on next time

    def test_dlc_by_name_and_size(self):
        (self.app / "dlc").mkdir(parents=True)
        (self.app / "dlc/Pack 1.nsp").write_bytes(b"D" * 10)
        self.assertEqual(self.console.send_game_files(self.game(dlc={"Pack 1.nsp": b"D" * 10, "Pack 2.nsp": b"E" * 10}), quiet,
                                                      self.cancel), ["Pack 2.nsp"])

    def test_stopping(self):
        self.cancel.set()
        with self.assertRaises(Cancelled):
            self.console.send_game_files(self.game(base=BIG), quiet, self.cancel)
        self.assertFalse((self.app / "Smash.xci").exists())

    def unpacked(self) -> Path:
        """unpack.py's folder for this test, in place of the setup's own."""
        folder = self.root / "unpacked"
        patcher = mock.patch.object(unpack, "FOLDER", folder)
        patcher.start()
        self.addCleanup(patcher.stop)
        return folder

    def test_a_package_as_the_base_game(self):
        """An .nsp is sent as it is, and on the PS5 it is the base game by its size: the update is a package too."""
        base = nsp({"program.nca": NCA, "meta.cnmt.xml": BASE_XML})
        with mock.patch.object(console, "BASE_FLOOR", 0x8000):
            self.app.mkdir(parents=True)
            (self.app / "their.xci").write_bytes(xci(0x9000))
            notes = []
            sent = self.console.send_game_files([Send(UPDATE, io.BytesIO(b"U" * 3000), "Smash 13.0.5.nsp", 3000),
                                                 Send(BASE, io.BytesIO(base), "Smash.nsp", len(base))], quiet, self.cancel, notes.append)
            self.assertEqual(sent, ["Smash 13.0.5.nsp", "Smash.nsp"])
            self.assertEqual((self.app / "Smash.nsp").read_bytes(), base)
            self.assertTrue(any("their.xci.old" in n for n in notes))       # one base game for the launcher to find
            g = self.console.status().game
            self.assertEqual(([r.name for r in g.base], [r.name for r in g.update]), (["Smash.nsp"], ["Smash 13.0.5.nsp"]))
            again = [Send(UPDATE, io.BytesIO(b"U" * 3000), "Smash 13.0.5.nsp", 3000), Send(BASE, io.BytesIO(base), "Smash.nsp", len(base))]
            self.assertEqual(self.console.send_game_files(again, quiet, self.cancel), [])

    def test_a_compressed_package_is_unpacked_here_and_sent_plain(self):
        folder = self.unpacked()
        src = self.root / "Smash [v0].nsz"
        src.write_bytes(nsz())
        said = []
        plain = unpack.Plain(str(src), said.append, self.cancel)
        self.assertEqual((plain.name, plain.size), ("Smash [v0].nsp", unpack.sent_size(str(src))))
        self.assertFalse(folder.exists())                                   # nothing is made before it is read
        with mock.patch.object(console, "BASE_FLOOR", 0x8000):
            self.assertEqual(self.console.send_game_files([Send(BASE, plain, plain.name, plain.size)], quiet, self.cancel), ["Smash [v0].nsp"])
            plain.close()
            sent = (self.app / "Smash [v0].nsp").read_bytes()
            self.assertEqual((len(sent), files_of(sent)), (plain.size, PLAIN))
            self.assertEqual(said[-1], "")
            self.assertEqual([r.name for r in self.console.status().game.base], ["Smash [v0].nsp"])
            unpack.clear()
            self.assertFalse(folder.exists())
            again = unpack.Plain(str(src), said.append, self.cancel)        # on the PS5 already: not unpacked again
            self.assertEqual(self.console.send_game_files([Send(BASE, again, again.name, again.size)], quiet, self.cancel), [])
            self.assertFalse(folder.exists())

    def test_unpacking_stops_and_fails_without_leftovers(self):
        folder = self.unpacked()
        src = self.root / "Smash.nsz"
        src.write_bytes(nsz())
        stop = threading.Event()
        stop.set()
        with self.assertRaises(Cancelled):
            unpack.Plain(str(src), quiet, stop).read(1)
        self.assertEqual(list(folder.iterdir()), [])
        with mock.patch.object(unpack.shutil, "disk_usage", return_value=mock.Mock(free=1 << 20)), self.assertRaises(Problem) as e:
            unpack.Plain(str(src)).read(1)
        self.assertIn("free on this PC", str(e.exception))
        for cut in (nsz()[:-0x400], nsz().replace(ncz()[0x4050:], bytes(len(ncz()) - 0x4050))):    # cut short; not a zstd stream
            src.write_bytes(cut)
            with self.assertRaises(Problem) as e:
                unpack.Plain(str(src)).read()
            self.assertIn("damaged", str(e.exception))
            self.assertEqual(list(folder.iterdir()), [])

    def test_a_stopped_transfer_goes_on_with_the_same_copy(self):
        folder = self.unpacked()
        src = self.root / "Smash.nsz"
        src.write_bytes(nsz())
        first = unpack.Plain(str(src))
        first.read(16)
        first.close()
        made = (folder / "Smash.nsp").stat().st_mtime_ns
        with mock.patch.object(unpack.nsz, "convert", side_effect=AssertionError("made again")):
            second = unpack.Plain(str(src))
            self.assertEqual(files_of(second.read()), PLAIN)
            second.close()
        self.assertEqual((folder / "Smash.nsp").stat().st_mtime_ns, made)

    def test_without_shadowmount(self):
        self.ps5.api_on = False
        s = self.console.status()
        self.assertEqual((s.shadowmount, s.shadowmount_seen), (None, True))
        self.install(self.zipped())
        self.assertFalse(self.console.register(self.cancel))

    def test_the_whole_window(self):
        """Page 3's Install, as the window runs it: with a local zip, and nothing in the log of the keys."""
        a, files, log = self.window("Smash.xci", xci(), "Smash [13.0.5].nsp", nsp({"a.cnmt.xml": cnmt(), "b.nca": b"x"}))
        self.assertEqual(a.home_name, "SmashStation Ultimate")
        self.assertEqual((self.app / "Smash.xci").read_bytes(), files[BASE].read_bytes())
        self.assertEqual((self.app / "Smash [13.0.5].nsp").read_bytes(), files[UPDATE].read_bytes())
        self.assertIn("SmashMP local", log.read_text())
        self.assertNotIn(KEY, log.read_text())
        self.assertEqual(self.console.status().installed_text(), "SmashMP local")

    def test_the_whole_window_with_compressed_packages(self):
        """A compressed base game and update: both on the PS5 as plain packages, under .nsp names."""
        folder = self.unpacked()
        with mock.patch.object(console, "BASE_FLOOR", 0x20000):
            a, _files, log = self.window("Smash.nsz", nsz(), "Smash [13.0.5].nsz", nsp({"a.cnmt.xml": cnmt(), "b.ncz": ncz(NCA[:0x10000])}))
            self.assertEqual(files_of((self.app / "Smash.nsp").read_bytes()), PLAIN)
            self.assertEqual(files_of((self.app / "Smash [13.0.5].nsp").read_bytes()), {"a.cnmt.xml": cnmt(), "b.nca": NCA[:0x10000]})
            g = self.console.status().game
            self.assertEqual(([r.name for r in g.base], [r.name for r in g.update]), (["Smash.nsp"], ["Smash [13.0.5].nsp"]))
            self.assertIn("on your PS5 already", a.game_text(BASE)[0])
        self.assertIn("game files sent: prod.keys, Smash [13.0.5].nsp, Smash.nsp", log.read_text())
        a.finish = a.page_done = a.log = quiet
        a.installed(True)
        self.assertFalse(folder.exists())                                   # the copies go once all is on the PS5

    def window(self, base_name, base, update_name, update):
        """(the window after its Install ran, the chosen files, the log)"""
        pc = self.root / "pc"
        pc.mkdir()
        files = {BASE: pc / base_name, UPDATE: pc / update_name, KEYS: pc / "prod.keys"}
        files[BASE].write_bytes(base)
        files[UPDATE].write_bytes(update)
        files[KEYS].write_bytes(KEYS_TEXT)
        a = app.App.__new__(app.App)
        a.console, a.status, a.cancel, a.notes, a.home_name = self.console, self.console.status(), threading.Event(), [], ""
        a.picks = {**{k: str(p) for k, p in files.items()}, ADDON: []}
        a.local_zip = str(make_zip(self.root / "app.zip", app_files()))
        a.rows = mock.MagicMock()
        a.ui = lambda fn, *args: fn(*args)
        a.checked = {str(p): (True, "") for p in files.values()}
        log = self.root / "log.txt"
        with mock.patch.object(app, "LOG", log):
            a.log("start")
            self.assertTrue(a.install_all())
        a.status = self.console.status()
        return a, files, log


class Addresses(unittest.TestCase):
    def test_addresses(self):
        self.assertEqual(console.parse_address(" 192.168.1.20 "), ("192.168.1.20", None))
        self.assertEqual(console.parse_address("ftp://192.168.1.20:1337/"), ("192.168.1.20", 1337))
        for bad in ("", "192.168.1", "192.168.1.", "192.168.1.300", "my ps5", "192.168.1.20:99999"):
            with self.assertRaises(Problem, msg=bad):
                console.parse_address(bad)

    def test_nobody_there(self):
        with self.assertRaises(Problem) as e:
            Console.find("127.0.0.1:9")
        self.assertIn("Nothing answers", str(e.exception))


class TheZip(unittest.TestCase):
    """The guard: a player zip holds nothing of the game, and nothing of a private build."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.root = Path(self.dir.name)

    def check(self, files: dict, top="PPSA96505") -> list[str]:
        return playerzip.problems(make_zip(self.root / "x.zip", files, top))

    def test_a_good_one(self):
        self.assertEqual(self.check(app_files()), [])
        z = PlayerZip(self.root / "x.zip")
        self.assertEqual(z.title(), ("SmashStation Ultimate", "01.000.008"))
        z.close()

    def test_game_files_are_refused(self):
        for name, data in (("romfs/fighter/mario.bin", b"x"), ("exefs/main", b"x"), ("Smash.xci", b"x"), ("update.nsp", b"x"),
                           ("a.nsz", b"x"), ("c.nca", b"x"), ("main.nso", b"x"), ("x.nro", b"x"), ("prod.keys", b"x"),
                           ("keys/title.keys", b"x"), ("data.arc", b"x"), ("backup.zip", b"x"), ("startup-check.img", b"x"),
                           ("game.o", b"x"), ("linked-roster.json", b"{}"), ("renamed.bin", b"NSO0" + bytes(0x100)),
                           ("card.bin", bytes(0x100) + b"HEAD"), ("pack.bin", b"PFS0" + bytes(12)), ("nro.bin", bytes(0x10) + b"NRO0")):
            with self.subTest(name):
                self.assertEqual(len(self.check(app_files(**{name: data}))), 1, name)

    def test_the_layout(self):
        self.assertIn("outside PPSA96505/", self.check(app_files(), top="other")[0])
        self.assertTrue(any("outside" in p for p in self.check({"PPSA96505/../evil": b"x"}, top="")))
        self.assertEqual(self.check({"sce_sys/param.json": b"{}"}), ["PPSA96505/eboot.bin: missing"])
        with self.assertRaises(Problem):
            PlayerZip(make_zip(self.root / "bad.zip", app_files(**{"prod.keys": b"x"})))

    def test_make(self):
        out = self.root / "out"
        for name, data in app_files().items():
            (out / "PPSA96505" / name).parent.mkdir(parents=True, exist_ok=True)
            (out / "PPSA96505" / name).write_bytes(data)
        (out / "launcher.elf").write_bytes(b"not in the zip")
        first = playerzip.make(out, self.root / "dist/SmashMP-PS5-PPSA96505.zip")
        again = playerzip.make(out, self.root / "dist/SmashMP-PS5-PPSA96505.zip")
        self.assertEqual(first, again)          # the same files, the same bytes
        self.assertTrue(first.endswith("  SmashMP-PS5-PPSA96505.zip"))
        with zipfile.ZipFile(self.root / "dist/SmashMP-PS5-PPSA96505.zip") as z:
            self.assertEqual(sorted(z.namelist()), sorted(f"PPSA96505/{n}" for n in app_files()))
        (out / "PPSA96505/startup-check.img").write_bytes(b"private")
        with self.assertRaises(SystemExit):
            playerzip.make(out, self.root / "dist/other.zip")
        self.assertEqual(sorted(p.name for p in (self.root / "dist").iterdir()), ["SmashMP-PS5-PPSA96505.zip"])


class GameFiles(unittest.TestCase):
    def file(self, name: str, data: bytes) -> str:
        d = tempfile.mkdtemp()
        self.addCleanup(lambda: (os.unlink(os.path.join(d, name)), os.rmdir(d)))
        Path(d, name).write_bytes(data)
        return os.path.join(d, name)

    def refused(self, kind, name, data, says):
        with self.assertRaises(Problem) as e:
            gamefiles.check(kind, self.file(name, data))
        self.assertIn(says, str(e.exception))

    def test_base(self):
        self.assertIn("Game card image", gamefiles.check(BASE, self.file("Smash.xci", xci())))
        self.refused(BASE, "Smash.xci", bytes(0x200), "not a game card image")
        self.refused(BASE, "Smash.bin", b"PK\3\4", "not a game card image (.xci) or a game package")
        self.refused(BASE, "Smash.xcz", xci(), "compressed")
        for name, data in (("Smash.nsp", nsp({"p.nca": b"x", "m.cnmt.xml": BASE_XML})), ("Smash.nsp", nsp({"p.nca": b"x"}))):
            self.assertRegex(gamefiles.check(BASE, self.file(name, data)), r"^Game package  ·  \d+ bytes$")
        self.assertIn("compressed: unpacked on this PC first, to ", gamefiles.check(BASE, self.file("Smash.nsz", nsz())))
        self.refused(BASE, "Smash.nsp", nsp({"m.cnmt.xml": cnmt()}), "an update, not the game")
        self.refused(BASE, "Smash.nsp", nsp({"m.cnmt.xml": cnmt("AddOnContent")}), "This is DLC")
        self.refused(BASE, "Smash.nsp", nsp({"m.cnmt.xml": cnmt("Application", 0, "0x0100000000010000")}), "another game")
        self.refused(BASE, "Smash.nsz", nsp({"p.ncz": b"x"}), "damaged")
        self.refused(BASE, "Smash.nsp", nsp({"p.nca": b"x" * 100})[:-50], "not whole")

    def test_update(self):
        self.assertIn("13.0.5", gamefiles.check(UPDATE, self.file("u.nsp", nsp({"a.cnmt.xml": cnmt(), "p.nca": b"x"}))))
        self.assertIn("checks its version", gamefiles.check(UPDATE, self.file("u.nsp", nsp({"p.nca": b"x", "a.cnmt.nca": b"y"}))))
        self.refused(UPDATE, "u.nsp", nsp({"a.cnmt.xml": cnmt(version=0x1E0000)}), "13.0.4 update")
        self.refused(UPDATE, "u.nsp", nsp({"a.cnmt.xml": cnmt(version=0x100000)}), "v16 update")
        self.refused(UPDATE, "u.nsp", nsp({"a.cnmt.xml": cnmt("AddOnContent")}), "This is DLC")
        self.refused(UPDATE, "u.nsp", nsp({"a.cnmt.xml": cnmt("Application")}), "base game")
        self.refused(UPDATE, "u.nsp", nsp({"a.cnmt.xml": cnmt(original="0x0100000000010000")}), "another game")
        self.assertRegex(gamefiles.check(UPDATE, self.file("u.nsz", nsp({"a.cnmt.xml": cnmt(), "p.ncz": ncz()}))),
                         r"^Update 13\.0\.5  ·  .*compressed: unpacked on this PC first, to \d+ KB$")
        self.refused(UPDATE, "u.nsz", nsp({"p.ncz": b"x"}), "damaged")
        self.refused(UPDATE, "u.nsp", b"PK\3\4", "not an .nsp")
        self.refused(UPDATE, "u.nsp", nsp({"p.nca": b"x" * 100})[:-50], "not whole")

    def test_keys(self):
        self.assertEqual(gamefiles.check(KEYS, self.file("prod.keys", KEYS_TEXT)), "3 keys")
        for text, says in ((KEYS_TEXT.replace(b"header_key", b"other_key"), "no header_key"),
                           (KEYS_TEXT.replace(b"titlekek", b"nothing"), "titlekek"),
                           (b"\xff\xfe", "not text"), (b"hello", "no keys")):
            with self.assertRaises(Problem) as e:
                gamefiles.check(KEYS, self.file("prod.keys", text))
            self.assertIn(says, str(e.exception))
            self.assertNotIn(KEY, str(e.exception))

    def test_dlc(self):
        for name, data in (("a.nsp", nsp({})), ("b.zip", b"PK\3\4rest"), ("c.7z", b"7z\xbc\xaf\x27\x1c")):
            self.assertIn("DLC", gamefiles.check(ADDON, self.file(name, data)))
        self.refused(ADDON, "a.nsp", b"PK\3\4", "not an .nsp")
        self.refused(ADDON, "a.rar", b"Rar!", ".nsp, .nsz, .zip or .7z")


class Releases(unittest.TestCase):
    """GitHub's API and downloads, from a server of this PC that answers Range requests."""

    def setUp(self):
        self.files: dict[str, bytes] = {}
        self.ranges: list[str] = []
        test = self

        class Files(BaseHTTPRequestHandler):
            def log_message(self, *_a):
                pass

            def do_GET(self):
                data = test.files.get(self.path)
                if data is None:
                    self.send_error(404)
                    return
                at = int((self.headers.get("Range") or "bytes=0-")[6:].rstrip("-"))
                if self.headers.get("Range"):
                    test.ranges.append(self.headers["Range"])
                self.send_response(206 if at else 200)
                self.send_header("Content-Length", str(len(data) - at))
                self.end_headers()
                self.wfile.write(data[at:])
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Files)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.http.server_address[1]}"
        self.dir = tempfile.TemporaryDirectory()
        self.home = Path(self.dir.name)

    def tearDown(self):
        self.http.shutdown()
        self.http.server_close()
        self.dir.cleanup()

    def publish(self, tag: str, data: bytes, sums: str | None = None, asset=True):
        assets = [{"name": "SHA256SUMS", "browser_download_url": f"{self.base}/{tag}/SHA256SUMS", "size": 1}]
        if asset:
            assets.append({"name": playerzip.ASSET, "browser_download_url": f"{self.base}/{tag}/zip", "size": len(data)})
        self.files[f"/api/tags/{tag}"] = self.files["/api/latest"] = json.dumps({"tag_name": tag, "assets": assets}).encode()
        self.files[f"/{tag}/zip"] = data
        self.files[f"/{tag}/SHA256SUMS"] = (sums if sums is not None else
                                            f"{'0' * 64}  OpenSmash-{tag}-Windows-x64.zip\n{hashlib.sha256(data).hexdigest()}  {playerzip.ASSET}\n").encode()

    def test_sums(self):
        self.assertEqual(release.parse_sums(f"{'A' * 64}  a.zip\n{'b' * 64} *b.zip\nnonsense\n"), {"a.zip": "a" * 64, "b.zip": "b" * 64})

    def test_find(self):
        self.publish("v1.0.0", BIG)
        r = release.find("latest", self.base + "/api/")
        self.assertEqual((r.tag, r.size, r.sha256), ("v1.0.0", len(BIG), hashlib.sha256(BIG).hexdigest()))
        self.assertEqual(release.find("v1.0.0", self.base + "/api/").tag, "v1.0.0")
        with self.assertRaises(Problem) as e:
            release.find("v9.9.9", self.base + "/api/")
        self.assertIn("no release v9.9.9", str(e.exception))
        self.publish("v1.0.1", BIG, asset=False)
        with self.assertRaisesRegex(Problem, "has no PS5 app"):
            release.find("latest", self.base + "/api/")
        self.publish("v1.0.2", BIG, sums="")
        with self.assertRaisesRegex(Problem, "no checksum"):
            release.find("latest", self.base + "/api/")

    def test_a_download_goes_on_where_it_stopped(self):
        self.publish("v1", BIG)
        r = release.find("latest", self.base + "/api/")
        dst = self.home / "downloads/v1" / playerzip.ASSET
        dst.parent.mkdir(parents=True)
        dst.with_name(dst.name + ".part").write_bytes(BIG[:1000])
        got = release.download(r, self.home, quiet, quiet, threading.Event())
        self.assertEqual((got, got.read_bytes(), self.ranges), (dst, BIG, ["bytes=1000-"]))

    def test_a_damaged_download(self):
        self.publish("v1", BIG)
        r = release.find("latest", self.base + "/api/")
        self.files["/v1/zip"] = BIG[:-1] + b"!"
        with self.assertRaisesRegex(Problem, "arrived damaged"):
            release.download(r, self.home, quiet, quiet, Quick())
        self.assertEqual(list((self.home / "downloads/v1").iterdir()), [])

    def test_downloads_of_other_releases_go(self):
        (self.home / "downloads/v0").mkdir(parents=True)
        (self.home / "downloads/v0" / playerzip.ASSET).write_bytes(b"old")
        self.publish("v1", BIG)
        r = release.find("latest", self.base + "/api/")
        release.download(r, self.home, quiet, quiet, threading.Event())
        self.assertEqual([p.name for p in (self.home / "downloads").iterdir()], ["v1"])
        self.files["/v1/zip"] = b"not asked for again"
        self.assertEqual(release.download(r, self.home, quiet, quiet, threading.Event()).read_bytes(), BIG)


if __name__ == "__main__":
    unittest.main()
