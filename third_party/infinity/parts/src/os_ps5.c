// SPDX-License-Identifier: MIT
// os.h on the PS5, as far as the account page needs it. The updater and the bug report are a computer's: a title is
// replaced as a whole, and has no Desktop.
#include "os.h"

#include <string.h>

int sceSystemServiceLaunchWebBrowser(const char *uri, void *param);

int infp_os_open_url(const char *url) {
    if (!url || (strncmp(url, "https://", 8) != 0 && strncmp(url, "http://", 7) != 0)) return 0;
    return sceSystemServiceLaunchWebBrowser(url, NULL) == 0;
}
