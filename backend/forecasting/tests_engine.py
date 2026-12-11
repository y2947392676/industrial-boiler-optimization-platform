from datetime import timedelta
import tempfile
from pathlib import Path
from unittest.mock import patch
import numpy as np
from django.core.exceptions import ValidationError
from django.test import TestCase, SimpleTestCase, override_settings
from django.utils import timezone
from industrial.models import DataSource, Asset, MeasurementPoint, Observation, ImportBatch
from .models import ForecastTask, TrainingJob, ModelVersion, ForecastRun, ForecastEpisode
from .training import build_model, configuration, conformal_quantile, dataset, predict, request_training, recover_jobs, run_pending
from .monitor import evaluate_due
from .runtime import trainer_lock, trainer_snapshot, write_state


class ForecastFixture(TestCase):
    def setUp(self):
        self.source = DataSource.objects.create(key='test-series', name='Fixture', nature='public_measured', metadata={'sampling_interval_s': 5})
        self.asset = Asset.objects.create(source=self.source, key='unit', name='Fixture unit')
        self.point = MeasurementPoint.objects.create(source=self.source, asset=self.asset, key='flow', name='Fixture flow', unit='unknown')
        self.batch = ImportBatch.objects.create(source=self.source, idempotency_key='fixture', payload_sha256='f'*64, method='test')
        self.task = ForecastTask.objects.create(point=self.point, name='Fixture predictor', window_samples=600,
                                               lag_samples=6, horizon_samples=3, min_consecutive=2)
        self.samples(0, 600)

    def samples(self, start, count, values=None, observed_start=None):
        values = values or [20+np.sin(i*.1) for i in range(start, start+count)]
        rows = []
        for index,value in enumerate(values, start):
            rows.append(Observation(point=self.point, batch=self.batch, identity='sample:'+str(index), sample_index=index,
                observed_at=observed_start+timedelta(seconds=index*5) if observed_start else None,
                raw_time='sample-'+str(index), value=value, quality='good' if value is not None else 'missing'))
        Observation.objects.bulk_create(rows)

    def install_persistence(self, threshold=.5):
        last = Observation.objects.filter(point=self.point).order_by('-sample_index').first()
        self.model = ModelVersion.objects.create(task=self.task, revision=self.task.revision, algorithm='persistence',
            configuration=configuration(self.task), parameters={'kind':'persistence','horizon':3}, report={},
            threshold=threshold, interval_widths=[threshold]*3, cadence_seconds=5,
            training_position={'sample_index':350,'observed_at':None}, data_position={'observation_id':last.pk,'sample_index':last.sample_index})
        self.task.current_model = self.model
        self.task.save(update_fields=['current_model'])
        return self.model


