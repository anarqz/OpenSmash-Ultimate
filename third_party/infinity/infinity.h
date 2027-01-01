/* SPDX-License-Identifier: MIT
 *
 * infinity.h, version 1: accounts, friends, invitations, rooms, servers and leaderboards for any multiplayer game.
 *
 * A game that already speaks netplay.h needs none of this: the ready-made Infinity plugin does it all. Use this header
 * when you write your own game or plugin.
 *
 * The whole of it, each frame:
 *     InfinityEvent e;
 *     while (infinity_poll(inf, &e)) { ... what changed ... }
 *
 * Rules:
 *   - No call waits on the network, so all of them are safe on the game's thread. What they start is answered by an
 *     event. Reading functions copy the state as it is now.
 *   - Every function may be called from any thread.
 *   - Every struct starts with its size: set it to sizeof before the call. Version 1 only ever grows, at the end.
 *   - Functions that act return INFINITY_OK or an INFINITY_E_*. Functions that fill a list return how many there are,
 *     and write at most cap of them.
 *   - Texts are UTF-8 and end with a zero.
 *   - The game never sees an Infinity password, PIN or account key. There is no function that gives one. */
#ifndef INFINITY_H
#define INFINITY_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#if defined(_WIN32) && defined(INFINITY_SHARED)
#define INFINITY_API __declspec(dllimport)
#else
#define INFINITY_API
#endif

#define INFINITY_VERSION 1

typedef struct Infinity Infinity;

enum {
    INFINITY_OK = 0,
    INFINITY_WAIT = 1,              /* started; an event tells when it is ready */
    INFINITY_E_ARGUMENT = -1,
    INFINITY_E_SIGNED_OUT = -2,     /* needs a signed-in player */
    INFINITY_E_OFFLINE = -3,        /* the network does not answer */
    INFINITY_E_REFUSED = -4,        /* the network said no: InfinityEvent.text says why, in words for the player */
    INFINITY_E_VERSION = -5,        /* another version of the game */
    INFINITY_E_FULL = -6,
    INFINITY_E_GONE = -7,           /* the room, server or player is not there any more */
    INFINITY_E_UNREACHABLE = -8,    /* no path to the host, not even through the relay */
    INFINITY_E_UPDATE = -9          /* this game must be updated to play online */
};

/* ---- Start and stop ------------------------------------------------------------------------------------------- */

enum {                              /* InfinityConfig.flags */
    INFINITY_OWN_ACCOUNTS = 1       /* a server may also take name-and-PIN accounts of its own: infinity_own_sign_in.
                                       Without it players come in with Infinity alone, which is the usual way */
};

typedef struct InfinityConfig {
    uint32_t size;
    uint32_t flags;                 /* 0, or INFINITY_OWN_ACCOUNTS */
    const char *app_key;            /* the App ID, from the app's page on the network's site: "app_examplegame_...". It is no
                                       secret. With infinity-dev, the game's id alone will do: "examplegame", 3 to 24 of
                                       a-z and 0-9. Never the app's secret: whoever has the game could read it */
    const char *version;            /* players meet only with the same one: "1.4.0" */
    const char *data_folder;        /* a folder this game may write to: it keeps a small key there */
    const char *identity;           /* NULL: the network whose launcher started the game (INFINITY_IDENTITY), else Infinity.
                                       An address here is that network's Identity service for good, whoever starts it */
    const char *beholder;           /* NULL: the same (INFINITY_BEHOLDER), for the list of rooms and servers */
    const char *records;            /* NULL, the usual way: the leaderboards are those of the server the game is on, the one of
                                       infinity_playing_on, and on none those of the records server on the app's page, which
                                       Beholder's list names once the app is public. So it can move without a new release. An address
                                       here ("https://records.example.net") is asked instead of both. infinity-dev puts its
                                       own in place of it */
    void (*log)(void *user, const char *line); /* may be NULL; may come from any thread; never holds a secret */
    void *user;
} InfinityConfig;

/* Starts it. A player whom a launcher signed in on this computer is signed in here too. INFINITY_E_ARGUMENT: the log says
 * what is wrong. */
INFINITY_API int infinity_open(const InfinityConfig *config, Infinity **out);
/* Leaves the room and stops. Nothing of it runs once it returned. The one call that may take a moment: a request on its
 * way is waited for. With a socket of your own, call infinity_leave first and send what infinity_next still gives. */
