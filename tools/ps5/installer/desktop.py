"""What differs between a Windows and a Linux PC, for the window: one window at a time, no sleep meanwhile, the file
dialog, opening a file or page, and the AppImage's fonts and certificates. Nothing runs Linux tools any more: the setup
builds nothing (release.py)."""
from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import escape

WINDOWS = os.name == "nt"
NAME = "SmashMP-PS5"
HERE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))      # the program's own files, or this folder
HOME = Path(os.environ.get("LOCALAPPDATA") if WINDOWS else os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / NAME


def clean_env() -> dict:
    """The environment for a program of the player's system: without the libraries and fonts that this one brings."""
    env = dict(os.environ)
    if not WINDOWS and getattr(sys, "frozen", False):
        env.pop("LD_LIBRARY_PATH", None)
        if "LD_LIBRARY_PATH_ORIG" in env:
            env["LD_LIBRARY_PATH"] = env.pop("LD_LIBRARY_PATH_ORIG")
        for k in ("FONTCONFIG_FILE", "TCL_LIBRARY", "TK_LIBRARY", "SSL_CERT_FILE"):
            env.pop(k, None)
    return env


_lock = None


def only_one() -> bool:
    """False when another window of this is open: two would send the same files. The lock goes with the process."""
    global _lock
    HOME.mkdir(parents=True, exist_ok=True)
    _lock = open(HOME / "lock", "a+b")      # noqa: SIM115  (held until the program ends)
    try:
        if WINDOWS:
            import msvcrt
            _lock.seek(0)
            msvcrt.locking(_lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


class Awake:
    """Keeps the PC from going to sleep while it works."""

    def __init__(self):
        self.proc = None

    def start(self) -> None:
        if WINDOWS:
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)
        elif not self.proc and shutil.which("systemd-inhibit"):
            # cat ends when this program does, however it ends, and the inhibition with it
            self.proc = subprocess.Popen(["systemd-inhibit", "--what=idle:sleep", "--who=SmashMP", "--why=Installing on your PS5", "cat"],
                                         stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=clean_env())

    def stop(self) -> None:
        if WINDOWS:
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
        elif self.proc:
            self.proc.stdin.close()
            self.proc.wait()
            self.proc = None


def open_it(what: str) -> None:
    """A file or page in the player's own program for it."""
    if WINDOWS:
        os.startfile(what)
    elif shutil.which("xdg-open"):
        subprocess.Popen(["xdg-open", what], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=clean_env())


def pick_files(title: str, folder: str, what: str, patterns: tuple[str, ...], many: bool = False) -> list[str] | None:
    """The desktop's own file dialog on Linux ([] when closed), None when there is none to use: Tk's is hard to find one's
    way in. patterns: ("*.xci",), () for any file."""
    if WINDOWS:
        return None
    folder = folder or str(Path.home())
    kde = "KDE" in os.environ.get("XDG_CURRENT_DESKTOP", "")
    globs = " ".join(patterns) or "*"
    dialogs = {"kdialog": ["kdialog", "--title", title, "--getopenfilename", folder, f"{what} ({globs})",
                           *(["--multiple", "--separate-output"] if many else [])],
               "zenity": ["zenity", "--file-selection", f"--title={title}", f"--filename={folder}/", f"--file-filter={what} | {globs}",
                          *(["--multiple", "--separator=\n"] if many else [])]}
    for name in ("kdialog", "zenity") if kde else ("zenity", "kdialog"):
        if shutil.which(name):
            r = subprocess.run(dialogs[name], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=clean_env())
            if r.returncode in (0, 1):      # 1: closed without a choice
                return [p for p in r.stdout.decode("utf-8", "replace").split("\n") if p]
    return None


def fonts() -> None:
    """The AppImage's fonts, beside the system's own. Before the first window."""
    ours = Path(os.environ.get("APPDIR", "")) / "fonts"
    if WINDOWS or not getattr(sys, "frozen", False) or not ours.is_dir():
        return
    conf = HOME / "fonts.conf"
    try:
        HOME.mkdir(parents=True, exist_ok=True)
        conf.write_text(f'<?xml version="1.0"?>\n<!DOCTYPE fontconfig SYSTEM "fonts.dtd">\n<fontconfig><dir>{escape(str(ours))}</dir>'
                        '<dir>/usr/share/fonts</dir><cachedir prefix="xdg">fontconfig</cachedir></fontconfig>\n', encoding="utf-8")
        os.environ["FONTCONFIG_FILE"] = str(conf)
    except OSError:
        pass            # the system's fonts alone


def certificates() -> None:
    """Python's own list of the system's certificates is looked for where Ubuntu has it: other systems have it elsewhere."""
    if not WINDOWS and not os.environ.get("SSL_CERT_FILE"):
        for p in ("/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt", "/etc/ssl/ca-bundle.pem", "/etc/ssl/cert.pem"):
            if os.path.isfile(p):
                os.environ["SSL_CERT_FILE"] = p
                return