class ForecastTrainingTests(ForecastFixture):
    def test_chronological_training_calibration_and_unseen_test(self):
        data = build_model(self.task, configuration(self.task))
        splits = data['report']['splits']
        for previous,current in zip(['train','validation','calibration'], ['validation','calibration','test']):
            self.assertLess(splits[previous]['end']['sample_index'],splits[current]['start']['sample_index'])
        self.assertEqual(data['report']['scaler_fit'],'train_only')
        self.assertEqual(data['training_position']['sample_index'],359)
        self.assertEqual(data['data_position']['sample_index'],599)
        self.assertEqual(len(data['interval_widths']),3)
        self.assertGreater(data['threshold'],0)
        metrics = data['report']['candidate_metrics']
        best = min(metrics,key=lambda k:metrics[k]['mae'])
        guarded = best if best=='persistence' or metrics[best]['mae'] <= .98*metrics['persistence']['mae'] else 'persistence'
        self.assertEqual(data['report']['best_validation_candidate'], best)
        self.assertEqual(data['algorithm'], guarded)
        self.assertIn('ridge_delta', metrics)
        self.assertTrue(np.isfinite(predict(data['parameters'], [[20]*6])).all())

    def test_conformal_quantile_is_the_finite_sample_rank(self):
        values = list(range(1, 101))
        self.assertEqual(conformal_quantile(values, .99), 100.)
        self.assertEqual(conformal_quantile(values, .9), 91.)
        self.assertEqual(conformal_quantile([3., 1., 2.], .5), 2.)
        with self.assertRaises(ValueError):
            conformal_quantile([], .99)

    def test_band_uses_conformal_rank_and_reports_previous_method(self):
        data = build_model(self.task, configuration(self.task))
        calibration = data['report']['calibration']
        self.assertEqual(calibration['method'], 'heldout_absolute_residual_split_conformal')
        self.assertEqual(calibration['previous_method'], 'heldout_absolute_residual_empirical_quantile')
        for key in ('test_coverage', 'previous_test_coverage'):
            self.assertTrue(0 <= calibration[key]['mean'] <= 1)
            self.assertEqual(len(calibration[key]['per_horizon']), 3)
        # The conformal rank is never below the interpolated quantile, so coverage cannot drop.
        self.assertGreaterEqual(calibration['test_coverage']['mean'], calibration['previous_test_coverage']['mean'])
        self.assertEqual(data['threshold'], data['interval_widths'][0])

    def test_model_that_only_wins_on_validation_falls_back_to_persistence(self):
        point = MeasurementPoint.objects.create(source=self.source, asset=self.asset, key='shift', name='Shift', unit='unknown')
        rng = np.random.default_rng(3)
        values = [(10. if i < 450 else 20.)+rng.normal(0, .1) for i in range(600)]
        Observation.objects.bulk_create([Observation(point=point, batch=self.batch, identity='shift:'+str(i), sample_index=i,
                                                     raw_time=str(i), value=v, quality='good') for i, v in enumerate(values)])
        task = ForecastTask.objects.create(point=point, name='Shift', window_samples=600, lag_samples=6, horizon_samples=3)
        constant = {'kind': 'ridge', 'x_mean': [0.]*6, 'x_scale': [1.]*6, 'y_mean': [10.]*3, 'y_scale': [1.]*3,
                    'coef': [[0.]*6]*3, 'intercept': [0., 0., 0.]}
        with patch('forecasting.training.fit_candidates', return_value={'persistence': {'kind': 'persistence', 'horizon': 3}, 'constant': constant}):
            data = build_model(task, configuration(task))
        self.assertEqual(data['report']['best_validation_candidate'], 'constant')
        self.assertFalse(data['report']['calibration_guard']['passed'])
        self.assertEqual(data['algorithm'], 'persistence')

    def test_delta_model_is_a_correction_on_the_last_reading(self):
        from .training import delta_features
        flat = {'kind':'ridge','target':'delta','x_mean':[0.]*8,'x_scale':[1.]*8,'y_mean':[0.]*3,'y_scale':[1.]*3,
                'coef':[[0.]*8]*3,'intercept':[0.,0.,0.]}
        # Zero correction reproduces persistence exactly, at any level.
        self.assertTrue(np.allclose(predict(flat, [[5,6,7,8,9,40]]), [[40,40,40]]))
        self.assertEqual(delta_features([[1,2,4,7,11,16]]).shape, (1,8))

    def test_missing_and_gap_windows_are_discarded_without_interpolation(self):
        rows = list(Observation.objects.filter(point=self.point).order_by('sample_index').values('id','sample_index','observed_at','raw_time','value','quality'))
        rows[40]['quality'],rows[40]['value'] = 'missing',None
        rows[80]['sample_index'] += 3
        x,y,positions = dataset(rows,0,120,6,3,5)
        self.assertTrue(np.isfinite(x).all())
        self.assertFalse(any(p['sample_index'] in range(38,47) for p in positions))
        self.assertFalse(any(p['sample_index'] in range(78,87) for p in positions))

    def test_requests_are_deduplicated_and_failed_training_keeps_previous_model(self):
        previous = self.install_persistence()
        job,created = request_training(self.task.pk)
        duplicate,created_again = request_training(self.task.pk)
        self.assertTrue(created)
        self.assertFalse(created_again)
        self.assertEqual(job.pk,duplicate.pk)
        with patch('forecasting.training.build_model', side_effect=RuntimeError('private SQL or payload')):
            self.assertTrue(run_pending('worker'))
        job.refresh_from_db()
        self.task.refresh_from_db()
        self.assertEqual(job.status,'failed')
        self.assertEqual(job.error_code,'training_failed')
        self.assertEqual(self.task.current_model_id,previous.pk)

    def test_revision_change_during_training_cannot_install_outdated_model(self):
        job,_ = request_training(self.task.pk)
        def changed(*_):
            ForecastTask.objects.filter(pk=self.task.pk).update(revision=2)
            return {}
        with patch('forecasting.training.build_model', side_effect=changed):
            run_pending('worker')
        job.refresh_from_db()
        self.assertEqual(job.status,'superseded')
        self.assertEqual(ModelVersion.objects.count(),0)

    def test_restart_records_controlled_failure_for_incomplete_job(self):
        job,_ = request_training(self.task.pk)
        TrainingJob.objects.filter(pk=job.pk).update(status='running')
        self.assertEqual(recover_jobs(),1)
        job.refresh_from_db()
        self.assertEqual(job.error_code,'trainer_restarted')

    def test_task_validation_bounds(self):
        self.task.anomaly_quantile=float('nan')
        with self.assertRaises(ValidationError):
            self.task.full_clean()
        self.task.anomaly_quantile=.99
        self.task.window_samples=240
        self.task.horizon_samples=60
        with self.assertRaises(ValidationError):
            self.task.full_clean()