INFINITY_API void infinity_close(Infinity *inf);
INFINITY_API uint32_t infinity_version(void);

/* ---- Events --------------------------------------------------------------------------------------------------- */

enum {                              /* InfinityEvent.kind                 and what else is in it */
    INFINITY_EV_ACCOUNT = 1,        /* infinity_account changed */
    INFINITY_EV_FRIENDS = 2,        /* infinity_friends changed */
    INFINITY_EV_INVITE = 3,         /* an invitation came: name (who), id, text (the room's or server's name) */
    INFINITY_EV_LISTINGS = 4,       /* infinity_listings changed, or error */
    INFINITY_EV_ROOM = 5,           /* infinity_room changed: hosting, joined, left, or error */
    INFINITY_EV_PEER_JOINED = 6,    /* peer, name */
    INFINITY_EV_PEER_LEFT = 7,      /* peer, name, text (why) */
    INFINITY_EV_PASS = 8,           /* infinity_server_pass has one for text (the server), or error: then text says why, and
                                       id is the server ("" when its address is longer than that) */
    INFINITY_EV_PLAY = 9,           /* go there: chosen outside the game, or by infinity_join. id (give it to infinity_join),
                                       or text: a server's address. It can be anybody's server: a game that plays on its
                                       own ones only checks it first */
    INFINITY_EV_SCORES = 10,        /* infinity_scores has the rows of the board in id, or error */
    INFINITY_EV_ASKED = 11,         /* infinity_friend_add, infinity_friend_remove, infinity_invite or infinity_call_friends
                                       is done, or error: name (whom; "" for all friends), text (how it went, in words for
                                       the player) */
    INFINITY_EV_COUNTED = 12        /* this player's part of a result counts on the board in id, or error: text (why it
                                       does not) */
};

typedef struct InfinityEvent {
    uint32_t size;
    uint32_t kind;
    int32_t error;                  /* INFINITY_OK, or what went wrong */
    uint32_t peer;
    char id[64];
    char name[32];
    char text[256];
} InfinityEvent;

/* The next event: 1, or 0 when there is none. */
INFINITY_API int infinity_poll(Infinity *inf, InfinityEvent *out);

/* ---- Account -------------------------------------------------------------------------------------------------- */

enum {                              /* InfinityAccount.state */
    INFINITY_SIGNED_OUT = 0,
    INFINITY_SIGN_IN_OPEN = 1,      /* open url in a browser, or show it as a QR code, and show code: the player sees the
                                       same one there */
    INFINITY_CHOOSE_NAME = 2,       /* a new player, on a network whose page does not ask for a gamertag itself: ask for one
                                       (name holds a free one), infinity_sign_in_name. message says why the last one they
                                       tried is not theirs */
    INFINITY_SIGNED_IN = 3,
    INFINITY_ACCOUNT_HELD = 4       /* cannot play: message says why, in words for the player. It may be about them, or about
                                       the game: its app is paused, or still in test and they are none of its testers */
};

typedef struct InfinityAccount {
    uint32_t size;
    uint32_t state;
    uint32_t online;                /* 0: signed in, but the network does not answer right now */
    char name[32];                  /* the gamertag */
    char id[64];                    /* the account: stays the same when the gamertag changes */
    char avatar_url[256];
    char code[16];
    char url[256];
    char message[256];              /* signed out: why the last sign-in did not work, or "". infinity_sign_in empties it */
} InfinityAccount;

INFINITY_API int infinity_account(Infinity *inf, InfinityAccount *out);
/* Starts a sign-in: INFINITY_EV_ACCOUNT when there is something to show. The page names your game, and the player says
 * there that it may play as them. The sign-in is this game's alone: each game asks once, and the player sees and ends them
 * all on the network's site. A player whom a launcher signed in is signed in here from the start, and sees no such page:
 * they said yes to the launcher, for every game on this computer. */
INFINITY_API int infinity_sign_in(Infinity *inf);
INFINITY_API int infinity_sign_in_name(Infinity *inf, const char *gamertag);
INFINITY_API int infinity_sign_in_cancel(Infinity *inf);
/* Signs out of this game. Whom a launcher signed in stays signed in everywhere else. */
INFINITY_API int infinity_sign_out(Infinity *inf);

