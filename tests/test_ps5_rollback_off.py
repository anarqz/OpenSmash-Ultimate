"""The PS5 has no rollback (hle_rb_core.c's stand-ins). It says so as a PC with rollback off does (hle_rb_watch.c off_thread,
once its player has signed in), a PC's rollback then leaves the match to the game's own netcode at once instead of waiting
ONLINE_WAIT_MS (online_setup_try), and its clock is fixed in those matches as the PC's is (rb_net_fixed_clock: Smashville)."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(ROOT / 'tools'))
import cc  # noqa: E402

CORE = (ROOT / 'runtime/hle_rb_core.c').read_text(encoding='utf-8')
WATCH = (ROOT / 'runtime/hle_rb_watch.c').read_text(encoding='utf-8')


def block(source, start_token, end_token):
    start = source.index(start_token)
    return source[start:source.index(end_token, start)]


STAND_INS = block(CORE, '#if !defined(_WIN32) && !defined(__linux__)', '\n#else')

# off_thread: not configured three times (the PS5 before its sign-in), then configured; the first note ends the run
OFF_STUBS = r'''
typedef unsigned long DWORD; typedef void *LPVOID; typedef unsigned u32;
#define WINAPI
#define RBW_OFF 4
void exit(int);
static int asked, slept;
static int net_configured(void) { return ++asked > 3; }
static void Sleep(int ms) { slept += ms; }
static void rb_off_note(void) { exit(asked == 5 && slept == 3000 ? 0 : 50); }
static int net_recent_peers(u32 *out, int max, int within_ms) { (void)out; (void)max; (void)within_ms; return 0; }
static void name_send(u32 ip, int kind) { (void)ip; (void)kind; }
'''
OFF_MAIN = r'''
int main(void) { off_thread(0); return asked == 1 && !slept ? 7 : 60; }   /* (7: given up at once, as before) */
'''

CLOCK_STUBS = r'''
typedef unsigned char u8; typedef unsigned u32; typedef unsigned long long u64;
char *getenv(const char *); int strcmp(const char *, const char *);
static u8 mode; static int peers; static u32 within;
static u8 ld8(u64 a) { return a == 0x71052c51b0ull ? mode : 0xff; }
static int net_recent_peers(u32 *out, int max, u32 within_ms) { within = within_ms; if (peers && max > 0) out[0] = 1; return peers; }
'''
CLOCK_MAIN = r'''
int main(int argc, char **argv) {
    static const struct { u8 mode; int peers, fixed; } T[] = {
        {14, 1, 1}, {20, 2, 1},   /* an Online match, an arena's, with other players */
        {14, 0, 0}, {20, 0, 0},   /* the mode left from the last match, nobody heard for 15 s: the menus */
        {0, 1, 0}, {1, 1, 0}, {2, 1, 0},   /* any other melee mode: a local match */
    };
    int off = argc > 1;   /* (run with SSBU_RB_FIXCLOCK=0) */
    (void)argv;
    for (unsigned i = 0; i < sizeof T / sizeof *T; i++) {
        mode = T[i].mode; peers = T[i].peers; within = 0;
        if (rb_net_fixed_clock() != (T[i].fixed && !off)) return 10 + (int)i;
        if (!off && mode == 14 && within != 15000) return 30;
    }
    return 0;
}
'''


class Ps5RollbackOff(unittest.TestCase):
    def build_run(self, source, runs):
        with tempfile.TemporaryDirectory() as d:
            src, exe = Path(d) / 't.c', Path(d) / ('t.exe' if os.name == 'nt' else 't')
            src.write_text(source, encoding='utf-8')
            built = subprocess.run(
                [cc.CLANG, '/nologo', *cc.LINK_FLAGS, str(src), '/Fo' + d + os.sep, '/Fe' + str(exe),
                 '/link', *cc.LINK_OPTIONS] if os.name == 'nt' else
                ['cc', '-std=c11', str(src), '-o', str(exe)],
                capture_output=True, text=True)
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            return [subprocess.run([str(exe), *args], env={**os.environ, **env}, timeout=30).returncode for args, env in runs]

    def test_the_ps5_says_off_from_its_start(self):
        self.assertIn('__attribute__((constructor)) static void rb_off_here(void) { void rbw_off_here(void); rbw_off_here(); }', STAND_INS)
        self.assertIn('void rb_off_note(void) {}', STAND_INS)   # (no arena note of its own: no rollback here)
        self.assertIn('if (!rb_on) { void rbw_off_here(void); rbw_off_here(); }', CORE)   # (a PC with rollback off, as before)

    def off_thread(self, ps5):
        fn = block(WATCH, 'static DWORD WINAPI off_thread(LPVOID a) {', '\n}\n') + '\n}\n'
        return self.build_run(('#define __PROSPERO__ 1\n' if ps5 else '') + OFF_STUBS + fn + OFF_MAIN, [([], {})])[0]

    def test_the_ps5_waits_for_its_sign_in(self):
        self.assertEqual(self.off_thread(True), 0, 'the PS5 tells the others once its network is configured')

    def test_a_pc_gives_up_as_before(self):
        self.assertEqual(self.off_thread(False), 7, 'a PC that plays no netplay starts no thread that waits')

    def test_the_ps5_fixes_its_clock_as_a_pc(self):
        fn = block(STAND_INS, 'int rb_net_fixed_clock(void) {', '\n}\n') + '\n}\n'
        on, off = self.build_run(CLOCK_STUBS + fn + CLOCK_MAIN, [([], {'SSBU_RB_FIXCLOCK': '1'}), (['off'], {'SSBU_RB_FIXCLOCK': '0'})])
        self.assertEqual(on, 0, 'melee mode 14 or 20 with other players heard in 15 s: the fixed clock')
        self.assertEqual(off, 0, 'SSBU_RB_FIXCLOCK=0: the real clock always')
        # (the PC's own is as it was; net_match_on stays 0 on the PS5: host.c's net_match_now drives the renderer)
        self.assertIn('return on && net_match_on();', CORE)
        self.assertIn('int net_match_on(void) { return 0; }', STAND_INS)
        self.assertEqual(CORE.count('int rb_net_fixed_clock(void) {'), 2)

    def test_a_pc_takes_off_as_a_refusal(self):
        up = block(CORE, 'static int online_setup_try(u64 st) {', '\n}\n')
        loop = block(up, 'double t0 = now_ms(), extended = 0, said_at = 0;', 'net_wait_say(NULL);')
        said = loop.index('if (!held && rbw_off_said(seen[at], 3000)) { online_up.why = RBM_OTHER; break; }')
        self.assertLess(loop.index('if (online_count_on() && now_ms() - said_at >= 100) {'), said)
        self.assertLess(loop.index('rbm_refused(online_up.p, peers, own, key)'), said)
        self.assertLess(said, loop.index('if (waited >= ONLINE_WAIT_MS) {'))
        # (then the game's own netcode, with no wait and no "no answer" note)
        rest = up[up.index('net_wait_say(NULL);'):]
        self.assertLess(rest.index('if (!hs_agreed && online_up.why) {'), rest.index('if (!hs_agreed) {'))


if __name__ == '__main__':
    unittest.main()
