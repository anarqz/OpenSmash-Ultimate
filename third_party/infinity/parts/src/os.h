// SPDX-License-Identifier: MIT
// What the parts need of the operating system: os_win.c, os_posix.c. Paths are UTF-8, with '/' or '\' between folders.
#ifndef INFP_OS_H
#define INFP_OS_H

#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

#ifdef _WIN32
#include <windows.h>
#else
#include <pthread.h>
#include <time.h>
#endif

// ---- atomics on an int32_t: full barriers
static inline int32_t infp_os_load(int32_t *p) { return __atomic_load_n(p, __ATOMIC_SEQ_CST); }
static inline void infp_os_store(int32_t *p, int32_t v) { __atomic_store_n(p, v, __ATOMIC_SEQ_CST); }
// *p = v if *p == was: 1 when it did
static inline int infp_os_take(int32_t *p, int32_t was, int32_t v) {
    return __atomic_compare_exchange_n(p, &was, v, 0, __ATOMIC_SEQ_CST, __ATOMIC_SEQ_CST);
}

// ---- a lock, statically initialisable, not recursive
#ifdef _WIN32
typedef SRWLOCK InfpOsLock;
#define INFP_OS_LOCK_INIT SRWLOCK_INIT
static inline void infp_os_lock(InfpOsLock *l) { AcquireSRWLockExclusive(l); }
static inline void infp_os_unlock(InfpOsLock *l) { ReleaseSRWLockExclusive(l); }
static inline uint64_t infp_os_ms(void) { return GetTickCount64(); }   // monotonic milliseconds
static inline void infp_os_sleep_ms(uint32_t ms) { Sleep(ms); }
#else
typedef pthread_mutex_t InfpOsLock;
#define INFP_OS_LOCK_INIT PTHREAD_MUTEX_INITIALIZER
static inline void infp_os_lock(InfpOsLock *l) { pthread_mutex_lock(l); }
static inline void infp_os_unlock(InfpOsLock *l) { pthread_mutex_unlock(l); }
static inline uint64_t infp_os_ms(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec * 1000u + (uint64_t)t.tv_nsec / 1000000u;
}
static inline void infp_os_sleep_ms(uint32_t ms) {
    struct timespec t = {(time_t)(ms / 1000u), (long)(ms % 1000u) * 1000000L};
    while (nanosleep(&t, &t)) {}
}
#endif

// ---- threads: NULL on failure; join returns once fn returned, and frees t
typedef struct InfpOsThread InfpOsThread;
InfpOsThread *infp_os_thread_new(void (*fn)(void *arg), void *arg);
void infp_os_thread_join(InfpOsThread *t);

// ---- files
int infp_os_exe_path(char *out, size_t cap, const char *name);        // <the program's folder>/name
long infp_os_read_file(const char *path, void *buf, size_t cap);      // bytes read (at most cap); -1: it cannot be opened
int infp_os_mkdirs(const char *dir);                                  // dir and its missing parents: 1 when it is there
// The whole file, replaced in one step: a reader sees the old bytes or the new ones, never a part. Where the system can
// say so, only this user reads it.
int infp_os_write_private(const char *path, const void *data, size_t n);
int infp_os_remove(const char *path);                                 // 1 when the file is gone, also when it never was
FILE *infp_os_fopen(const char *path, const char *mode);

typedef struct {
    char name[256];    // no folder
    uint64_t size;     // bytes (0 for a folder)
    int64_t mtime;     // last write, Unix seconds
    int dir;
} InfpOsDirEntry;
int infp_os_list_dir(const char *dir, InfpOsDirEntry *out, int cap);  // how many (at most cap); -1: it cannot be read
int infp_os_desktop_dir(char *out, size_t cap);                       // the player's Desktop folder, when there is one: 1
int infp_os_show_file(const char *path);                              // opens its folder (Windows: with it selected): 1 asked
int infp_os_user_data_dir(char *out, size_t cap, const char *app);    // %LOCALAPPDATA%\app\, or ~/.local/share/app/

// ---- what is known of this computer
int infp_os_getenv(const char *name, char *buf, size_t cap);          // 1 when set; buf (may be NULL) gets it
int infp_os_user_name(char *out, size_t cap);
int infp_os_os_text(char *out, size_t cap);                           // "Windows 11 10.0.26300", "Linux 6.8.0 x86_64"

// ---- programs
unsigned long infp_os_process_id(void);
#ifdef _WIN32
int infp_os_spawn(const char *exe, const char *args);                 // detached, in exe's folder: 1 when it started
int infp_os_spawn_proc(const char *exe, const char *args, uintptr_t *proc);   // the same, and *proc for the next two
#endif
int infp_os_proc_ended(uintptr_t proc, long *code);                   // 1 ended (its exit code), 0 runs, -1 cannot be told
void infp_os_proc_close(uintptr_t proc);
int infp_os_open_url(const char *url);                                // http(s) alone, in the browser: 1 when the system took it

#endif
