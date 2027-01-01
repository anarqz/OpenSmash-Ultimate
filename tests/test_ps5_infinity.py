"""PS5 Infinity sign-in: no console, no network, no Infinity library (its C calls are mocked)."""
import importlib.util
import json
import os
from pathlib import Path
import platform
import shutil
import stat
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
PS5 = ROOT / "tools/ps5"
sys.path[:0] = [str(PS5 / "launcher"), str(PS5), str(PS5.parent)]
import infinity_online as inf
import service_mods as mods

ORIGIN = "https://smash.example.net"
DETAILS = json.dumps({"rooms": 2, "lobbyPort": 39421}).encode()
TICKET = "acct-1|Ann|2000000000|1700000000|3.c2lnbmF0dXJl"


def answer(ticket=TICKET, expires=2000000000):
    return json.dumps({"ticket": ticket, "expires": expires, "name": "Ann"}).encode()


class Listing(unittest.TestCase):
    def test_lobby_port_from_json_or_from_details_cut_short(self):
        self.assertEqual(inf.lobby_port(DETAILS), 39421)
        self.assertEqual(inf.lobby_port(b'{"rooms":[1,2,3],"lobbyPort": 39500, "arenas":[{"na'), 39500)
        # (cut inside the number: a part of the port is no port)
        for cut in (b'{"rooms":[1,2,3],"lobbyPort": 3942', b'{"rooms":[1,2,3],"lobbyPort": 39', b'{"lobbyPort": 39421'):
            self.assertEqual(inf.lobby_port(cut), 0, cut)
        for bad in (b"", b"{}", b'{"lobbyPort":0}', b'{"lobbyPort":70000}', b'{"lobbyPort":"39421"}', b"[1]", b"\xff"):
            self.assertEqual(inf.lobby_port(bad), 0, bad)

    def test_server_is_the_listed_origin_and_its_lobby_port(self):
        self.assertEqual(inf.server_from(ORIGIN, DETAILS), inf.Server(ORIGIN, ORIGIN, "smash.example.net:39421"))
        self.assertEqual(inf.server_from(ORIGIN + "/", DETAILS).origin, ORIGIN)
        self.assertEqual(inf.server_from("https://10.0.0.2:8443", DETAILS).lobby, "10.0.0.2:39421")
        for bad in ("http://smash.example.net", "https://smash.example.net/x", "https://a@b.net", "https://",
                    "https://.example.net", "https://smash.example.net:0", "https://smash.example.net:x", "smash.example.net",
                    "https://smash.example.net?x", None):
            self.assertIsNone(inf.server_from(bad, DETAILS), bad)
        self.assertIsNone(inf.server_from(ORIGIN, b"{}"))

    def test_only_an_official_server_is_chosen(self):
        self.assertIsNone(inf.pick_server([(ORIGIN, DETAILS, False)]))
        self.assertIsNone(inf.pick_server([("http://x.net", DETAILS, True), (ORIGIN, b"{}", True)]))
        other = "https://other.example.net"
        self.assertEqual(inf.pick_server([(other, DETAILS, False), ("bad", DETAILS, True), (ORIGIN, DETAILS, True)]).origin,
                         ORIGIN)

    def test_find_server_waits_for_the_list(self):
        io, sleep = Mock(), Mock()
        io.servers.side_effect = [[], [], [(ORIGIN, DETAILS, True)]]
        self.assertEqual(inf.find_server(io, sleep).lobby, "smash.example.net:39421")
        io.browse.assert_called_once_with()
        self.assertEqual(sleep.call_count, 2)
        io.servers.side_effect = None
        io.servers.return_value = []
        self.assertIsNone(inf.find_server(io, sleep, wait=1))


class Ticket(unittest.TestCase):
    server = inf.Server(ORIGIN, ORIGIN, "smash.example.net:39421")

    def test_ticket_checked_as_the_pc_launcher_does(self):
        self.assertEqual(inf.ticket_from(answer()), (TICKET, "Ann", 2000000000))
        # (no "expires" in the answer: the ticket's own, before its signature)
        self.assertEqual(inf.ticket_from(json.dumps({"ticket": "a|Ann|1900000000.sig"}))[2], 1900000000)
        self.assertEqual(inf.ticket_from(json.dumps({"ticket": TICKET}))[2], 2000000000)
        for bad in (b"", b"[]", b"{}", json.dumps({"ticket": 5}), answer("a||1.s"), answer("a|Ann"), answer("a|Ann|1|2"),
                    answer(" " + TICKET), answer(TICKET + "\n"), answer("x" * 320 + "|a|1.s"), answer(TICKET[:-1] + "\u00e9")):
            with self.assertRaises(ValueError, msg=bad):
                inf.ticket_from(bad)

    def test_pass_on_its_way_then_ticket(self):
        io, sleep = Mock(), Mock()
        io.ticket.side_effect = [(inf.WAIT, 0, b""), (inf.WAIT, 0, b""), (0, 200, answer())]
        self.assertEqual(inf.fetch_ticket(io, self.server, sleep)[0], TICKET)
        io.ticket.assert_called_with(ORIGIN, ORIGIN)

    def test_one_retry_after_401_then_errors(self):
        io, sleep = Mock(), Mock()
        io.ticket.side_effect = [(0, 401, b""), (0, 200, answer())]
        self.assertEqual(inf.fetch_ticket(io, self.server, sleep)[1], "Ann")
        io.ticket.side_effect = [(0, 401, b""), (0, 401, b"")]
        with self.assertRaisesRegex(OSError, "401"):
            inf.fetch_ticket(io, self.server, sleep)
        io.ticket.side_effect = [(0, 429, b"")]
        with self.assertRaisesRegex(OSError, "busy"):
            inf.fetch_ticket(io, self.server, sleep)
        io.ticket.side_effect = [(inf.E_SIGNED_OUT, 0, b"")]
        with self.assertRaises(inf.NotSignedIn):
            inf.fetch_ticket(io, self.server, sleep)
        io.ticket.side_effect = [(-8, 0, b"")]
        with self.assertRaisesRegex(OSError, "-8"):
            inf.fetch_ticket(io, self.server, sleep)
        io.ticket.side_effect = None
        io.ticket.return_value = (inf.WAIT, 0, b"")
        with self.assertRaisesRegex(OSError, "in time"):
            inf.fetch_ticket(io, self.server, sleep, wait=1)

    def test_ticket_file_replaced_whole_and_private(self):
        with tempfile.TemporaryDirectory() as folder:
            path = inf.write_ticket(os.path.join(folder, "user"), TICKET)
            self.assertEqual(Path(path).read_text(), TICKET + "\n")
            inf.write_ticket(os.path.join(folder, "user"), TICKET.replace("Ann", "Bo"))
            self.assertEqual(Path(path).read_text(), TICKET.replace("Ann", "Bo") + "\n")
            self.assertEqual(os.listdir(os.path.dirname(path)), [inf.TICKET_FILE])
            if os.name == "posix":
                self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)

    def test_renewal_every_five_minutes_or_sooner(self):
        self.assertEqual(inf.next_renewal(10000, 0), 300)
        self.assertEqual(inf.next_renewal(400, 0), 200)
        self.assertEqual(inf.next_renewal(0, 100), inf.RETRY)   # (past by the PS5's clock: not asked over and over)


