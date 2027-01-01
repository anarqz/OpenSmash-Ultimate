/* _infinity_io: the Infinity SDK (infinity.h, libinfinity.a) for services.py, as services_io.c is for OpenSmash's
 * account. Only a build made with build_launcher.py --infinity-lib has it; without it services.py offers no Infinity.
 *
 * Thin on purpose: infinity_online.py and services.py hold the logic (and its tests). No call here waits on the
 * network except ticket(), which runs with the GIL released. Secrets: the player's pass never reaches Python (ticket()
 * uses it and wipes it), and accounts.dat, which the SDK keeps in data_folder, is never read or logged here. */
#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include "infinity.h"
#include "infinity_page.h"
#include "online_http.h"
#ifdef OPENSMASH_GAME_PLAYER
#include "../../../runtime/ps5/services.h"
#endif
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

void opensmash_log(const char *, ...);

/* SmashMP's App ID on Infinity. It is no secret (infinity.h); the app's secret is the server's alone. */
#define SSU_INFINITY_APP "app_opensmashmp_e2e52db49b79551d69df8161"

static Infinity *inf;

static void library_log(void *user, const char *line) {
    (void)user;
    opensmash_log("Infinity: %s", line); /* (infinity.h: a log line never holds a secret) */
}

static PyObject *refused(const char *what, int rc) {
    return PyErr_Format(PyExc_OSError, "Infinity %s failed (%d)", what, rc);
}

static PyObject *io_open(PyObject *self, PyObject *args) {
    const char *folder, *version;
    if (!PyArg_ParseTuple(args, "ss", &folder, &version)) return NULL;
    if (inf) Py_RETURN_NONE; /* once a process: the library keeps running for the renewals */
    InfinityConfig config = {.size = sizeof config, .app_key = SSU_INFINITY_APP, .version = version,
                             .data_folder = folder, .log = library_log};
    Infinity *opened = NULL;
    int rc;
    Py_BEGIN_ALLOW_THREADS
    rc = infinity_open(&config, &opened);
    Py_END_ALLOW_THREADS
    if (rc != INFINITY_OK || !opened) return refused("start", rc);
    inf = opened;
    Py_RETURN_NONE;
}

#define NEED_OPEN() do { if (!inf) return PyErr_Format(PyExc_RuntimeError, "Infinity is not started"); } while (0)

/* (state, gamertag, sign-in address, short code, message, online) */
static PyObject *io_account(PyObject *self, PyObject *unused) {
    NEED_OPEN();
    InfinityAccount a = {.size = sizeof a};
    int rc = infinity_account(inf, &a);
    if (rc != INFINITY_OK) return refused("account", rc);
    a.name[sizeof a.name - 1] = a.url[sizeof a.url - 1] = a.code[sizeof a.code - 1] = a.message[sizeof a.message - 1] = 0;
    return Py_BuildValue("(issssO)", (int)a.state, a.name, a.url, a.code, a.message, a.online ? Py_True : Py_False);
}

static PyObject *io_sign_in(PyObject *self, PyObject *unused) { NEED_OPEN(); return PyLong_FromLong(infinity_sign_in(inf)); }
static PyObject *io_cancel(PyObject *self, PyObject *unused) { NEED_OPEN(); return PyLong_FromLong(infinity_sign_in_cancel(inf)); }
static PyObject *io_sign_out(PyObject *self, PyObject *unused) { NEED_OPEN(); return PyLong_FromLong(infinity_sign_out(inf)); }
static PyObject *io_browse(PyObject *self, PyObject *unused) { NEED_OPEN(); return PyLong_FromLong(infinity_browse(inf)); }

static PyObject *io_sign_in_name(PyObject *self, PyObject *args) {
    const char *name;
    if (!PyArg_ParseTuple(args, "s", &name)) return NULL;
    NEED_OPEN();
    return PyLong_FromLong(infinity_sign_in_name(inf, name));
}

