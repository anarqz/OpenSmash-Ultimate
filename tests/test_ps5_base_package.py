"""The base game as a package (.nsp) beside the app, with made-up contents: read in place like a game-card image."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import struct
import sys
import tempfile
import unittest

PS5 = Path(__file__).resolve().parents[1] / "tools/ps5"
sys.path[:0] = [str(PS5 / "launcher"), str(PS5), str(PS5.parent)]
import game_card
import launch_io
import launch_setup
import nca
from patch_metadata import PATCH, TITLE
from test_ps5_game_card import base_program, sample
from test_ps5_update_detection import binary_record, container, fixture, partition

RIGHTS, TITLE_KEY = bytes(range(16)), bytes(range(16, 32))


def ticket():
    data = bytearray(0x140 + 0x170)
    struct.pack_into("<I", data, 0, 0x10004)
    data[0x140 + 0x40:0x140 + 0x50] = TITLE_KEY
    data[0x140 + 0x160:0x140 + 0x170] = RIGHTS
    return bytes(data)


def base_package(title=TITLE, program="nca"):
    record = binary_record(version=0, title=title, kind=0x80)
    return partition([("a.tik", ticket()), ("base." + program, base_program()),
                      ("meta.cnmt.nca", container(1, title, [("Application.cnmt", record)]))])


class BasePackage(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.update = self.put("Smash [01006A800016E800][v2031616].nsp", fixture(embedded=binary_record()))

    def put(self, name, data):
        path = self.root / name
        path.write_bytes(data)
        return path

    def paths(self):
        return list(launch_setup.backup_paths(str(self.root)))

    def inputs(self):
        return launch_setup.inspect_inputs(str(self.root), False)[:2]

    def test_package_is_the_base_and_the_update_stays_the_update(self):
        base = self.put("Smash [01006A800016E000][v0].nsp", base_package())
        self.assertEqual(self.inputs(), ("Game package located", launch_setup.VERIFIED))
        self.assertEqual(launch_setup.selected_update(self.paths(), str(self.root))[0], str(self.update))
        with game_card.open_card(self.paths(), {}) as card:
            self.assertEqual((card.name, card.tell()), (str(base), 0))
            packaged = game_card.base_filesystem(card, {})
        carded = game_card.base_filesystem(sample(), {})
        self.assertEqual((packaged["size"], packaged["header"]), (carded["size"], carded["header"]))
        self.assertEqual(packaged["entries"], 3)

    def test_the_program_is_opened_with_the_packages_ticket(self):
        self.put("base.nsp", base_package())
        seen, real = [], nca.Nca

        def spy(*args, **kwargs):
            seen.append(kwargs.get("title_keys"))
            return real(*args, **kwargs)
        with game_card.open_card(self.paths(), {}) as card, patch("nca.Nca", spy):
            game_card.card_filesystem(card, {})
        self.assertEqual(seen, [{RIGHTS.hex(): TITLE_KEY}])

    def test_a_game_card_is_still_preferred_and_reads_as_before(self):
        self.put("base.nsp", base_package())
        card = self.put("Game.xci", sample().getvalue())
        self.assertEqual(self.inputs(), ("Game card image located", launch_setup.VERIFIED))
        with patch("archive_program.personal_keys", side_effect=AssertionError("a card needs no keys to be found")):
            self.assertEqual(launch_setup._find_base(self.paths(), str(self.root)), "Game card image located")
        with game_card.open_card(self.paths()) as stream:
            self.assertEqual(stream.name, str(card))
            self.assertEqual(game_card.base_filesystem(stream, {})["entries"], 1)

    def test_the_update_alone_or_another_games_package_is_no_base(self):
        self.assertEqual(self.inputs(), (launch_setup.BASE_MISSING, launch_setup.VERIFIED))
        self.put("other.nsp", base_package(title=TITLE + 0x10000))
        self.put("dlc.nsp", fixture(embedded=binary_record(kind=0x82), container_id=TITLE + 0x1001, program=None))
        self.assertEqual(self.inputs(), (launch_setup.BASE_MISSING, launch_setup.VERIFIED))
        with game_card.open_card(self.paths(), {}) as card:
            self.assertIsNone(card)
        result = launch_setup.build_from_backup(launch_setup.BASE_MISSING, launch_setup.VERIFIED, str(self.root))
        self.assertEqual(result, ("Game executable pending", "Place your Smash .xci or .nsp beside the app"))

    def test_a_compressed_package_says_what_to_do(self):
        self.put("base.nsz", base_package(program="ncz"))
        status = self.inputs()[0]
        self.assertEqual(status, "Compressed game package")
        self.assertIn(".nsp on a PC", launch_setup.build_from_backup(status, launch_setup.VERIFIED, str(self.root))[1])
        with game_card.open_card(self.paths(), {}) as card:
            self.assertIsNone(card)
        self.put("plain copy.nsp", base_package())
        self.assertEqual(self.inputs()[0], "Game package located")

    def test_unreadable_metadata_names_the_keys_and_stops_nothing(self):
        self.put("base.nsp", base_package())
        with patch("nca.Nca", side_effect=SystemExit("prod.keys has no header_key")):
            status = self.inputs()[0]
            with game_card.open_card(self.paths(), {}) as card:
                self.assertIsNone(card)
        self.assertEqual(status, "Cannot open game package")
        self.assertIn("prod.keys", launch_setup.build_from_backup(status, launch_setup.VERIFIED, str(self.root))[1])
        self.put("base.nsp", base_package()[:-0x800])
        self.assertEqual(self.inputs()[0], "Could not read game backup")

    def test_the_base_package_holds_no_dlc_and_its_log_lines_pass(self):
        import addons
        base = self.put("base.nsp", base_package())
        self.assertEqual(list(addons.package_addons(str(base), {})), [])
        lines = []
        with patch.object(launch_io, "native", SimpleNamespace(log=lines.append)):
            launch_io.report("Player opened the base NSP for direct reads")
            launch_io.report("Player opened the extracted XCI for direct reads")
            launch_io.report("Player opened the base NSP for direct reads /private")
        self.assertEqual(len(lines), 2)
        self.assertEqual(PATCH, TITLE + 0x800)


if __name__ == "__main__":
    unittest.main()