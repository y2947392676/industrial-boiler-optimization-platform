from unittest.mock import patch
from django.test import SimpleTestCase
from assistant.management.commands.run_agent import Command


class PreviewLifetimeTests(SimpleTestCase):
    def test_four_hour_worker_deadline_is_bounded_and_only_available_offline(self):
        with patch('assistant.agent.options.mode',return_value='fake'), patch('time.monotonic',side_effect=[0,14461]), patch('assistant.management.commands.run_agent.run_pending') as pending:
            Command().advance_tasks({'serve_seconds':14460,'rounds':8})
            pending.assert_not_called()

    def test_live_and_overlong_workers_are_rejected_before_running_tasks(self):
        for mode,seconds in [('live',14460),('fake',14461),('fake',-1)]:
            with self.subTest(mode=mode,seconds=seconds), patch('assistant.agent.options.mode',return_value=mode), patch('assistant.management.commands.run_agent.run_pending') as pending:
                with self.assertRaises(ValueError):Command().advance_tasks({'serve_seconds':seconds,'rounds':8})
                pending.assert_not_called()
