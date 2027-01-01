// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "infinity_switch.h"

// The game asks two NAT check servers, on two fixed ports, and keeps its router's port open with packets to a third one.
// The SmashMP server has one address: it answers the NAT check on its port..port+3 (UDP), and sees on port+4 which port
// a player's game plays on, since the game itself never says.
// Both NAT check servers get an address that exists only inside the game (TEST-NET-2, never a real host): two different
// ones, and not the server's real one, so that a player at the server's own address is never taken for a NAT check server.
#define NAT_FIRST 0xC6336401u
#define NAT_SECOND 0xC6336402u
#define NAT_PORT 10025
#define NAT_OTHER_PORT 10125
#define KEEP_OPEN 33334  // and 33335
#define SEEN_STEP 4

enum { NAME_FIRST = NAME_SERVER + 1, NAME_SECOND };

// "%" (filled in later by the system) or "lp1", then exactly `rest`.
static int environment_then(const char *s, const char *rest) {
    const char *t = skip(s, "%");
    if (!t) t = skip(s, "lp1");
    if (t) t = skip(t, rest);
    return t && !*t;
}

static int name_rule(const char *name) {
    const char *s = name;
    if (!*s) return NAME_REFUSED;
    while ((*s >= '0' && *s <= '9') || *s == '.') s++;
    if (!*s) return NAME_NUMERIC;
    if ((s = skip(name, "nncs1-"))) return environment_then(s, ".n.n.srv.nintendo.net") ? NAME_FIRST : NAME_REFUSED;
    if ((s = skip(name, "nncs2-"))) return environment_then(s, ".n.n.srv.nintendo.net") ? NAME_SECOND : NAME_REFUSED;
    if ((s = skip(name, "g"))) {  // the game server: g, its number in hex, the environment
        int digits = 0;
        while ((*s >= '0' && *s <= '9') || (*s >= 'a' && *s <= 'f')) s++, digits++;
        if (digits == 8 && *s == '-' && environment_then(s + 1, ".s.n.srv.nintendo.net")) return NAME_SERVER;
    }
    return NAME_REFUSED;  // (api-%.znc.srv.nintendo.net and www-aaaba-%-hac.cdn.nintendo.net too: nothing of ours answers them)
}

static u32 name_address(Endpoint server, int rule) { return rule == NAME_FIRST ? NAT_FIRST : rule == NAME_SECOND ? NAT_SECOND : server.ip; }

// TCP goes to the server only. Returns 0 when the connection must be refused.
static _Bool tcp_out(Endpoint server, Endpoint *to) {
    if (to->ip != server.ip) return 0;
    if (to->port == 443) to->port = server.port;
    return 1;
}

// UDP: what goes to a NAT check server goes to the server's own ports. Everything else (other players) is left alone.
static _Bool udp_out(Endpoint server, Endpoint *to) {
    const int second = to->ip == NAT_SECOND;
    if (!second && to->ip != NAT_FIRST) return 0;
    if (to->port == NAT_PORT) to->port = (u16)(server.port + (second ? 2 : 0));
    else if (to->port == NAT_OTHER_PORT) to->port = (u16)(server.port + (second ? 3 : 1));
    else if (to->port == KEEP_OPEN || to->port == KEEP_OPEN + 1) to->port = (u16)(server.port + SEEN_STEP);
    else return to->ip = 0, 1;  // nothing of the server's is there: lost on the way
    to->ip = server.ip;
    return 1;
}

static _Bool udp_in(Endpoint server, Endpoint *from, u8 *data, i64 size) {
    if (from->ip != server.ip || from->port < server.port || from->port > server.port + 3) return 0;
    const int n = from->port - server.port;
    from->port = n & 1 ? NAT_OTHER_PORT : NAT_PORT;
    from->ip = n & 2 ? NAT_SECOND : NAT_FIRST;
    if (data && size >= 16)  // the answer's last word: the address the question was sent to
        for (int i = 0; i < 4; i++) data[12 + i] = (u8)(from->ip >> (24 - 8 * i));
    return 1;
}
