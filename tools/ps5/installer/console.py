"""The player's PS5: what is on it now, and putting SmashMP and the player's game files there.

Files go over the console's FTP server (ftpsrv, port 2121; other loaders use 1337), and ShadowMountPlus, which adds the
app folder to the home screen, is driven over its HTTP API (port 10101). Python's standard library only.

SmashMP is a loose app folder, /data/homebrew/PPSA96505 (the folder tools/ps5/launcher/app.c reads as /app0). The player's
own files live in it too: the base game, the update, prod.keys, dlc/, "SSU Log", and the settings the launcher reads
beside eboot.bin. The console's build, saves and mods are in /data/opensmash, which this never touches.

Nothing of the player's is deleted. An update replaces only the files that SmashMP's zip holds, and deletes only files that
an earlier SmashMP put there (smashmp-setup.json lists them). A file is sent under a name nobody reads (.part) and gets its
own once it is whole, so a transfer that stops leaves the PS5 as it was and goes on from there the next time.
"""
from __future__ import annotations

import ftplib
import io
import json
import re
import socket
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

TITLE = "PPSA96505"                         # SmashStation Ultimate's title: SmashMP takes its place
HOMEBREW = "/data/homebrew"
APP = f"{HOMEBREW}/{TITLE}"
DLC = f"{APP}/dlc"
PACKAGE = f"{HOMEBREW}/{TITLE}.ffpkg"       # the same title as a package: ShadowMountPlus wants one of the two
RECORD = f"{APP}/smashmp-setup.json"        # what this setup put there last
FTP_PORTS = (2121, 1337)
API_PORT = 10101
BLOCK = 1 << 20
KEYS_LIMIT = 2 << 20                        # the launcher reads no bigger prod.keys (archive_program.personal_keys)


class Problem(Exception):
    """Something the player can act on: the message is shown as it is."""


class Cancelled(Exception):
    pass


def parse_address(text: str) -> tuple[str, int | None]:
    """ "192.168.1.20", "192.168.1.20:2121" or "ftp://192.168.1.20:2121/" as (host, port or None)."""
    t = re.sub(r"^\s*(ftp|http)://", "", text.strip(), flags=re.IGNORECASE).strip("/ ")
    m = re.fullmatch(r"([A-Za-z0-9.-]+)(?::(\d{1,5}))?", t)
    if not m or (m.group(2) and not 0 < int(m.group(2)) < 65536):
        raise Problem("That is not an address. It looks like 192.168.1.20, and your PS5 shows it in Settings > Network > "
                      "Connection Status > View Connection Status.")
    if re.fullmatch(r"[\d.]+", m.group(1)):
        parts = m.group(1).split(".")
        if len(parts) != 4 or any(not p or int(p) > 255 for p in parts):
            raise Problem("That address is not complete: it has four numbers, like 192.168.1.20.")
    return m.group(1), int(m.group(2)) if m.group(2) else None


