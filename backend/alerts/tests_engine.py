from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from industrial.models import Asset, DataSource, ImportBatch, MeasurementPoint, Observation
from .engine import evaluate_pending, evaluate_stale, seed_missing_rules
from .models import AlertAction, AlertEpisode, WarningRule


class WarningFixture(TestCase):
    def setUp(self):
        self.source = DataSource.objects.create(key="history", name="Published plant", nature="public_measured")
        self.asset = Asset.objects.create(source=self.source, key="boiler", name="Source boiler")
        self.point = MeasurementPoint.objects.create(source=self.source, asset=self.asset, key="flow", name="Flow", unit="unknown")
        self.batch = ImportBatch.objects.create(source=self.source, idempotency_key="test", payload_sha256="a"*64, method="test")
        self.rule = WarningRule.objects.create(point=self.point, name="Missing flow", kind="missing")

    def observe(self, index, value=5.0, quality=None, observed_at=None, point=None):
        point = point or self.point
        return Observation.objects.create(point=point, batch=self.batch, identity="sample:"+str(index),
            sample_index=index, observed_at=observed_at, raw_time="source-clock-"+str(index), value=value,
            quality=quality or ("missing" if value is None else "good"))


class WarningEngineTests(WarningFixture):
    def test_two_missing_episodes_preserve_raw_positions_and_are_idempotent(self):
        for i, value in enumerate([3, None, None, 4, 5, None, 6]):
            self.observe(i, value)
        report = evaluate_pending()
        self.assertEqual((report["created"], report["recovered"]), (2, 2))
        first, second = AlertEpisode.objects.order_by("id")
        self.assertEqual(first.trigger_position["sample_index"], 1)
        self.assertIsNone(first.trigger_position["observed_at"])
        self.assertEqual(first.trigger_position["raw_time"], "source-clock-1")
        self.assertEqual(first.recovered_position["sample_index"], 3)
        self.assertEqual(second.trigger_position["sample_index"], 5)
        self.assertFalse(first.condition_active)
        self.assertEqual(first.scope, "historical")
        self.assertFalse(first.evidence["confirmed_equipment_fault"])
        self.assertEqual(first.asset, self.asset)
        self.assertEqual(evaluate_pending()["processed"], 0)
        self.assertEqual(AlertEpisode.objects.count(), 2)
        self.assertEqual(AlertAction.objects.filter(action="recovered").count(), 2)

    def test_debounce_and_peak_cross_batches_with_hysteresis(self):
        self.rule.kind, self.rule.threshold, self.rule.clear_threshold, self.rule.min_consecutive = "above", 10, 8, 2
        self.rule.save()
        for i, value in enumerate([15, 12, 9, 8]):
            self.observe(i, value)
        self.assertEqual(evaluate_pending(batch_size=1)["created"], 0)
        self.assertEqual(evaluate_pending(batch_size=1)["created"], 1)
        episode = AlertEpisode.objects.get()
        self.assertEqual(episode.trigger_value, 15)
        self.assertEqual(episode.peak_value, 15)
        self.assertEqual(episode.trigger_position["sample_index"], 0)
        self.assertEqual(evaluate_pending(batch_size=1)["recovered"], 0)
        self.assertEqual(evaluate_pending(batch_size=1)["recovered"], 1)

    def test_lower_threshold_and_peak(self):
        self.rule.kind, self.rule.threshold, self.rule.clear_threshold = "below", 5, 6
        self.rule.save()
        for i, value in enumerate([4, 2, 5.5, 6]):
            self.observe(i, value)
        evaluate_pending()
        episode = AlertEpisode.objects.get()
        self.assertEqual(episode.peak_value, 2)
        self.assertFalse(episode.condition_active)
        self.assertEqual(episode.recovered_position["sample_index"], 3)

    def test_bad_uncertain_and_missing_quality_do_not_clear_numeric_warning(self):
        self.rule.kind, self.rule.threshold = "above", 10
        self.rule.save()
        self.observe(0, 15)
        self.observe(1, 1, "bad")
        self.observe(2, 1, "uncertain")
        self.observe(3, None)
        evaluate_pending()
        self.assertTrue(AlertEpisode.objects.get().condition_active)
        self.observe(4, 1)
        evaluate_pending()
        self.assertFalse(AlertEpisode.objects.get().condition_active)

    def test_uncertain_measurement_does_not_clear_missing_episode(self):
        self.observe(0, None)
        self.observe(1, 3, "uncertain")
        evaluate_pending()
        self.assertTrue(AlertEpisode.objects.get().condition_active)

    def test_unknown_quality_breaks_consecutive_trigger(self):
        self.rule.kind, self.rule.threshold, self.rule.min_consecutive = "above", 10, 2
        self.rule.save()
        self.observe(0, 20)
        self.observe(1, 20, "uncertain")
        self.observe(2, 20)
        evaluate_pending()
        self.assertEqual(AlertEpisode.objects.count(), 0)
        self.observe(3, 20)
        evaluate_pending()
        self.assertEqual(AlertEpisode.objects.get().trigger_position["sample_index"], 2)

    def test_late_history_is_stored_but_cannot_reverse_state(self):
        self.observe(5, None)
        evaluate_pending()
        self.observe(1, 3)
        report = evaluate_pending()
        self.assertEqual(report["late_skipped"], 1)
        self.assertTrue(AlertEpisode.objects.get().condition_active)
        self.rule.refresh_from_db()
        self.assertEqual(self.rule.late_skipped_count, 1)
        self.observe(6, 3)
        evaluate_pending()
        self.assertFalse(AlertEpisode.objects.get().condition_active)

    def test_late_live_timestamp_does_not_reverse_state(self):
        self.source.nature = "live"
        self.source.save()
        now = timezone.now()
        self.observe(1, None, observed_at=now)
        evaluate_pending()
        self.observe(2, 5, observed_at=now-timedelta(seconds=10))
        evaluate_pending()
        episode = AlertEpisode.objects.get()
        self.assertTrue(episode.condition_active)
        self.assertEqual(episode.scope, "live")

    def test_acknowledgement_does_not_clear_and_is_preserved_on_recovery(self):
        self.observe(0, None)
        evaluate_pending()
        episode = AlertEpisode.objects.get()
        episode.acknowledged = True
        episode.save()
        evaluate_pending()
        episode.refresh_from_db()
        self.assertTrue(episode.condition_active)
        self.observe(1, 3)
        evaluate_pending()
        episode.refresh_from_db()
        self.assertFalse(episode.condition_active)
        self.assertTrue(episode.acknowledged)
        self.assertEqual(episode.revision, 2)

    def test_disabled_sources_and_rules_pause_without_fabricating_recovery(self):
        self.observe(0, None)
        evaluate_pending()
        self.source.enabled = False
        self.source.save()
        self.observe(1, 3)
        self.assertEqual(evaluate_pending()["processed"], 0)
        self.assertTrue(AlertEpisode.objects.get().condition_active)
        self.source.enabled = True
        self.source.save()
        self.rule.enabled = False
        self.rule.save()
        self.assertEqual(evaluate_pending()["processed"], 0)

    def test_source_filter_and_default_rules_do_not_invent_limits(self):
        other = DataSource.objects.create(key="other", name="Other", nature="simulated")
        other_asset = Asset.objects.create(source=other, key="other", name="Other")
        other_point = MeasurementPoint.objects.create(source=other, asset=other_asset, key="other", name="Other", unit="bar")
        self.assertEqual(seed_missing_rules(self.source.pk), 0)
        self.assertEqual(seed_missing_rules(), 1)
        self.assertEqual(seed_missing_rules(), 0)
        self.assertEqual(set(WarningRule.objects.values_list("kind", flat=True)), {"missing"})
        self.observe(1, None)
        self.observe(1, None, point=other_point)
        evaluate_pending(self.source.pk)
        self.assertEqual(AlertEpisode.objects.count(), 1)
        self.assertEqual(AlertEpisode.objects.get().source, self.source)

    def test_cursor_and_episode_roll_back_together(self):
        self.observe(0, 1)
        self.observe(1, None)
        with patch("alerts.engine._create_episode", side_effect=RuntimeError("isolated test")):
            with self.assertRaises(RuntimeError):
                evaluate_pending()
        self.rule.refresh_from_db()
        self.assertEqual(self.rule.last_processed_id, 0)
        self.assertEqual(AlertEpisode.objects.count(), 0)
        self.assertEqual(evaluate_pending()["created"], 1)

    def test_evaluation_queries_do_not_scale_per_normal_sample(self):
        for i in range(100):
            self.observe(i, 5)
        with CaptureQueriesContext(connection) as queries:
            evaluate_pending()
        self.assertLess(len(queries), 20)
        self.rule.refresh_from_db()
        self.assertIsNotNone(self.rule.last_evaluated_at)

    def test_evaluation_queries_do_not_scale_per_triggering_sample(self):
        for i in range(100):
            self.observe(i, None)
        with CaptureQueriesContext(connection) as queries:
            evaluate_pending()
        self.assertLess(len(queries), 20)
        self.assertEqual(AlertEpisode.objects.get().last_position["sample_index"], 99)

    def test_invalid_rule_configurations(self):
        for updates in ({"min_consecutive": 0}, {"kind": "above"}, {"kind": "above", "threshold": 5, "clear_threshold": 6},
                        {"kind": "below", "threshold": 5, "clear_threshold": 4}, {"threshold": float("nan")},
                        {"kind": "stale", "threshold": 30}, {"kind": "missing", "threshold": 1}):
            rule = WarningRule(point=self.point, name="invalid", kind="missing")
            for key, value in updates.items():
                setattr(rule, key, value)
            with self.subTest(updates=updates), self.assertRaises(ValidationError):
                rule.full_clean()

    def test_cli_is_bounded_and_validates_source(self):
        self.observe(0, None)
        self.observe(1, 3)
        out = StringIO()
        call_command("evaluate_alerts", source=self.source.key, batch_size=1, max_passes=1, stdout=out)
        self.assertIn('"caught_up": false', out.getvalue())
        self.assertTrue(AlertEpisode.objects.get().condition_active)
        with self.assertRaises(CommandError):
            call_command("evaluate_alerts", source="unknown", stdout=StringIO())