class Build(unittest.TestCase):
    def setUp(self):
        try:
            with patch.dict(os.environ):   # (tools/ps5/build_module.py's store marks off: the PS5 scripts' process, not the tests')
                import build_launcher
        except ImportError as error:
            self.skipTest("build script imports: %s" % error)
        self.b = build_launcher

    def test_infinity_is_optional_and_checked_first(self):
        self.assertIsNone(self.b.infinity_library(None))
        with tempfile.TemporaryDirectory() as folder:
            lib = Path(folder) / "libinfinity.a"
            with self.assertRaisesRegex(ValueError, "ps5/build.py"):
                self.b.infinity_library(lib)
            lib.write_bytes(b"not an archive")
            with self.assertRaisesRegex(ValueError, "no static library"):
                self.b.infinity_library(lib)
            lib.write_bytes(b"!<arch>\n")
            self.assertEqual(self.b.infinity_library(lib), lib.resolve())

    def test_sources_and_notices_in_place(self):
        source = (PS5 / "build_launcher.py").read_text(encoding="utf-8")
        self.assertIn('"infinity_online"', source)
        for path in ("third_party/infinity/infinity.h", "third_party/infinity/LICENSE", "third_party/infinity/parts/LICENSE",
                     "third_party/infinity/parts/include/infinity_page.h", "third_party/infinity/parts/src/page.c",
                     "third_party/infinity/parts/src/qrcodegen.c", "third_party/infinity/parts/src/os_ps5.c",
                     "tools/ps5/launcher/infinity_io.c"):
            self.assertTrue((ROOT / path).is_file(), path)
        self.assertFalse((ROOT / "third_party/qrcodegen").exists())   # (the SDK's page brings its own)
        notices = self.b.infinity_notices()
        self.assertEqual(sorted(notices), ["Infinity-SDK-parts.txt", "Infinity-SDK.txt", "qrcodegen.txt"])
        self.assertTrue(notices["qrcodegen.txt"].startswith("QR Code generator library (C)\n\nCopyright (c) Project Nayuki."))
        self.assertIn("Permission is hereby granted", notices["qrcodegen.txt"])
        self.assertNotIn(" * ", notices["qrcodegen.txt"])
        io = (PS5 / "launcher/infinity_io.c").read_text(encoding="utf-8")
        self.assertIn('"app_opensmashmp_e2e52db49b79551d69df8161"', io)
        self.assertNotIn("secret_", io)
        self.assertNotRegex(io, r'"https?://[a-z]')  # (no server address of our own: it comes from Infinity's list)


SQUARES = bytes(i % 3 == 0 for i in range(21 * 21))


class AccountPage(unittest.TestCase):
    def test_phone_page_puts_the_steps_above_the_code_and_the_wait_under_it(self):
        view = inf.page_view([
            ("heading", "Sign in with your phone"), ("text", 0, "1. Point your phone's camera at this QR code."), ("qr", 29),
            ("text", 0, "2. Finish signing in there. Your phone shows this code too:"), ("heading", "K7Q2-M9XD"),
            ("text", 3, "The code runs out soon."), ("busy", "Waiting for your phone."), ("button", "infinity.cancel", "Cancel", 3, 1)])
        self.assertEqual(view.title, "Sign in with your phone")
        self.assertEqual(view.hint, "1. Point your phone's camera at this QR code. 2. Finish signing in there. "
                                    "Your phone shows this code too:")
        self.assertEqual((view.code, view.after, view.qr), ("K7Q2-M9XD", "The code runs out soon. Waiting for your phone.", 29))
        self.assertEqual(view.rows, (("button", "infinity.cancel", "Cancel", ""),))
        self.assertIsNone(view.ask)

    def test_without_a_code_everything_is_the_hint(self):
        view = inf.page_view([("heading", "Welcome to Infinity!"), ("text", 4, "The code ran out."),
                              ("button", "infinity.sign_in", "Sign in", 1, 1)])
        self.assertEqual((view.hint, view.code, view.after, view.qr), ("The code ran out.", "", "", 0))
        self.assertEqual([row[1] for row in view.rows], ["infinity.sign_in"])

    def test_field_row_and_a_button_not_to_be_pressed_yet(self):
        view = inf.page_view([("heading", "Choose a gamertag"), ("field", "infinity.name", "Gamertag", "3 to 16.", "Al"),
                              ("button", "infinity.continue", "Continue", 1, 0), ("button", "infinity.cancel", "Cancel", 3, 1)])
        self.assertEqual(view.rows, (("field", "infinity.name", "Gamertag: Al", "Al"), ("button", "infinity.cancel", "Cancel", "")))
        self.assertEqual(view.hint, "3 to 16.")

    def test_question(self):
        view = inf.page_view([("heading", "Ann"), ("button", "infinity.sign_out", "Sign out", 3, 1),
                              ("ask", "infinity.ask", "Sign out of Ann?", "Sign out", 0)])
        self.assertEqual(view.ask, ("infinity.ask", "Sign out of Ann?", "Sign out"))


