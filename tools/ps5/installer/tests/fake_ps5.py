"""A PS5 for the tests: an FTP server over a folder of this PC, as ftpsrv is (LIST of the current folder, no NLST or MLSD), and
ShadowMountPlus's API. `python fake_ps5.py FOLDER [FTP PORT]` runs one to try the setup by hand (its API on 10101)."""
import json
import os
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TITLE = "PPSA96505"


class FakePs5:
    def __init__(self, root: Path, ftp_port=0, api_port=0):
        self.root = Path(root)
        (self.root / "data/homebrew").mkdir(parents=True, exist_ok=True)
        (self.root / "data/shadowmount").mkdir(exist_ok=True)
        self.running = 0            # how many more times "unmount" answers that the game runs
        self.cut_after = 0          # bytes after which the next upload's connection breaks
        self.api_on = True
        self.registered = False
        self.calls: list[str] = []
        self.stored: list[str] = []     # every STOR's path
        self.sock = socket.create_server(("127.0.0.1", ftp_port))
        self.ftp_port = self.sock.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()
        fake = self

        class Api(BaseHTTPRequestHandler):
            def log_message(self, *_a):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                status, body = fake.api(self.path.removeprefix("/api/v1/"))
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        self.http = ThreadingHTTPServer(("127.0.0.1", api_port), Api)
        self.api_port = self.http.server_address[1]
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def close(self):
        self.sock.close()
        self.http.shutdown()
        self.http.server_close()

    @property
    def app(self) -> Path:
        return self.root / "data/homebrew" / TITLE

    def api(self, route):
        self.calls.append(route)
        if not self.api_on:
            return 503, {}
        if route == "version":
            return 200, {"status": 0, "shadowmount_version": "1.7"}
        if route == "storage":
            return 200, {"destinations": [{"path": "/data/homebrew", "available_bytes": 300 << 30}]}
        if route == "games/unmount":
            if self.running:
                self.running -= 1
                return 409, {"status": 16, "error": "busy", "error_reason": "game_active"}
            return (200, {"status": 0}) if self.registered else (404, {"status": 2})
        if route == "scan":
            self.registered = (self.app / "eboot.bin").is_file()
            return 200, {"status": 0, "scan_queued": True}
        if route == "games":
            g = {"title_id": TITLE, "installed": True, "source_available": (self.app / "eboot.bin").is_file(),
                 "path": f"/data/homebrew/{TITLE}"}
            return 200, {"count": 1, "games": [{"title_id": "CUSA00001"}] + ([g] if self.registered else [])}
        return 404, {"status": 2}

    def _accept(self):
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(c,), daemon=True).start()

    def _serve(self, c):
        cwd, rest, rename, data = "/", 0, None, None
        f = c.makefile("rb")

        def say(line):
            c.sendall(line.encode() + b"\r\n")

        def local(path):
            p = path if path.startswith("/") else cwd.rstrip("/") + "/" + path
            return self.root / p.strip("/")
        try:
            say("220 fake")
            for raw in f:
                cmd, _, arg = raw.decode().rstrip("\r\n").partition(" ")
                cmd = cmd.upper()
                if cmd == "USER":
                    say("230 in")
                elif cmd == "TYPE":
                    say("200 ok")
                elif cmd == "CWD":
                    if local(arg).is_dir():
                        cwd = arg
                        say("250 ok")
                    else:
                        say("550 no such folder")
                elif cmd == "SIZE":
                    p = local(arg)
                    say(f"213 {p.stat().st_size}" if p.is_file() else "550 no such file")
                elif cmd == "MKD":
                    try:
                        local(arg).mkdir()
                        say(f'257 "{arg}"')
                    except OSError:
                        say("550 no")
                elif cmd == "DELE":
                    ok = local(arg).is_file()
                    if ok:
                        local(arg).unlink()
                    say("226 File deleted" if ok else "550 no such file")
                elif cmd == "RNFR":
                    rename = local(arg)
                    say("350 to?" if rename.exists() else "550 no such file")
                elif cmd == "RNTO":
                    os.replace(rename, local(arg))
                    say("250 ok")
                elif cmd == "REST":
                    rest = int(arg)
                    say("350 ok")
                elif cmd == "PASV":
                    if data:
                        data.close()        # one that no transfer took
                    data = socket.create_server(("127.0.0.1", 0))
                    port = data.getsockname()[1]
                    say(f"227 Entering Passive Mode (127,0,0,1,{port >> 8},{port & 255})")
                elif cmd in ("LIST", "RETR", "STOR"):
                    p = local(arg) if arg else local(cwd)
                    if cmd == "RETR" and not p.is_file():
                        say("550 no such file")
                        continue
                    if cmd == "STOR":
                        self.stored.append(arg)
                    say("150 go")
                    d, _ = data.accept()
                    data.close()
                    with d:
                        if cmd == "LIST":
                            for e in sorted(local(cwd).iterdir()):
                                kind, size = ("d", 512) if e.is_dir() else ("-", e.stat().st_size)
                                d.sendall(f"{kind}rwxrwxrwx 1 0 0 {size} Dec 03 16:15 {e.name}\r\n".encode())
                        elif cmd == "RETR":
                            with open(p, "rb") as src:
                                src.seek(rest)
                                rest, left = 0, self.cut_after or p.stat().st_size
                                while left > 0 and (buf := src.read(min(1 << 20, left))):
                                    d.sendall(buf)
                                    left -= len(buf)
                            if self.cut_after:
                                self.cut_after = 0
                                c.close()
                                return
                        else:
                            got, cut = 0, self.cut_after
                            with open(p, "r+b" if rest else "wb") as out:
                                out.seek(rest)
                                rest = 0
                                while buf := d.recv(1 << 20):
                                    out.write(buf)
                                    got += len(buf)
                                    if cut and got >= cut:
                                        self.cut_after = 0
                                        break
                            if cut and got >= cut:
                                c.close()
                                return
                    say("226 done")
                else:
                    say("502 not here")
        except OSError:
            pass
        finally:
            if data:
                data.close()
            f.close()
            c.close()


if __name__ == "__main__":
    ps5 = FakePs5(Path(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 2121, 10101)
    print(f"a PS5 at 127.0.0.1:{ps5.ftp_port}, ShadowMountPlus at {ps5.api_port}")
    while True:
        time.sleep(60)