def size_text(n: float) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit in ("bytes", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return ""


def parse_list(lines) -> list[tuple[str, int | None, bool]]:
    """[(name, size, is folder)] from LIST lines ("-rwxrwxrwx 1 0 0 23541004803 Dec 03 16:15 Smash.xci")."""
    out = []
    for line in lines:
        p = line.split(None, 8)
        if len(p) < 9 or p[0][:1] not in ("-", "d", "l") or p[8] in (".", ".."):
            continue
        folder = p[0][0] == "d"
        out.append((p[8], None if folder or not p[4].isdigit() else int(p[4]), folder))
    return out


class Ftp:
    """The few FTP operations this needs, over an ftplib.FTP."""

    def __init__(self, ftp):
        self.ftp = ftp

    @classmethod
    def connect(cls, host: str, port: int, timeout: float = 20) -> "Ftp":
        ftp = ftplib.FTP(encoding="utf-8")
        ftp.connect(host, port, timeout=timeout)
        ftp.login()                 # anonymous: what the console's FTP servers take
        ftp.set_pasv(True)
        f = cls(ftp)
        f.selfs_as_they_are()
        return f

    def selfs_as_they_are(self) -> None:
        """ftpsrv (its FEAT lists SELF) shows a PS5 program, a SELF such as eboot.bin or a .prx, as the ELF inside it: SIZE,
        LIST and RETR give the ELF's size and bytes, not the ones that were sent and are on the disk (133,088,629 bytes of
        eboot.bin are 138,074,424 then). A sent program then never looks whole. Its SELF command turns that off and on
        again, for this connection only."""
        try:
            features = self.ftp.sendcmd("FEAT")
        except ftplib.Error:
            return                  # no FEAT: not ftpsrv
        if not re.search(r"^\s*SELF\s*$", features, re.MULTILINE | re.IGNORECASE):
            return
        for _ in range(2):          # "226 SELF transfer mode disabled"; "enabled": it was off, so once more
            if "enabled" not in self.ftp.sendcmd("SELF").lower():
                return

    def close(self) -> None:
        try:
            self.ftp.close()
        except OSError:
            pass

    def size(self, path: str) -> int | None:
        """A file's size, None when there is none."""
        try:
            self.ftp.voidcmd("TYPE I")
            n = self.ftp.size(path)
            return None if n is None else int(n)
        except ftplib.error_perm:
            return None

    def is_folder(self, path: str) -> bool:
        try:
            self.ftp.cwd(path)
        except ftplib.error_perm:
            return False
        self.ftp.cwd("/")
        return True

    def list(self, path: str) -> list[tuple[str, int | None, bool]] | None:
        """What is in a folder, None when there is none. Taken from inside it: ftpsrv 0.22 lists the current folder
        whatever path MLSD names, and has no NLST."""
        try:
            self.ftp.cwd(path)
        except ftplib.error_perm:
            return None
        try:
            lines: list[str] = []
            try:
                self.ftp.retrlines("LIST", lines.append)
            except ftplib.error_perm:       # an empty folder, for some servers
                return []
            return parse_list(lines)
        finally:
            self.ftp.cwd("/")

    def walk(self, path: str, depth: int = 3) -> list[tuple[str, int]]:
        """[(path under `path`, size)] of every file in a folder and its subfolders, `depth` deep."""
        out = []
        for name, size, is_dir in self.list(path) or []:
            if is_dir and depth > 1:
                out += [(f"{name}/{sub}", n) for sub, n in self.walk(f"{path}/{name}", depth - 1)]
            elif not is_dir:
                out.append((name, size or 0))
        return out

    def make_folders(self, path: str) -> None:
        at = ""
        for part in path.strip("/").split("/"):
            at += "/" + part
            if not self.is_folder(at):
                try:
                    self.ftp.mkd(at)
                except ftplib.error_perm:
                    if not self.is_folder(at):
                        raise Problem(f"The PS5 does not let this make the folder {at}. Is the FTP server running with full access?")

    def rename(self, a: str, b: str) -> None:
        self.ftp.rename(a, b)

    def delete(self, path: str) -> bool:
        try:
            self.ftp.voidcmd(f"DELE {path}")     # not ftplib's delete(): ftpsrv answers 226, which that takes for an error
            return True
        except ftplib.error_perm:
            return False

    def read(self, path: str, limit: int = 65536) -> bytes | None:
        out = io.BytesIO()
        try:
            self.ftp.retrbinary(f"RETR {path}", lambda b: out.write(b) if out.tell() < limit else None)
        except ftplib.error_perm:
            return None
        return out.getvalue()

    def write(self, path: str, data: bytes) -> None:
        self.ftp.storbinary(f"STOR {path}", io.BytesIO(data))

    def send(self, src, path: str, offset: int, on_sent, cancel: threading.Event) -> None:
        """The rest of the open file src, from offset, to path."""
        self.ftp.voidcmd("TYPE I")
        src.seek(offset)
        if offset:
            try:
                conn = self.ftp.transfercmd(f"STOR {path}", rest=offset)
            except ftplib.error_perm:
                conn = self.ftp.transfercmd(f"APPE {path}")
        else:
            conn = self.ftp.transfercmd(f"STOR {path}")
        sent = offset
        try:
            while buf := src.read(BLOCK):
                if cancel.is_set():
                    raise Cancelled()
                conn.sendall(buf)
                sent += len(buf)
                on_sent(sent)
        finally:
            conn.close()
        self.ftp.voidresp()


class ShadowMount:
    """ShadowMountPlus's HTTP API (its docs/api.md)."""

    def __init__(self, host: str, port: int = API_PORT, timeout: float = 15):
        self.base, self.timeout = f"http://{host}:{port}/api/v1/", timeout
        self.open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open   # the home network: no proxy

    def call(self, route: str, **body) -> tuple[int, dict]:
        """(HTTP status, the answer); status 0: it does not answer."""
        req = urllib.request.Request(self.base + route, json.dumps(body).encode(), {"Content-Type": "application/json"})
        try:
            with self.open(req, timeout=self.timeout) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read())
            except ValueError:
                return e.code, {}
        except (OSError, ValueError):
            return 0, {}

    def version(self) -> str | None:
        status, a = self.call("version")
        return str(a.get("shadowmount_version") or "?") if status == 200 else None

    def title(self) -> dict | None:
        """The console's record of the title, {} when it has none, None when ShadowMountPlus does not answer."""
        status, a = self.call("games")
        if status != 200:
            return None
        return next((g for g in a.get("games", []) if g.get("title_id") == TITLE), {})

    def release(self) -> str:
        """Lets go of the app so that its files can be replaced: "ok", "running" (the player has it open) or "busy"."""
        status, a = self.call("games/unmount", title_id=TITLE)
        if status in (200, 404, 0):         # 404: not one of its titles yet
            return "ok"
        why = json.dumps(a)
        return "running" if "game_active" in why else "busy" if status == 409 else "ok"

    def rescan(self) -> bool:
        return self.call("scan", reset_attempts=True)[0] in (200, 202)


