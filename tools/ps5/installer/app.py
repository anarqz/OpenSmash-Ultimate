"""SmashMP for PS5: one window that takes a player from their own copy of the game to SmashMP on their PS5.

    1. Your PS5       its address; what is on it now
    2. Your game      the player's base game, 13.0.5 update, prod.keys and DLC; what is on the PS5 already needs nothing
    3. Install        downloads SmashMP's PS5 app, sends it and the game files, has ShadowMountPlus add it
    4. Ready to play

    python app.py               the window (Python 3.10+; players get it as one .exe or .AppImage, make.py)
    python app.py --zip FILE    the same with a player zip of this PC instead of the release's (for trying a build)
    python app.py --shots DIR   a picture of each page with made-up contents, for looking at a change

Nothing is built on this PC: the app holds no game code, the console builds the game from the player's files on first
launch. release.py gets the app, console.py does the PS5's part, gamefiles.py checks the player's files and desktop.py has
what differs between Windows and Linux; this file only shows them. Work runs in threads, which never touch a widget: they
queue what is to be shown.
"""
from __future__ import annotations

import collections
import ctypes
import json
import os
import queue
import sys
import threading
import time
import tkinter as tk
import traceback
from pathlib import Path
from tkinter import filedialog, font, messagebox

import console
import desktop
import gamefiles
import release
import unpack
from console import ADDON, BASE, KEYS, UPDATE, Cancelled, Console, Problem, Send, Status, size_text
from playerzip import PlayerZip

NAME = "SmashMP for PS5"
HELP = "https://github.com/anarqz/OpenSmash-Ultimate/blob/main/docs/PS5-SETUP.md"
BG, CARD, LINE, TEXT, MUTED = "#12151e", "#1b202c", "#2b3242", "#f2f5fa", "#9aa6ba"
ACCENT, ACCENT_HI, ON_ACCENT, GOOD, WARN, BAD = "#5cb8ff", "#8accff", "#0f1a26", "#5fd38a", "#ffc061", "#ff7b7b"
FONT = "Segoe UI" if desktop.WINDOWS else "Noto Sans"      # the AppImage brings Noto (make.py)
SETTINGS = desktop.HOME / "settings.json"
LOG = desktop.HOME / "log.txt"
# The rows of page 2: what, in a few words, and the file dialog's filter
GAME_ROWS = ((BASE, "Base game", "Your Super Smash Bros. Ultimate, as an .xci, .nsp or .nsz", ("*.xci", "*.nsp", "*.nsz")),
             (UPDATE, "Update 13.0.5", "The 13.0.5 update, as an .nsp or .nsz", ("*.nsp", "*.nsz")),
             (KEYS, "prod.keys", "The keys of your own Switch", ("*.keys", "*.txt")),
             (ADDON, "DLC (optional)", "As .nsp, .nsz, .zip or .7z", ("*.nsp", "*.nsz", "*.zip", "*.7z")))
NEEDED = (BASE, UPDATE, KEYS)


def duration(seconds: float) -> str:
    m = max(1, round(seconds / 60))
    return f"about {m} min" if m < 60 else f"about {m // 60} h {m % 60:02d} min"


def art(name: str) -> str:
    """A picture the window shows: beside the program, or the PS5 app's own artwork in this repository."""
    for folder in (desktop.HERE / "art", desktop.HERE.parent / "launcher/branding"):
        if (folder / name).is_file():
            return str(folder / name)
    raise FileNotFoundError(name)


def which_release() -> str:
    """The release this setup installs: the one make.py --tag named, or the latest."""
    f = desktop.HERE / "release.txt"
    return (f.read_text(encoding="utf-8").strip() if f.is_file() else "") or "latest"


class Pace:
    """What is left of a transfer, from the last 20 seconds."""

    def __init__(self):
        self.seen: collections.deque = collections.deque()

    def text(self, done: int, total: int) -> str:
        now = time.monotonic()
        self.seen.append((now, done))
        while now - self.seen[0][0] > 20:
            self.seen.popleft()
        (t0, d0) = self.seen[0]
        out = f"{size_text(done)} of {size_text(total)}"
        if now - t0 > 3 and done > d0:
            speed = (done - d0) / (now - t0)
            out += f"  ·  {size_text(speed)}/s  ·  {duration((total - done) / speed)} left"
        return out


