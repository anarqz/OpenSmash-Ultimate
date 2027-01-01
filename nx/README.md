# SmashMP for the Switch

The patch that lets the game on a Nintendo Switch play on OpenSmashMP servers, with the other players who use it on a
Switch. The Infinity app for the Switch installs it, signs the player in and lets them choose a server.

You need your own copy of the game, version 13.0.5, on a console that runs homebrew. There is nothing of the game in
this folder, and nothing here removes a game's copy protection.

**Not yet tried on a console.** The patch builds, passes its tests and fits the game's 13.0.5 files. What the game does
with it on a real Switch is still to be seen.

## How it works

The patch is made with the Switch kit of the [Infinity SDK](https://github.com/InfinityMP/infinity-sdk/tree/main/switch), which is
the submodule `third_party/infinity-sdk`, pinned at commit `93ffcdd`. A fix of the kit is on the way: the pin moves to it then. It is one code module that the game loads beside its own (`exefs/subsdk4`). It has functions under the same names as
a few of the system's, so the game calls these instead:

| What the game does | What the patch does |
|---|---|
| looks up its online servers | gives it the address of the OpenSmashMP server. Every other name is refused, so the game reaches nobody else |
| connects, and checks the server's certificate | uses the OpenSmashMP server's certificate authority, for this game alone |
| asks for the player's online account | signs in to Infinity as the player who signed in to the app, and gives the game their place on the server and their gamertag |
| asks what the player's router does | asks the OpenSmashMP server, which also learns there which port the game plays on |

It never writes to the console's memory or to the game's files, and changes nothing for other games. In any other version of
the game it stays offline.

The app leaves two small files for it: `romfs/infinity/login.txt`, a key that is good for playing only, and
`romfs/infinity/server.txt`, the server that the player chose or the closest one. No server is named in the patch: the game asks
Infinity's directory where the servers are, each time it goes online. It plays on the one from the app while that is listed, or
else on an official one.

What belongs to this game, and not to the kit, is here:

| | |
|---|---|
| `patch.toml` | which game it is, and how players sign in |
| `facts.toml` | numbers that tell this version of the game from any other, read from a copy of it with `build.py look` |
| `game.h`, `game_test.h` | the rules for its names, its NAT check and the port it keeps open, and their tests |

## Known limits

- **Switch players meet Switch players only.** The players of OpenSmash on a PC are on the same server, in Quickplay and Battle
  Arenas of their own. A PC plays through the server's own network and, by default, with rollback, which the game on a Switch
  doesn't have.
- **Friends are the console's own**, not the player's friends on Infinity, and the server knows nobody's friends. An arena for
  friends only finds nobody. Join an arena by its ID.
- **News and events are the console's own.** If the game waits for them before it opens Online, it will not get there on a
  console that can't reach Nintendo. The kit can't answer in the console's place for this game yet.
- Two players behind the same router can't play each other, and the server can't tell their consoles apart.
- Players whose routers don't let them connect can't play each other: the server passes no packets on for the Switch yet.
- Both NAT check servers are one address of the server, so the game takes most routers for open ones.
- Nothing is counted for a match played on a Switch: no mastery points.
- After choosing another server in the app, start the game again.

## Build

Python 3.11 with `pip install cryptography`, and LLVM with `clang`, `ld.lld` and `llvm-ar` (the one inside Visual Studio will do):

    git submodule update --init third_party/infinity-sdk
    python third_party/infinity-sdk/switch/build.py make nx

It runs the tests (on Windows) and makes `build/nx/opensmashmp/nx-patch.zip`, with the version from `nx/VERSION`. With
`--game <the ExeFS folder of your own copy>` it also checks that the game will use the patch as planned. To put a build of
your own on a console, sign it with a key of your own:

    python third_party/infinity-sdk/switch/build.py key my.key
    python third_party/infinity-sdk/switch/build.py sign build/nx/opensmashmp/nx-patch.zip --key my.key

For the tests alone: `python third_party/infinity-sdk/switch/build.py test nx --out build/nx` (without `--out` the kit would make a
second build folder inside the submodule).

A release of this repository has `nx-patch.zip`, signed with the repository secret `NX_KEY`, which only a run on a tag gets
(`.github/workflows/release.yml`).

Keep that key out of any repository. The app takes updates of a patch only from the key that signed the first one.

## Licence

The files in this folder are under the GNU GPL-3.0-or-later (`LICENSE`). The Infinity SDK is MIT, and so is BearSSL, which it
contains. The zip holds all three licences.
