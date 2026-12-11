"""Independent review regressions on fake clients and isolated Django fixtures."""
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from forecasting.models import TrainingJob
from assistant.models import AgentConversation, AgentRun
from . import tests as fixture
from . import service
from .answer import validate_answer
from .error_labels import describe, ERROR_TEXT
from .policy import AgentError


class ReviewRepairTest(TestCase):
    submit = fixture.AgentRunTest.submit
    finish_run = fixture.AgentRunTest.finish_run

    def setUp(self):
        fixture.AgentRunTest.setUp(self)

    def test_per_user_limit_preserves_capacity_and_rejected_request_has_no_side_effect(self):
        first, second = self.submit(), self.submit()
        before = (AgentRun.objects.count(), AgentConversation.objects.count())
        with self.assertRaisesRegex(AgentError, 'user_queue_full') as caught:
            self.submit()
        self.assertEqual(caught.exception.status, 429)
        self.assertEqual((AgentRun.objects.count(), AgentConversation.objects.count()), before)
        other = get_user_model().objects.create_user('independent-operator', is_staff=True)
        row, created = service.enqueue(other, {'message': '检查当前系统状态', 'request_key': 'independent'})
        self.assertTrue(created)
        self.assertNotEqual(row.owner_id, first.owner_id)
        self.assertEqual(second.status, 'queued')

    def test_same_request_is_idempotent_even_at_user_limit_and_cancellation_frees_slot(self):
        payload = {'message': '检查当前系统状态', 'request_key': 'repeat'}
        first, _ = service.enqueue(self.operator, payload)
        self.submit()
        same, created = service.enqueue(self.operator, payload)
        self.assertFalse(created)
        self.assertEqual(same.pk, first.pk)
        first.status = 'cancelled'
        first.save(update_fields=['status'])
        self.assertEqual(self.submit().status, 'queued')

    def test_global_limit_still_applies_across_users(self):
        for index in range(8):
            operator = get_user_model().objects.create_user(f'global-{index}', is_staff=True)
            service.enqueue(operator, {'message': '检查当前系统状态', 'request_key': 'first'})
        with self.assertRaisesRegex(AgentError, 'queue_full'):
            self.submit()
        self.assertEqual(AgentRun.objects.count(), 8)

    def test_error_descriptions_in_three_languages_are_cited_and_raw_codes_are_rejected(self):
        TrainingJob.objects.create(task=self.task, revision=self.task.revision, status='failed',
            finished_at=timezone.now(), error_code='insufficient_contiguous_data')
        for language in ('zh', 'en', 'ru'):
            row = self.finish_run(self.submit(message='查看近期错误摘要', language=language))
            self.assertEqual(row.status, 'succeeded', row.validation)
            answer = row.final_answer
            text = str(answer)
            self.assertIn(describe('insufficient_contiguous_data', language), text)
            self.assertNotIn('insufficient_contiguous_data', text)
            self.assertTrue(validate_answer(answer, row)['passed'])
            answer['observations'][0]['text'] += ' insufficient_contiguous_data'
            self.assertIn('internal_error_code', validate_answer(answer, row)['errors'])

    def test_all_allowlisted_errors_have_reviewed_descriptions_and_unknown_text_is_not_echoed(self):
        from .health import TRAIN_ERRORS, JOB_ERRORS, FORECAST_ISSUES
        self.assertFalse((TRAIN_ERRORS | JOB_ERRORS | FORECAST_ISSUES | {'evaluation_failed', 'training_cycle_failed'}) - ERROR_TEXT.keys())
        for code in ERROR_TEXT:
            for language in ('zh', 'en', 'ru'):
                self.assertNotIn(code, describe(code, language))
        for language in ('zh', 'en', 'ru'):
            self.assertEqual(describe('private-secret-host', language), describe('unspecified_error', language))

    def test_guest_read_scope_is_successful_calculations_not_private_agent_runs(self):
        import uuid
        from jobs.models import Job
        completed = Job.objects.create(owner=self.operator, kind='simulation', status='succeeded',
            configuration={}, result={'timesteps': []}, idempotency_key=uuid.uuid4().hex, payload_sha256='0'*64)
        queued = Job.objects.create(owner=self.operator, kind='simulation', status='queued',
            configuration={}, idempotency_key=uuid.uuid4().hex, payload_sha256='0'*64)
        private = self.submit()
        rows = self.client.get('/api/jobs/').json()['jobs']
        self.assertEqual([row['id'] for row in rows], [str(completed.pk)])
        self.assertIn('result', self.client.get(f'/api/jobs/{completed.pk}/').json())
        self.assertEqual(self.client.get(f'/api/jobs/{queued.pk}/').status_code, 404)
        self.assertEqual(self.client.get(f'/api/assistant/agent/runs/{private.pk}/').status_code, 401)
        self.client.force_login(self.operator)
        self.assertEqual(self.client.get(f'/api/jobs/{queued.pk}/').status_code, 200)
