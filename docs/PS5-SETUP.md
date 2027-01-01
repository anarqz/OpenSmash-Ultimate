# SmashMP for PS5: the setup

`SmashMP-PS5-Setup.exe` (Windows) and `SmashMP-PS5-Setup.AppImage` (Linux, the Steam Deck too) put SmashMP's PS5 app on a
player's console. They download the app from the latest release, send it and the player's own game files to the PS5, and
have ShadowMountPlus add it to the home screen. Nothing is built on the PC: the app holds no game code, and the console
builds the game from the player's files the first time it starts (see [PS5.md](PS5.md)).

The source is in [`tools/ps5/installer/`](../tools/ps5/installer). It follows MKWRecompMP's PS5 installer.

## For players

### What you need

- A PS5 that runs homebrew, with ShadowMountPlus and an FTP server (for example ftpsrv) running. The setup looks for the FTP server on port 2121, then 1337. Type `address:port` for another port.
- A PC on the same network, with Windows 10 or newer, or Linux (glibc 2.35 or newer: Ubuntu 22.04, Debian 12, SteamOS 3.5,
  Fedora 36 and newer). It needs no Python.
- Your own copy of Super Smash Bros. Ultimate:
  - the **base game**, as a game card image (.xci) or a package (.nsp or .nsz). An .xcz must be decompressed first.
  - the **13.0.5 update**, as an .nsp or .nsz.
  - A compressed package (.nsz) is unpacked on the PC before it is sent, because the PS5 reads these files in place.
    That takes a few minutes and as much free disk space on the PC as the unpacked file (about 14 GB for the base
    game, 4 GB for the update). The setup deletes its copy when the installation is done.
  - **prod.keys**, the keys of your own Switch.
  - **DLC** if you have it (optional): .nsp, .nsz, .zip or .7z.

### The four steps

1. **Your PS5.** Type the PS5's IP address (Settings > Network > Connection Status > View Connection Status) and press
   Connect. The setup shows what is on the PS5 now.
2. **Your game.** Choose your files. What is on the PS5 already needs nothing. The setup checks each file as far as it
   cheaply can: that the base game is a game card image or a package, that the update is 13.0.5 (when the package
   says), and that prod.keys has the keys SSU uses. It never shows or logs what is in prod.keys.
3. **Install.** The setup downloads SmashMP, sends your files and SmashMP's files, and has ShadowMountPlus add the title. If
   the game is open on the PS5, it asks you to close it first and waits.
4. **Play.** Open SmashStation Ultimate on the PS5. The first start builds the game from your files and takes a long time.
   To play on SmashMP's server: press R1 + touchpad, open the Online tab and sign in with your phone
   (a QR code), then select Online. (Infinity is the server unless you choose another there.)

### Where things go on the PS5

Everything goes in `/data/homebrew/PPSA96505/`, the folder ShadowMountPlus runs as the title:

| What | Where |
|---|---|
| SmashMP's app (eboot.bin, sce_sys/, fonts, licenses...) | `/data/homebrew/PPSA96505/` |
| your base game and update (an .nsz as the .nsp it was unpacked to) | `/data/homebrew/PPSA96505/`, under their own names |
| prod.keys | `/data/homebrew/PPSA96505/prod.keys` |
| DLC | `/data/homebrew/PPSA96505/dlc/` |
| what this setup installed | `/data/homebrew/PPSA96505/smashmp-setup.json` |

The console's build, your saves, your mods and their settings are in `/data/opensmash/`. The setup never touches that
folder.

### Updates

Run the setup again. It sends only the files that changed: your game files are not sent again when they are on the PS5
already (by size; prod.keys by its contents), and SmashMP's files only when the new release changed them.

Nothing of yours is deleted. The setup replaces only the files that SmashMP's app holds, and deletes only files that an
earlier SmashMP put there and the new one no longer has. Your game files, DLC, `SSU Log/`, `opensmash-paths.json`,
`opensmash-build.json` and anything else in the folder stay. If you choose another base game, update or prod.keys
than the one on the PS5, the old one is renamed to end in `.old`, so that SSU does not see two. Delete those when you like.

A transfer that stops (a closed window, a network problem) goes on where it stopped the next time.

### SmashMP replaces SmashStation Ultimate

SmashMP uses SmashStation Ultimate's title, **PPSA96505**. A console has one app per title, so installing SmashMP replaces an
SSU install on that console, and the home screen still shows it as SmashStation Ultimate. Page 1 says when another app of
this title is there. Your game files in its folder stay, and so does `/data/opensmash/`. The console may build the game
again on the first start. An SSU install as a package (`/data/homebrew/PPSA96505.ffpkg`) is renamed to
`PPSA96505.ffpkg.old`, because ShadowMountPlus runs one of the two. To go back to SSU, install SSU's app the way its
release says.

### On your PC

The setup keeps its files in `%LOCALAPPDATA%\SmashMP-PS5` (Windows) or `~/.local/share/SmashMP-PS5` (Linux):

- `settings.json`: the PS5's address and the paths of the files you chose, never their contents.
- `log.txt`: what the last installation did, with file names and sizes only. The Log button opens it. Send it with a
  report.
- `downloads/<release>/SmashMP-PS5-PPSA96505.zip`: the downloaded app. The ones of older releases are deleted.

## For a release

