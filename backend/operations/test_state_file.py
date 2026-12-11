import json
import os
from pathlib import Path
import tempfile
from unittest.mock import patch

from django.test import SimpleTestCase
from operations.state_file import write_json_atomic


class StateFileTests(SimpleTestCase):
    def test_windows_replace_conflict_retries_then_succeeds(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'state.json'
            original = os.replace
            calls = []

            def replace(source, destination):
                calls.append(destination)
                if len(calls) == 1:
                    raise PermissionError('simulated sharing conflict')
                original(source, destination)

            with patch('operations.state_file.os.replace', side_effect=replace), \
                    patch('operations.state_file.time.sleep') as sleep:
                self.assertTrue(write_json_atomic(path, {'status': 'ready'}))
            self.assertEqual(json.loads(path.read_text()), {'status': 'ready'})
            self.assertEqual(len(calls), 2)
            sleep.assert_called_once_with(.05)
            self.assertEqual(list(Path(directory).glob('*.partial')), [])

    def test_exhausted_errors_preserve_snapshot_and_remove_temporary_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'state.json'
            path.write_text('{"status":"old"}')
            with patch('operations.state_file.os.replace', side_effect=OSError('unavailable')) as replace, \
                    patch('operations.state_file.time.sleep'), \
                    self.assertLogs('operations.state_file', level='WARNING'):
                self.assertFalse(write_json_atomic(path, {'status': 'new'}, retries=2))
            self.assertEqual(replace.call_count, 3)
            self.assertEqual(json.loads(path.read_text()), {'status': 'old'})
            self.assertEqual(list(Path(directory).glob('*.partial')), [])

    def test_write_error_is_also_bounded_and_does_not_escape(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch('operations.state_file.Path.write_text', side_effect=PermissionError('denied')), \
                    patch('operations.state_file.time.sleep') as sleep, \
                    self.assertLogs('operations.state_file', level='WARNING'):
                self.assertFalse(write_json_atomic(Path(directory) / 'state.json', {}, retries=1))
            self.assertEqual(sleep.call_count, 1)

    def test_logs_never_include_state_values_or_exception_text(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch('operations.state_file.os.replace', side_effect=PermissionError('private-value')), \
                    self.assertLogs('operations.state_file', level='WARNING') as logs:
                self.assertFalse(write_json_atomic(Path(directory) / 'state.json',
                                                  {'token': 'private-value'}, retries=0))
            self.assertNotIn('private-value', '\n'.join(logs.output))
