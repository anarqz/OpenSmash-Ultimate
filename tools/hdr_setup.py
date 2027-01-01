#!/usr/bin/env python3
"""(SmashMP) The setup's "Install HewDraw Remix" (Infinity Launcher's prepare option -Hdr: recomplauncher_prepare.ps1 on
Windows, recomplauncher-prepare.sh on Linux), after the game is built: the HDR release OpenSmash pins (tools/hdr_pin.json)
downloaded, or updated when the installed one differs, its ARCropolis workspace made, and its plugins built when they
need it - so the game's Play mode setting (config/play_mode.txt "hdr", runtime/hle_mod_switch.c) can start it.

Every step is tools/os_mods.py's (hdr-check, hdr-download, hdr-update, hdr-setup, hdr-ready, build); their lines go to
stderr, the launcher's log. Exit 0 when HDR is ready, 1 when not (said why): the setup goes on either way."""
import json
import os
import subprocess
import sys

OS_MODS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "os_mods.py")


def os_mods(*args, run=subprocess.run):
    """os_mods.py's RESULT object, or None when it failed"""
    p = run([sys.executable, OS_MODS, *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            encoding="utf-8", errors="replace")
    result = None
    for line in p.stdout.splitlines():
        print(line, file=sys.stderr, flush=True)
        if line.startswith("RESULT "):
            try:
                result = json.loads(line[7:])
            except ValueError:
                pass
    return result if p.returncode == 0 and result and result.get("ok") else None


def install(step=os_mods, say=print):
    """True when HDR is ready to start"""
    check = step("hdr-check")
    job = "hdr-download" if not check or not check.get("installed") else "hdr-update" if check.get("newer") else None
    if job:
        say("HDR: downloading HewDraw Remix (about 1.4 GB)")
        if not step(job):
            return False
    if not step("hdr-setup"):
        return False
    ready = step("hdr-ready")
    if ready and not ready.get("ready") and ready.get("fix") == "build":
        say("HDR: building its plugins")
        if not step("build"):
            return False
        ready = step("hdr-ready")
    return bool(ready and ready.get("ready"))


def main():
    ok = install(say=lambda text: print(text, file=sys.stderr, flush=True))
    print("HDR: ready; the Play mode setting (HewDraw Remix) starts it" if ok else
          "HDR: not ready (see above); the game plays without it. Set up again in Infinity Launcher to try again.",
          file=sys.stderr, flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
