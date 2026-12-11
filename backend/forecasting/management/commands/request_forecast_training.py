"""Queue existing tasks without changing their configuration or creating users."""
import json
import time

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from industrial.models import DataSource
from operations.audit import record_event
from forecasting.models import ForecastTask, TrainingJob
from forecasting.training import request_training


class Command(BaseCommand):
    help = 'Request training for existing forecast tasks of one source; optionally wait.'

    def add_arguments(self, parser):
        parser.add_argument('--source', required=True)
        parser.add_argument('--task', type=int)
        parser.add_argument('--wait', type=int, default=0, metavar='SECONDS')

    def handle(self, *args, **options):
        seconds, task_id = options['wait'], options['task']
        if seconds < 0 or task_id is not None and task_id < 1:
            raise CommandError('invalid_wait_or_task')
        source = DataSource.objects.filter(key=options['source']).first()
        if source is None:
            raise CommandError('source_not_found')
        if not source.enabled:
            raise CommandError('source_paused')
        query = ForecastTask.objects.filter(point__source=source)
        # Source-wide training targets enabled tasks, as the monitor does.
        query = query.filter(pk=task_id) if task_id is not None else query.filter(enabled=True)
        task_ids = list(query.order_by('id').values_list('id', flat=True))
        if not task_ids:
            raise CommandError('task_not_found_for_source' if task_id is not None else 'no_enabled_tasks')
        jobs = []
        try:
            with transaction.atomic():
                for selected_id in task_ids:
                    job, created = request_training(selected_id)
                    jobs.append({'task_id': selected_id, 'job_id': job.pk, 'created': created})
                    record_event(None, 'forecast.train.request', str(selected_id), {
                        'actor': 'cli', 'source': source.key, 'job_id': job.pk,
                        'revision': job.revision, 'created': created})
        except ValueError as error:
            raise CommandError(str(error)) from None
        self.stdout.write(json.dumps({'source': source.key, 'jobs': jobs}))
        if not seconds:
            return
        deadline = time.monotonic() + seconds
        while True:
            rows = list(TrainingJob.objects.filter(pk__in=[item['job_id'] for item in jobs])
                        .order_by('id').values('id', 'task_id', 'status', 'error_code'))
            failures = [row for row in rows if row['status'] in ('failed', 'superseded')]
            if failures:
                raise CommandError('forecast_training_failed: ' + json.dumps(failures))
            if len(rows) == len(jobs) and all(row['status'] == 'succeeded' for row in rows):
                # Success includes installation, not just completion of a stale job.
                installed = list(ForecastTask.objects.filter(pk__in=task_ids)
                                 .values('id', 'revision', 'current_model_id', 'current_model__revision',
                                         'current_model__algorithm'))
                if any(row['current_model_id'] is None or row['revision'] != row['current_model__revision']
                       for row in installed):
                    raise CommandError('trained_model_not_current')
                self.stdout.write(json.dumps({'status': 'succeeded', 'models': installed}))
                return
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise CommandError('forecast_training_timeout: ' + json.dumps(rows))
            time.sleep(min(0.5, remaining))
