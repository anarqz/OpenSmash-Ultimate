"""SmashMP on Infinity, for the PS5 launcher: which server, its lobby and its lobby ticket, and the SDK's account page as
rows for the PS5 dialog. No drawing: services.py shows the pages. io is _infinity_io (infinity_io.c), or a stand-in for
it in the tests.

What Infinity Launcher does on a PC (OpenSmash.cpp), the PS5 does here: the server is the official SmashMP one of
Infinity's list (never an address of our own), the lobby is that server's host at the "lobbyPort" its listing names,
and the ticket comes from POST <server>/signin/v1/ticket with the player's Infinity pass, which stays in C."""
import json
import os
import re
import time
from collections import namedtuple

SIGNED_OUT, SIGN_IN_OPEN, CHOOSE_NAME, SIGNED_IN, ACCOUNT_HELD = range(5)  # infinity.h: InfinityAccount.state
OK, WAIT, E_SIGNED_OUT = 0, 1, -2
VERSION = "0.6.0"  # the OpenSmash release this port plays as: players meet only with the same one
TICKET_FILE = "infinity_ticket.txt"
RENEW, RETRY = 300, 60  # seconds: a new ticket every 5 minutes, as Infinity Launcher; again in a minute after a failure

Server = namedtuple("Server", "address origin lobby")


class NotSignedIn(ValueError):
    pass


_HOST = re.compile(r"[A-Za-z0-9.-]{1,253}")


def lobby_port(details):
    """The "lobbyPort" of a server's details (its listing's JSON, which may be cut short at 200 bytes); 0: none."""
    if isinstance(details, bytes):
        details = details.decode("utf-8", "replace")
    try:
        port = json.loads(details).get("lobbyPort")
    except (ValueError, AttributeError):
        # (a number the cut ended in may be a part of the port: only one that is followed by more is taken)
        match = re.search(r'"lobbyPort"\s*:\s*(\d{1,5})\s*[,}]', details or "")
        port = int(match.group(1)) if match else 0
    return port if type(port) is int and 0 < port < 65536 else 0


def server_from(address, details):
    """The Server of one listing: its address must be https://host[:port] (a trailing / aside), as SmashMP's
    --endpoint; None for anything else, or for no lobby port."""
    if not isinstance(address, str) or not address.startswith("https://"):
        return None
    origin = address[:-1] if address.endswith("/") else address
    host, _, port = origin[len("https://"):].partition(":")
    if not _HOST.fullmatch(host) or host[0] in ".-" or (port and not (port.isascii() and port.isdigit() and 0 < int(port) < 65536)):
        return None
    lobby = lobby_port(details)
    return Server(address, origin, "%s:%d" % (host, lobby)) if lobby else None


def pick_server(servers):
    """The first official SmashMP server of the list that can be played on; None when there is none."""
    for address, details, official in servers:
        server = official and server_from(address, details)
        if server:
            return server
    return None


def find_server(io, sleep=time.sleep, wait=5.0, step=0.25):
    """Asks for the list and waits for an official server in it, wait seconds at most."""
    io.browse()
    for _ in range(max(1, int(wait / step))):
        io.poll()  # (the library's events are not needed here: keep its queue short)
        server = pick_server(io.servers())
        if server:
            return server
        sleep(step)
    return None


def ticket_from(body):
    """(ticket, name, expires) of SmashMP's answer, checked as Infinity Launcher checks it (SmashTicketFrom): printable
    ASCII, under 320 bytes, account|name|expires|...signature with a name."""
    try:
        answer = json.loads(body)
        ticket = answer["ticket"]
    except (ValueError, TypeError, KeyError):
        raise ValueError("SmashMP sent no lobby ticket") from None
    if not isinstance(ticket, str):
        raise ValueError("SmashMP sent no lobby ticket")
    fields = ticket.split("|")
    if (not 0 < len(ticket) < 320 or ticket != ticket.strip() or any(not " " <= c <= "~" for c in ticket)
            or len(fields) < 3 or not fields[1] or "." not in "|".join(fields[2:])):
        raise ValueError("SmashMP sent a lobby ticket that is not one")
    expires = answer.get("expires")
    if type(expires) is not int:
        seconds = fields[2].split(".")[0]   # (<id>|<name>|<expiry>.<mac>: the signature follows the last field)
        expires = int(seconds) if seconds.isascii() and seconds.isdigit() else 0
    return ticket, fields[1], expires


