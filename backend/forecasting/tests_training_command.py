import io
import json
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from industrial.models import Asset, DataSource, MeasurementPoint
from operations.models import AuditEvent
from forecasting.models import ForecastTask, ModelVersion, TrainingJob
from forecasting.training import configuration


class TrainingCommandTests(TestCase):
    def setUp(self):
        self.source = DataSource.objects.create(key='training-source', name='Test', nature='public_measured')
        asset = Asset.objects.create(source=self.source, key='boiler', name='Boiler')
        self.point = MeasurementPoint.objects.create(source=self.source, asset=asset,
                                                     key='flow', name='Flow', unit='unknown')
        self.task = ForecastTask.objects.create(point=self.point, name='Flow')

    def command(self, **options):
        output = io.StringIO()
        call_command('request_forecast_training', source=self.source.key, stdout=output, **options)
        return [json.loads(line) for line in output.getvalue().splitlines()]

    def test_queue_is_idempotent_and_audit_has_no_fabricated_user(self):
        original = ForecastTask.objects.filter(pk=self.task.pk).values().get()
        self.command()
        second = self.command()
        self.assertFalse(second[0]['jobs'][0]['created'])
        self.assertEqual(TrainingJob.objects.count(), 1)
        self.task.refresh_from_db()
        self.assertEqual(ForecastTask.objects.filter(pk=self.task.pk).values().get(), original)
        event = AuditEvent.objects.latest('id')
        self.assertIsNone(event.user_id)
        self.assertEqual(event.username, '')
        self.assertEqual(event.action, 'forecast.train.request')
        self.assertEqual(event.details['actor'], 'cli')

    def test_task_must_belong_to_selected_source(self):
        with self.assertRaisesMessage(CommandError, 'task_not_found_for_source'):
            self.command(task=self.task.pk + 100)
        self.assertEqual(TrainingJob.objects.count(), 0)
        self.assertEqual(AuditEvent.objects.count(), 0)

    def test_disabled_task_cannot_be_requested_explicitly(self):
        ForecastTask.objects.filter(pk=self.task.pk).update(enabled=False)
        with self.assertRaisesMessage(CommandError, 'task_disabled'):
            self.command(task=self.task.pk)
        self.assertFalse(TrainingJob.objects.exists())

    def test_wait_timeout_fails_without_removing_queued_job(self):
        with patch('forecasting.management.commands.request_forecast_training.time.monotonic',
                   side_effect=[0, 2]):
            with self.assertRaisesMessage(CommandError, 'forecast_training_timeout'):
                self.command(wait=1)
        self.assertEqual(TrainingJob.objects.get().status, 'queued')

    def test_failed_job_ends_wait_and_reports_error_code(self):
        def finish(_):
            TrainingJob.objects.update(status='failed', error_code='insufficient_data')
        with patch('forecasting.management.commands.request_forecast_training.time.sleep', side_effect=finish):
            with self.assertRaisesMessage(CommandError, 'insufficient_data'):
                self.command(wait=2)

    def test_success_wait_requires_a_current_installed_model(self):
        def finish(_):
            model = ModelVersion.objects.create(task=self.task, revision=self.task.revision,
                algorithm='persistence', configuration=configuration(self.task),
                parameters={'kind': 'persistence', 'horizon': 12}, threshold=1.)
            ForecastTask.objects.filter(pk=self.task.pk).update(current_model=model)
            TrainingJob.objects.update(status='succeeded')
        with patch('forecasting.management.commands.request_forecast_training.time.sleep', side_effect=finish):
            result = self.command(wait=2)
        self.assertEqual(result[-1]['status'], 'succeeded')
        self.assertEqual(result[-1]['models'][0]['current_model__algorithm'], 'persistence')

    def test_success_job_without_installed_model_is_rejected(self):
        def finish(_):
            TrainingJob.objects.update(status='succeeded')
        with patch('forecasting.management.commands.request_forecast_training.time.sleep', side_effect=finish):
            with self.assertRaisesMessage(CommandError, 'trained_model_not_current'):
                self.command(wait=2)

    def test_paused_source_is_rejected_without_writes(self):
        DataSource.objects.filter(pk=self.source.pk).update(enabled=False)
        with self.assertRaisesMessage(CommandError, 'source_paused'):
            self.command()
        self.assertFalse(TrainingJob.objects.exists())
