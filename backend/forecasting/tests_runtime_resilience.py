import json
import os
from pathlib import Path
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings
from forecasting.runtime import heartbeat_loop, state_path, trainer_snapshot, write_state
from alerts.runtime import monitor_snapshot, write_state as write_monitor_state


class HeartbeatResilienceTests(SimpleTestCase):
    def test_replace_permission_error_does_not_kill_heartbeat_thread(self):
        with tempfile.TemporaryDirectory() as directory, \
                override_settings(OPERATIONS_RUNTIME_DIR=Path(directory)):
            stop, progressed = threading.Event(), threading.Event()
            original_replace = os.replace
            attempts, successes = [], []

            def replace(source, destination):
                attempts.append(destination)
                if len(attempts) == 1:
                    raise PermissionError('simulated Windows read conflict')
                original_replace(source, destination)
                successes.append(destination)
                if len(successes) >= 2:
                    progressed.set()

            with patch('operations.state_file.os.replace', side_effect=replace):
                thread = threading.Thread(target=heartbeat_loop, args=(stop, {
                    'status': 'ready', 'error_code': None}, .01))
                thread.start()
                try:
                    self.assertTrue(progressed.wait(2), 'heartbeat did not progress after sharing conflict')
                    self.assertTrue(thread.is_alive())
                    self.assertEqual(trainer_snapshot()['status'], 'ready')
                finally:
                    stop.set()
                    thread.join(timeout=2)
            self.assertFalse(thread.is_alive())
            self.assertGreaterEqual(len(successes), 2)

    def test_unexpected_write_exception_is_contained_in_heartbeat(self):
        stop, progressed = threading.Event(), threading.Event()
        calls = []

        def write(*args):
            calls.append(args)
            if len(calls) == 1:
                raise RuntimeError('unexpected status failure')
            progressed.set()

        with patch('forecasting.runtime.write_state', side_effect=write), \
                self.assertLogs('operations.forecast_trainer', level='ERROR'):
            thread = threading.Thread(target=heartbeat_loop, args=(stop, {
                'status': 'ready', 'error_code': None}, .01))
            thread.start()
            try:
                self.assertTrue(progressed.wait(2))
                self.assertTrue(thread.is_alive())
            finally:
                stop.set()
                thread.join(timeout=2)

    def test_failed_writes_do_not_extend_fifteen_second_freshness(self):
        with tempfile.TemporaryDirectory() as directory, \
                override_settings(OPERATIONS_RUNTIME_DIR=Path(directory)):
            write_state('ready')
            path = state_path()
            value = json.loads(path.read_text())
            value['heartbeat_at'] = (datetime.now(timezone.utc) - timedelta(seconds=16)).isoformat()
            path.write_text(json.dumps(value))
            with patch('operations.state_file.os.replace', side_effect=PermissionError('denied')), \
                    patch('operations.state_file.time.sleep'), \
                    self.assertLogs('operations.state_file', level='WARNING'):
                self.assertFalse(write_state('ready'))
            self.assertEqual(trainer_snapshot()['status'], 'unavailable')

    def test_monitor_uses_resilient_writer_too(self):
        with tempfile.TemporaryDirectory() as directory, \
                override_settings(OPERATIONS_RUNTIME_DIR=Path(directory)):
            original_replace = os.replace
            with patch('operations.state_file.os.replace', side_effect=[PermissionError('denied'), None]) as mocked:
                # Preserve real replacement on the retry so the public reader sees a real snapshot.
                def replace(source, destination):
                    if mocked.call_count == 1:
                        raise PermissionError('denied')
                    return original_replace(source, destination)
                mocked.side_effect = replace
                self.assertTrue(write_monitor_state('ready'))
            self.assertEqual(monitor_snapshot()['status'], 'ready')