class ForecastMonitoringTests(ForecastFixture):
    def test_monitor_only_queues_training_and_records_every_actual_check(self):
        with patch('forecasting.training.build_model', side_effect=AssertionError('monitor must never train')):
            first = evaluate_due()
            self.assertEqual(first['queued'],1)
            self.assertEqual(ForecastRun.objects.get().status,'awaiting_model')
            self.assertEqual(evaluate_due()['runs'],0)
            evaluate_due(timezone.now()+timedelta(seconds=31))
        self.assertEqual(TrainingJob.objects.count(),1)
        self.assertEqual(ForecastRun.objects.count(),2)

    def test_tail_window_is_holdout_and_forecast_matches_source_position(self):
        model=self.install_persistence()
        first=evaluate_due()
        self.assertEqual(first['runs'],60)
        run=ForecastRun.objects.order_by('-id').first()
        self.assertEqual(run.data_position['sample_index'],599)
        self.assertTrue(run.evidence['actual_excluded_from_training'])
        self.assertEqual(run.scope,'historical')
        self.assertEqual(run.evidence['mode'],'tail_window_review')
        self.assertEqual(run.forecast[0]['sample_index'],600)
        self.assertEqual(run.forecast[0]['offset_seconds'],5)
        self.assertIsNone(run.forecast[0]['observed_at'])
        self.assertAlmostEqual(run.forecast[0]['predicted'],run.actual)
        self.assertEqual(run.model_id,model.pk)
        evaluate_due(timezone.now()+timedelta(seconds=31))
        self.assertEqual(ForecastRun.objects.order_by('-id').first().status,'data_unchanged')
        self.assertEqual(ForecastEpisode.objects.count(),0)

    def test_repeated_unchanged_checks_update_one_counted_run(self):
        self.install_persistence()
        evaluate_due()
        start=timezone.now()
        for offset in (31,62,93):
            evaluate_due(start+timedelta(seconds=offset))
        unchanged=ForecastRun.objects.filter(task=self.task,status='data_unchanged')
        self.assertEqual(unchanged.count(),1)
        run=unchanged.get()
        self.assertEqual(run.evidence['repeat_count'],3)
        self.assertIn('first_checked_at',run.evidence)
        self.assertEqual(ForecastRun.objects.order_by('-id').first().pk,run.pk)
        self.assertEqual(len(run.forecast),3)
        # A new source row is scored normally and starts a new unchanged streak afterwards.
        self.samples(600,1)
        evaluate_due(start+timedelta(seconds=124))
        self.assertEqual(ForecastRun.objects.order_by('-id').first().status,'normal')
        evaluate_due(start+timedelta(seconds=155))
        self.assertEqual(ForecastRun.objects.filter(task=self.task,status='data_unchanged').count(),2)
        latest=ForecastRun.objects.order_by('-id').first()
        self.assertEqual(latest.evidence['repeat_count'],1)
        self.assertEqual(latest.data_position['sample_index'],600)

    def test_two_consecutive_deviations_aggregate_and_normal_residual_recovers(self):
        self.install_persistence(threshold=.5)
        evaluate_due()
        self.samples(600,4,values=[30,40,50,50])
        report=evaluate_due(timezone.now()+timedelta(seconds=31))
        episode=ForecastEpisode.objects.get()
        self.assertFalse(episode.condition_active)
        self.assertEqual(episode.trigger_run.data_position['sample_index'],601)
        self.assertEqual(episode.recovered_run.data_position['sample_index'],603)
        self.assertFalse(episode.evidence['confirmed_equipment_fault'])
        self.assertEqual(episode.source,self.source)

    def test_missing_quality_does_not_falsely_clear_episode(self):
        self.install_persistence(threshold=.5)
        evaluate_due()
        self.samples(600,3,values=[30,40,None])
        evaluate_due(timezone.now()+timedelta(seconds=31))
        episode=ForecastEpisode.objects.get()
        self.assertTrue(episode.condition_active)
        self.assertEqual(ForecastRun.objects.order_by('-id').first().status,'data_gap')

    def test_disabled_sources_and_tasks_do_not_train_or_check(self):
        self.task.enabled=False
        self.task.save()
        self.assertEqual(evaluate_due()['tasks'],0)
        with self.assertRaisesMessage(ValueError,'task_disabled'):
            request_training(self.task.pk)
        self.task.enabled=True
        self.task.save()
        self.source.enabled=False
        self.source.save()
        self.assertEqual(evaluate_due()['tasks'],0)

    def test_old_backfill_cannot_rewind_cursor_or_trigger_prediction(self):
        self.install_persistence()
        evaluate_due()
        last = ForecastRun.objects.order_by('-id').first().data_position
        Observation.objects.filter(point=self.point,sample_index=10).delete()
        self.samples(10,1,values=[999999])
        evaluate_due(timezone.now()+timedelta(seconds=31))
        run=ForecastRun.objects.order_by('-id').first()
        self.assertEqual(run.status,'data_unchanged')
        self.assertEqual(run.data_position,last)
        self.assertEqual(ForecastEpisode.objects.count(),0)

    def test_model_from_previous_configuration_is_invalidated(self):
        self.install_persistence()
        ForecastTask.objects.filter(pk=self.task.pk).update(revision=2,horizon_samples=4)
        evaluate_due()
        self.task.refresh_from_db()
        self.assertIsNone(self.task.current_model_id)
        self.assertEqual(ForecastRun.objects.get().status,'awaiting_model')
        self.assertEqual(TrainingJob.objects.get().revision,2)

    def test_large_batch_advances_in_order_and_never_skips_short_anomaly(self):
        self.install_persistence(threshold=.5)
        evaluate_due()
        boundary = ForecastRun.objects.order_by('-id').first().pk
        self.samples(600,300,values=[20,30,40,40]+[40]*296)
        now=timezone.now()+timedelta(seconds=31)
        first=evaluate_due(now)
        self.assertEqual(first['runs'],100)
        self.assertEqual(ForecastRun.objects.order_by('-id').first().data_position['sample_index'],699)
        self.assertEqual(ForecastEpisode.objects.count(),1)
        self.assertEqual(evaluate_due(now)['runs'],100)
        self.assertEqual(evaluate_due(now)['runs'],100)
        positions=list(ForecastRun.objects.filter(task=self.task,id__gt=boundary).order_by('id').values_list('data_position',flat=True))
        self.assertEqual([position['sample_index'] for position in positions],list(range(600,900)))

    def test_corrupt_model_records_failed_check_and_does_not_block_other_tasks(self):
        model=self.install_persistence()
        ModelVersion.objects.filter(pk=model.pk).update(parameters={'kind':'invalid'})
        other=ForecastTask.objects.create(point=self.point,name='Other task',window_samples=600,lag_samples=6,horizon_samples=3)
        report=evaluate_due()
        self.assertEqual(report['tasks'],2)
        self.assertEqual(self.task.runs.get().status,'inference_error')
        self.assertEqual(other.runs.get().status,'awaiting_model')

    def test_time_only_historical_source_can_train_and_monitor(self):
        start=timezone.now()-timedelta(hours=2)
        for index,row in enumerate(Observation.objects.filter(point=self.point).order_by('sample_index')):
            row.observed_at=start+timedelta(seconds=index*5)
            row.sample_index=None
            row.save(update_fields=['observed_at','sample_index'])
        data=build_model(self.task,configuration(self.task))
        model=ModelVersion.objects.create(task=self.task,revision=1,configuration=configuration(self.task),**data)
        self.task.current_model=model
        self.task.save(update_fields=['current_model'])
        evaluate_due()
        latest=self.task.runs.order_by('-id').first()
        self.assertEqual(latest.status,'normal')
        self.assertIsNone(latest.data_position['sample_index'])
        self.assertIsNotNone(latest.forecast[0]['observed_at'])

    def test_live_future_timestamp_does_not_advance_cursor(self):
        self.source.nature='live'
        self.source.save(update_fields=['nature'])
        start=timezone.now()-timedelta(seconds=599*5)
        for index,row in enumerate(Observation.objects.filter(point=self.point).order_by('sample_index')):
            row.observed_at=start+timedelta(seconds=index*5)
            row.save(update_fields=['observed_at'])
        self.install_persistence()
        self.model.training_position={'observed_at':(start+timedelta(seconds=350*5)).isoformat(),'sample_index':350}
        self.model.save(update_fields=['training_position'])
        evaluate_due()
        self.task.refresh_from_db()
        cursor=self.task.last_observation_id
        self.samples(600,1,values=[100],observed_start=start+timedelta(days=1))
        evaluate_due(timezone.now()+timedelta(seconds=31))
        self.task.refresh_from_db()
        self.assertEqual(self.task.last_observation_id,cursor)
        self.assertEqual(self.task.runs.order_by('-id').first().status,'clock_skew')

    def test_retrained_model_cannot_inherit_forecast_from_old_configuration(self):
        self.install_persistence()
        evaluate_due()
        old_run=self.task.runs.order_by('-id').first()
        self.assertEqual(len(old_run.forecast),3)
        self.task.refresh_from_db()
        self.task.revision=2
        self.task.horizon_samples=4
        model=ModelVersion.objects.create(task=self.task,revision=2,algorithm='persistence',
            configuration=configuration(self.task),parameters={'kind':'persistence','horizon':4},
            report={},threshold=.5,interval_widths=[.5]*4,cadence_seconds=5,
            training_position={'sample_index':350,'observed_at':None},data_position=self.model.data_position)
        self.task.current_model=model
        self.task.save(update_fields=['revision','horizon_samples','current_model'])
        evaluate_due(timezone.now()+timedelta(seconds=31))
        run=self.task.runs.order_by('-id').first()
        self.assertEqual(run.model_id,model.pk)
        self.assertEqual(run.status,'data_unchanged')
        self.assertEqual(len(run.forecast),4)
        self.assertEqual(run.forecast[0]['sample_index'],600)
        self.assertIsNone(run.actual)
        self.assertIsNone(run.residual)
        self.assertFalse(run.anomalous)
        self.assertTrue(run.evidence['forecast_recomputed_without_scoring'])
        self.assertIsNone(run.evidence['forecast_origin_run_id'])

    def test_final_test_values_cannot_change_selection_scaling_or_calibration(self):
        first=build_model(self.task,configuration(self.task))
        # Alternate a large offset so every model family (level, delta, persistence) is hurt on the test span.
        for observation in Observation.objects.filter(point=self.point,sample_index__gte=525):
            observation.value=observation.value+(1000000. if observation.sample_index%2 else 0.)
            observation.save(update_fields=['value'])
        second=build_model(self.task,configuration(self.task))
        self.assertEqual(first['algorithm'],second['algorithm'])
        self.assertEqual(first['parameters'],second['parameters'])
        self.assertEqual(first['threshold'],second['threshold'])
        self.assertEqual(first['report']['candidate_metrics'],second['report']['candidate_metrics'])
        self.assertGreater(second['report']['test_metrics']['mae'],first['report']['test_metrics']['mae'])