class FakeInfinity:
    """_infinity_io with a server listed and a player who signs in on their phone a few looks at the page later. page()
    says what the SDK's page.c says in each state (phone = 1), in its own words."""

    def __init__(self, signed_in=False):
        self.state = inf.SIGNED_IN if signed_in else inf.SIGNED_OUT
        self.calls, self.looks, self.cancelled, self.pages = [], 0, 0, []
        self.answers, self.new_player, self.named, self.gamertag, self.asking = [], False, [], "", False
        self.slow_code = False   # (signed out still, getting a code, as right after infinity_sign_in)
        self.servers = Mock(return_value=[(ORIGIN, DETAILS, True)])
        self.ticket = Mock(return_value=(0, 200, answer()))

    def page(self, pressed, field, answered, opened):
        state = self.account()[0]
        if state == inf.SIGNED_OUT and self.fetching:
            return inf.PAGE_NOTHING, [("heading", "Sign in with your phone"), ("busy", "Getting a code..."),
                                      ("button", "infinity.cancel", "Cancel", 3, 1)], b""
        if state == inf.SIGNED_OUT:
            if pressed == "infinity.sign_in":
                self.sign_in()
                return inf.PAGE_SIGN_IN, [("heading", "Welcome to Infinity!")], b""
            return inf.PAGE_NOTHING, [("heading", "Welcome to Infinity!"),
                                      ("button", "infinity.sign_in", "Sign in", 1, 1)], b""
        if state == inf.SIGN_IN_OPEN:
            if pressed == "infinity.cancel":
                self.cancel()
                return inf.PAGE_CANCEL, [], b""
            return inf.PAGE_NOTHING, [
                ("heading", "Sign in with your phone"), ("text", 0, "1. Point your phone's camera at this QR code."),
                ("qr", 21), ("text", 0, "2. Finish signing in there. Your phone shows this code too:"),
                ("heading", "K7Q2-M9XD"), ("busy", "Waiting for your phone. This page goes on by itself."),
                ("button", "infinity.cancel", "Cancel", 3, 1)], SQUARES
        if state == inf.CHOOSE_NAME:
            if field is not None:
                self.gamertag = field
            ok = 3 <= len(self.gamertag) <= 16
            if pressed == "infinity.continue" and ok:
                self.named.append(self.gamertag)
                self.state = inf.SIGNED_IN
                return inf.PAGE_NAME, [], b""
            return inf.PAGE_NOTHING, [
                ("heading", "Choose a gamertag"),
                ("field", "infinity.name", "Gamertag", "3 to 16 letters, digits, _ or -.", self.gamertag),
                ("button", "infinity.continue", "Continue", 1, int(ok)), ("button", "infinity.cancel", "Cancel", 3, 1)], b""
        parts = [("heading", "Ann"), ("button", "infinity.sign_out", "Sign out", 3, 1)]
        if pressed == "infinity.sign_out":
            self.asking = True
        if self.asking:
            parts.append(("ask", "infinity.ask", "Sign out of Ann?", "Sign out", 0))
            if answered:
                self.asking = False
                if answered > 0:
                    return inf.PAGE_SIGN_OUT, parts, b""
        return inf.PAGE_NOTHING, parts, b""

    def show(self, heading, hint, code, after, rows, squares, size):
        self.pages.append((heading, code, tuple(rows), size, len(squares)))

    def answer(self):
        return self.answers.pop(0) if self.answers else (0, 0)

    def open(self, folder, version):
        self.calls.append(("open", version))

    def browse(self):
        return 0

    def poll(self):
        return []

    def account(self):
        if self.state == inf.SIGN_IN_OPEN:
            self.looks += 1
            if self.looks > 6:   # (the page and services.py each look once a round)
                self.state = inf.SIGNED_IN
        url, code = ("https://id.example.net/d?c=K7Q2", "K7Q2-M9XD") if self.state == inf.SIGN_IN_OPEN else ("", "")
        return (self.state, "Ann" if self.state == inf.SIGNED_IN else "", url, code, "", True)

    fetching = False

    def sign_in(self):
        if self.slow_code:
            self.fetching = True
            return 0
        self.state = inf.CHOOSE_NAME if self.new_player else inf.SIGN_IN_OPEN
        self.gamertag = "Ann1"   # (the free one the network suggests)
        return 0

    def cancel(self):
        self.cancelled += 1
        self.state, self.fetching = inf.SIGNED_OUT, False
        return 0

    def sign_out(self):
        self.state = inf.SIGNED_OUT
        return 0


ACCOUNT_ROW = (0x4000, 1)   # Cross on the overlay's second row: the account, or its sign-in


