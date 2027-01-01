// SPDX-License-Identifier: MIT
// infinity_page.h: the account page. What it knows by itself is only what the player is doing on it.
#include "../include/infinity_page.h"

#include "os.h"
#include "qrcodegen.h"

#include <string.h>

enum { QR_VERSION_MAX = 12, QR_MAX = QR_VERSION_MAX * 4 + 17, START_MS = 15000 };

static struct {
    int asking;               // whether to sign out
    uint64_t started;         // Sign in was pressed at this time, and the library has not said anything since; 0: no
    char opened[256];         // the address the browser was opened at
    int suggested;            // the field got the free gamertag
    char name[32];
    char qr_of[256];
    uint32_t qr_size;
    uint8_t qr[QR_MAX * QR_MAX];
} g;

static const char *tr(const InfinityPageUi *ui, const char *key, const char *english) __attribute__((format_arg(3)));
static const char *tr(const InfinityPageUi *ui, const char *key, const char *english) {
    const char *t = ui->translate ? ui->translate(ui->user, key, english) : NULL;
    return t && *t ? t : english;
}

static int name_ok(const char *name) {
    size_t n = strlen(name);
    return n >= 3 && n <= 16 && strspn(name, "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-") == n;
}

static void open_page(const InfinityPageUi *ui, const char *url) {
    if (ui->open_url) ui->open_url(ui->user, url);
    else infp_os_open_url(url);
}

// Draws the QR code of url; 0 when the page has none to draw.
static int qr(const InfinityPageUi *ui, const char *url) {
    if (strcmp(g.qr_of, url) != 0) {
        uint8_t code[qrcodegen_BUFFER_LEN_FOR_VERSION(QR_VERSION_MAX)], work[qrcodegen_BUFFER_LEN_FOR_VERSION(QR_VERSION_MAX)];
        snprintf(g.qr_of, sizeof g.qr_of, "%s", url);
        g.qr_size = 0;
        if (qrcodegen_encodeText(url, work, code, qrcodegen_Ecc_MEDIUM, qrcodegen_VERSION_MIN, QR_VERSION_MAX, qrcodegen_Mask_AUTO, true)) {
            const int size = qrcodegen_getSize(code);
            for (int y = 0; y < size; y++)
                for (int x = 0; x < size; x++) g.qr[y * size + x] = qrcodegen_getModule(code, x, y);
            g.qr_size = (uint32_t)size;
        }
    }
    return ui->qr && g.qr_size;
}

static void phone(const InfinityPageUi *ui, const char *url) {
    if (qr(ui, url)) {
        ui->text(ui->user, INFINITY_TONE_DIM, tr(ui, "infinity.scan", "On your phone? Scan this."));
        ui->qr(ui->user, g.qr, g.qr_size);
    } else {
        ui->text(ui->user, INFINITY_TONE_DIM, tr(ui, "infinity.on_phone", "On your phone? Open this address and type the code."));
        ui->text(ui->user, INFINITY_TONE_NORMAL, url);
    }
}

static int cancel(const InfinityPageUi *ui) {
    return ui->button(ui->user, "infinity.cancel", tr(ui, "infinity.cancel", "Cancel"), INFINITY_BUTTON_QUIET, 1) ? INFINITY_PAGE_CANCEL
                                                                                                                   : INFINITY_PAGE_NOTHING;
}

static int signed_out(const InfinityPageUi *ui, const InfinityAccount *a) {
    ui->heading(ui->user, tr(ui, "infinity.welcome", "Welcome to Infinity!"));
    if (g.started && (a->message[0] || infp_os_ms() > g.started + START_MS)) g.started = 0;   // (infinity_sign_in empties the message)
    if (g.started) {
        ui->busy(ui->user, tr(ui, "infinity.getting_code", "Getting a code..."));
        const int what = cancel(ui);
        if (what) g.started = 0;
        return what;
    }
    if (a->message[0]) ui->text(ui->user, INFINITY_TONE_ERROR, a->message);
    if (!ui->button(ui->user, "infinity.sign_in", tr(ui, "infinity.sign_in", "Sign in"), INFINITY_BUTTON_MAIN, 1)) return INFINITY_PAGE_NOTHING;
    g.started = infp_os_ms() | 1;
    return INFINITY_PAGE_SIGN_IN;
}

// (a console: nothing opens there, so the phone is the page and not an aside of it)
static int on_the_phone(const InfinityPageUi *ui, const InfinityAccount *a) {
    ui->heading(ui->user, tr(ui, "infinity.phone_title", "Sign in with your phone"));
    if (!a->url[0]) {
        ui->busy(ui->user, tr(ui, "infinity.getting_code", "Getting a code..."));
        return cancel(ui);
    }
    g.started = 0;
    if (qr(ui, a->url)) {
        ui->text(ui->user, INFINITY_TONE_NORMAL, tr(ui, "infinity.phone_scan", "1. Point your phone's camera at this QR code."));
        ui->qr(ui->user, g.qr, g.qr_size);
    } else {
        ui->text(ui->user, INFINITY_TONE_NORMAL, tr(ui, "infinity.phone_open", "1. Open this address on your phone:"));
        ui->text(ui->user, INFINITY_TONE_NORMAL, a->url);
    }
    ui->text(ui->user, INFINITY_TONE_NORMAL, tr(ui, "infinity.phone_finish", "2. Finish signing in there. Your phone shows this code too:"));
    ui->heading(ui->user, a->code);
    if (a->message[0]) ui->text(ui->user, INFINITY_TONE_WARN, a->message);
    ui->busy(ui->user, tr(ui, "infinity.phone_waiting", "Waiting for your phone. This page goes on by itself."));
    return cancel(ui);
}

