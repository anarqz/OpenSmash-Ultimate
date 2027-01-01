"""What makes this fork SmashMP, read from the source so that a merge from upstream cannot undo it unseen:

- Infinity Launcher installs, updates and starts the game: OpenSmash's own launchers are not here, nor anything that
  fetches or builds them.
- The program is always the one built here, never OpenSmash's prebuilt ssbu.exe.
- The game plays on both networks: the lobby Infinity Launcher names (SSBU_OFFICIAL_LOBBY, with the ticket it keeps in
  SSBU_ONLINE_TICKET_FILE), or OpenSmash's official servers by region.
"""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parent.parent


def read(rel):
    return (ROOT / rel).read_text(encoding='utf-8', errors='replace')


class SmashMPFork(unittest.TestCase):
    def test_no_opensmash_launcher(self):
        for rel in ('OpenSmash.Avalonia', 'OpenSmash.Core', 'OpenSmash.Launcher', 'tools/weblauncher', 'tests/core',
                    'tests/desktop', 'tools/launcher_fetch.py', 'tools/publish_avalonia.py', 'tools/build_avalonia.py',
                    'tools/build_launcher.ps1', 'tools/launcher.ps1'):
            self.assertFalse((ROOT / rel).exists(), rel)
        for rel in ('tools/install_opensmash.ps1', 'tools/linux/install_linux.py', 'tools/mac/install_mac.py',
                    'tools/build_game.py'):
            self.assertNotRegex(read(rel), r'launcher_fetch|Step-Launcher|Update-LauncherExe|step_opensmash_launcher', rel)

    def test_the_program_is_the_one_built_here(self):
        for rel in ('tools/build_game.py', 'tools/recomp.py', 'tools/install_opensmash.ps1', 'tools/runtime_fetch.py'):
            self.assertNotRegex(read(rel), r'SSBU_PREBUILT_RUNTIME|opensmash-runtime-windows|prebuilt_runtime_first', rel)
        self.assertNotIn('runtime-release.yml', read('.github/workflows/release.yml'))

    def test_the_shader_library_comes_from_this_fork(self):
        # (glslang-release.yml publishes it here; OpenSmash's repository has no library of this fork's sources)
        self.assertIn('REPO = "anarqz/OpenSmash-Ultimate"', read('tools/runtime_fetch.py'))

    def test_both_networks(self):
        net = read('runtime/net.h')
        self.assertRegex(net, r'lobby\.opensmashultimate\.com')          # (OpenSmash's regions)
        self.assertIn('SSBU_OFFICIAL_LOBBY', read('runtime/net_region.c'))   # (the lobby Infinity Launcher names)
        self.assertIn('SSBU_ONLINE_TICKET_FILE', read('runtime/net_discord_core.c'))   # (its ticket, renewed while playing)

    def test_messages_point_at_infinity_launcher(self):
        # (the no-ticket words follow the network: Infinity's lobby, which the launcher names, or OpenSmash's)
        relay = read('runtime/net_relay.c')
        self.assertIn('start the game from Infinity Launcher, signed in to your Infinity account', relay)
        self.assertIn('sign in to OpenSmash in Infinity Launcher', relay)
        self.assertIn('Sign in to Infinity in Infinity Launcher to play online.', read('runtime/gpu_menu.c'))
        told = re.compile(r'(?i)OpenSmash\.exe again|(?<!could not )start OpenSmash\.exe|OpenSmash\.exe goes on|\(OpenSmash\.exe\)|'
                          r'Double-click "OpenSmash\.exe"|in the OpenSmash launcher and show')
        for p in sorted([*(ROOT / 'tools').rglob('*'), *(ROOT / 'runtime').glob('*')]):
            if p.suffix not in ('.py', '.ps1', '.c', '.h', '.bat') or 'generated' in p.name:
                continue
            for n, line in enumerate(p.read_text(encoding='utf-8', errors='replace').splitlines(), 1):
                if told.search(line) and not line.lstrip().startswith(('#', '//', '*', '/*', '<#', 'REM ')):
                    self.fail(f'{p.relative_to(ROOT)}:{n} sends players to OpenSmash.exe: {line.strip()}')


if __name__ == '__main__':
    unittest.main()