class Network(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(mods, "ROOT", str(self.root / "marketplace")))
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.native = Mock()
        self.native.online_mods.return_value = True
        self.native.choose.return_value = (0, 0)
        self.enterContext(patch.object(mods, "_net_selection", None))
        self.infinity = FakeInfinity()
        self.enterContext(patch.dict(sys.modules, {"_opensmash_io": self.native, "_infinity_io": self.infinity,
                                                   "account_service_config": SimpleNamespace(KEY="fixture")}))
        spec = importlib.util.spec_from_file_location("ps5_menu_infinity", PS5 / "launcher/services.py")
        self.s = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.s)
        self.files = {}
        self.s.read_private = lambda name: self.files.get(name, "").strip()
        self.s.write_private = lambda name, value: self.files.__setitem__(name, value)
        self.s.get_ticket = Mock(return_value=("Test player", 2000000000))
        self.s.signin = Mock(return_value="")
        self.written = self.enterContext(patch.object(inf, "write_ticket"))
        self.enterContext(patch.object(inf.time, "sleep"))
        self.enterContext(patch.object(self.s.time, "sleep"))
        self.thread = self.enterContext(patch("_thread.start_new_thread"))
        mods.save({"installed": {}, "enabled": [], "generation": ""})

    def presses(self, *answers):
        """The player's answers to the dialogs that have rows, in order, then Circle. (A status has no rows.)"""
        left = list(answers)
        self.native.choose.side_effect = lambda title, rows, *rest: left.pop(0) if rows and left else (0, 0)

    def dialogs(self):
        """(title, rows, hint) of the dialogs shown that had rows."""
        return [call.args[:3] for call in self.native.choose.call_args_list if call.args[1]]

    def test_infinity_by_default(self):
        self.files["session"] = "saved"   # (an OpenSmash account kept on this PS5 does not choose the network)
        self.infinity.state = inf.SIGNED_IN
        self.assertEqual(self.s.network(), "infinity")
        self.assertEqual(self.s.playing(), "infinity")   # (also before home() names it)
        self.assertEqual(self.s.home(4), "online")
        self.assertEqual(os.environ["SSU_ONLINE_NETWORK"], "infinity")
        self.assertEqual(self.infinity.calls, [("open", inf.VERSION)])
        self.written.assert_called_once_with(self.s.ACCOUNT, TICKET)
        self.s.get_ticket.assert_not_called()
        self.assertNotIn("online_network.txt", self.files)   # (a default, not a choice written for the player)

    def test_opensmash_by_default_without_the_infinity_sdk(self):
        self.files["session"] = "saved"
        with patch.dict(sys.modules, {"_infinity_io": None}):
            self.assertEqual(self.s.network(), "opensmash")
            self.assertEqual(self.s.playing(), "opensmash")
            self.assertEqual(self.s.home(4), "online")
        self.assertEqual(os.environ["SSU_ONLINE_NETWORK"], "opensmash")
        self.s.get_ticket.assert_called_once_with("saved")
        self.assertEqual(self.infinity.calls, [])

    def test_opensmash_chosen_is_unchanged(self):
        self.files["online_network.txt"] = "opensmash"
        self.files["session"] = "saved"
        self.assertEqual(self.s.home(4), "online")
        self.assertEqual(os.environ["SSU_ONLINE_NETWORK"], "opensmash")
        self.assertTrue(os.environ["SSBU_ONLINE_TICKET_FILE"].endswith("lobby_ticket.txt"))
        self.assertNotIn("SSBU_OFFICIAL_LOBBY", os.environ)
        self.assertNotIn("SSBU_NET_RELAY", os.environ)
        self.s.get_ticket.assert_called_once_with("saved")
        self.assertEqual(self.infinity.calls, [])

    def test_infinity_signed_in_at_start_plays_online_at_once(self):
        self.files["online_network.txt"] = "infinity\n"
        self.infinity.state = inf.SIGNED_IN
        self.assertEqual(self.s.home(4), "online")
        self.assertEqual(self.infinity.calls, [("open", inf.VERSION)])
        self.assertEqual(os.environ["SSU_ONLINE_NETWORK"], "infinity")
        self.assertEqual(os.environ["SSBU_OFFICIAL_LOBBY"], "smash.example.net:39421")
        self.assertTrue(os.environ["SSBU_ONLINE_TICKET_FILE"].endswith(inf.TICKET_FILE))
        self.assertNotIn("SSBU_NET_RELAY", os.environ)
        self.assertEqual(os.environ["OPENSMASH_SESSION_MODE"], "online")
        self.written.assert_called_once_with(self.s.ACCOUNT, TICKET)
        self.s.get_ticket.assert_not_called()
        self.thread.assert_called_once()
        self.assertTrue(self.s.in_game("online"))  # (the settings gate: ps5_authenticated)
        # No secret in the launch log.
        for call in self.native.log.call_args_list:
            self.assertNotIn("Ann", call.args[0])
            self.assertNotIn(TICKET, call.args[0])

    def test_sign_in_by_qr_code_then_online(self):
        self.files["online_network.txt"] = "infinity"
        self.assertEqual(self.s.home(4), "ready")
        self.written.assert_not_called()
        self.presses(ACCOUNT_ROW)
        self.assertTrue(self.s.in_game("online"))
        title, rows, hint = self.dialogs()[0]   # (the Online tile with nobody signed in: the overlay, which says why)
        self.assertEqual((title, rows), ("Online play", ["Server    Infinity", "Sign in to Infinity with your phone",
                                                         "Back to the game"]))
        self.assertIn("R1 + touchpad, Online tab", hint)
        self.s.signin.assert_not_called()   # (never the PS5's browser)
        # The SDK's phone page, once, with its own QR squares: the same page is not sent again while it waits.
        self.assertEqual(self.infinity.pages, [("Sign in with your phone", "K7Q2-M9XD", ("Cancel",), 21, 21 * 21)])
        self.assertEqual(os.environ["OPENSMASH_SESSION_MODE"], "online")
        self.written.assert_called_once_with(self.s.ACCOUNT, TICKET)
        self.assertEqual(self.infinity.cancelled, 0)

    def test_circle_on_the_qr_page_ends_the_sign_in(self):
        self.files["online_network.txt"] = "infinity"
        self.assertEqual(self.s.home(4), "ready")
        self.infinity.answers = [(self.s.BACK, 0)]
        self.presses(ACCOUNT_ROW)
        self.assertFalse(self.s.in_game("online"))
        self.assertEqual(self.infinity.cancelled, 1)
        self.assertEqual(os.environ["OPENSMASH_SESSION_MODE"], "ready")
        self.written.assert_not_called()

    def test_circle_while_getting_a_code_ends_the_sign_in(self):
        self.files["online_network.txt"] = "infinity"
        self.assertEqual(self.s.home(4), "ready")
        self.infinity.slow_code = True
        self.infinity.answers = [(self.s.BACK, 0)]
        self.presses(ACCOUNT_ROW)
        self.assertFalse(self.s.in_game("online"))
        self.assertEqual(self.infinity.cancelled, 1)   # (signed out yet, but a sign-in was started: it is ended)

    def test_signing_out_a_held_account_lets_another_sign_in(self):
        self.files["online_network.txt"] = "infinity"
        self.infinity.state = inf.ACCOUNT_HELD
        self.assertEqual(self.s.home(4), "ready")
        self.infinity.answers = [(self.s.X, 0)]
        self.presses(ACCOUNT_ROW, (self.s.X, 1), (self.s.X, 0))   # (the page's question: Sign out; then the notice)
        self.assertFalse(self.s.in_game("online"))
        self.assertEqual(self.infinity.state, inf.SIGNED_OUT)
        self.assertEqual(os.environ["OPENSMASH_SESSION_MODE"], "ready")   # (no session ran: none to end)
        self.assertEqual(self.infinity.cancelled, 0)

    def test_the_pages_cancel_button(self):
        self.files["online_network.txt"] = "infinity"
        self.assertEqual(self.s.home(4), "ready")
        self.infinity.answers = [(self.s.X, 0)]
        self.presses(ACCOUNT_ROW)
        self.assertFalse(self.s.in_game("online"))
        self.assertEqual(self.infinity.cancelled, 1)   # (by the page itself: nothing left to end after it)
        self.assertEqual(self.infinity.state, inf.SIGNED_OUT)

    def test_the_d_pad_does_not_cancel_the_qr_page(self):
        self.files["online_network.txt"] = "infinity"
        self.assertEqual(self.s.home(4), "ready")
        self.infinity.answers = [(0x80, 0), (0x20, 0)]   # (left, right)
        self.presses(ACCOUNT_ROW)
        self.assertTrue(self.s.in_game("online"))
        self.assertEqual(self.infinity.cancelled, 0)

    def test_a_new_player_types_a_gamertag(self):
        self.files["online_network.txt"] = "infinity"
        self.assertEqual(self.s.home(4), "ready")
        self.infinity.new_player = True
        self.native.mod_view.return_value = (self.s.DONE, 0, " Player_2 ")
        self.infinity.answers = [(self.s.X, 0), (self.s.X, 1)]   # the field, then Continue
        self.presses(ACCOUNT_ROW)
        self.assertTrue(self.s.in_game("online"))
        self.assertEqual(self.infinity.named, ["Player_2"])
        self.assertEqual(self.native.mod_view.call_args.args[:2], (self.s.KEYBOARD, "Ann1"))
        rows = [page[2] for page in self.infinity.pages]
        self.assertEqual(rows[:2], [("Gamertag: Ann1", "Continue", "Cancel"), ("Gamertag: Player_2", "Continue", "Cancel")])
        self.assertEqual(os.environ["OPENSMASH_SESSION_MODE"], "online")

    def test_a_gamertag_too_short_cannot_go_on(self):
        self.files["online_network.txt"] = "infinity"
        self.s.home(4)
        self.infinity.new_player = True
        self.native.mod_view.return_value = (self.s.DONE, 0, "Al")
        self.infinity.answers = [(self.s.X, 0), (self.s.BACK, 0)]
        self.presses(ACCOUNT_ROW)
        self.assertFalse(self.s.in_game("online"))
        self.assertEqual(self.infinity.pages[-1][2], ("Gamertag: Al", "Cancel"))
        self.assertEqual(self.infinity.named, [])
        self.assertEqual(self.infinity.cancelled, 1)

    def test_a_sign_out_during_a_renewal_writes_no_ticket(self):
        self.files["online_network.txt"] = "infinity"
        self.infinity.state = inf.SIGNED_IN
        self.assertEqual(self.s.home(4), "online")
        self.written.reset_mock()

        def signed_out_meanwhile(address, origin):
            self.s._infinity_sessions[0] += 1   # (what the account page's Sign out does, while this asks)
            return (0, 200, answer())
        self.infinity.ticket.side_effect = signed_out_meanwhile
        with self.assertRaises(inf.NotSignedIn):
            self.s._infinity_ticket()
        self.written.assert_not_called()

    def test_signed_out_elsewhere_ends_the_renewal(self):
        self.files["online_network.txt"] = "infinity"
        self.infinity.state = inf.SIGNED_IN
        self.assertEqual(self.s.home(4), "online")
        self.infinity.ticket.return_value = (inf.E_SIGNED_OUT, 0, b"")
        sleeps = []
        with patch.object(self.s.time, "sleep", sleeps.append):
            self.s.infinity_renew(2000000000)
        self.assertEqual(len(sleeps), 1)
        self.assertEqual(os.environ["OPENSMASH_SESSION_MODE"], "ready")

    def test_no_server_listed_is_local_play_with_the_reason(self):
        self.files["online_network.txt"] = "infinity"
        self.infinity.servers.return_value = [("https://other.example.net", DETAILS, False)]
        self.assertEqual(self.s.home(4), "local")
        self.assertNotIn("SSBU_OFFICIAL_LOBBY", os.environ)
        self.assertNotIn("SSBU_ONLINE_TICKET_FILE", os.environ)
        self.assertFalse(self.s.in_game("online"))
        self.assertIn("Infinity's list", self.native.choose.call_args.args[2])

    def test_refused_ticket_at_start_waits_for_online(self):
        self.files["online_network.txt"] = "infinity"
        self.infinity.state = inf.SIGNED_IN
        self.infinity.ticket.return_value = (0, 500, b"")
        self.assertEqual(self.s.home(4), "ready")
        self.assertEqual(os.environ["SSBU_OFFICIAL_LOBBY"], "smash.example.net:39421")
        self.infinity.ticket.return_value = (0, 200, answer())
        self.assertTrue(self.s.in_game("online"))

    def test_offline_plays_locally_and_says_why(self):
        self.files["online_network.txt"] = "offline"
        self.files["session"] = "saved"
        self.assertEqual(self.s.home(4), "local")
        self.assertEqual(os.environ["SSU_ONLINE_NETWORK"], "offline")
        self.s.get_ticket.assert_not_called()
        self.assertFalse(self.s.in_game("online"))
        self.assertIn("Online play is off", self.native.choose.call_args.args[2])

    def test_choosing_a_network_is_saved_for_the_next_launch(self):
        self.files["online_network.txt"] = "opensmash"
        self.s.home(4)
        self.native.choose.side_effect = [(self.s.X, 0), (self.s.X, 0)]
        self.assertTrue(self.s.in_game("network"))
        self.assertEqual(self.files["online_network.txt"], "infinity\n")
        title, rows = self.native.choose.call_args_list[0].args[:2]
        self.assertEqual(rows, ["Infinity", "OpenSmash servers    (chosen)", "Offline", "Back"])
        self.assertEqual(os.environ["SSU_ONLINE_NETWORK"], "opensmash")  # (this launch keeps its network)

    def test_no_infinity_in_a_build_without_the_library(self):
        self.files["online_network.txt"] = "infinity"
        with patch.dict(sys.modules, {"_infinity_io": None}):
            self.assertEqual(self.s.home(4), "ready")
            self.assertEqual(self.s.network(), "opensmash")
            self.assertEqual(os.environ["SSU_ONLINE_NETWORK"], "opensmash")
            self.assertEqual(self.infinity.calls, [])
            self.native.choose.side_effect = [(self.s.BACK, 0)]
            self.s.in_game("network")
            self.assertEqual(self.native.choose.call_args.args[1], ["OpenSmash servers    (chosen)", "Offline", "Back"])

    def test_sign_out_removes_the_ticket_and_ends_renewal(self):
        self.files["online_network.txt"] = "infinity"
        self.infinity.state = inf.SIGNED_IN
        self.assertEqual(self.s.home(4), "online")
        sessions = self.s._infinity_sessions[0]
        # The page's Sign out, its question (the dialog's second row: Sign out), then the notice.
        self.infinity.answers = [(self.s.X, 0)]
        self.native.choose.side_effect = [(self.s.X, 1), (self.s.X, 0)]
        self.assertFalse(self.s.in_game("account"))   # (no longer online)
        self.assertEqual(self.infinity.pages[0][:3], ("Ann", "", ("Sign out",)))
        self.assertEqual(self.native.choose.call_args_list[0].args[:2], ("Sign out of Ann?", ["Back", "Sign out"]))
        self.assertEqual(self.infinity.state, inf.SIGNED_OUT)
        self.assertEqual(os.environ["OPENSMASH_SESSION_MODE"], "ending")
        self.assertEqual(self.s._infinity_sessions[0], sessions + 1)   # (a renewal on its way writes nothing now)

    def test_no_to_the_sign_out_question_keeps_the_account(self):
        self.files["online_network.txt"] = "infinity"
        self.infinity.state = inf.SIGNED_IN
        self.assertEqual(self.s.home(4), "online")
        self.infinity.answers = [(self.s.X, 0), (0, 0), (self.s.BACK, 0)]
        self.native.choose.side_effect = [(self.s.BACK, 0)]
        self.assertTrue(self.s.in_game("account"))
        self.assertEqual(self.infinity.state, inf.SIGNED_IN)
        self.assertEqual(os.environ["OPENSMASH_SESSION_MODE"], "online")
        self.assertEqual(self.infinity.cancelled, 0)

    # ---- The Online play page: the server and the sign-in, for the Online tile to play with ----
    def test_online_tile_never_opens_the_browser(self):
        self.files["online_network.txt"] = "opensmash"
        self.assertEqual(self.s.home(4), "ready")
        self.assertFalse(self.s.in_game("online"))
        title, rows, hint = self.dialogs()[0]
        self.assertEqual((title, rows), ("Online play", ["Server    OpenSmash servers",
                                                         "Sign in to OpenSmash (opens the PS5's browser)", "Back to the game"]))
        self.assertEqual(hint, self.s.SET_UP_FIRST)
        self.s.signin.assert_not_called()
        self.s.get_ticket.assert_not_called()

    def test_opensmash_sign_in_is_the_overlays_and_the_tile_then_plays(self):
        self.files["online_network.txt"] = "opensmash"
        self.assertEqual(self.s.home(4), "ready")
        self.s.signin.return_value = "new"
        self.presses(ACCOUNT_ROW)
        self.assertTrue(self.s.in_game("overlay"))   # (online: the C side's ps5_authenticated)
        self.s.signin.assert_called_once()
        self.s.get_ticket.assert_called_once_with("new")
        self.assertEqual(os.environ["OPENSMASH_SESSION_MODE"], "online")
        self.assertTrue(self.s.in_game("online"))
        self.s.signin.assert_called_once()

    def test_saved_opensmash_session_goes_online_from_the_tile(self):
        self.files["online_network.txt"] = "opensmash"
        self.assertEqual(self.s.home(4), "ready")
        self.files["session"] = "saved"   # (signed in on the overlay of a launch that could not go online, say)
        self.assertTrue(self.s.in_game("online"))
        self.s.get_ticket.assert_called_once_with("saved")
        self.assertEqual(self.dialogs(), [])
        self.s.signin.assert_not_called()

    def test_overlay_says_where_the_player_stands(self):
        self.files["online_network.txt"] = "opensmash"
        self.files["session"] = "saved"
        self.assertEqual(self.s.home(4), "online")
        self.assertTrue(self.s.in_game("overlay"))
        self.assertEqual(self.dialogs(), [("Online play", ["Server    OpenSmash servers", "OpenSmash account",
                                                           "Back to the game"], "You are online on OpenSmash servers.")])

    def test_another_server_is_chosen_and_signed_in_to_for_the_next_launch(self):
        self.files["online_network.txt"] = "opensmash"
        self.files["session"] = "saved"
        self.assertEqual(self.s.home(4), "online")
        # Server, Infinity, its notice; then the account row: the phone page; its notice.
        self.presses((self.s.X, 0), (self.s.X, 0), (self.s.X, 0), ACCOUNT_ROW, (self.s.X, 0))
        self.assertTrue(self.s.in_game("overlay"))   # (still online on OpenSmash)
        self.assertEqual(self.files["online_network.txt"], "infinity\n")
        dialogs = self.dialogs()
        self.assertEqual(dialogs[3][1:], (["Server    Infinity", "Sign in to Infinity with your phone", "Back to the game"],
                                          "Infinity from the next launch: close SSU from PS5 Home and open it again."))
        self.assertEqual(self.infinity.pages, [("Sign in with your phone", "K7Q2-M9XD", ("Cancel",), 21, 21 * 21)])
        self.assertEqual(dialogs[4][0], "Signed in")
        self.assertEqual(dialogs[5][1][1], "Infinity account    Ann")
        # This launch stays what it was: no Infinity ticket, no lobby of Infinity's.
        self.written.assert_not_called()
        self.assertNotIn("SSBU_OFFICIAL_LOBBY", os.environ)
        self.assertEqual(os.environ["SSU_ONLINE_NETWORK"], "opensmash")
        self.native.choose.side_effect = None
        self.assertEqual(self.s.home(4), "online")   # (the next launch: on Infinity at once)
        self.assertEqual(os.environ["SSU_ONLINE_NETWORK"], "infinity")
        self.written.assert_called_once_with(self.s.ACCOUNT, TICKET)
        self.assertEqual(self.infinity.calls, [("open", inf.VERSION)])

    def test_signing_out_of_the_other_network_keeps_this_session(self):
        self.files["session"] = "saved"
        self.files["online_network.txt"] = "infinity"
        self.infinity.state = inf.SIGNED_IN
        self.assertEqual(self.s.home(4), "online")
        self.files["online_network.txt"] = "opensmash"   # (chosen for the next launch)
        removed = self.enterContext(patch.object(self.s.os, "remove"))
        # The account row, Sign out, Forget account, the notice.
        self.presses(ACCOUNT_ROW, (self.s.X, 1), (self.s.X, 1), (self.s.X, 0))
        self.assertTrue(self.s.in_game("overlay"))
        self.assertEqual([Path(call.args[0]).name for call in removed.call_args_list], ["session", "lobby_ticket.txt"])
        self.assertEqual(os.environ["OPENSMASH_SESSION_MODE"], "online")
        self.assertIn("signed out of OpenSmash", self.dialogs()[-2][2])

    def test_offline_has_no_account_row(self):
        self.files["online_network.txt"] = "offline"
        self.assertEqual(self.s.home(4), "local")
        self.assertFalse(self.s.in_game("overlay"))
        self.assertEqual(self.dialogs(), [("Online play", ["Server    Offline", "Back to the game"],
                                           "Online play is off. Choose a server to play online.")])

    def test_no_touchpad_alone_shortcut_and_the_tile_signs_nobody_in(self):
        menu = (ROOT / "runtime/gpu_menu.c").read_text(encoding="utf-8")
        self.assertNotIn('ps5_service_open("overlay"', menu)
        self.assertNotIn("*guide |= 8", menu)
        self.assertIn("*guide |= 2;", menu)   # (L1 + touchpad: Debug)
        self.assertIn("*guide |= 4;", menu)   # (R1 + touchpad: Settings)
        self.assertNotIn("Online      Touchpad", (PS5 / "launcher/boot_view.h").read_text(encoding="utf-8"))
        services = (ROOT / "runtime/ps5/services.c").read_text(encoding="utf-8")
        self.assertIn('!strcmp(page, "overlay")', services)
        source = (PS5 / "launcher/services.py").read_text(encoding="utf-8")
        tile = source[source.index("def online():"):source.index("def account():")]
        self.assertNotIn("signin(", tile)
        self.assertNotIn("infinity_page(", tile)

    def test_a_signed_in_players_name_is_the_accounts_and_not_editable(self):
        menu = (ROOT / "runtime/gpu_menu.c").read_text(encoding="utf-8")
        row = menu[menu.index("if (net_ticket_named())"):menu.index("r = add(R_NET_DIRECT")]
        signed_in, signed_out = row.split("else", 1)
        self.assertIn('add(R_NET_NAME, K_INFO, W_NONE, "Your name"', signed_in)
        self.assertIn("net_player_name()", signed_in)
        self.assertIn('add(R_NET_NAME, K_TEXT, W_RESTART, "Your name"', signed_out)
        relay = (ROOT / "runtime/net_relay.c").read_text(encoding="utf-8")
        self.assertIn("int net_ticket_named(void)", relay)

    def test_renewal_keeps_the_ticket_fresh_until_the_session_ends(self):
        self.files["online_network.txt"] = "infinity"
        self.infinity.state = inf.SIGNED_IN
        self.s.home(4)
        self.written.reset_mock()
        self.infinity.ticket.side_effect = [(0, 503, b""), (0, 200, answer())]
        sleeps = []

        def sleep(seconds):
            sleeps.append(seconds)
            if len(sleeps) == 3:
                os.environ["OPENSMASH_SESSION_MODE"] = "ending"
        with patch.object(self.s.time, "sleep", sleep):
            self.s.infinity_renew(2000000000)
        self.assertEqual(sleeps[0], inf.RENEW)
        self.written.assert_called_once_with(self.s.ACCOUNT, TICKET)

