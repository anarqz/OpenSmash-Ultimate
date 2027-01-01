/* No network. The Infinity ticket request: what goes out (method, headers, body) and which origins are refused. */
#include "online_http.h"
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

static int method = -1, redirect = -1, status = 200, reads;
static uint64_t content;
static size_t sent = 99;
static char url[512], headers[2048];

int sceNetInit(void) { return 0; }
int sceNetPoolCreate(const char *s, int n, int flags) { return 1; }
int sceNetPoolDestroy(int id) { return 0; }
int sceSslInit(size_t n) { return 2; }
int sceSslTerm(int id) { return 0; }
int sceHttpInit(int pool, int ssl, size_t n) { return 3; }
int sceHttpCreateTemplate(int id, const char *ua, int ver, int flags) { return 4; }
int sceHttpDeleteTemplate(int id) { return 0; }
int sceHttpCreateConnectionWithURL(int id, const char *u, int flags) { return 5; }
int sceHttpDeleteConnection(int id) { return 0; }
int sceHttpCreateRequestWithURL(int id, int m, const char *u, uint64_t n) {
    method = m; content = n;
    snprintf(url, sizeof url, "%s", u);
    return 6;
}
int sceHttpDeleteRequest(int id) { return 0; }
int sceHttpSetRecvBlockSize(int id, unsigned size) { return 0; }
int sceHttpSetResponseHeaderMaxSize(int id, unsigned limit) { return 0; }
int sceHttpSendRequest(int id, const void *p, size_t n) { sent = n; return 0; }
int sceHttpAddRequestHeader(int id, const char *name, const char *value, int flags) {
    size_t at = strlen(headers);
    snprintf(headers + at, sizeof headers - at, "%s: %s\n", name, value);
    return 0;
}
int sceHttpGetStatusCode(int id, int *out) { *out = status; return 0; }
int sceHttpGetAllResponseHeaders(int id, char **out, size_t *n) { *out = ""; *n = 0; return 0; }
int sceHttpSetAutoRedirect(int id, int value) { redirect = value; return 0; }
int sceHttpSetConnectTimeOut(int id, unsigned us) { return 0; }
int sceHttpSetRecvTimeOut(int id, unsigned us) { return 0; }
int sceHttpSetResolveTimeOut(int id, unsigned us) { return 0; }
int sceHttpsEnableOption(int id, unsigned flags) { assert(flags & 0x01); return 0; }
int sceHttpReadData(int id, void *buf, size_t len) {
    static const char answer[] = "{\"ticket\":\"acct|Ann|2000000000|1|3.sig\"}";
    if (reads++) return 0;
    memcpy(buf, answer, sizeof answer - 1);
    return (int)(sizeof answer - 1);
}

static char body[256];
static size_t got;
static int store(void *ctx, const void *bytes, size_t size) {
    if (got + size >= sizeof body) return 0;
    memcpy(body + got, bytes, size);
    got += size;
    return 1;
}

int main(void) {
    SmashHttpResult r;
    assert(smash_ticket_post("https://smash.example.net", "pass-value", 16384, store, NULL, &r));
    assert(r.status == 200 && !strcmp(url, "https://smash.example.net/signin/v1/ticket"));
    assert(method == 1 && content == 0 && sent == 0 && redirect == 0);
    assert(strstr(headers, "Authorization: Bearer pass-value\n") && strstr(headers, "Accept: application/json\n"));
    assert(!strstr(headers, "apikey") && !strstr(headers, "Content-Type"));
    assert(strstr(body, "\"ticket\""));
    /* The account service's POST keeps its headers. */
    headers[0] = 0; reads = 1;
    assert(smash_account_post("/rest/v1/rpc/lobby_ticket", "key", "token", "{}", 64, store, NULL, &r));
    assert(strstr(headers, "Content-Type: application/json\n") && strstr(headers, "apikey: key\n"));
    assert(strstr(headers, "Authorization: Bearer token\n") && !strstr(headers, "Accept"));
    /* A refusal is an answer: the caller reads the status. */
    headers[0] = 0; reads = 1; status = 401;
    assert(smash_ticket_post("https://smash.example.net:8443", "pass", 16384, store, NULL, &r) && r.status == 401);
    const char *bad[] = {"http://smash.example.net", "https://", "https://smash.example.net/", "https://a@b.net",
                         "https://smash.example.net/x", "https://smash.example.net:0", "https://smash.example.net:70000",
                         "https://smash.example.net?x=1", "https://.example.net", "ftp://smash.example.net", NULL};
    for (int i = 0; bad[i]; ++i) {
        method = -1;
        assert(!smash_ticket_origin(bad[i]));
        assert(!smash_ticket_post(bad[i], "pass", 16384, store, NULL, &r) && method == -1);
        assert(!strcmp(r.step, "ticket endpoint"));
    }
    assert(!smash_ticket_post("https://smash.example.net", "", 16384, store, NULL, &r) && method == -1);
    assert(!smash_ticket_post("https://smash.example.net", "a\r\nX-Injected: 1", 16384, store, NULL, &r));
    assert(!strstr(headers, "X-Injected"));
    assert(smash_ticket_origin("https://smash.example.net") && smash_ticket_origin("https://10.0.0.2:39422"));
    char secret[] = "secret";
    smash_wipe(secret, sizeof secret);
    for (size_t i = 0; i < sizeof secret; ++i) assert(!secret[i]);
    puts("ticket ok");
    return 0;
}