static int in_the_browser(const InfinityPageUi *ui, const InfinityAccount *a) {
    if (ui->phone) return on_the_phone(ui, a);
    ui->heading(ui->user, tr(ui, "infinity.welcome", "Welcome to Infinity!"));
    if (!a->url[0]) {
        ui->busy(ui->user, tr(ui, "infinity.getting_code", "Getting a code..."));
        return cancel(ui);
    }
    // by itself only for a sign-in that was asked for on this page, and once
    if (g.started && strcmp(g.opened, a->url) != 0) open_page(ui, a->url), snprintf(g.opened, sizeof g.opened, "%s", a->url);
    g.started = 0;
    ui->text(ui->user, INFINITY_TONE_NORMAL, tr(ui, "infinity.finish_browser", "Finish signing in in your browser."));
    ui->heading(ui->user, a->code);
    if (a->message[0]) ui->text(ui->user, INFINITY_TONE_WARN, a->message);
    if (ui->button(ui->user, "infinity.open", strcmp(g.opened, a->url) ? tr(ui, "infinity.open_browser", "Open in the browser")
                                                                       : tr(ui, "infinity.reopen", "Open the browser again"),
                   INFINITY_BUTTON_NORMAL, 1)) {
        open_page(ui, a->url);
        snprintf(g.opened, sizeof g.opened, "%s", a->url);
    }
    phone(ui, a->url);
    return cancel(ui);
}

static int choose(const InfinityPageUi *ui, const InfinityAccount *a, char name[32]) {
    if (!g.suggested) snprintf(g.name, sizeof g.name, "%s", a->name), g.suggested = 1;
    ui->heading(ui->user, tr(ui, "infinity.choose_gamertag", "Choose a gamertag"));
    if (a->message[0]) ui->text(ui->user, INFINITY_TONE_ERROR, a->message);
    ui->field(ui->user, "infinity.name", tr(ui, "infinity.gamertag", "Gamertag"), tr(ui, "infinity.name_rule", "3 to 16 letters, digits, _ or -."),
              g.name, sizeof g.name);
    g.name[sizeof g.name - 1] = 0;
    const int ok = name_ok(g.name);
    if (ui->button(ui->user, "infinity.continue", tr(ui, "infinity.continue", "Continue"), INFINITY_BUTTON_MAIN, (uint32_t)ok) && ok) {
        snprintf(name, 32, "%s", g.name);
        return INFINITY_PAGE_NAME;
    }
    return cancel(ui);
}

static int signed_in(const InfinityPageUi *ui, const InfinityAccount *a) {
    char question[160];
    const int held = a->state == INFINITY_ACCOUNT_HELD;
    // (a held account's message says why; and one that plays may have something to be told too)
    const char *state = a->message[0] ? a->message : a->online ? "" : tr(ui, "infinity.offline", "The server doesn't answer. Check your connection.");
    const uint32_t tone = held ? INFINITY_TONE_ERROR : a->online ? INFINITY_TONE_OK : INFINITY_TONE_WARN;
    if (ui->player) ui->player(ui->user, a->name, a->avatar_url, tone, state);
    else {
        ui->heading(ui->user, a->name);
        if (state[0]) ui->text(ui->user, tone, state);
    }
    if (!held && ui->play && ui->button(ui->user, "infinity.play", tr(ui, "infinity.play", "Play"), INFINITY_BUTTON_MAIN, 1)) ui->play(ui->user);
    if (!held && ui->more) ui->more(ui->user);
    if (ui->button(ui->user, "infinity.sign_out", tr(ui, "infinity.sign_out", "Sign out"), INFINITY_BUTTON_QUIET, 1)) g.asking = 1;
    if (!g.asking) return INFINITY_PAGE_NOTHING;
    snprintf(question, sizeof question, tr(ui, "infinity.sign_out_of", "Sign out of %s?"), a->name);
    const int answer = ui->ask(ui->user, "infinity.ask", question, tr(ui, "infinity.sign_out", "Sign out"), INFINITY_BUTTON_NORMAL);
    if (answer) g.asking = 0;
    return answer > 0 ? INFINITY_PAGE_SIGN_OUT : INFINITY_PAGE_NOTHING;
}

int infinity_page_draw(const InfinityPageUi *given, const InfinityAccount *account, char name[32]) {
    if (!given || !account || !name) return INFINITY_PAGE_NOTHING;
    name[0] = 0;
    InfinityPageUi full = {0};
    InfinityAccount known = {0};
    memcpy(&full, given, given->size < sizeof full ? given->size : sizeof full);
    memcpy(&known, account, account->size < sizeof known ? account->size : sizeof known);
    const InfinityPageUi *ui = &full;
    const InfinityAccount *a = &known;
    if (!ui->heading || !ui->text || !ui->busy || !ui->button || !ui->field || !ui->ask) return INFINITY_PAGE_NOTHING;
    if (ui->opened) g.asking = 0;
    if (a->state != INFINITY_CHOOSE_NAME) g.suggested = 0;
    if (a->state != INFINITY_SIGNED_IN && a->state != INFINITY_ACCOUNT_HELD) g.asking = 0;
    else g.started = 0;
    switch (a->state) {
    case INFINITY_SIGNED_OUT: return signed_out(ui, a);
    case INFINITY_SIGN_IN_OPEN: return in_the_browser(ui, a);
    case INFINITY_CHOOSE_NAME: return choose(ui, a, name);
    default: return signed_in(ui, a);
    }
}
