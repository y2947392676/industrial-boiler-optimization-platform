"""Site mode file (.local/site.json): validation, settings effects and the public-link guard."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.core.exceptions import ImproperlyConfigured
from django.test import Client, SimpleTestCase, TestCase

from config.site import DEFAULTS, site_settings, trusted_origins

ROOT = Path(__file__).resolve().parents[2]


class SiteSettingsTests(SimpleTestCase):
    def load(self, data):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'site.json'
            path.write_text(json.dumps(data) if not isinstance(data, str) else data, encoding='utf-8')
            with patch.dict(os.environ, {'BOILER_SITE_CONFIG': str(path)}):
                return site_settings(folder)

    def test_missing_file_keeps_local_only_defaults(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {}, clear=False):
            os.environ.pop('BOILER_SITE_CONFIG', None)
            self.assertEqual(site_settings(folder), DEFAULTS)

    def test_factory_mode_with_plant_hosts(self):
        site = self.load({'factory_mode': True, 'lan_hosts': ['boiler-pc', '10.20.0.15'], 'bind': '10.20.0.15'})
        self.assertTrue(site['factory_mode'])
        self.assertEqual(trusted_origins(site, 8000)[:2], ['http://boiler-pc', 'http://boiler-pc:8000'])
        self.assertIn('https://boiler-pc', trusted_origins({**site, 'https': True}, 8000))

    def test_invalid_files_are_refused(self):
        for bad in ('not json', ['list'], {'factory_mode': 'yes'}, {'unknown': 1}, {'lan_hosts': ['bad host!']},
                    {'bind': 'example'}, {'bind': '0.0.0.0'}, {'lan_hosts': ['h%d' % i for i in range(21)]}):
            with self.subTest(bad=bad), self.assertRaises(ImproperlyConfigured):
                self.load(bad)

    def test_wide_bind_needs_factory_mode(self):
        self.assertEqual(self.load({'factory_mode': True, 'bind': '0.0.0.0'})['bind'], '0.0.0.0')

    def test_public_link_refuses_in_factory_mode(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'site.json'
            path.write_text(json.dumps({'factory_mode': True}), encoding='utf-8')
            env = {**os.environ, 'BOILER_SITE_CONFIG': str(path)}
            code = 'import sys; sys.path.insert(0, r"%s"); import temporary_share as t; print(t.factory_mode())' % (ROOT / 'scripts')
            out = subprocess.run([sys.executable, '-c', code], env=env, capture_output=True, text=True, timeout=60).stdout.strip()
            self.assertEqual(out.splitlines()[-1], 'True')
            path.write_text('{broken', encoding='utf-8')
            out = subprocess.run([sys.executable, '-c', code], env=env, capture_output=True, text=True, timeout=60).stdout.strip()
            self.assertEqual(out.splitlines()[-1], 'True')


class SiteModeApiTests(TestCase):
    def test_settings_report_the_site_mode_read_only(self):
        mode = Client().get('/api/ops/site-mode/').json()
        self.assertEqual(mode, {'factory_mode': False, 'https': False, 'lan_access': False, 'public_link_allowed': True})
