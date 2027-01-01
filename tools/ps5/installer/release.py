"""SmashMP's PS5 app, from a release of anarqz/OpenSmash-Ultimate: SmashMP-PS5-PPSA96505.zip, checked against the
release's SHA256SUMS.

Nothing is built on the player's PC: the app holds no game code, the console builds the game from the player's own files
on first launch. The setup takes the latest release, or the one it was made for (release.txt beside it, make.py --tag).
"""
from __future__ import annotations

import hashlib
import json
import shutil
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from console import Cancelled, Problem
from playerzip import ASSET

REPO = "anarqz/OpenSmash-Ultimate"
API = f"https://api.github.com/repos/{REPO}/releases/"
SUMS = "SHA256SUMS"
AGENT = {"User-Agent": "smashmp-ps5-setup"}


@dataclass(frozen=True)
class Release:
    tag: str
    url: str
    size: int
    sha256: str


def get(url: str, limit: int = 1 << 20) -> bytes:
    req = urllib.request.Request(url, headers={**AGENT, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read(limit)


def parse_sums(text: str) -> dict[str, str]:
    """{file name: sha256} from a SHA256SUMS ("<hex>  <name>" lines; a * before the name is binary mode)."""
    out = {}
    for line in text.splitlines():
        digest, _, name = line.strip().partition(" ")
        name = name.strip().lstrip("*")
        if len(digest) == 64 and name:
            out[name] = digest.lower()
    return out


def find(which: str = "latest", api: str = API, fetch=get) -> Release:
    """The release `which` names ("latest" or a tag), with its PS5 app and that app's SHA-256."""
    route = "latest" if which == "latest" else f"tags/{which}"
    try:
        r = json.loads(fetch(api + route))
        assets = {a["name"]: a for a in r.get("assets", [])}
        tag = r["tag_name"]
    except urllib.error.HTTPError as e:
        e.close()
        if e.code == 404:
            raise Problem(f"There is no release {which} of SmashMP." if which != "latest" else
                          "There is no release of SmashMP yet.") from e
        raise Problem(f"GitHub did not answer as it should ({e.code}). Wait a minute and press Try again.") from e
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise Problem(f"SmashMP's releases could not be read ({e}). Check the internet connection and press Try again.") from e
    if ASSET not in assets:
        raise Problem(f"SmashMP {tag} has no PS5 app ({ASSET}). Try again later, or ask on SmashMP's page.")
    try:
        sums = parse_sums(fetch(assets[SUMS]["browser_download_url"]).decode("utf-8", "replace")) if SUMS in assets else {}
    except OSError as e:
        raise Problem(f"SmashMP's checksums could not be read ({e}). Check the internet connection and press Try again.") from e
    if ASSET not in sums:
        raise Problem(f"SmashMP {tag} has no checksum for its PS5 app, so it is not installed. Please report it.")
    a = assets[ASSET]
    return Release(tag, a["browser_download_url"], int(a["size"]), sums[ASSET])


def fetch(url: str, dst: Path, size: int, sha256: str, progress, cancel: threading.Event) -> None:
    """A file from the web, going on from an earlier try, checked."""
    part = dst.with_name(dst.name + ".part")
    dst.parent.mkdir(parents=True, exist_ok=True)
    last: Exception = OSError("nothing arrived")
    for _ in range(4):
        at = part.stat().st_size if part.exists() else 0
        if at > size:
            part.unlink()
            at = 0
        if at < size:
            try:
                req = urllib.request.Request(url, headers={**AGENT, **({"Range": f"bytes={at}-"} if at else {})})
                with urllib.request.urlopen(req, timeout=60) as r:
                    if at and r.status != 206:
                        at = 0
                    with open(part, "ab" if at else "wb") as f:
                        while buf := r.read(1 << 20):
                            if cancel.is_set():
                                raise Cancelled()
                            f.write(buf)
                            at += len(buf)
                            progress(at, size)
            except OSError as e:
                last = e
                if cancel.wait(3):
                    raise Cancelled() from e
                continue
        if sha256_of(part) == sha256:
            part.replace(dst)
            return
        part.unlink()
        last = ValueError("it arrived damaged")
    raise Problem(f"SmashMP could not be downloaded ({last}). Check the internet connection and press Try again.")


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while buf := f.read(1 << 20):
            digest.update(buf)
    return digest.hexdigest()


def download(release: Release, home: Path, progress, say, cancel: threading.Event) -> Path:
    """The release's PS5 app in home/downloads/<tag>/, downloaded once; the ones of other releases go."""
    folder = home / "downloads"
    dst = folder / release.tag / ASSET
    if dst.is_file() and sha256_of(dst) != release.sha256:     # the release's file was replaced since
        dst.unlink()
    if not dst.is_file():
        say(f"Downloading SmashMP {release.tag}.")
        fetch(release.url, dst, release.size, release.sha256, progress, cancel)
    for old in folder.iterdir():
        if old.is_dir() and old.name != release.tag:
            shutil.rmtree(old, ignore_errors=True)
    return dst
