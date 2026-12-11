"""archive_observations: live sources only, one-minute summaries written before raw rows are deleted."""
import csv
import gzip
import io
import json
import tempfile
from datetime import datetime, timedelta, timezone as dt_timezone
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import TestCase

from .models import Asset, DataSource, ImportBatch, MeasurementPoint, Observation


class ArchiveObservationsTests(TestCase):
    def setUp(self):
        self.source = DataSource.objects.create(key='archive-live', name='Archive live', nature='live')
        asset = Asset.objects.create(source=self.source, key='boiler', name='Boiler')
        self.point = MeasurementPoint.objects.create(source=self.source, asset=asset, key='pressure', name='Pressure', unit='MPa')
        batch = ImportBatch.objects.create(source=self.source, idempotency_key='a', payload_sha256='a' * 64, method='test')
        old = (datetime.now(dt_timezone.utc) - timedelta(days=120)).replace(hour=10, minute=0, second=0, microsecond=0)
        recent = datetime.now(dt_timezone.utc) - timedelta(days=1)
        rows = [Observation(point=self.point, batch=batch, identity=f'o{i}', observed_at=old + timedelta(seconds=5 * i),
                            value=None if i == 3 else 9.0 + i * .01, quality='missing' if i == 3 else 'good') for i in range(24)]
        rows += [Observation(point=self.point, batch=batch, identity=f'r{i}', observed_at=recent + timedelta(seconds=5 * i), value=9.5, quality='good')
                 for i in range(10)]
        Observation.objects.bulk_create(rows)
        self.folder = Path(tempfile.mkdtemp())

    def backup(self):
        """A managed-backup manifest made now, as --apply on MySQL requires (the .sql itself is not read)."""
        path = self.folder / 'boiler-mysql-test.sql'
        path.write_text('-- test', encoding='utf-8')
        path.with_suffix('.manifest.json').write_text(json.dumps({'filename': path.name, 'created_at': datetime.now(dt_timezone.utc).isoformat()}), encoding='utf-8')
        return ['--confirm-backup', str(path)]

    def run_command(self, *extra):
        if '--apply' in extra and connection.vendor == 'mysql':
            extra = (*extra, *self.backup())
        out = io.StringIO()
        call_command('archive_observations', '--source', self.source.key, '--archive-dir', str(self.folder), *extra, stdout=out)
        return json.loads(out.getvalue())

    def test_dry_run_changes_nothing(self):
        summary = self.run_command()
        self.assertEqual(summary['raw_rows_before_cutoff'], 24)
        self.assertEqual(Observation.objects.count(), 34)
        self.assertFalse((self.folder / self.source.key).exists())

    def test_apply_writes_minute_summaries_then_deletes_only_old_rows(self):
        summary = self.run_command('--apply')
        self.assertEqual(summary['days'][0]['deleted'], 24)
        self.assertEqual(Observation.objects.count(), 10)
        archive = self.folder / self.source.key
        data_file = next(archive.glob('*.csv.gz'))
        manifest = json.loads(next(archive.glob('*.manifest.json')).read_text(encoding='utf-8'))
        self.assertEqual(manifest['raw_rows'], 24)
        rows = list(csv.DictReader(io.StringIO(gzip.decompress(data_file.read_bytes()).decode('utf-8'))))
        self.assertEqual([int(r['count']) for r in rows], [12, 12])           # two minutes at 5 s
        self.assertEqual(int(rows[0]['good']), 11)                            # the missing reading is counted, not averaged
        expected = sum(9.0 + i * .01 for i in range(12) if i != 3) / 11
        self.assertAlmostEqual(float(rows[0]['mean']), expected, places=9)
        self.assertEqual(float(rows[1]['last']), 9.0 + 23 * .01)
        self.assertEqual(self.run_command('--apply')['days'], [])              # nothing left to archive

    def test_reference_data_and_bad_arguments_are_refused(self):
        public = DataSource.objects.create(key='archive-public', name='Public', nature='public_measured')
        with self.assertRaises(CommandError):
            call_command('archive_observations', '--source', public.key, stdout=io.StringIO())
        with self.assertRaises(CommandError):
            self.run_command('--keep-days', '3')
        if connection.vendor == 'mysql':
            with self.assertRaises(CommandError):
                call_command('archive_observations', '--source', self.source.key, '--archive-dir', str(self.folder), '--apply', stdout=io.StringIO())
            self.assertEqual(Observation.objects.count(), 34)