/* Signs in to this one server with an account of the server's own, instead of the Infinity one: for servers that keep
 * their own, and only with INFINITY_OWN_ACCOUNTS. create 1: make it now. The player types name and PIN in the game, so
 * offer it as the second choice, and never ask for an Infinity PIN here. Such a player has no friends, rooms or
 * leaderboards on Infinity.
 *
 * INFINITY_WAIT, and INFINITY_EV_PASS in a moment: infinity_server_pass then gives that account's pass, also the next
 * time the game starts, so do not keep the PIN. INFINITY_E_ARGUMENT: the name is not 3 to 16 letters, digits, - or _,
 * or the PIN not 6 to 64 characters. Whether name and PIN are right, only the server knows: it says so when the player
 * connects (infinity_check). name NULL: back to Infinity on this server. */
INFINITY_API int infinity_own_sign_in(Infinity *inf, const char *address, const char *name, const char *pin,
                                      uint32_t create);

/* ---- Friends and invitations ---------------------------------------------------------------------------------- */

enum {                              /* InfinityFriend.state */
    INFINITY_FRIEND_OFFLINE = 0,
    INFINITY_FRIEND_ONLINE = 1,
    INFINITY_FRIEND_PLAYING = 2,
    INFINITY_FRIEND_ASKS_YOU = 3,   /* wants to be friends: infinity_friend_add accepts */
    INFINITY_FRIEND_ASKED = 4       /* you asked; no answer yet */
};

typedef struct InfinityFriend {
    uint32_t size;
    uint32_t state;
    uint32_t joinable;              /* plays this game where you can follow: give join to infinity_join */
    char name[32];
    char id[64];                    /* the account, as in InfinityPeer. A moment after the friend */
    char avatar_url[256];
    char game[48];                  /* what they play, for the player to read */
    char join[64];
} InfinityFriend;

/* Those who ask first, then friends, the ones who play first, then those who were asked. It is kept up to date, and more
 * often while the game asks for it: call it each frame while the player looks at it. */
INFINITY_API int infinity_friends(Infinity *inf, InfinityFriend *out, uint32_t cap);
/* Asks to be friends, or accepts when they asked first. This and the next two are answered by INFINITY_EV_ASKED. */
INFINITY_API int infinity_friend_add(Infinity *inf, const char *name);
/* Ends a friendship, or declines or takes back a request. */
INFINITY_API int infinity_friend_remove(Infinity *inf, const char *name);

typedef struct InfinityInvite {
    uint32_t size;
    char id[64];                    /* infinity_join takes it */
    char from[32];
    char text[128];                 /* the room's or server's name */
} InfinityInvite;

/* Invites a friend to the room or server this player is in: INFINITY_E_GONE when there is none. */
INFINITY_API int infinity_invite(Infinity *inf, const char *name);

typedef struct InfinityNumber {
    uint32_t size;                  /* in each of them */
    uint32_t value;                 /* 0 to 9999 */
    const char *name;               /* as in the text: "members" for {members} */
} InfinityNumber;

/* What the player does in the game, for their friends to read in the launcher: "In a raid: 2 of 4". key is the text's, in
 * infinity-texts.json of the game's release ("raid" for activity.raid), with at most 4 numbers for it, so friends only
 * ever read words of your own release. key and names: 1 to 24 of a-z, 0-9 and -, no name twice, and none is "player".
 * INFINITY_E_ARGUMENT: it is none of that.
 *
 * It stays until the next call, also when the player leaves the room or the server: say so then. key NULL: nothing to tell.
 * Call it as often as you like: friends hear of it every 5 seconds at most, and nothing while the player is in a hidden
 * room. They read it only when the player's launcher gave this game a sign-in of its own, or the player signed in in the
 * game (infinity_sign_in), and when their own launcher knows the text; else they see that the player plays, as ever. */
INFINITY_API int infinity_activity_detail(Infinity *inf, const char *key, const InfinityNumber *numbers, uint32_t count);
/* Invites all friends to where this player is, and says why: notice.<key> of the same file ("{player} needs a hand").
 * Where the reason cannot be read, by the same rule, it is an invitation like any other. Only for something the player
 * does on purpose, such as a call for help: never by itself. Into a hidden room it lets every friend in.
 *
 * INFINITY_WAIT, and INFINITY_EV_ASKED without a name. INFINITY_E_GONE: the player is in no room and on no server.
 * INFINITY_E_REFUSED: friends were called less than a minute ago. The network lets 6 an hour through. */