class StaleWarningTests(WarningFixture):
    def setUp(self):
        super().setUp()
        self.source.nature = "live"
        self.source.save()
        self.rule.kind, self.rule.threshold = "stale", 30
        self.rule.save()

    def test_stale_before_first_record_is_acquisition_warning_with_grace(self):
        self.assertEqual(evaluate_stale(self.rule.created_at+timedelta(seconds=10))["created"], 0)
        now = self.rule.created_at+timedelta(seconds=31)
        self.assertEqual(evaluate_stale(now)["created"], 1)
        episode = AlertEpisode.objects.get()
        self.assertEqual(episode.evidence["reason"], "no_data_received")
        self.assertIsNone(episode.trigger_position["observed_at"])
        self.assertFalse(episode.evidence["confirmed_equipment_fault"])
        self.assertEqual(evaluate_stale(now)["created"], 0)
        self.observe(0, 4, observed_at=now)
        self.assertEqual(evaluate_stale(now)["recovered"], 1)

    def test_old_backfill_cannot_restore_stale_condition(self):
        now = timezone.now()
        self.observe(1, 4, observed_at=now-timedelta(seconds=50))
        evaluate_stale(now)
        self.observe(2, 4, observed_at=now-timedelta(seconds=100))
        self.assertEqual(evaluate_stale(now)["recovered"], 0)
        self.observe(3, 4, observed_at=now-timedelta(seconds=5))
        self.assertEqual(evaluate_stale(now)["recovered"], 1)

    def test_public_history_does_not_raise_wall_clock_staleness(self):
        self.source.nature = "public_measured"
        self.source.save()
        evaluate_stale(timezone.now()+timedelta(days=1))
        self.assertEqual(AlertEpisode.objects.count(), 0)

    def test_stale_source_filter_does_not_evaluate_other_sources(self):
        other = DataSource.objects.create(key="unrelated-live", name="Unrelated", nature="live")
        evaluate_stale(timezone.now()+timedelta(days=1), source_id=other.pk)
        self.assertEqual(AlertEpisode.objects.count(), 0)

    def test_disabled_source_does_not_clear_stale_warning(self):
        now = self.rule.created_at+timedelta(seconds=31)
        evaluate_stale(now)
        self.source.enabled = False
        self.source.save()
        self.observe(1, 4, observed_at=now)
        evaluate_stale(now)
        self.assertTrue(AlertEpisode.objects.get().condition_active)
