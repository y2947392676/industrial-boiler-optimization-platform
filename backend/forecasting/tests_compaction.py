import json
import shutil
import tempfile
from datetime import datetime, timedelta, timezone
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from django.core.management import call_command
from django.core.management.base import CommandError
from .models import ForecastEpisode, ForecastRun
from .tests_engine import ForecastFixture


class CompactForecastRunsTests(ForecastFixture):
    def runs(self):
        model = self.install_persistence()
        scored = ForecastRun.objects.create(task=self.task, model=model, status='normal', scope='historical',
                                            data_position={'observation_id': 10, 'sample_index': 599}, forecast=[{'step': 1}])
        unchanged = [ForecastRun.objects.create(task=self.task, model=model, status='data_unchanged', scope='historical',
                                                data_position={'observation_id': 10, 'sample_index': 599}, forecast=[{'step': 1}],
                                                evidence={'reason': 'no_new_source_position', 'forecast_origin_run_id': scored.pk})
                     for _ in range(5)]
        stale = ForecastRun.objects.create(task=self.task, model=model, status='data_stale', scope='historical',
                                           data_position={'observation_id': 10}, evidence={'forecast_origin_run_id': scored.pk})
        later = [ForecastRun.objects.create(task=self.task, model=model, status='data_unchanged', scope='historical',
                                            data_position={'observation_id': 11}, evidence={'forecast_origin_run_id': scored.pk, 'repeat_count': 3})
                 for _ in range(2)]
        return scored, unchanged, stale, later

    def compact(self, *args):
        out = StringIO()
        call_command('compact_forecast_runs', *args, stdout=out)
        return json.loads(out.getvalue())

    def backup(self, age_hours=1):
        """A managed-backup manifest stand-in; the guard reads only the manifest."""
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        dump = folder / 'boiler-mysql-fixture.sql'
        dump.write_text('-- fixture', encoding='utf-8')
        created = datetime.now(timezone.utc) - timedelta(hours=age_hours)
        dump.with_suffix('.manifest.json').write_text(json.dumps({'filename': dump.name, 'created_at': created.isoformat()}), encoding='utf-8')
        return str(dump)

    def apply(self):
        return self.compact('--apply', '--confirm-backup', self.backup())

    def test_dry_run_reports_without_changing_rows(self):
        self.runs()
        before = ForecastRun.objects.count()
        self.assertEqual(self.compact(), {'mode': 'dry_run', 'tasks': 1, 'groups': 2, 'rows_removed': 5})
        self.assertEqual(ForecastRun.objects.count(), before)

    def test_apply_keeps_first_run_of_each_streak_with_total_count(self):
        scored, unchanged, stale, later = self.runs()
        self.assertEqual(self.apply()['rows_removed'], 5)
        kept = ForecastRun.objects.get(pk=unchanged[0].pk)
        self.assertEqual(kept.evidence['repeat_count'], 5)
        self.assertTrue(kept.evidence['compacted'])
        self.assertEqual(ForecastRun.objects.get(pk=later[0].pk).evidence['repeat_count'], 6)
        self.assertTrue(ForecastRun.objects.filter(pk__in=[scored.pk, stale.pk]).count() == 2)
        self.assertFalse(ForecastRun.objects.filter(pk__in=[row.pk for row in unchanged[1:] + later[1:]]).exists())
        self.assertEqual(self.apply()['rows_removed'], 0)

    def test_runs_referenced_by_events_are_never_removed(self):
        scored, unchanged, _, _ = self.runs()
        ForecastEpisode.objects.create(task=self.task, source=self.source, asset=self.asset, point=self.point,
                                       trigger_run=unchanged[2], last_run=unchanged[2])
        self.apply()
        self.assertTrue(ForecastRun.objects.filter(pk=unchanged[2].pk).exists())
        self.assertEqual(ForecastRun.objects.get(pk=unchanged[0].pk).evidence['repeat_count'], 2)
        self.assertEqual(ForecastRun.objects.get(pk=unchanged[2].pk).evidence['repeat_count'], 3)

    def test_mysql_apply_requires_recent_managed_backup(self):
        self.runs()
        before = ForecastRun.objects.count()
        with patch('forecasting.management.commands.compact_forecast_runs.connection') as database:
            database.vendor = 'mysql'
            with self.assertRaisesMessage(CommandError, 'managed backup'):
                self.compact('--apply')
            with self.assertRaisesMessage(CommandError, '24 hours'):
                self.compact('--apply', '--confirm-backup', self.backup(age_hours=30))
            self.assertEqual(ForecastRun.objects.count(), before)
            self.assertEqual(self.apply()['rows_removed'], 5)