NATIVE = sys.platform.startswith("linux") and platform.machine() == "x86_64" and shutil.which("clang")

# The SDK's account page (page.c, phone = 1) for a sign-in that is open, then the settings renderer's page with its
# squares, drawn with recorded rectangles: the dark ones must make up the same QR code as the SDK's, and as qrcodegen
# makes of the address, in whole pixels, with a white quiet zone around it, on screen at 720p to 2160p.
QR_VIEW = r"""
#include <assert.h>
#include <stdio.h>
#include "ps5/settings_view.c"
#include "infinity_page.h"
#include "qrcodegen.h"
int infp_os_open_url(const char *url) { assert(!"a console's page opens no browser"); return 0; }
static const uint8_t *page_squares;
static uint32_t page_size;
static char page_hint[320], page_after[256], page_code[16], page_title[192], page_rows[4][64];
static int page_count, seen_code;
static void append(char *to, size_t cap, const char *s) {
    size_t n = strlen(to);
    snprintf(to + n, cap - n, "%s%s", n ? " " : "", s);
}
static void p_heading(void *u, const char *s) {
    if (!page_title[0]) snprintf(page_title, sizeof page_title, "%s", s);
    else snprintf(page_code, sizeof page_code, "%s", s), seen_code = 1;
}
static void p_text(void *u, uint32_t tone, const char *s) {
    if (seen_code) append(page_after, sizeof page_after, s); else append(page_hint, sizeof page_hint, s);
}
static void p_busy(void *u, const char *s) { p_text(u, 0, s); }
static int p_button(void *u, const char *id, const char *label, uint32_t style, uint32_t on) {
    snprintf(page_rows[page_count++], 64, "%s", label);
    return 0;
}
static void p_field(void *u, const char *id, const char *l, const char *h, char *t, uint32_t cap) { assert(0); }
static int p_ask(void *u, const char *id, const char *q, const char *y, uint32_t s) { assert(0); return 0; }
static void p_qr(void *u, const uint8_t *squares, uint32_t size) { page_squares = squares; page_size = size; }
typedef struct { float x, y, w, h; unsigned c; } Rect;
static Rect rects[20000];
static int nrects;
int ps5_cross_select(void) { return 0; }
void ovl_rect(float x, float y, float w, float h, unsigned c) { assert(nrects < 20000); rects[nrects++] = (Rect){x, y, w, h, c}; }
void ovl_quad_soft(const float p[8], unsigned c) {}
float ovl_mod_glyph(float x, float y, float px, unsigned c, int title, unsigned cp) { return px * .5f; }
static void check(const Ps5ServiceView *v, float W, float H) {
    nrects = 0;
    ps5_settings_service(v, W, H);
    int n = v->qr_size, quiet = -1;
    for (int i = 0; i < nrects; ++i)   /* the white square: (n + 8) modules a side */
        if (rects[i].c == WHITE && rects[i].w == rects[i].h && rects[i].w >= n + 8) quiet = i;
    assert(quiet >= 0);
    Rect q = rects[quiet];
    float m = q.w / (n + 8);
    assert(m >= 3 && m == (int)m && q.x == (int)q.x && q.y == (int)q.y);
    assert(q.x >= 0 && q.y >= 0 && q.x + q.w <= W && q.y + q.h <= H);
    static unsigned char seen[PS5_QR_MAX * PS5_QR_MAX];
    memset(seen, 0, sizeof seen);
    for (int i = quiet + 1; i < nrects; ++i) {
        Rect r = rects[i];
        if (r.c != RGB(0, 0, 0)) continue;
        int col = (int)((r.x - q.x) / m) - 4, row = (int)((r.y - q.y) / m) - 4, len = (int)(r.w / m);
        assert(r.h == m && row >= 0 && row < n && col >= 0 && col + len <= n);
        for (int k = 0; k < len; ++k) seen[row * n + col + k] = 1;
    }
    assert(!memcmp(seen, v->qr, (size_t)n * n));
}
int main(void) {
    uint8_t code[qrcodegen_BUFFER_LEN_FOR_VERSION(12)], work[qrcodegen_BUFFER_LEN_FOR_VERSION(12)];
    const char *urls[] = {"https://id.infinitymp.dev/device?code=K7Q2-M9XD",
                          "https://id.infinitymp.dev/device?code=K7Q2-M9XD&client=app_opensmashmp_e2e52db49b79551d69df8161&platform=ps5&x=0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"};
    InfinityPageUi ui = {.size = sizeof ui, .opened = 1, .heading = p_heading, .text = p_text, .busy = p_busy,
                         .button = p_button, .field = p_field, .ask = p_ask, .qr = p_qr, .phone = 1};
    for (int u = 0; u < 3; ++u) {
        InfinityAccount a = {.size = sizeof a, .state = INFINITY_SIGN_IN_OPEN, .online = 1};
        snprintf(a.url, sizeof a.url, "%s", u < 2 ? urls[u] : "");
        strcpy(a.code, "K7Q2-M9XD");
        char name[32];
        page_squares = NULL, page_size = 0, page_count = seen_code = 0;
        page_hint[0] = page_after[0] = page_code[0] = page_title[0] = 0;
        assert(infinity_page_draw(&ui, &a, name) == INFINITY_PAGE_NOTHING);
        assert(!strcmp(page_title, "Sign in with your phone") && page_count == 1 && !strcmp(page_rows[0], "Cancel"));
        if (u == 2) {   /* (no address yet: "Getting a code...", no QR code) */
            assert(!page_squares && !seen_code && strstr(page_hint, "Getting a code"));
            continue;
        }
        assert(page_squares && page_size && page_size <= PS5_QR_MAX && !strcmp(page_code, "K7Q2-M9XD"));
        assert(strstr(page_hint, "1. Point your phone's camera") && strstr(page_hint, "2. Finish signing in"));
        assert(strstr(page_after, "Waiting for your phone"));
        assert(qrcodegen_encodeText(urls[u], work, code, qrcodegen_Ecc_MEDIUM, qrcodegen_VERSION_MIN, 12, qrcodegen_Mask_AUTO, true));
        int n = qrcodegen_getSize(code);
        assert((uint32_t)n == page_size);
        for (int y = 0; y < n; ++y)
            for (int x = 0; x < n; ++x) assert(page_squares[y * n + x] == qrcodegen_getModule(code, x, y));
        /* What ps5_service_page puts in the view. */
        Ps5ServiceView v = {.count = 1, .live = 1};
        v.qr_size = n;
        memcpy(v.qr, page_squares, (size_t)n * n);
        strcpy(v.rows[0], page_rows[0]);
        snprintf(v.qr_code, sizeof v.qr_code, "%s", page_code);
        snprintf(v.qr_after, sizeof v.qr_after, "%s", page_after);
        snprintf(v.title, sizeof v.title, "%s", page_title);
        snprintf(v.hint, sizeof v.hint, "%s", page_hint);
        check(&v, 1920, 1080);
        check(&v, 1280, 720);
        check(&v, 3840, 2160);
    }
    /* No squares (an address too long for a QR code): the page still shows, with no dark squares. */
    Ps5ServiceView plain = {.count = 1, .live = 1};
    strcpy(plain.qr_code, "K7Q2-M9XD");
    strcpy(plain.hint, "1. Open this address on your phone: https://example.net/");
    nrects = 0;
    ps5_settings_service(&plain, 1920, 1080);
    for (int i = 0; i < nrects; ++i) assert(rects[i].c != RGB(0, 0, 0));
    assert(nrects > 0);
    return 0;
}
"""