INFINITY_API int infinity_call_friends(Infinity *inf, const char *key, const InfinityNumber *numbers, uint32_t count);
/* The invitations that wait. One is gone after 5 minutes, or when the player followed it. One to where the player is
   already is not told: they followed it from outside the game. */
INFINITY_API int infinity_invites(Infinity *inf, InfinityInvite *out, uint32_t cap);
INFINITY_API int infinity_invite_dismiss(Infinity *inf, const char *id);

/* ---- The player's Discord -------------------------------------------------------------------------------------- */

enum {                              /* InfinityDiscord.show: what the list of members says after "Playing" */
    INFINITY_SHOW_NAME = 0,
    INFINITY_SHOW_STATE = 1,
    INFINITY_SHOW_DETAILS = 2
};

typedef struct InfinityDiscord {
    uint32_t size;
    uint32_t show;                  /* INFINITY_SHOW_* */
    const char *name;               /* "Playing <name>": the game's own name, always give it. NULL: the application's */
    const char *image;              /* NULL, the usual way: the game's cover, which Discord fetches from Infinity's site. Else a
                                       square one of your own: https, at most 256 bytes */
    const char *details;            /* the first line: "3rd in Canyon Rush". Each text here may be NULL */
    const char *state;              /* the second line: "Online race" */
    const char *image_text;         /* when somebody points at the picture */
    const char *button[2];          /* at most 32 bytes: "Get the mod". The player does not see their own */
    const char *button_url[2];      /* where it leads: https, at most 512 bytes */
    int64_t start;                  /* Unix seconds: Discord counts up from then. 0: no clock */
    int64_t end;                    /* Unix seconds: it counts down to then */
    uint32_t party_size, party_max; /* "(18 of 24)" after state. 0: nothing */
    const char *application;        /* a Discord application of your own, by its number. NULL, the usual way: Infinity's */
} InfinityDiscord;

/* What the player's own Discord shows of the game, when it runs on this computer; it needs no sign-in and no network. It
 * goes from this program to Discord, not through Infinity, and there anybody who sees the player reads it. So these are
 * the game's own words, unlike those of infinity_activity_detail: never put another player's name in them, nor the
 * code of a room.
 *
 * It stays until the next call, or until the game ends. what NULL: nothing to show. Call it as often as you like: Discord
 * hears of news every 4 seconds at most. Longer texts than 128 bytes are cut. INFINITY_E_ARGUMENT: an address, a time,
 * a button, application or show is not as above, or a text is no UTF-8. INFINITY_OK says nothing of Discord being there.
 * The switch for it is the launcher's, for every game: with INFINITY_DISCORD=0 set, this does nothing, as on a console. */
INFINITY_API int infinity_discord(Infinity *inf, const InfinityDiscord *what);

/* ---- Finding rooms and servers -------------------------------------------------------------------------------- */

enum { INFINITY_LISTING_ROOM = 1, INFINITY_LISTING_SERVER = 2 };

typedef struct InfinityListing {
    uint32_t size;
    uint32_t kind;                  /* INFINITY_LISTING_* */
    uint32_t players;
    uint32_t max_players;
    uint32_t official;              /* a server of the game's own developer */
    uint32_t compatible;            /* the same version of the game */
    char id[64];                    /* infinity_join takes it */
    char name[64];
    char region[20];
    char version[36];
    char address[256];              /* a server's */
    uint8_t data[200];              /* a room's own description, as its host gave it; a server's details, as JSON */
    uint32_t data_size;
} InfinityListing;

/* Asks for the list again; INFINITY_EV_LISTINGS when it is there. Asking often is fine: it is fetched at most every
 * 10 seconds. */
INFINITY_API int infinity_browse(Infinity *inf);
INFINITY_API int infinity_listings(Infinity *inf, InfinityListing *out, uint32_t cap);

/* ---- Rooms: one player hosts, the others join ------------------------------------------------------------------ */

typedef struct InfinityRoomInfo {
    uint32_t size;
    uint32_t max_players;
    uint32_t players;               /* 0: those connected here. Else what the game counts (two on one screen, say) */
    uint32_t hidden;                /* 1: infinity_listings leaves it out; an invitation or the code still opens it */
    const char *name;
    const uint8_t *data;            /* the game's own description (map, mode): at most 200 bytes */
    uint32_t data_size;
} InfinityRoomInfo;

