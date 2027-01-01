"""(SmashMP) tools/hdr_setup.py, the setup's Install HewDraw Remix (Infinity Launcher's prepare option -Hdr): os_mods.py's
steps in order, each only when it is needed, and a failed one ends it (the setup goes on: tools/recomplauncher_prepare.ps1,
recomplauncher-prepare.sh)."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import hdr_setup  # noqa: E402


class Steps:
    """os_mods.py as hdr_setup calls it: each subcommand's RESULT (None: it failed)"""
    def __init__(self, **results):
        self.results, self.ran = results, []

    def __call__(self, job):
        self.ran.append(job)
        answer = self.results.get(job.replace('-', '_'), {'ok': True})
        return answer.pop(0) if isinstance(answer, list) else answer


class Install(unittest.TestCase):
    def install(self, steps):
        return hdr_setup.install(step=steps, say=lambda text: None)

    def test_a_first_install(self):
        steps = Steps(hdr_check={'ok': True, 'installed': None}, hdr_ready={'ok': True, 'ready': True})
        self.assertTrue(self.install(steps))
        self.assertEqual(steps.ran, ['hdr-check', 'hdr-download', 'hdr-setup', 'hdr-ready'])

    def test_a_newer_release_is_an_update(self):
        steps = Steps(hdr_check={'ok': True, 'installed': '1.0', 'newer': '1.1'}, hdr_ready={'ok': True, 'ready': True})
        self.assertTrue(self.install(steps))
        self.assertEqual(steps.ran, ['hdr-check', 'hdr-update', 'hdr-setup', 'hdr-ready'])

    def test_installed_and_current_downloads_nothing(self):
        steps = Steps(hdr_check={'ok': True, 'installed': '1.1', 'newer': None}, hdr_ready={'ok': True, 'ready': True})
        self.assertTrue(self.install(steps))
        self.assertEqual(steps.ran, ['hdr-check', 'hdr-setup', 'hdr-ready'])

    def test_plugins_to_build(self):
        steps = Steps(hdr_check={'ok': True, 'installed': '1.1'},
                      hdr_ready=[{'ok': True, 'ready': False, 'fix': 'build'}, {'ok': True, 'ready': True}])
        self.assertTrue(self.install(steps))
        self.assertEqual(steps.ran, ['hdr-check', 'hdr-setup', 'hdr-ready', 'build', 'hdr-ready'])

    def test_a_failed_step_ends_it(self):
        steps = Steps(hdr_check={'ok': True, 'installed': None}, hdr_download=None)
        self.assertFalse(self.install(steps))
        self.assertEqual(steps.ran, ['hdr-check', 'hdr-download'])
        steps = Steps(hdr_check={'ok': True, 'installed': '1.1'}, hdr_ready={'ok': True, 'ready': False, 'fix': 'mods'})
        self.assertFalse(self.install(steps))

    def test_the_result_line(self):
        class Done:
            returncode = 0
            stdout = 'downloading\nRESULT {"ok": true, "installed": "1.1"}\n'
        self.assertEqual(hdr_setup.os_mods('hdr-check', run=lambda *a, **k: Done()), {'ok': True, 'installed': '1.1'})
        Done.returncode = 1
        self.assertIsNone(hdr_setup.os_mods('hdr-check', run=lambda *a, **k: Done()))

    def test_both_setups_run_it(self):
        self.assertIn("tools\\hdr_setup.py", (ROOT / 'tools' / 'recomplauncher_prepare.ps1').read_text(encoding='utf-8-sig'))
        self.assertIn('tools/hdr_setup.py', (ROOT / 'recomplauncher-prepare.sh').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