@unittest.skipUnless(NATIVE, "Linux x64 clang required")
class NativeInfinity(unittest.TestCase):
    def run_c(self, name, *sources, flags=()):
        with tempfile.TemporaryDirectory() as out:
            exe = Path(out) / name
            subprocess.run(["clang", "-std=gnu11", "-O1", "-pthread", *flags, *sources, "-o", exe],
                           cwd=ROOT, check=True, timeout=120)
            run = subprocess.run([exe], capture_output=True, text=True, timeout=30)
            self.assertEqual(run.returncode, 0, run.stderr)
            return run.stdout

    def test_sign_in_page_draws_a_scannable_grid_of_whole_pixels(self):
        with tempfile.TemporaryDirectory() as out:
            Path(out, "windows.h").write_text("#define GetTickCount64() 0ull\n")
            source = Path(out) / "qrview.c"
            source.write_text(QR_VIEW)
            exe = Path(out) / "qrview"
            parts = "third_party/infinity/parts/"
            subprocess.run(["clang", "-std=gnu11", "-D__PROSPERO__", "-I" + out, "-Iruntime", "-Ithird_party/infinity",
                            "-I" + parts + "include", "-I" + parts + "src", source, parts + "src/page.c",
                            parts + "src/qrcodegen.c", "-pthread", "-o", exe], cwd=ROOT, check=True, timeout=120)
            run = subprocess.run([exe], capture_output=True, text=True, timeout=30)
            self.assertEqual(run.returncode, 0, run.stderr)

    def test_ticket_request_sends_the_pass_to_that_server_only(self):
        self.assertIn("ticket ok", self.run_c("ticket", "tools/ps5/launcher/online_http.c", "tools/dev/ps5tickettest.c",
                                              flags=["-Itools/ps5/launcher"]))


if __name__ == "__main__":
    unittest.main()