# ----- the player's game files, as the launcher finds them in the app folder (launch_setup.backup_paths, addons._sources)

BASE, UPDATE, KEYS, ADDON = "base", "update", "keys", "dlc"
BASE_FLOOR = 8 << 30        # a package this big is the base game (13.6 GB), not its 13.0.5 update (3.7 GB)


def kind_of(name: str, size: int) -> str | None:
    """Which of the player's files a file at the top of the app folder is, None for none of them. The base game and the
    update are both packages: a listing tells them apart by their sizes alone."""
    n = name.lower()
    if n.endswith((".nsp", ".nsz")):
        return BASE if size >= BASE_FLOOR else UPDATE
    return BASE if n.endswith(".xci") else KEYS if n == "prod.keys" else None


@dataclass
class RemoteFile:
    path: str               # full path on the PS5
    size: int

    @property
    def name(self) -> str:
        return self.path.rsplit("/", 1)[1]


@dataclass
class GameFiles:
    """The player's files in the app folder."""
    base: list[RemoteFile] = field(default_factory=list)
    update: list[RemoteFile] = field(default_factory=list)
    keys: RemoteFile | None = None
    dlc: list[RemoteFile] = field(default_factory=list)

    def of(self, kind: str) -> list[RemoteFile]:
        return {BASE: self.base, UPDATE: self.update, KEYS: [self.keys] if self.keys else [], ADDON: self.dlc}[kind]


@dataclass
class Send:
    """One of the player's files to put in the app folder."""
    kind: str
    src: object             # an open binary file, or what seeks and reads as one (unpack.Plain)
    name: str               # its name on the PS5 (prod.keys for the keys)
    size: int


@dataclass
class Status:
    host: str
    ftp_port: int
    homebrew: bool = False
    shadowmount: str | None = None          # its version; None: it does not answer
    shadowmount_seen: bool = False          # its folder is there: it ran on this PS5 before
    app: bool = False                       # an app folder with eboot.bin
    package: bool = False                   # the same title as a .ffpkg
    record: dict = field(default_factory=dict)      # this setup's, when it is still true
    title: dict = field(default_factory=dict)       # the app's sce_sys/param.json: titleName, contentVersion
    registered: bool = False
    game: GameFiles = field(default_factory=GameFiles)
    free: int | None = None

    @property
    def other_install(self) -> bool:
        """An app of this title that this setup did not put there (SmashStation Ultimate's own, for example)."""
        return (self.app and not self.record) or self.package

    def installed_text(self) -> str:
        if self.record:
            return f"SmashMP {self.record.get('tag') or ''}".strip()
        if not self.app and not self.package:
            return "Not installed yet"
        name = (self.title.get("localizedParameters", {}).get("en-US", {}).get("titleName") or "Another app").strip()
        version = self.title.get("contentVersion")
        return (f"{name}{f' {version}' if version else ''} is installed, with the same title. SmashMP takes its place. Your "
                "game files, DLC, saves and logs stay.")