/* The events since the last call: [(kind, error, text)]. No event holds a secret (a pass is never in one). */
static PyObject *io_poll(PyObject *self, PyObject *unused) {
    NEED_OPEN();
    PyObject *list = PyList_New(0);
    InfinityEvent e = {.size = sizeof e};
    for (int i = 0; list && i < 256 && infinity_poll(inf, &e); ++i) {
        e.text[sizeof e.text - 1] = 0;
        PyObject *item = Py_BuildValue("(iis)", (int)e.kind, (int)e.error, e.text);
        if (!item || PyList_Append(list, item)) Py_CLEAR(list);
        Py_XDECREF(item);
        e = (InfinityEvent){.size = sizeof e};
    }
    return list;
}

/* The servers of Infinity's list: [(address, details, official)]; details: the server's JSON bytes (with "lobbyPort"),
 * at most 200 of them, so possibly cut short. */
static PyObject *io_servers(PyObject *self, PyObject *unused) {
    NEED_OPEN();
    /* (rooms and servers come together: a list longer than the first ask is asked for again, whole) */
    int cap = 64, n = 0;
    InfinityListing *all = NULL;
    for (int tries = 0; tries < 2; ++tries) {
        free(all);
        all = calloc((size_t)cap, sizeof *all);
        if (!all) return PyErr_NoMemory();
        for (int i = 0; i < cap; ++i) all[i].size = sizeof *all;
        n = infinity_listings(inf, all, (uint32_t)cap);
        if (n <= cap || n > 4096) break;
        cap = n;
    }
    PyObject *list = n < 0 ? refused("list", n) : PyList_New(0);
    for (int i = 0; list && i < n && i < cap; ++i) {
        InfinityListing *l = &all[i];
        if (l->kind != INFINITY_LISTING_SERVER) continue;
        l->address[sizeof l->address - 1] = 0;
        PyObject *address = PyUnicode_DecodeUTF8(l->address, (Py_ssize_t)strlen(l->address), NULL);
        if (!address) {   /* (someone's listing that is not text: not one of ours, and no reason to lose the rest) */
            PyErr_Clear();
            continue;
        }
        uint32_t size = l->data_size < sizeof l->data ? l->data_size : sizeof l->data;
        PyObject *item = Py_BuildValue("(Ny#O)", address, (const char *)l->data, (Py_ssize_t)size,
                                       l->official ? Py_True : Py_False);
        if (!item || PyList_Append(list, item)) Py_CLEAR(list);
        Py_XDECREF(item);
    }
    free(all);
    return list;
}

typedef struct { char *bytes; size_t size, capacity; } Answer;
static int keep(void *ctx, const void *bytes, size_t size) {
    Answer *a = ctx;
    if (a->size + size > a->capacity) {
        size_t cap = 2 * (a->size + size);
        char *p = realloc(a->bytes, cap);
        if (!p) return 0;
        a->bytes = p;
        a->capacity = cap;
    }
    memcpy(a->bytes + a->size, bytes, size);
    a->size += size;
    return 1;
}

/* ticket(address, origin) -> (rc, status, body). The player's pass for the server at address (as Infinity's list names
 * it), posted to origin/signin/v1/ticket. rc INFINITY_WAIT: the pass is on its way, ask again after a moment; another
 * rc < 0: no pass (INFINITY_E_SIGNED_OUT: nobody signed in). rc 0: status and body are SmashMP's answer. */
static PyObject *io_ticket(PyObject *self, PyObject *args) {
    const char *address, *origin;
    if (!PyArg_ParseTuple(args, "ss", &address, &origin)) return NULL;
    NEED_OPEN();
    if (!smash_ticket_origin(origin)) return PyErr_Format(PyExc_ValueError, "Not a server address Infinity lists");
    char *pass = malloc(INFINITY_MAX_PASS);
    if (!pass) return PyErr_NoMemory();
    Answer body = {0};
    SmashHttpResult r = {0};
    int rc, ok = 0;
    Py_BEGIN_ALLOW_THREADS
    rc = infinity_server_pass(inf, address, pass, INFINITY_MAX_PASS);
    if (rc == INFINITY_OK) {
        pass[INFINITY_MAX_PASS - 1] = 0;
        ok = smash_ticket_post(origin, pass, 16 << 10, keep, &body, &r);
    }
    smash_wipe(pass, INFINITY_MAX_PASS);
    Py_END_ALLOW_THREADS
    free(pass);
    PyObject *value;
    if (rc != INFINITY_OK) value = Py_BuildValue("(iiy)", rc, 0, "");
    else if (!ok) value = PyErr_Format(PyExc_OSError, "Infinity ticket: %s failed (0x%x)", r.step, (unsigned)r.error);
    else value = Py_BuildValue("(iiy#)", 0, r.status, body.bytes ? body.bytes : "", (Py_ssize_t)body.size);
    if (body.bytes) smash_wipe(body.bytes, body.size);
    free(body.bytes);
    return value;
}