class Button(tk.Label):
    def __init__(self, parent, text, command, main=True):
        super().__init__(parent, text=text, font=(FONT, 11, "bold"), padx=22, pady=9, cursor="hand2", takefocus=1,
                         highlightthickness=2, highlightbackground=parent["bg"], highlightcolor=TEXT)
        self.command, self.main, self.on = command, main, True
        self.bind("<Button-1>", lambda _e: self.press())
        self.bind("<Return>", lambda _e: self.press())
        self.bind("<space>", lambda _e: self.press())
        self.bind("<Enter>", lambda _e: self.paint(True))
        self.bind("<Leave>", lambda _e: self.paint(False))
        self.paint(False)

    def press(self):
        if self.on:
            self.command()

    def paint(self, over):
        if not self.on:
            self.configure(bg=LINE, fg=MUTED, cursor="arrow")
        elif self.main:
            self.configure(bg=ACCENT_HI if over else ACCENT, fg=ON_ACCENT, cursor="hand2")
        else:
            self.configure(bg="#3a4358" if over else LINE, fg=TEXT, cursor="hand2")

    def enable(self, on):
        self.on = on
        self.paint(False)


class Bar(tk.Canvas):
    """A progress bar: a share, or a moving piece while nothing can be told (None)."""

    def __init__(self, parent):
        super().__init__(parent, height=6, bg=LINE, highlightthickness=0)
        self.share: float | None = 0
        self.at = 0
        self.bind("<Configure>", lambda _e: self.draw())

    def set(self, share):
        moving = self.share is None
        self.share = share
        self.draw()
        if share is None and not moving:
            self.move_on()

    def move_on(self):
        if self.share is None and self.winfo_exists():
            self.at = (self.at + 2) % 130
            self.draw()
            self.after(40, self.move_on)

    def draw(self):
        w = self.winfo_width()
        a, b = (0, self.share * w) if self.share is not None else ((self.at - 30) / 100 * w, self.at / 100 * w)
        self.delete("all")
        self.create_rectangle(a, 0, b, 8, fill=ACCENT, width=0)


class Row(tk.Frame):
    """One line of the installation: a mark, what it is, how it goes."""
    MARKS = {"wait": ("○", MUTED), "run": ("●", ACCENT), "ask": ("!", WARN), "done": ("✓", GOOD), "failed": ("✕", BAD)}

    def __init__(self, parent, title):
        super().__init__(parent, bg=CARD, padx=16, pady=9)
        self.mark = tk.Label(self, bg=CARD, font=(FONT, 13, "bold"), width=2)
        self.mark.grid(row=0, column=0, rowspan=2, sticky="n")
        self.title = tk.Label(self, text=title, bg=CARD, font=(FONT, 11, "bold"), anchor="w")
        self.title.grid(row=0, column=1, sticky="w")
        self.note = tk.Label(self, bg=CARD, fg=MUTED, font=(FONT, 10), anchor="w", justify="left", wraplength=520)
        self.note.grid(row=1, column=1, sticky="ew")
        self.bar = Bar(self)
        self.columnconfigure(1, weight=1)
        self.says = ""
        self.pace = Pace()
        self.state("wait")

    def state(self, s, note=None):
        text, color = self.MARKS[s]
        self.now = s
        self.mark.configure(text=text, fg=color)
        self.title.configure(fg=MUTED if s == "wait" else TEXT)
        if note is not None:
            self.note.configure(text=note, fg=WARN if s == "ask" else BAD if s == "failed" else MUTED)
        if s == "run":
            self.bar.grid(row=2, column=1, sticky="ew", pady=(6, 2))
        elif s != "ask":
            self.bar.grid_remove()

    def say(self, text):
        self.says = text
        self.state("run", text)

    def ask(self, text):
        self.state("ask" if text else "run", text)

    def progress(self, done, total, transfer=False):
        self.bar.set(None if not total else done / total)
        if transfer and total:
            self.state("run", ((self.says + "  ") if self.says else "") + self.pace.text(done, total))