class Console:
    def __init__(self, host: str, ftp_port: int, connect=Ftp.connect, api: ShadowMount | None = None, sleep=time.sleep):
        self.host, self.port, self._connect, self._sleep = host, ftp_port, connect, sleep
        self.api = api or ShadowMount(host)

    @classmethod
    def find(cls, address: str) -> "Console":
        """The PS5 at an address the player typed. Problem: says what to do."""
        host, port = parse_address(address)
        for p in (port,) if port else FTP_PORTS:
            try:
                Ftp.connect(host, p, timeout=5).close()
                return cls(host, p)
            except ftplib.Error as e:
                raise Problem(f"Something answers at {host}, but it is not the PS5's FTP server ({e}).")
            except (OSError, EOFError):
                continue
        if ShadowMount(host, timeout=4).version():
            raise Problem("Your PS5 is there, but its FTP server is not running. Start it on the PS5 (for example ftpsrv), "
                          "then press Connect again.")
        raise Problem(f"Nothing answers at {host}. Check that the PS5 is on (not in rest mode), on the same network as this PC, that "
                      "its FTP server is running, and that the address is right.")

    def ftp(self) -> Ftp:
        try:
            return self._connect(self.host, self.port)
        except (OSError, EOFError, ftplib.Error) as e:
            raise Problem(f"The PS5's FTP server does not answer any more ({e}). Is the PS5 still on? What was sent is kept.") from e

    def status(self) -> Status:
        s = Status(self.host, self.port)
        f = self.ftp()
        try:
            s.homebrew = f.list(HOMEBREW) is not None
            s.package = f.size(PACKAGE) is not None
            s.app = f.size(f"{APP}/eboot.bin") is not None
            s.shadowmount_seen = f.is_folder("/data/shadowmount")
            s.record = self.record(f)
            try:
                s.title = json.loads(f.read(f"{APP}/sce_sys/param.json") or b"{}")
            except ValueError:
                pass
            s.game = self.game_files(f)
        finally:
            f.close()
        s.shadowmount = self.api.version()
        if s.shadowmount:
            s.registered = bool(self.api.title())
            _, a = self.api.call("storage")
            s.free = next((d.get("available_bytes") for d in a.get("destinations", []) if d.get("path") == HOMEBREW), None)
        return s

    @staticmethod
    def record(f: Ftp) -> dict:
        """This setup's record, {} when there is none or another tool changed the app since (eboot.bin's size tells)."""
        try:
            r = json.loads(f.read(RECORD) or b"{}")
            files = r["files"] if isinstance(r, dict) else {}
            return r if files.get("eboot.bin", [None])[0] == f.size(f"{APP}/eboot.bin") else {}
        except (ValueError, KeyError, TypeError, AttributeError):
            return {}

    @staticmethod
    def game_files(f: Ftp) -> GameFiles:
        g = GameFiles()
        for name, size, is_dir in f.list(APP) or []:
            kind = None if is_dir else kind_of(name, size or 0)
            if kind == KEYS:
                g.keys = RemoteFile(f"{APP}/{name}", size or 0)
            elif kind:
                g.of(kind).append(RemoteFile(f"{APP}/{name}", size or 0))
        if g.keys is None and (n := f.size(f"{APP}/keys/prod.keys")) is not None:
            g.keys = RemoteFile(f"{APP}/keys/prod.keys", n)
        g.dlc = [RemoteFile(f"{DLC}/{p}", n) for p, n in f.walk(DLC) if p.lower().endswith((".nsp", ".nsz", ".zip", ".7z"))]
        return g

    # ----- sending

    def _send_part(self, src, size: int, part: str, progress, cancel) -> None:
        """An open local file to `part`, whole; goes on where an earlier try stopped, and tries again by itself when the
        connection breaks."""
        tries = 0
        while True:
            f = self.ftp()
            at = 0
            try:
                if size == 0:
                    f.write(part, b"")
                    return
                at = f.size(part) or 0
                if at > size:
                    f.delete(part)
                    at = 0
                if at < size:
                    progress(at, size)
                    f.send(src, part, at, lambda n: progress(n, size), cancel)
                got = f.size(part)
                if got == size:
                    return
                raise OSError(f"{got} of {size} bytes arrived")
            except (OSError, EOFError, ftplib.Error) as e:
                f.close()
                tries += 1
                now = 0
                try:
                    g = self.ftp()
                    now = g.size(part) or 0
                    g.close()
                except Problem:
                    pass
                if at + 64 * BLOCK < now <= size:   # it got further: a flaky network, not a full disk. More than
                    tries = 1                       # was sent is no progress: a server that shows other sizes
                if tries >= 4:
                    raise Problem(f"The transfer to the PS5 keeps stopping ({e}). Is there room on the PS5, and is it awake? "
                                  "What was sent is kept: try again and it goes on from there.") from e
                if cancel.wait(3 * tries):
                    raise Cancelled() from e
            finally:
                f.close()

    @staticmethod
    def _aside(f: Ftp, path: str) -> str:
        """A file of the player's moved to a name the launcher does not read, beside it: nothing is copied or lost."""
        kept = f"{path}.old"
        if f.size(kept) is not None:
            kept = f"{path}.{int(time.time())}.old"
        f.rename(path, kept)
        return kept

    def send_game_files(self, items: list[Send], progress, cancel: threading.Event, note=lambda t: None) -> list[str]:
        """The player's files to where the launcher reads them; returns the names that were sent. A file that is there
        already (by size; prod.keys by its contents) is not sent again. Another base or update would leave the launcher two
        to choose from: it is set aside under a name the launcher does not read."""
        f = self.ftp()
        plan = []
        try:
            f.make_folders(APP)
            have = self.game_files(f)
            for item in items:
                there = have.of(item.kind)
                if item.kind == KEYS:
                    same = have.keys and have.keys.size == item.size and self._same_keys(f, have.keys.path, item.src)
                elif item.kind == ADDON:        # two packs may have one size
                    same = any(r.size == item.size and r.name == item.name for r in there)
                else:
                    same = any(r.size == item.size for r in there)
                if same:
                    continue
                if item.kind in (BASE, UPDATE, KEYS):
                    for r in there:
                        if r.path.startswith(APP + "/keys/"):
                            continue        # app/prod.keys is read first: keys/prod.keys stays as it is
                        kept = self._aside(f, r.path)
                        note(f"The file that was there is kept as {kept} ({size_text(r.size)}). Delete it when you like.")
                folder = DLC if item.kind == ADDON else APP
                f.make_folders(folder)
                plan.append((item, f"{folder}/{item.name}"))
        finally:
            f.close()
        total = sum(i.size for i, _ in plan)
        done = 0
        for item, path in plan:
            item.src.seek(0)        # a copy that is made when first read is made now, not while the PS5 waits for it
            self._send_part(item.src, item.size, path + ".part", lambda n, _t, d=done: progress(d + n, total), cancel)
            f = self.ftp()
            try:
                if f.size(path) is not None:        # the same name, another file: the player's, kept
                    note(f"The file that was there is kept as {self._aside(f, path)}. Delete it when you like.")
                f.rename(path + ".part", path)
            finally:
                f.close()
            done += item.size
        return [i.name for i, _ in plan]

    @staticmethod
    def _same_keys(f: Ftp, path: str, src) -> bool:
        """Whether the PS5's prod.keys is the chosen one. Its contents are compared here and never shown or kept."""
        src.seek(0)
        mine = src.read(KEYS_LIMIT + 1)
        return f.read(path, KEYS_LIMIT + 1) == mine

    def send_app(self, zipped, progress, cancel: threading.Event) -> list[tuple[str, str]]:
        """SmashMP's files beside the ones that are there: [(unfinished copy, its place)] for put_app. Files that are on
        the PS5 already, the same by this setup's record, are not sent again. An unfinished copy's name has its file's
        CRC in it: only the same file is ever continued."""
        f = self.ftp()
        try:
            f.make_folders(APP)
            record = self.record(f)
            had = record.get("files", {})
            todo, folders = [], set()
            for e in zipped.entries:
                path = f"{APP}/{e.path}"
                if had.get(e.path) == [e.size, e.crc] and f.size(path) == e.size:
                    continue
                folder = path.rsplit("/", 1)[0]
                if folder not in folders:
                    f.make_folders(folder)
                    folders.add(folder)
                todo.append((e, path))
        finally:
            f.close()
        total = sum(e.size for e, _ in todo)
        done, ready = 0, []
        for e, path in todo:
            part = f"{path}.{e.crc:08x}.part"
            with zipped.open(e) as src:
                self._send_part(src, e.size, part, lambda n, _t, d=done: progress(d + n, total), cancel)
            ready.append((part, path))
            done += e.size
        progress(total, total)
        return ready

    def wait_closed(self, say, cancel: threading.Event) -> None:
        """Returns once the game is not running; say(text) asks the player to close it, say("") takes that back."""
        asked = False
        while (state := self.api.release()) != "ok":
            say("The game is open on your PS5. Close it there (Options button > Close Game), and this goes on by itself."
                if state == "running" else "Your PS5 is busy with another game or installation. This goes on when it is done.")
            asked = True
            if cancel.wait(3):
                raise Cancelled()
        if asked:
            say("")

    def put_app(self, zipped, ready: list[tuple[str, str]], record: dict, say, cancel: threading.Event, note=lambda t: None) -> None:
        """The sent files in their places, once the game is closed; then what an earlier SmashMP put there and this one
        has no more goes, and the record says what is there now."""
        self.wait_closed(say, cancel)
        f = self.ftp()
        try:
            if f.size(PACKAGE) is not None:
                kept = self._aside(f, PACKAGE)
                note(f"An install of the same title as a package is kept as {kept}. Delete it when you like.")
            old = self.record(f).get("files", {})
            for part, path in ready:
                if f.size(path) is not None:
                    f.delete(path)
                f.rename(part, path)
            now = {e.path: [e.size, e.crc] for e in zipped.entries}
            for gone in sorted(set(old) - set(now)):
                f.delete(f"{APP}/{gone}")
            for folder in sorted({f"{APP}/{p}".rsplit("/", 1)[0] for p in now}):      # unfinished copies of other releases
                for name, _n, is_dir in f.list(folder) or []:
                    if not is_dir and re.search(r"\.[0-9a-f]{8}\.part$", name):
                        f.delete(f"{folder}/{name}")
            f.write(RECORD, json.dumps({**record, "files": now}, indent=1).encode() + b"\n")
        except (OSError, ftplib.Error) as e:
            raise Problem(f"The PS5 did not let SmashMP's new files take the old ones' place ({e}). Close the game, and try again.") from e
        finally:
            f.close()

    def register(self, cancel: threading.Event, wait: float = 120) -> bool:
        """Has ShadowMountPlus take the app folder in, and waits until the console has the title. False: it doesn't answer,
        so it does that by itself the next time it runs."""
        if self.api.version() is None:
            return False
        self.api.rescan()
        until = time.monotonic() + wait
        again = time.monotonic() + 25       # a new file is left alone for some seconds: ask once more after them
        while time.monotonic() < until:
            t = self.api.title()
            if t and t.get("installed") and t.get("source_available") and str(t.get("path", APP)).rstrip("/") == APP:
                return True
            if time.monotonic() > again:
                self.api.rescan()
                again += 25
            if cancel.is_set():
                raise Cancelled()
            self._sleep(2)
        raise Problem("Everything is on your PS5, but ShadowMountPlus has not added the title yet. Open its page "
                      f"(http://{self.host}:{API_PORT}) to see why, or restart ShadowMountPlus and press Try again.")


def local_address_hint() -> str:
    """The start of this PC's own address ("192.168.1."), as a hint for the PS5's; "" when unknown. Sends nothing."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))     # a documentation address: only picks the network card
            return s.getsockname()[0].rsplit(".", 1)[0] + "."
    except OSError:
        return ""