enum { INFINITY_ROOM_NONE = 0, INFINITY_ROOM_OPENING = 1, INFINITY_ROOM_HOSTING = 2, INFINITY_ROOM_JOINING = 3,
       INFINITY_ROOM_JOINED = 4 };

typedef struct InfinityRoom {
    uint32_t size;
    uint32_t state;                 /* INFINITY_ROOM_* */
    uint32_t me;                    /* this player's peer number; the host is always 1 */
    uint32_t peers;                 /* the others in it: infinity_peers */
    char id[64];
    char code[16];                  /* to read out or type: "K7Q2-M9XD" */
    char name[64];
    int32_t error;                  /* why the last one ended */
} InfinityRoom;

typedef struct InfinityPeer {
    uint32_t size;
    uint32_t peer;
    uint32_t relayed;               /* 1: through the relay, a little slower */
    uint32_t ping_ms;
    char name[32];                  /* see below */
    char id[64];
    uint8_t ip[4];                  /* the made-up address that stands for this player: infinity_outbound */
    uint16_t port;
    uint16_t platform;              /* what they play on: 1 a PC, 2 a Switch, 3 a PlayStation 5. 0: not known, as always with
                                       a library from before this. Their own game says it: good for an icon, not for a rule */
} InfinityPeer;

/* Who a peer is, name and id: the network vouches to the host for every player, and to every player for the host. Of
 * the other players in it, a player hears from the host. What they send each other goes through the host too. */

/* Opens a room, or changes the one that is open. At most 64 players. */
INFINITY_API int infinity_host(Infinity *inf, const InfinityRoomInfo *info);
/* A listing's, friend's or invitation's id, or a code the player typed. For a server, INFINITY_EV_PLAY names it. */
INFINITY_API int infinity_join(Infinity *inf, const char *id_or_code);
INFINITY_API int infinity_leave(Infinity *inf);
INFINITY_API int infinity_room(Infinity *inf, InfinityRoom *out);
INFINITY_API int infinity_peers(Infinity *inf, InfinityPeer *out, uint32_t cap);
/* The host only: out, and not back into this room. */
INFINITY_API int infinity_kick(Infinity *inf, uint32_t peer);
/* The host only: the one with this account (InfinityPeer.id) may come back after all; NULL: all of them. */
INFINITY_API int infinity_let_back(Infinity *inf, const char *id);

/* Packets, the simple way: the SDK has a socket of its own. Every packet is encrypted, comes from a proven player, and
 * may be lost or arrive out of order, as with UDP. */
enum { INFINITY_EVERYONE = 0, INFINITY_MAX_PACKET = 8192 };
INFINITY_API int infinity_send(Infinity *inf, uint32_t peer, const void *data, uint32_t length);
/* The next packet's length, and who sent it; 0 when there is none. One longer than cap is dropped, so give it
 * INFINITY_MAX_PACKET. */
INFINITY_API int infinity_receive(Infinity *inf, uint32_t *peer, void *out, uint32_t cap);

/* Packets, for a game with a UDP socket of its own (most existing games). Its players are then the made-up addresses in
 * InfinityPeer (240.x.x.x, which nobody has), and the game can keep its network code. Call infinity_use_socket first,
 * before a room, and again when the next room has a socket on another port. Before you close one, send what
 * infinity_next still gives.
 *   infinity_inbound    for each datagram received: 0 the game's as it is, 1 taken, 2 read out instead, from ip and port
 *   infinity_outbound   for each datagram sent: 1 taken care of, 0 send it yourself
 *   infinity_next       until it returns 0: a datagram for the game's socket to send, to ip and port */
INFINITY_API int infinity_use_socket(Infinity *inf, uint16_t port);
INFINITY_API int infinity_inbound(Infinity *inf, const void *data, uint32_t length, uint8_t ip[4], uint16_t *port,
                                  void *out, uint32_t cap, uint32_t *out_length);
INFINITY_API int infinity_outbound(Infinity *inf, const void *data, uint32_t length, const uint8_t ip[4], uint16_t port);
INFINITY_API int infinity_next(Infinity *inf, void *out, uint32_t cap, uint8_t ip[4], uint16_t *port);