/* ---- The account page: the SDK's own (parts/src/page.c, infinity_page.h), as MKWRecompMP's PS5 port shows it ------
 * page(pressed, field, answer, opened) -> (action, parts, squares): one build of the page. pressed: the id of the button
 * the player chose on the last one ("" none), field: the gamertag they typed (None: keep the page's own), answer: their
 * answer to its question (1 yes, -1 no, 0 none), opened: 1 the first time. parts: what it says, in order:
 *   ("heading", text), ("text", tone, text), ("busy", text), ("button", id, label, style, enabled),
 *   ("field", id, label, hint, text), ("ask", id, question, yes, style), ("qr", size)
 * squares: the QR code's size x size squares (1 dark), b"" for none. What the page asks for is done here (sign in, a
 * gamertag, cancel), except a sign-out, which is only returned as the action: services.py does it, with the renewal's
 * lock. The page's texts are its English ones (no translate), as the rest of SSU's PS5 menus. Phone: a console. */
typedef struct {
    PyObject *parts;
    const char *pressed, *field;
    int answer, failed;
    const uint8_t *squares;
    uint32_t size;
} PageBuild;

static PyObject *page_text(const char *s) {   /* (UTF-8, as infinity.h's texts; a broken one is not lost) */
    return PyUnicode_DecodeUTF8(s ? s : "", (Py_ssize_t)strlen(s ? s : ""), "replace");
}
static void page_add(PageBuild *b, PyObject *item) {
    if (!item || PyList_Append(b->parts, item)) b->failed = 1;
    Py_XDECREF(item);
}
static void p_heading(void *user, const char *text) { page_add(user, Py_BuildValue("(sN)", "heading", page_text(text))); }
static void p_text(void *user, uint32_t tone, const char *text) {
    page_add(user, Py_BuildValue("(sIN)", "text", (unsigned)tone, page_text(text)));
}
static void p_busy(void *user, const char *text) { page_add(user, Py_BuildValue("(sN)", "busy", page_text(text))); }
static int p_button(void *user, const char *id, const char *label, uint32_t style, uint32_t enabled) {
    PageBuild *b = user;
    page_add(b, Py_BuildValue("(sNNII)", "button", page_text(id), page_text(label), (unsigned)style, (unsigned)enabled));
    return enabled && *b->pressed && !strcmp(b->pressed, id);
}
static void p_field(void *user, const char *id, const char *label, const char *hint, char *text, uint32_t cap) {
    PageBuild *b = user;
    if (b->field && cap) snprintf(text, cap, "%s", b->field);
    page_add(b, Py_BuildValue("(sNNNN)", "field", page_text(id), page_text(label), page_text(hint), page_text(text)));
}
static int p_ask(void *user, const char *id, const char *question, const char *yes, uint32_t style) {
    PageBuild *b = user;
    page_add(b, Py_BuildValue("(sNNNI)", "ask", page_text(id), page_text(question), page_text(yes), (unsigned)style));
    return b->answer;
}
static void p_qr(void *user, const uint8_t *squares, uint32_t size) {
    PageBuild *b = user;
    b->squares = squares;
    b->size = size;
    page_add(b, Py_BuildValue("(sI)", "qr", (unsigned)size));
}
static int p_open_url(void *user, const char *url) { (void)user; (void)url; return 0; }   /* (phone: never asked) */