Every release of anarqz/OpenSmash-Ultimate gets three more files, always under the same names:

| File | What |
|---|---|
| `SmashMP-PS5-PPSA96505.zip` | the PS5 app: the `PPSA96505/` folder of `tools/ps5/build_launcher.py --out` |
| `SmashMP-PS5-Setup.exe` | the setup for Windows (PyInstaller, one file, with Python and Tk) |
| `SmashMP-PS5-Setup.AppImage` | the setup for Linux (Python, Tk and the Noto fonts in it) |

All three need a line in the release's `SHA256SUMS`. The setup refuses an app zip without one.

`release.yml` cannot make them: the PS5 app needs the private PS5 kit, and the workflow only makes the draft. So a person
adds them to the draft before publishing it:

1. **Tag the release.** `release.yml` makes the draft with its `SHA256SUMS`, as before.
2. **Build the PS5 app** from the tag, in a clean output folder, as [PS5.md](PS5.md) says. Build it with Infinity, so
   players can play on SmashMP's server:

   ```sh
   out="$PWD/build/smashmp-ps5"
   python tools/ps5/build_launcher.py --kit "$KIT" --python-sdk "$SDK" --python-source "$CPY" \
     --console-runtime "$BRPS64" --infinity-lib "$out/infinity/x86_64-sie-ps5/ps5/libinfinity.a" --out "$out"
   ```

   Never use `--private-startup-check`, `--private-game-object` or `--compiled-roster` for a release.
3. **Make the zip.** This zips `$out/PPSA96505/` and checks it: it refuses a zip with anything of the game in it (.nca,
   .nsp, .xci, .nsz, .nso, .nro, prod.keys, title.keys, romfs/ or exefs/ content, archives) or anything only private builds
   have (`startup-check.img`, compiled game objects). It prints the zip's `SHA256SUMS` line.

   ```sh
   python tools/ps5/installer/make.py --player-zip "$out"      # build/ps5-setup/dist/SmashMP-PS5-PPSA96505.zip
   python tools/ps5/installer/make.py --check-zip FILE.zip     # the same check of a zip made elsewhere
   ```
4. **Make the setups** on Windows, with WSL and podman in it for the AppImage (`pip install pyinstaller` in the Python
   that runs it, which also needs `requirements.txt`: the setups carry `tools/nsz.py`, pycryptodomex and zstandard). They go in `build/ps5-setup/dist/`:

   ```sh
   python tools/ps5/installer/make.py              # both; --windows or --linux for one
   ```

   The setups install the latest release, so they need to be made again only when `tools/ps5/installer/` changed. Attach
   them to every release all the same, so that the latest release always has them. `--tag vX.Y.Z` makes setups that
   install that release only.
5. **Attach them and add their lines to `SHA256SUMS`:**

   ```sh
   tag=vX.Y.Z
   cd build/ps5-setup/dist
   gh release download "$tag" --repo anarqz/OpenSmash-Ultimate --pattern SHA256SUMS --clobber
   sha256sum SmashMP-PS5-PPSA96505.zip SmashMP-PS5-Setup.exe SmashMP-PS5-Setup.AppImage >> SHA256SUMS
   gh release upload "$tag" --repo anarqz/OpenSmash-Ultimate --clobber \
     SmashMP-PS5-PPSA96505.zip SmashMP-PS5-Setup.exe SmashMP-PS5-Setup.AppImage SHA256SUMS
   ```
6. **Publish the draft.** The setups see a release once it is published (GitHub's "latest release" is never a draft or a
   prerelease).

## For developers

```sh
deps/venv/Scripts/python -m unittest discover -s tools/ps5/installer/tests   # Windows; deps/venv/bin/python on Linux
python tools/ps5/installer/app.py --zip FILE.zip      # the window, with a player zip of this PC instead of the release's
python tools/ps5/installer/tests/fake_ps5.py FOLDER   # a fake PS5 (FTP on 2121, ShadowMountPlus's API on 10101)
python tools/ps5/installer/app.py --shots DIR         # a picture of each page (needs Pillow)
```

| Module | What it does |
|---|---|
| `app.py` | the window: its four pages; work runs in threads |
| `console.py` | the PS5: FTP, ShadowMountPlus's API, what is installed, sending and replacing files |
| `release.py` | finds the release, downloads the app (going on where it stopped), checks its SHA-256 |
| `playerzip.py` | reads the app zip, and refuses one with game files or private build files |
| `gamefiles.py` | checks the player's base game, update, prod.keys and DLC on the PC |
| `unpack.py` | makes a compressed base game or update (.nsz) a plain .nsp before it is sent, with `tools/nsz.py` |
| `desktop.py` | what differs between Windows and Linux: file dialog, no sleep, one window, fonts |
| `make.py`, `image/make_appimage.sh` | the .exe, the .AppImage and the release's app zip |

On the PS5 a package is the base game when it is 8 GB or bigger, and the update when it is smaller (`console.kind_of`):
a file listing has nothing else to tell them apart.

Not yet tried on a PS5: the base game read from an .nsp, ShadowMountPlus's handling of a loose app folder through its
API (`games/unmount` and the `path` it reports for the title), and ftpsrv's answers for the app's file names. The tests
use a fake PS5 that behaves like ftpsrv and ShadowMountPlus do for MKWRecompMP.
