"""infinity.json: how Infinity Launcher installs and starts this fork, and the game's settings it shows. Every setting
must write a file the game reads, under a key it reads, with values it takes; the release attaches the file."""
import json
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = json.loads((ROOT / 'infinity.json').read_text(encoding='utf-8'))
RECOMP = MANIFEST['recomp']


def read(rel):
    return (ROOT / rel).read_text(encoding='utf-8', errors='replace')


def configs():
    return {c['id']: c for c in RECOMP['config'] + MANIFEST['options']['config']}


def settings():
    return RECOMP['settings'] + MANIFEST['options']['settings']


class InfinityManifest(unittest.TestCase):
    def test_other_servers_are_the_online_networks_choices(self):
        # (Infinity Launcher's "other_servers": the setting's value for Infinity, and one entry for every other choice)
        other = MANIFEST['other_servers']
        network = next(s for s in settings() if s['id'] == other['setting'])
        values = {v for c in network['choices'] for v in c['set'].values()}
        self.assertEqual(values, {other['infinity']} | {e['value'] for e in other['list']})
        opensmash = next(e for e in other['list'] if e['value'] == 'opensmash')
        # (the game's no-ticket path: runtime/net_relay.c reads SSBU_ONLINE_TICKET_FILE; auto is OpenSmash's own lobby)
        self.assertEqual(opensmash['env'], {'SSBU_ONLINE_TICKET_FILE': '{ticket_file}', 'SSBU_NET_RELAY': 'auto'})
        self.assertIn('SSBU_ONLINE_TICKET_FILE', read('runtime/net_relay.c') + read('runtime/net_discord_core.c'))
        self.assertTrue(opensmash['sign_in']['ticket_file'].endswith('.ticket'))

    def test_the_launcher_it_needs_has_the_network_choice(self):
        # (Infinity Launcher 0.4.12: the Online network setting, other_servers' OpenSmash sign-in, the setup's optional switches)
        # (0.4.14: the mods block's json list, hidden, refused_files and changed_file; an older launcher writes it as ini)
        version = tuple(int(n) for n in MANIFEST['min_launcher'].split('.'))
        self.assertGreaterEqual(version, (0, 4, 14))

    def test_mods_are_where_the_game_reads_them(self):
        mods = MANIFEST['mods']
        self.assertEqual((mods['dir'], mods['list']['file'], mods['list']['style']), ('{install}/mods', '{mods}/mods.json', 'json'))
        self.assertIn('*.nro', mods['refused_files'])

    def test_host_and_join_set_the_private_play_the_game_reads(self):
        # (launchers before 0.4.15 leave connect out; runtime/net_relay.c private_target: "host", or the host's code)
        connect = MANIFEST['connect']
        self.assertEqual(connect['host']['env'], {'SSBU_PRIVATE_PLAY': 'host'})
        self.assertEqual(connect['join']['env'], {'SSBU_PRIVATE_PLAY': '{address}'})
        self.assertIn('getenv("SSBU_PRIVATE_PLAY")', read('runtime/net_relay.c'))

    def test_import_miis_runs_the_miis_tool(self):
        task = next(t for t in MANIFEST['tasks'] if t['id'] == 'miis')
        self.assertEqual(task['args'][-2:], ['{install}/tools/miis.py', 'import'])
        self.assertTrue((ROOT / 'tools/miis.py').is_file())
        self.assertFalse([p for p in task['program'] if p.endswith(('.bat', '.cmd'))])   # (the launcher refuses them)
        self.assertEqual(task['program'][-1], 'import-miis.sh')
        self.assertTrue(read('import-miis.sh').startswith('#!/bin/sh\n'))

    def test_every_setting_writes_a_known_file(self):
        known = configs()
        for s in settings():
            self.assertIn(s.get('in', 'main'), known, s['id'])
            for c in s.get('choices', []):
                self.assertTrue(c['set'], (s['id'], c['label']))

    def test_display_ini_keys_are_read_by_the_game(self):
        display = read('runtime/gpu_display.c')
        for s in settings():
            if s.get('in', 'main') != 'main':
                continue
            keys = {k for c in s.get('choices', []) for k in c['set']} | ({s['slider']['key']} if 'slider' in s else set())
            for k in keys:
                self.assertRegex(display, r'_stricmp\(key, "%s"\)' % re.escape(k), (s['id'], k))

    def test_controllers_ini_keys_are_read_by_the_game(self):
        pads = read('runtime/hle_pad.c')
        for s in settings():
            if s.get('in') == 'pads':
                for k in s['defaults']:
                    section, key = k.split('/')
                    self.assertIn(f'!_stricmp(section, "{section}") && !_stricmp(key, "{key}")', pads, s['id'])

    def test_word_files_are_read(self):
        # (online_network.txt is Infinity Launcher's: which network it signs in to; every other one the game reads)
        sources = ''.join(read(p.relative_to(ROOT)) for p in sorted((ROOT / 'runtime').glob('*.[ch]')))
        for c in configs().values():
            if c['format'] != 'word' or c['id'] == 'online_network':
                continue
            name = Path(c['file'][0]['path']).name
            if c['id'] in ('complete_save', 'unlock_fighters'):
                continue   # (the launcher's own: it writes the save before the game starts)
            self.assertIn(name, sources, c['id'])

    def test_opensmash_only_rows_follow_the_network(self):
        by_id = {s['id']: s for s in settings()}
        networks = [c['set']['online_network'] for c in by_id['online_network']['choices']]
        self.assertEqual(networks, ['infinity', 'opensmash', 'offline'])
        for sid in ('server_region', 'rooms_relay'):
            self.assertEqual(by_id[sid]['when'], {'online_network': 'opensmash'}, sid)
        # (SmashMP's server pairs by the max ping too, OpenSmashMP maxping.rs: the game sends it to any lobby)
        self.assertNotIn('when', by_id['max_ping'])

    def test_no_ticket_plays_offline(self):
        # (Infinity Launcher sets SSBU_NET_RELAY only when it signed the player in: without it the game would follow
        # online_server.txt, which may name OpenSmash's lobby - HDR's queue writes it there)
        self.assertEqual(RECOMP['start']['env']['SSBU_NET_RELAY'], 'off')

    def test_setup_options_are_arguments_the_setup_takes(self):
        flags = re.search(r"^\$flags = @\(([^)]*)\)", read('tools/recomplauncher_prepare.ps1'), re.M).group(1)
        for option in RECOMP['prepare']['options']:
            for arg in option['args']:
                self.assertIn(f"'{arg}'", flags, option['id'])

    def test_the_release_attaches_it(self):
        flow = read('.github/workflows/release.yml')
        self.assertIn('cp infinity.json dist/', flow)
        self.assertNotIn('OPENSMASH_RELEASE_TAG', json.dumps(RECOMP['prepare']))   # (prepare_env's v{version})
        self.assertEqual(MANIFEST['prepare_env']['OPENSMASH_RELEASE_TAG'], 'v{version}')

    def test_the_zips_manifest_is_its_recomp_block(self):
        """recomplauncher.json (the release zip's top, tools/make_recomplauncher_zip.py) says what infinity.json's recomp
        says. After an edit of infinity.json: python -c "import json; m = json.load(open('infinity.json', encoding='utf-8'));
        open('recomplauncher.json', 'w', encoding='utf-8', newline='\\n').write(json.dumps(m['recomp'], indent=2,
        ensure_ascii=False) + '\\n')" """
        self.assertEqual(json.loads(read('recomplauncher.json')), RECOMP)


if __name__ == '__main__':
    unittest.main()