class App:
    PAGES = ("Your PS5", "Your game", "Install", "Play")

    def __init__(self, root: tk.Tk, local_zip: str = ""):
        self.root = root
        self.local_zip = local_zip
        self.todo: queue.Queue = queue.Queue()
        self.cancel = threading.Event()
        self.busy = False
        self.console: Console | None = None
        self.status: Status | None = None
        self.picks: dict = {BASE: None, UPDATE: None, KEYS: None, ADDON: []}
        self.checked: dict[str, tuple[bool, str]] = {}      # path: (fine, what it is or what is wrong)
        self.notes: list[str] = []
        self.home_name = "SmashStation Ultimate"
        self.awake = desktop.Awake()
        try:
            self.settings = json.loads(SETTINGS.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.settings = {}
        root.title(NAME)
        root.configure(bg=BG)
        if FONT not in font.families():
            globals()["FONT"] = font.nametofont("TkDefaultFont").actual("family")
        s = self.scale = max(1.0, root.winfo_fpixels("1i") / 96)
        w, h = int(1000 * s), int(660 * s)
        root.geometry(f"{w}x{h}+{(root.winfo_screenwidth() - w) // 2}+{max(0, (root.winfo_screenheight() - h) // 2 - 20)}")
        root.minsize(int(900 * s), int(620 * s))
        try:
            self.icon = tk.PhotoImage(file=art("icon0.png"))
            root.iconphoto(True, self.icon)
            self.picture = self.icon.subsample(max(1, round(2 / s)))
        except (tk.TclError, FileNotFoundError):
            self.picture = None
        self.side = tk.Frame(root, bg=BG, width=int(400 * s))
        self.side.pack(side="left", fill="y", padx=(24, 0))
        self.side.pack_propagate(False)
        tk.Label(self.side, text="SmashMP", bg=BG, fg=TEXT, font=(FONT, 24, "bold"), anchor="w").pack(anchor="w", pady=(26, 0))
        tk.Label(self.side, text="for PS5", bg=BG, fg=MUTED, font=(FONT, 12), anchor="w").pack(anchor="w")
        if self.picture:
            tk.Label(self.side, image=self.picture, bg=BG).pack(expand=True)
        steps = tk.Frame(self.side, bg=BG)
        steps.pack(side="bottom", anchor="w", pady=(0, 28))
        self.steps = []
        for i, n in enumerate(self.PAGES):
            lab = tk.Label(steps, text=f"{i + 1}  {n}", bg=BG, font=(FONT, 10, "bold"))
            lab.pack(side="left", padx=(0, 16))
            self.steps.append(lab)
        self.body = tk.Frame(root, bg=BG)
        self.body.pack(side="left", fill="both", expand=True, padx=28, pady=26)
        self.closing = "by its button"
        root.protocol("WM_DELETE_WINDOW", self.closed_by_desktop)
        self.poll()
        self.page_ps5()

    # ----- plumbing

    def ui(self, fn, *args):
        self.todo.put((fn, args))

    def poll(self):
        try:
            for _ in range(200):
                fn, args = self.todo.get_nowait()
                try:
                    fn(*args)
                except tk.TclError:     # a widget of a page that is gone
                    pass
        except queue.Empty:
            pass
        self.root.after(50, self.poll)

    def log(self, line: str):
        """To log.txt, which a player may send with a report: names and sizes only, never a key."""
        if not line:
            return
        try:
            LOG.parent.mkdir(parents=True, exist_ok=True)
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%H:%M:%S')} {line}\n")
        except OSError:
            pass

    def remember(self, **kw):
        self.settings.update(kw)
        try:
            SETTINGS.parent.mkdir(parents=True, exist_ok=True)
            SETTINGS.write_text(json.dumps(self.settings, indent=1), encoding="utf-8")
        except OSError:
            pass

    def work(self, fn, done, failed):
        """fn in a thread, then done(result) or failed(message) in the window."""
        def run():
            try:
                r = fn()
            except Cancelled:
                self.ui(failed, "")
            except Problem as e:
                self.log(f"problem: {e}")
                self.ui(failed, str(e))
            except Exception as e:      # noqa: BLE001  (a thread must not end in silence)
                self.log(traceback.format_exc())
                self.ui(failed, f"Something went wrong: {e}")
            else:
                self.ui(done, r)
        threading.Thread(target=run, daemon=True).start()

    def closed_by_desktop(self):
        self.closing = "by the desktop"
        self.close()
        self.closing = "by its button"

    def close(self):
        if self.busy and not messagebox.askyesno(NAME, "The installation is not done yet. Close anyway?\n\nWhat was sent is "
                                                       "kept: next time it goes on from there.", parent=self.root):
            return
        self.log("closed" + (" while it worked" if self.busy else "") + f", {self.closing}")
        self.cancel.set()
        self.root.after(700 if self.busy else 0, self.root.destroy)

    # ----- pages

    def page(self, n: int, title: str, text: str):
        for w in self.body.winfo_children():
            w.destroy()
        for i, lab in enumerate(self.steps):
            lab.configure(fg=ACCENT if i == n else TEXT if i < n else MUTED)
        self.head = tk.Label(self.body, text=title, bg=BG, fg=TEXT, font=(FONT, 22, "bold"), anchor="w")
        self.head.pack(fill="x")
        self.lead = tk.Label(self.body, text=text, bg=BG, fg=MUTED, font=(FONT, 11), anchor="w", justify="left", wraplength=int(520 * self.scale))
        self.lead.pack(fill="x", pady=(4, 16))
        self.foot = tk.Frame(self.body, bg=BG)
        self.foot.pack(side="bottom", fill="x")
        self.main = tk.Frame(self.body, bg=BG)
        self.main.pack(fill="both", expand=True)

    def card(self, parent=None, pady=(0, 12)):
        f = tk.Frame(parent or self.main, bg=CARD, padx=18, pady=12)
        f.pack(fill="x", pady=pady)
        return f

    def text(self, parent, text, color=TEXT, size=11, bold=False, **pack):
        lab = tk.Label(parent, text=text, bg=parent["bg"], fg=color, font=(FONT, size, "bold" if bold else "normal"), anchor="w",
                       justify="left", wraplength=int(480 * self.scale))
        lab.pack(fill="x", **pack)
        return lab

    # 1: the PS5

    def page_ps5(self):
        self.page(0, "Connect to your PS5", "On the PS5, start your homebrew, ShadowMountPlus and an FTP server (for example ftpsrv). Then type the "
                                            "PS5's IP address: it is in Settings > Network > Connection Status > "
                                            "View Connection Status.")
        c = self.card()
        self.text(c, "PS5 IP address", MUTED, 10)
        line = tk.Frame(c, bg=CARD)
        line.pack(fill="x", pady=(4, 0))
        box = tk.Frame(line, bg=BG, padx=10)
        box.pack(side="left", padx=(0, 12))
        self.address = tk.Entry(box, font=(FONT, 15), bg=BG, fg=TEXT, insertbackground=TEXT, relief="flat", width=17, highlightthickness=0)
        self.address.insert(0, self.settings.get("ps5") or console.local_address_hint())
        self.address.icursor("end")
        self.address.pack(side="left", ipady=8)
        self.address.bind("<Return>", lambda _e: self.connect())
        self.address.focus_set()
        self.b_connect = Button(line, "Connect", self.connect)
        self.b_connect.pack(side="left")
        self.found = tk.Frame(self.main, bg=BG)
        self.found.pack(fill="x")
        self.b_next = Button(self.foot, "Next", self.page_game)
        self.b_next.pack(side="right")
        self.b_next.enable(False)

    def connect(self):
        if not self.b_connect.on:
            return
        typed = self.address.get()
        for w in self.found.winfo_children():
            w.destroy()
        self.b_connect.enable(False)
        self.b_next.enable(False)
        self.text(self.found, "Looking at your PS5...", MUTED)

        def look():
            c = Console.find(typed)
            return c, c.status()
        self.work(look, self.connected, self.not_connected)

    def not_connected(self, why):
        for w in self.found.winfo_children():
            w.destroy()
        self.b_connect.enable(True)
        c = self.card(self.found)
        self.text(c, why, BAD)

    def connected(self, result):
        self.console, self.status = result
        self.remember(ps5=self.address.get().strip())
        for w in self.found.winfo_children():
            w.destroy()
        self.b_connect.enable(True)
        c = self.card(self.found)
        for ok, name, what in self.findings(self.status):
            r = tk.Frame(c, bg=CARD)
            r.pack(fill="x", pady=3)
            mark, color = {True: ("✓", GOOD), None: ("–", MUTED), False: ("!", WARN)}[ok]
            tk.Label(r, text=mark, bg=CARD, fg=color, font=(FONT, 12, "bold"), width=2).pack(side="left", anchor="n")
            tk.Label(r, text=name, bg=CARD, fg=TEXT, font=(FONT, 11, "bold"), width=16, anchor="w").pack(side="left", anchor="n")
            tk.Label(r, text=what, bg=CARD, fg=MUTED if ok is not False else WARN, font=(FONT, 11), anchor="w", justify="left",
                     wraplength=int(320 * self.scale)).pack(side="left", fill="x")
        self.b_next.enable(True)
        self.b_next.focus_set()

    @staticmethod
    def findings(s: Status):
        yield True, "PS5", f"Connected ({s.host})"
        if s.shadowmount:
            yield True, "ShadowMountPlus", f"Running, version {s.shadowmount}"
        else:
            yield False, "ShadowMountPlus", ("It is not running. Start it on the PS5 and press Connect again." if s.shadowmount_seen else
                                             "It was not found. The PS5 needs it to show SmashMP on its home screen: install it, start "
                                             "it, and press Connect again.")
        if s.other_install:
            yield False, "Installed now", s.installed_text()
        else:
            yield (True if s.record else None), "SmashMP", s.installed_text()
        g = s.game
        there = [n for n, ok in (("base game", g.base), ("update", g.update), ("prod.keys", g.keys)) if ok]
        text = ("On the PS5: " + ", ".join(there) if there else "Not on the PS5 yet") + (f", DLC ({len(g.dlc)})" if g.dlc else "")
        yield (True if len(there) == 3 else None), "Your game files", text
        if s.free is not None:
            need = (4 << 30) + (0 if len(there) == 3 else 24 << 30)
            yield s.free > need, "Free space", size_text(s.free) + ("" if s.free > need else f": this needs about {size_text(need)}")

    # 2: the player's game files

    def page_game(self):
        self.page(1, "Your game files", "SmashMP needs your own Super Smash Bros. Ultimate. The PS5 builds the game from these files the "
                                        "first time you start it. What is on your PS5 already needs nothing here.")
        self.game_notes = {}
        for kind, title, what, patterns in GAME_ROWS:
            c = self.card(pady=(0, 8))
            line = tk.Frame(c, bg=CARD)
            line.pack(fill="x")
            Button(line, "Add..." if kind == ADDON else "Choose...", lambda k=kind, t=title, p=patterns: self.pick(k, t, p),
                   main=False).pack(side="right", padx=(12, 0))
            if kind == ADDON:
                Button(line, "Clear", self.clear_dlc, main=False).pack(side="right")
            self.text(line, title, bold=True)
            self.game_notes[kind] = self.text(line, what, MUTED, 10, pady=(2, 0))
            self.game_notes[kind].configure(wraplength=int(340 * self.scale))
        self.b_next = Button(self.foot, "Next", self.page_install)
        self.b_next.pack(side="right")
        Button(self.foot, "Back", self.page_ps5, main=False).pack(side="right", padx=10)
        saved = self.settings.get("files", {})
        for kind in NEEDED:
            if not self.picks[kind] and os.path.isfile(saved.get(kind) or ""):
                self.picks[kind] = saved[kind]
            if self.picks[kind]:
                self.look_at(kind, self.picks[kind])
        if not self.picks[ADDON]:
            self.picks[ADDON] = [p for p in saved.get(ADDON, []) if os.path.isfile(p)]
        for path in self.picks[ADDON]:
            self.look_at(ADDON, path)
        self.show_game()

    def pick(self, kind: str, title: str, patterns: tuple[str, ...]):
        many = kind == ADDON
        folder = os.path.dirname(self.settings.get("folder", ""))
        got = desktop.pick_files(title, folder, title, patterns, many)
        if got is None:
            types = [(title, " ".join(patterns)), ("All files", "*")]
            got = (filedialog.askopenfilenames if many else filedialog.askopenfilename)(
                parent=self.root, title=title, filetypes=types, initialdir=folder or None)
            got = list(got) if many else [got] if got else []
        got = [os.path.normpath(p) for p in got if p]
        if not got:
            return
        self.remember(folder=got[0])
        if many:
            self.picks[ADDON] += [p for p in got if p not in self.picks[ADDON]]
        else:
            self.picks[kind] = got[0]
        self.save_picks()
        for p in got:
            self.look_at(kind, p)
        self.show_game()

    def clear_dlc(self):
        self.picks[ADDON] = []
        self.save_picks()
        self.show_game()

    def save_picks(self):
        """The paths only: what is in the files stays in them."""
        self.remember(files={k: self.picks[k] for k in (*NEEDED, ADDON)})

    def look_at(self, kind: str, path: str):
        if path in self.checked:
            return
        self.checked[path] = (False, "Reading it...")

        def ok(what):
            self.checked[path] = (True, what)
            self.show_game()

        def bad(why):
            self.checked[path] = (False, why)
            self.show_game()
        self.work(lambda: gamefiles.check(kind, path), ok, bad)

    def on_ps5(self, kind: str) -> list[console.RemoteFile]:
        return self.status.game.of(kind) if self.status else []

    def game_text(self, kind: str) -> tuple[str, str, bool]:
        """(what row `kind` says, its colour, whether it is ready)."""
        there = self.on_ps5(kind)
        if kind == ADDON:
            picks = self.picks[ADDON]
            if not picks:
                return (f"On your PS5: {len(there)} files. You can add more." if there else "None. You can add DLC later too."), MUTED, True
            bad = [(p, self.checked.get(p, (False, ""))[1]) for p in picks if not self.checked.get(p, (False,))[0]]
            if bad:
                return f"{os.path.basename(bad[0][0])}: {bad[0][1]}", BAD if bad[0][1] != "Reading it..." else MUTED, False
            return f"{len(picks)} files chosen  ·  {size_text(sum(os.path.getsize(p) for p in picks))}", GOOD, True
        path = self.picks[kind]
        if not path:
            if there:
                return f"On your PS5: {there[0].name} ({size_text(there[0].size)})", GOOD, True
            return dict((k, w) for k, _, w, _ in GAME_ROWS)[kind], MUTED, False
        fine, what = self.checked.get(path, (False, "Reading it..."))
        text = f"{os.path.basename(path)}\n{what}"
        if fine and any(r.size == unpack.sent_size(path) for r in there):
            text += "  ·  on your PS5 already"
        return text, GOOD if fine else MUTED if what == "Reading it..." else BAD, fine

    def show_game(self):
        if not getattr(self, "game_notes", None) or not self.game_notes[BASE].winfo_exists():
            return
        ready = True
        for kind, label in self.game_notes.items():
            text, color, fine = self.game_text(kind)
            label.configure(text=text, fg=color)
            ready = ready and fine
        self.b_next.enable(ready)

    def sends(self, say=lambda text: None) -> list[Send]:
        """The chosen files, opened, for Console.send_game_files. A compressed base game or update goes as the plain
        package it is unpacked to, once the PS5 turns out not to have it; say tells how far that is."""
        out = []
        for kind in (KEYS, UPDATE, BASE, ADDON):        # the small ones first
            for path in ([self.picks[kind]] if kind != ADDON else self.picks[ADDON]):
                if path and kind in (BASE, UPDATE) and unpack.plain_size(path):
                    plain = unpack.Plain(path, say, self.cancel)
                    out.append(Send(kind, plain, plain.name, plain.size))
                elif path:
                    name = "prod.keys" if kind == KEYS else os.path.basename(path)
                    out.append(Send(kind, open(path, "rb"), name, os.path.getsize(path)))   # noqa: SIM115  (closed by install_all)
        return out

    # 3: installing

    def page_install(self):
        self.page(2, "Install", "Press Install and leave the rest to this window. The first time, your game files go to the PS5 "
                                "(about 25 GB): that takes a while, by the speed of your network. Keep the PC and the PS5 on.")
        game = any(self.picks[k] for k in NEEDED) or self.picks[ADDON]
        self.rows = {k: Row(self.main, t) for k, t in (
            ("fetch", "Download SmashMP"), ("game", "Send your game files" if game else "Your game files, on the PS5 already"),
            ("app", "Send SmashMP to the PS5"), ("add", "Add it to the PS5's home screen"))}
        for r in self.rows.values():
            r.pack(fill="x", pady=(0, 6))
        self.trouble = self.text(self.main, "", BAD, 10, pady=(4, 0))
        self.b_go = Button(self.foot, "Install", self.install)
        self.b_go.pack(side="right")
        self.b_back = Button(self.foot, "Back", self.page_game, main=False)
        self.b_back.pack(side="right", padx=10)
        self.b_log = Button(self.foot, "Log", lambda: LOG.exists() and desktop.open_it(str(LOG)), main=False)
        self.b_log.pack(side="left")
        self.b_go.focus_set()

    def install(self):
        self.busy = True
        self.cancel.clear()
        self.notes = []
        self.trouble.configure(text="")
        self.b_go.enable(False)
        self.b_back.configure(text="Stop")
        self.b_back.command = self.stop
        for r in self.rows.values():
            r.state("wait", "")
            r.says = ""
        LOG.unlink(missing_ok=True)
        self.log(f"{NAME}: release {self.local_zip or which_release()}, files " +
                 ", ".join(f"{k} {os.path.basename(p)} ({os.path.getsize(p)})" for k in (*NEEDED, ADDON)
                           for p in ([self.picks[k]] if k != ADDON else self.picks[k]) if p))
        self.awake.start()
        self.work(self.install_all, self.installed, self.stopped)

    def stop(self):
        self.b_back.enable(False)
        self.cancel.set()

    def report(self, key, transfer=False):
        """progress and say of one row, for the workers."""
        row = self.rows[key]
        last = [0.0]

        def progress(done, total):
            now = time.monotonic()
            if transfer and now - last[0] < 0.25 and done != total:
                return
            last[0] = now
            self.ui(row.progress, done, total, transfer)
        return progress, lambda text: self.ui(row.say, text)

    def install_all(self):
        """The download and the game files go side by side; SmashMP's files once the download is there. They take their
        places once the game is closed on the PS5, and ShadowMountPlus adds the title."""
        rows, errors, got = self.rows, [], {}

        def part(fn):
            def run():
                try:
                    fn()
                except Exception as e:      # noqa: BLE001  (told by the thread that waits)
                    errors.append(e)
                    self.cancel.set()
            t = threading.Thread(target=run, daemon=True)
            t.start()
            return t

        def step(key, fn, done=lambda _r: ""):
            """fn() as row `key`: running, then done with done(result)'s note (done None: still running), or failed."""
            self.ui(rows[key].state, "run", "")
            try:
                r = fn()
            except Cancelled:
                raise
            except Exception:
                self.ui(rows[key].state, "failed")
                raise
            if done:
                self.ui(rows[key].state, "done", done(r))
            return r

        def download():
            """(the checked player zip, its path, its release's tag)"""
            if self.local_zip:
                path, tag = Path(self.local_zip), "local"
            else:
                p, say = self.report("fetch", True)
                say("Looking for SmashMP's newest release.")
                found = release.find(which_release())
                path, tag = release.download(found, desktop.HOME, p, say, self.cancel), found.tag
            return PlayerZip(path), path, tag

        def the_app():
            zipped, path, tag = step("fetch", download, lambda r: f"SmashMP {r[2]}")
            got["zip"] = zipped
            self.home_name, version = zipped.title()
            got["record"] = {"product": "SmashMP", "tag": tag, "sha256": release.sha256_of(path), "version": version}
            self.log(f"SmashMP {tag}, app {version}, {len(zipped.entries)} files")
            got["ready"] = step("app", lambda: self.console.send_app(zipped, self.report("app", True)[0], self.cancel), None)
            self.log(f"{len(got['ready'])} of SmashMP's files sent")

        def send_game():
            progress, say = self.report("game", True)
            items = self.sends(say)
            try:
                return self.console.send_game_files(items, progress, self.cancel, self.notes.append)
            finally:
                for i in items:
                    i.src.close()

        def the_game():
            sent = step("game", send_game, lambda s: f"Sent: {', '.join(s)}" if s else "They were on the PS5 already")
            self.log(f"game files sent: {', '.join(sent) or 'none'}")

        try:
            for t in [part(the_app), part(the_game)]:
                t.join()
            if errors:
                raise next((e for e in errors if not isinstance(e, Cancelled)), errors[0])
            step("app", lambda: self.console.put_app(got["zip"], got["ready"], got["record"], lambda t: self.ui(rows["app"].ask, t),
                                                     self.cancel, self.notes.append))
        finally:
            if "zip" in got:
                got["zip"].close()

        def add():
            self.ui(rows["add"].say, "ShadowMountPlus is adding it. This takes up to a minute.")
            self.ui(rows["add"].progress, None, None)
            return self.console.register(self.cancel)
        return step("add", add)

    def finish(self):
        self.busy = False
        self.awake.stop()

    def stopped(self, why):
        self.finish()
        for r in self.rows.values():
            if r.now in ("run", "ask"):
                r.state("wait", "Stopped")
        self.trouble.configure(text=why or "Stopped. What was sent is kept.", fg=BAD if why else MUTED)
        self.b_go.configure(text="Try again" if why else "Go on")
        self.b_go.enable(True)
        self.b_back.configure(text="Back")
        self.b_back.command = self.page_game
        self.b_back.enable(True)

    def installed(self, added):
        self.finish()
        unpack.clear()
        self.log("installed" if added else "sent; ShadowMountPlus does not run")
        self.page_done(added)

    # 4: ready

    def page_done(self, added):
        name = self.home_name
        self.page(3, "Ready to play" if added else "Almost there",
                  f"It is on your PS5's home screen, as {name}." if added else
                  f"Everything is on your PS5. Start ShadowMountPlus there, and {name} shows up on the home screen within a minute.")
        c = self.card()
        for i, t in enumerate((f"Open {name} on the PS5. The first start builds the game from your files: that takes a long time. "
                               "Later starts are quick.",
                               "To play on SmashMP's server, open Settings > Online > Online network, choose Infinity, and start the "
                               "game again.",
                               "Then choose Settings > Online > Sign in to Infinity. Scan the QR code with your phone and say yes "
                               "there."), 1):
            r = tk.Frame(c, bg=CARD)
            r.pack(fill="x", pady=5)
            tk.Label(r, text=str(i), bg=CARD, fg=ACCENT, font=(FONT, 14, "bold"), width=2).pack(side="left", anchor="n")
            tk.Label(r, text=t, bg=CARD, fg=TEXT, font=(FONT, 11), anchor="w", justify="left", wraplength=int(440 * self.scale)).pack(side="left", fill="x")
        for n in self.notes:
            self.text(self.main, n, MUTED, 10, pady=(0, 6))
        Button(self.foot, "Close", self.close).pack(side="right")
        Button(self.foot, "Help", lambda: desktop.open_it(HELP), main=False).pack(side="right", padx=10)


def shots(folder: str) -> None:
    """Every page with made-up contents, as a PNG each: nothing is asked of a PS5 or downloaded."""
    from PIL import ImageGrab
    global SETTINGS, LOG
    SETTINGS = LOG = Path(folder) / "none" / "x"
    root = tk.Tk()
    app = App(root)
    app.settings = {}
    root.attributes("-topmost", True)

    def shot(name):
        for _ in range(12):
            root.update()
            time.sleep(0.03)
        x, y = root.winfo_rootx(), root.winfo_rooty()
        ImageGrab.grab((x, y, x + root.winfo_width(), y + root.winfo_height())).save(Path(folder) / f"{name}.png")
    app.remember = lambda **kw: app.settings.update(kw)
    app.address.delete(0, "end")
    app.address.insert(0, "192.168.1.20")
    game = console.GameFiles(base=[console.RemoteFile(f"{console.APP}/Smash.xci", 16 << 30)], keys=console.RemoteFile(f"{console.APP}/prod.keys", 9000))
    app.connected((None, Status("192.168.1.20", 2121, True, "1.7", True, True, False, {}, {"contentVersion": "01.000.008",
                   "localizedParameters": {"en-US": {"titleName": "SmashStation Ultimate"}}}, True, game, 280 << 30)))
    shot("1-ps5")
    app.not_connected("Nothing answers at 192.168.1.20. Check that the PS5 is on (not in rest mode), on the same network as this PC, that "
                      "its FTP server is running, and that the address is right.")
    shot("1-ps5-problem")
    app.page_game()
    app.picks[UPDATE] = "Smash 13.0.5 [v31].nsp"
    app.checked["Smash 13.0.5 [v31].nsp"] = (False, "This is the 13.0.4 update. SSU needs 13.0.5 (v31).")
    app.game_notes[UPDATE].configure(text="Smash 13.0.5 [v31].nsp\nThis is the 13.0.4 update. SSU needs 13.0.5 (v31).", fg=BAD)
    shot("2-game")
    app.page_install()
    r = app.rows
    r["fetch"].state("done", "SmashMP v0.8.1")
    r["game"].state("run", "")
    r["game"].progress(9 << 30, 22 << 30, True)
    r["app"].state("run", "")
    r["app"].progress(40 << 20, 120 << 20, True)
    shot("3-install")
    r["game"].state("done", "Sent: Smash 13.0.5.nsp")
    r["app"].ask("The game is open on your PS5. Close it there (Options button > Close Game), and this goes on by itself.")
    shot("3-install-close")
    app.page_done(True)
    shot("4-done")
    root.destroy()


def main() -> None:
    desktop.certificates()
    desktop.fonts()
    if desktop.WINDOWS:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)      # sharp text on a scaled screen
        except (AttributeError, OSError):
            pass
    if "--shots" in sys.argv:
        shots(sys.argv[sys.argv.index("--shots") + 1])
        return
    root = tk.Tk(className="SmashMP-PS5")
    if not desktop.only_one():
        root.withdraw()
        messagebox.showinfo(NAME, "This is open already, in another window.")
        return
    unpack.clear()          # what an earlier run that was closed or cut short left
    app = App(root, os.path.abspath(sys.argv[sys.argv.index("--zip") + 1]) if "--zip" in sys.argv else "")
    root.mainloop()
    unpack.clear()
    app.log("ended")


if __name__ == "__main__":
    main()