class ExogenousForecastTests(TestCase):
    """The target follows the recent change of another point on the same asset (driver)."""
    def setUp(self):
        self.source = DataSource.objects.create(key='exo-series', name='Exo fixture', nature='public_measured', metadata={'sampling_interval_s': 5})
        self.asset = Asset.objects.create(source=self.source, key='unit', name='Unit')
        self.target = MeasurementPoint.objects.create(source=self.source, asset=self.asset, key='target', name='Target', unit='unknown')
        self.driver = MeasurementPoint.objects.create(source=self.source, asset=self.asset, key='driver', name='Driver', unit='unknown')
        other_asset = Asset.objects.create(source=self.source, key='other', name='Other unit')
        MeasurementPoint.objects.create(source=self.source, asset=other_asset, key='elsewhere', name='Elsewhere', unit='unknown')
        self.batch = ImportBatch.objects.create(source=self.source, idempotency_key='exo', payload_sha256='e'*64, method='test')
        rng = np.random.default_rng(7)
        driver = np.cumsum(rng.normal(0, 1, 700))
        target = np.zeros(700)
        for i in range(2, 700):
            target[i] = target[i-1]+.8*(driver[i-1]-driver[i-2])+rng.normal(0, .02)
        rows = []
        for point, values in ((self.driver, driver), (self.target, target+50)):
            rows += [Observation(point=point, batch=self.batch, identity=f'{point.key}:{i}', sample_index=i, raw_time=str(i),
                                 value=float(v), quality='good') for i, v in enumerate(values[:600])]
        Observation.objects.bulk_create(rows)
        self.future = (driver, target+50)
        self.task = ForecastTask.objects.create(point=self.target, name='Target', window_samples=600, lag_samples=6,
                                               horizon_samples=3, min_consecutive=2)

    def test_exogenous_candidate_uses_same_asset_points_and_wins(self):
        data = build_model(self.task, configuration(self.task))
        self.assertIn('ridge_exo', data['report']['candidate_metrics'])
        self.assertEqual(data['algorithm'], 'ridge_exo')
        self.assertEqual(data['parameters']['exogenous']['points'], ['driver'])
        self.assertEqual(data['parameters']['exogenous']['steps'], [1, 3])
        # Step one depends only on the driver's last change; later steps also need its future moves.
        self.assertLess(data['report']['test_metrics']['per_horizon_mae'][0], .2*data['report']['persistence_test_metrics']['per_horizon_mae'][0])
        self.assertLess(data['report']['test_metrics']['mae'], data['report']['persistence_test_metrics']['mae'])
        self.assertEqual(data['report']['exogenous']['fallback'], 'persistence_when_any_exogenous_value_missing')
        # Without exogenous values the model returns persistence, never a guess.
        self.assertEqual(predict(data['parameters'], [[1, 2, 3, 4, 5, 6]]).tolist(), [[6., 6., 6.]])
        self.assertEqual(predict(data['parameters'], [[1, 2, 3, 4, 5, 6]], [[np.nan]*2]).tolist(), [[6., 6., 6.]])

    def test_monitor_reads_exogenous_values_and_falls_back_when_missing(self):
        data = build_model(self.task, configuration(self.task))
        model = ModelVersion.objects.create(task=self.task, revision=self.task.revision, configuration=configuration(self.task), **data)
        self.task.current_model = model
        self.task.save(update_fields=['current_model'])
        evaluate_due()
        driver, target = self.future
        new = []
        for i in range(600, 606):
            new.append(Observation(point=self.target, batch=self.batch, identity=f'target:{i}', sample_index=i, raw_time=str(i), value=float(target[i]), quality='good'))
            if i != 603:   # the driver reading at 603 never arrives
                new.append(Observation(point=self.driver, batch=self.batch, identity=f'driver:{i}', sample_index=i, raw_time=str(i), value=float(driver[i]), quality='good'))
        Observation.objects.bulk_create(new)
        evaluate_due(timezone.now()+timedelta(seconds=31))
        used = {run.data_position['sample_index']: run.evidence.get('exogenous_used')
                for run in ForecastRun.objects.filter(data_position__sample_index__gte=600)}
        self.assertTrue(used[601])
        self.assertTrue(used[603])        # forecasting 603 uses readings up to 602
        self.assertFalse(used[604])       # needs the missing 603 driver reading
        run = ForecastRun.objects.get(data_position__sample_index=601)
        self.assertLess(run.residual, abs(target[601]-target[600]))


class TrainerRuntimeTests(SimpleTestCase):
    def test_duplicate_database_lock_and_stale_heartbeat(self):
        with tempfile.TemporaryDirectory() as directory,override_settings(OPERATIONS_RUNTIME_DIR=Path(directory)):
            self.assertEqual(trainer_snapshot()['status'],'unavailable')
            write_state('ready')
            self.assertEqual(trainer_snapshot()['status'],'ready')
            with trainer_lock(),self.assertRaises(ValueError):
                with trainer_lock():
                    pass