static PyObject *io_page(PyObject *self, PyObject *args) {
    const char *pressed, *field;
    int answer, opened;
    if (!PyArg_ParseTuple(args, "szip", &pressed, &field, &answer, &opened)) return NULL;
    NEED_OPEN();
    InfinityAccount a = {.size = sizeof a};
    int rc = infinity_account(inf, &a);
    if (rc != INFINITY_OK) return refused("account", rc);
    PageBuild b = {.parts = PyList_New(0), .pressed = pressed, .field = field, .answer = answer};
    if (!b.parts) return NULL;
    InfinityPageUi ui = {.size = sizeof ui, .opened = (uint32_t)opened, .user = &b, .heading = p_heading, .text = p_text,
                         .busy = p_busy, .button = p_button, .field = p_field, .ask = p_ask, .qr = p_qr,
                         .open_url = p_open_url, .phone = 1};
    char name[32];
    int action = infinity_page_draw(&ui, &a, name);
    if (action == INFINITY_PAGE_SIGN_IN) infinity_sign_in(inf);   /* (before the next build: it empties the message) */
    else if (action == INFINITY_PAGE_NAME) infinity_sign_in_name(inf, name);
    else if (action == INFINITY_PAGE_CANCEL) infinity_sign_in_cancel(inf);
    if (b.failed) {
        Py_DECREF(b.parts);
        return NULL;
    }
    uint32_t size = b.squares && b.size <= 177 ? b.size : 0;
    return Py_BuildValue("(iNy#)", action, b.parts, (const char *)(size ? b.squares : (const uint8_t *)""),
                         (Py_ssize_t)size * (Py_ssize_t)size);
}

#ifdef OPENSMASH_GAME_PLAYER
/* show(heading, text, code, after, rows, squares, size): the page over the game (ps5_service_page). */
static PyObject *io_show(PyObject *self, PyObject *args) {
    const char *heading, *hint, *code, *after, *squares;
    PyObject *list;
    Py_ssize_t length;
    int size;
    if (!PyArg_ParseTuple(args, "ssssO!y#i", &heading, &hint, &code, &after, &PyList_Type, &list, &squares, &length, &size))
        return NULL;
    if (size < 0 || size > PS5_QR_MAX || (Py_ssize_t)size * size != length) size = 0;
    const char *rows[PS5_SERVICE_ROWS];
    Py_ssize_t count = PyList_GET_SIZE(list);
    if (count > PS5_SERVICE_ROWS) count = PS5_SERVICE_ROWS;
    for (Py_ssize_t i = 0; i < count; ++i)
        if (!(rows[i] = PyUnicode_AsUTF8(PyList_GET_ITEM(list, i)))) return NULL;
    ps5_service_page(heading, hint, code, after, rows, (int)count, (const unsigned char *)squares, size);
    Py_RETURN_NONE;
}

/* answer() -> (button, row): what was pressed on the page (PS5_ACCEPT, PS5_BACK, ...), once; (0, row) while nothing. */
static PyObject *io_answer(PyObject *self, PyObject *unused) {
    int index = 0, button = ps5_service_answer(&index);
    return Py_BuildValue("(ii)", button, index);
}
#endif

static PyMethodDef functions[] = {
    {"open", io_open, METH_VARARGS, NULL}, {"account", io_account, METH_NOARGS, NULL},
    {"sign_in", io_sign_in, METH_NOARGS, NULL}, {"sign_in_name", io_sign_in_name, METH_VARARGS, NULL},
    {"cancel", io_cancel, METH_NOARGS, NULL}, {"sign_out", io_sign_out, METH_NOARGS, NULL},
    {"browse", io_browse, METH_NOARGS, NULL}, {"servers", io_servers, METH_NOARGS, NULL},
    {"poll", io_poll, METH_NOARGS, NULL}, {"ticket", io_ticket, METH_VARARGS, NULL},
    {"page", io_page, METH_VARARGS, NULL},
#ifdef OPENSMASH_GAME_PLAYER
    {"show", io_show, METH_VARARGS, NULL}, {"answer", io_answer, METH_NOARGS, NULL},
#endif
    {NULL, NULL, 0, NULL}
};
static PyModuleDef module = {PyModuleDef_HEAD_INIT, "_infinity_io", NULL, -1, functions};
PyObject *PyInit__infinity_io(void) { return PyModule_Create(&module); }