/* ---- Servers -------------------------------------------------------------------------------------------------- */

#define INFINITY_MAX_PASS 1025      /* the longest pass, with the zero at its end: room for one */

/* A pass that proves to this one server who the player is: INFINITY_OK and the pass, or INFINITY_WAIT and
 * INFINITY_EV_PASS later. It lasts minutes and is renewed by itself: ask again before each use. INFINITY_SIGNED_OUT:
 * nobody is signed in, and no event comes. Another error: the network is asked again after a while, and until then every
 * call gives the same error. INFINITY_EV_PASS says why, once for each time that the network was asked. */
INFINITY_API int infinity_server_pass(Infinity *inf, const char *address, char *out, uint32_t cap);
/* The game plays there now, so friends see it and can follow; NULL: it left. */
INFINITY_API int infinity_playing_on(Infinity *inf, const char *address);

/* ---- Leaderboards --------------------------------------------------------------------------------------------- */

/* Every game keeps its own: on its own server, or on a records server that its developer runs and names on the app's page.
 * docs/records.md says what that server answers; launchers and web pages show the boards from the same answers.
 *
 * The boards are set up once, with the game: each has an id ("laps-canyon"), what is better (more or less), what is
 * kept of a player (the best, the sum or the last), for how long (ever, a month, a week, or several of them), and whose
 * word counts:
 *   the server's    a game with its own server: infinity_server_report. The surest
 *   the players'    a room's match: every player's game reports the whole result, and a player's line counts when their
 *                   own game reported too and more than half of the others say the same. So one player with a changed
 *                   game gains nothing, but friends who cheat together can, and who never reports loses nothing: for a
 *                   board that matters, take a server
 *   the player's    playing alone: nobody can check it, and the board says so */

typedef struct InfinityResult {
    uint32_t size;
    uint32_t peer;                  /* INFINITY_ME, or another player in the room */
    int64_t score;
    int64_t also[4];                /* other numbers shown beside it, kept by the same rule (deaths, laps), or 0 */
    uint8_t info[64];               /* the game's own, shown back in InfinityScore (car, map): the first info_size */
    uint32_t info_size;
    uint32_t zero;
} InfinityResult;

enum { INFINITY_ME = 0 };

/* This is how it ended. In a room, every player's game calls it with the same players and scores, those who left before
 * the end among them if they should count: their games call it as well. It may still do so when the room is closed. match: the same text in each of
 * them, and another for each match in this room ("3"); NULL when playing alone. One of the results is this player's.
 * INFINITY_EV_COUNTED says what became of it, at the latest 90 seconds after the first player's game reported. While the
 * records server does not answer it is kept and sent again, for as long as the game runs. INFINITY_E_REFUSED: too
 * much waits already. A game without any leaderboards hears that by the event, as INFINITY_E_REFUSED. */
INFINITY_API int infinity_report(Infinity *inf, const char *board, const char *match, const InfinityResult *results,
                                 uint32_t count);

typedef struct InfinityScore {
    uint32_t size;
    uint32_t place;                 /* 1 is the best; players with the same score share a place */
    int64_t score;
    int64_t also[4];
    int64_t when;                   /* Unix seconds */
    uint32_t me;                    /* 1: this player */
    uint32_t info_size;
    char name[32];                  /* "": their new gamertag isn't known yet */
    uint8_t info[64];
} InfinityScore;

enum { INFINITY_SCORES_ALL = 0, INFINITY_SCORES_FRIENDS = 1, INFINITY_SCORES_AROUND_ME = 2 };

/* Asks for up to 100 rows of a board: INFINITY_EV_SCORES when they are there. first: from this row on (1 is the top).
 * INFINITY_SCORES_FRIENDS: this player and their friends, with their places on the whole board. INFINITY_SCORES_AROUND_ME:
 * this player in the middle, and first is not looked at. A board that is kept for a month or a week too shows that by
 * "kills:month", "kills:last-month", "kills:week" or "kills:last-week". */
INFINITY_API int infinity_scores_ask(Infinity *inf, const char *board, uint32_t which, uint32_t first, uint32_t count);
/* The rows last asked for, and how many there are in all: players on the board, or friends on it (total may be NULL). */
INFINITY_API int infinity_scores(Infinity *inf, InfinityScore *out, uint32_t cap, uint32_t *total);

#ifdef __cplusplus
}
#endif
#endif
