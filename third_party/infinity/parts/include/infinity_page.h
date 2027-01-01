/* SPDX-License-Identifier: MIT
 *
 * infinity_page.h: a ready-made account page over infinity.h: signing in with the code and a QR code, a gamertag for a new
 * player, who is signed in, and signing out. Optional. It says what is on the page; you draw it, in your game's own look
 * and with its own input, with a few functions of a few lines each. A friends page or a server list is yours: infinity.h
 * has what they need.
 *
 *     #include "infinity.h"            (or infinity_load.h)
 *     #include "infinity_page.h"
 *
 *     each frame that the page is on the screen:   infinity_page(inf, &ui);
 *
 * For a game that is built anew each frame, or whenever something changed: then call it after INFINITY_EV_ACCOUNT, and after
 * each input. All of it on one thread. Its texts are in English; parts/texts has them in 24 more languages, a JSON file of
 * key and text each, which your mod ships and reads as it does its own: translate hands them over. */
#ifndef INFINITY_PAGE_H
#define INFINITY_PAGE_H

#include "infinity.h"

#ifdef __cplusplus
extern "C" {
#endif

enum { INFINITY_TONE_NORMAL = 0, INFINITY_TONE_DIM = 1, INFINITY_TONE_OK = 2, INFINITY_TONE_WARN = 3, INFINITY_TONE_ERROR = 4 };
enum { INFINITY_BUTTON_NORMAL = 0, INFINITY_BUTTON_MAIN = 1, INFINITY_BUTTON_DANGER = 2, INFINITY_BUTTON_QUIET = 3 /* a way aside: small, or like
       a link */ };

/* An id names an element for the player's input: the same in every build. Every text is UTF-8, and good until you return. */
typedef struct InfinityPageUi {
    uint32_t size;
    uint32_t opened;                    /* 1 in the first build after the page came on the screen */
    void *user;                         /* comes back in every call */

    /* All of these are needed. */
    void (*heading)(void *user, const char *text);
    void (*text)(void *user, uint32_t tone, const char *text);                  /* a paragraph */
    void (*busy)(void *user, const char *text);                                 /* a spinner, with the text */
    int (*button)(void *user, const char *id, const char *label, uint32_t style, uint32_t enabled); /* 1 when pressed */
    /* A text field for a gamertag (A-Z a-z 0-9 _ -): text holds it, and takes the player's. */
    void (*field)(void *user, const char *id, const char *label, const char *hint, char *text, uint32_t cap);
    /* A question over the page, in every build while it stands: 0 no answer yet, 1 yes, -1 no. */
    int (*ask)(void *user, const char *id, const char *question, const char *yes, uint32_t style);

    /* These may be NULL. */
    /* The top of the page: the player's picture, name, and whether they are online. Without it, a heading and a text. */
    void (*player)(void *user, const char *name, const char *avatar_url, uint32_t tone, const char *state);
    /* A QR code, size x size squares row by row, 1 is dark: draw it dark on white, with 4 white squares around it. Without
     * it the page shows the address. */
    void (*qr)(void *user, const uint8_t *squares, uint32_t size);
    int (*open_url)(void *user, const char *url);                               /* NULL: the page opens the player's browser */
    void (*play)(void *user);                                                   /* a Play button for who is signed in */
    void (*more)(void *user);                                                   /* your own lines, under a signed-in player */
    const char *(*translate)(void *user, const char *key, const char *english); /* the text of key in parts/texts, or english */
    /* 1: the player signs in on a phone (a console, whose own browser nobody wants to type in). The page never opens a browser
     * and has no button for one: it shows the QR code first, what to do in two steps, and that it waits. Draw the QR code large
     * then, for someone who sits away from the screen. */
    uint32_t phone;
} InfinityPageUi;

/* What the page wants done: infinity_page does it. */
enum { INFINITY_PAGE_NOTHING = 0, INFINITY_PAGE_SIGN_IN = 1, INFINITY_PAGE_NAME = 2, INFINITY_PAGE_CANCEL = 3, INFINITY_PAGE_SIGN_OUT = 4 };
/* Draws the page of this account and says what was pressed; name is then the gamertag for INFINITY_PAGE_NAME. For
 * INFINITY_PAGE_SIGN_IN call infinity_sign_in before you draw again: it empties the message that the last one left. */
int infinity_page_draw(const InfinityPageUi *ui, const InfinityAccount *account, char name[32]);

static inline void infinity_page(Infinity *inf, const InfinityPageUi *ui) {
    InfinityAccount account;
    char name[32];
    account.size = sizeof account;
    if (infinity_account(inf, &account) != INFINITY_OK) return;
    switch (infinity_page_draw(ui, &account, name)) {
    case INFINITY_PAGE_SIGN_IN: infinity_sign_in(inf); break;
    case INFINITY_PAGE_NAME: infinity_sign_in_name(inf, name); break;
    case INFINITY_PAGE_CANCEL: infinity_sign_in_cancel(inf); break;
    case INFINITY_PAGE_SIGN_OUT: infinity_sign_out(inf); break;
    default: break;
    }
}

#ifdef __cplusplus
}
#endif
#endif