def fetch_ticket(io, server, sleep=time.sleep, wait=20.0, step=0.25):
    """A new lobby ticket for the player signed in to Infinity: (ticket, name, expires)."""
    refused = 0
    for _ in range(max(1, int(wait / step))):
        rc, status, body = io.ticket(server.address, server.origin)
        if rc == WAIT:  # the pass is on its way
            io.poll()
            sleep(step)
            continue
        if rc == E_SIGNED_OUT:
            raise NotSignedIn("Sign in to Infinity to play online.")
        if rc < 0:
            raise OSError("Infinity gave no pass for SmashMP (%d). Check the network and the PS5's clock." % rc)
        if status == 200:
            return ticket_from(body)
        if status == 401 and not refused:  # (a pass that just ran out: the library has a new one a moment later)
            refused = 1
            sleep(1)
            continue
        if status == 429:
            raise OSError("SmashMP is busy signing players in. Try again in a minute.")
        raise OSError("SmashMP refused the sign-in (HTTP %d)." % status)
    raise OSError("Infinity did not answer in time. Check the network.")


PAGE_NOTHING, PAGE_SIGN_IN, PAGE_NAME, PAGE_CANCEL, PAGE_SIGN_OUT = range(5)  # infinity_page.h
# The SDK's account page as the PS5 dialog shows it: title (its first heading), hint (what it says, above the code when
# there is one), code (a second heading: the sign-in's short code), after (what it says under the code), rows (what can be
# chosen: (kind "button" or "field", id, the row's text, the field's text)), ask (a question over it: (id, question, yes),
# or None) and qr (the size of its QR code, 0 for none).
PageView = namedtuple("PageView", "title hint code after rows ask qr")


def page_view(parts):
    """The PageView of one build of the page (io.page's parts)."""
    title, code, before, after, rows, ask, qr = "", "", [], [], [], None, 0
    for part in parts:
        kind = part[0]
        if kind == "heading" and not title:
            title = part[1]
        elif kind == "heading" and not code:
            code = part[1]
        elif kind in ("heading", "text", "busy"):
            (after if code else before).append(part[-1])
        elif kind == "button" and part[4]:   # (one it shows as not to be pressed yet, as Continue without a gamertag)
            rows.append(("button", part[1], part[2], ""))
        elif kind == "field":
            rows.append(("field", part[1], "%s: %s" % (part[2], part[4]), part[4]))
            before.append(part[3])
        elif kind == "ask":
            ask = (part[1], part[2], part[3])
        elif kind == "qr":
            qr = part[1]
    if not code:
        before, after = before + after, []
    return PageView(title, " ".join(filter(None, before)), code, " ".join(filter(None, after)), tuple(rows), ask, qr)


def write_ticket(folder, ticket):
    """The ticket where the game reads it (SSBU_ONLINE_TICKET_FILE): replaced at once, readable by this user only."""
    os.makedirs(folder, mode=0o700, exist_ok=True)
    dest = os.path.join(folder, TICKET_FILE)
    tmp = dest + ".new"
    fd = os.open(tmp, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="ascii") as stream:
        stream.write(ticket + "\n")
    os.replace(tmp, dest)
    return dest


def next_renewal(expires, now=None):
    """Seconds until the next ticket: every RENEW, sooner when this one runs out sooner - never sooner than RETRY, so a
    ticket whose expiry is unknown or already past by the PS5's clock (one set wrong) is not asked for over and over."""
    left = expires - (time.time() if now is None else now)
    return max(RETRY, min(RENEW, left / 2))
