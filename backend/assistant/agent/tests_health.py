"""Health and error queries on isolated records, with provider networking forbidden."""
from datetime import timedelta
import json
from pathlib import Path
import uuid
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from alerts import runtime as monitor_runtime
from forecasting import runtime as trainer_runtime
from forecasting.models import ForecastRun, TrainingJob
from industrial.models import DataSource, Asset, MeasurementPoint, Observation
from jobs.models import Job, WorkerState
from . import tests as fixture
from . import health
from .policy import AgentError, ToolContext
from .registry import execute, definitions
from .snapshots import encoded


class RuntimeToolsTest(TestCase):
    submit = fixture.AgentRunTest.submit
    finish_run = fixture.AgentRunTest.finish_run

    def setUp(self):
        fixture.AgentRunTest.setUp(self)
        runtime = override_settings(OPERATIONS_RUNTIME_DIR=Path(self.directory.name) / 'runtime')
        runtime.enable(); self.addCleanup(runtime.disable)
        monitor_runtime.write_state('ready')
        trainer_runtime.write_state('ready')
        WorkerState.objects.update_or_create(pk=1, defaults={'status': 'running', 'heartbeat_at': timezone.now(), 'pid': 999999})

    def calculation(self, owner=None, **updates):
        return Job.objects.create(owner=owner or self.operator, kind='simulation', status='failed',
            configuration={}, idempotency_key=uuid.uuid4().hex, payload_sha256='0' * 64,
            finished_at=updates.pop('finished_at', timezone.now()),
            error=updates.pop('error', {'code': 'calculation_failed', 'message': 'Private SECRET_TASK hostname=secret-host api_key=untrusted'}), **updates)

    def test_services_points_and_queues_use_current_records(self):
        self.calculation()
        report = execute('get_system_status', {'point_id': self.point.pk}, self.context)
        data = report['data']
        for name in ('monitor', 'trainer', 'calculation'):
            self.assertEqual(data['services'][name]['status'], 'ready')
        self.assertEqual(data['points'][0]['latest']['sample_index'], 159)
        self.assertEqual(data['points'][0]['forecast_tasks'][0]['task_id'], self.task.pk)
        self.assertIsNone(data['points'][0]['forecast_tasks'][0]['model_id'])
        self.assertEqual(data['calculation_queue']['counts']['failed'], 1)
        text = encoded(report).decode()
        for secret in ('999999', 'Private', 'SECRET_TASK', 'secret-host', 'hostname', 'api_key', 'database_identity', 'worker_token'):
            self.assertNotIn(secret, text)

    def test_old_missing_and_future_heartbeats_do_not_establish_readiness(self):
        for age in (60, -60):
            at = timezone.now() - timedelta(seconds=age)
            for runtime in (monitor_runtime, trainer_runtime):
                path = runtime.state_path()
                value = json.loads(path.read_text('utf-8'))
                value['heartbeat_at'] = at.isoformat()
                path.write_text(json.dumps(value), encoding='utf-8')
            WorkerState.objects.filter(pk=1).update(heartbeat_at=at)
            report = execute('get_system_status', {}, self.context)['data']
            self.assertTrue(all(value['status'] == 'unavailable' for value in report['services'].values()))
        monitor_runtime.state_path().unlink()
        self.assertEqual(execute('get_system_status', {}, self.context)['data']['services']['monitor']['status'], 'unavailable')

    def test_error_codes_are_allowlisted_and_not_raw_logs(self):
        monitor_runtime.write_state('degraded', 'evaluation_failed')
        trainer_runtime.write_state('degraded', 'Private hostname=secret-host')
        self.calculation(error={'code': 'Private secret-host', 'traceback': 'HIDDEN_INJECTION_ANSWER'})
        TrainingJob.objects.create(task=self.task, revision=self.task.revision, status='failed',
            error_code='insufficient_contiguous_data', finished_at=timezone.now())
        ForecastRun.objects.create(task=self.task, status='inference_error', scope='replay', evidence={'reason':'HIDDEN_INJECTION_ANSWER'})
        report = execute('get_error_summary', {}, self.context)
        codes = {record['code'] for record in report['data']['records']}
        self.assertEqual(codes, {'evaluation_failed', 'unspecified_error', 'insufficient_contiguous_data', 'inference_error'})
        for secret in ('Private', 'secret-host', 'HIDDEN_INJECTION_ANSWER', 'traceback', 'configuration', 'worker_pid'):
            self.assertNotIn(secret, encoded(report).decode())
        self.assertLessEqual(len(encoded(report)), 8192)

    def test_calculation_errors_and_queue_counts_are_owner_scoped(self):
        own = self.calculation()
        other = get_user_model().objects.create_user(username='health-other', is_staff=True)
        hidden = self.calculation(owner=other)
        report = execute('get_error_summary', {'service': 'calculation'}, self.context)['data']
        self.assertEqual([record['job_id'] for record in report['records']], [str(own.pk)])
        status = execute('get_system_status', {}, self.context)['data']
        self.assertEqual(status['calculation_queue']['counts']['failed'], 1)
        self.assertNotIn(str(hidden.pk), encoded(status).decode())
        admin = get_user_model().objects.create_user(username='health-admin', is_superuser=True)
        result = execute('get_error_summary', {'service': 'calculation'}, ToolContext(admin))['data']
        self.assertEqual(len(result['records']), 2)

    def test_recent_window_and_current_revision_are_explicit(self):
        self.calculation(finished_at=timezone.now() - timedelta(days=10))
        self.calculation(finished_at=timezone.now() + timedelta(days=1))
        TrainingJob.objects.create(task=self.task, revision=self.task.revision + 1, status='failed',
            error_code='training_failed', finished_at=timezone.now())
        result = execute('get_error_summary', {'hours': 1}, self.context)['data']
        self.assertEqual(len(result['records']), 1)
        self.assertFalse(result['records'][0]['current_revision'])
        result = execute('get_error_summary', {'service': 'calculation', 'hours': 1}, self.context)['data']
        self.assertEqual(result['records'], [])
        self.assertIn('not_proof', result['empty_means'])

    def test_source_point_scope_does_not_misattribute_calculation_failures(self):
        self.calculation()
        other_source = DataSource.objects.create(key='health-live', name='PRIVATE_SOURCE', nature='live')
        other_asset = Asset.objects.create(source=other_source, key='health-asset', name='PRIVATE_ASSET')
        other_point = MeasurementPoint.objects.create(source=other_source, asset=other_asset, key='health-point', name='PRIVATE_POINT')
        with self.assertRaisesRegex(AgentError, 'point_not_found'):
            execute('get_system_status', {'source_id': other_source.pk, 'point_id': self.point.pk}, self.context)
        result = execute('get_system_status', {'source_id': other_source.pk}, self.context)['data']
        self.assertEqual(result['points'][0]['point']['id'], other_point.pk)
        self.assertEqual(result['points'][0]['latest']['freshness'], 'no_data')
        result = execute('get_error_summary', {'point_id': self.point.pk}, self.context)['data']
        self.assertEqual(result['records'], [])
        self.assertEqual(result['calculation_scope'], 'excluded_when_point_or_source_selected')

    def test_history_is_not_marked_stale_and_live_missing_time_is_unknown(self):
        self.source.nature='public_measured'; self.source.save()
        report=execute('get_system_status', {'point_id':self.point.pk}, self.context)['data']
        self.assertEqual(report['points'][0]['latest']['freshness'], 'historical')
        self.source.nature='live'; self.source.save()
        self.assertEqual(execute('get_system_status', {}, self.context)['data']['points'][0]['latest']['freshness'], 'unknown_time')
        Observation.objects.filter(point=self.point).update(observed_at=timezone.now()-timedelta(minutes=10))
        self.assertEqual(execute('get_system_status', {}, self.context)['data']['points'][0]['latest']['freshness'], 'stale')
        self.source.enabled=False; self.source.save()
        self.assertEqual(execute('get_system_status', {}, self.context)['data']['points'][0]['latest']['freshness'], 'paused')

    def test_bounded_results_have_more_flag(self):
        for _ in range(12): self.calculation()
        report=execute('get_error_summary', {'limit':2}, self.context)
        self.assertEqual(len(report['data']['records']), 2)
        self.assertTrue(report['data']['has_more'])
        self.assertLessEqual(len(encoded(report)), 8192)

    def test_missing_forecast_task_is_reported_without_inventing_an_identifier(self):
        self.task.delete()
        result=execute('get_system_status', {'point_id':self.point.pk}, self.context)['data']
        self.assertEqual(result['points'][0]['forecast_task_count'],0)
        self.assertEqual(result['points'][0]['forecast_tasks'],[])
        row=self.finish_run(self.submit(message='为什么预测没更新？',event_context=''))
        self.assertEqual(row.status,'succeeded',row.validation)
        self.assertIn('尚无预测任务',json.dumps(row.final_answer,ensure_ascii=False))
        self.assertFalse(row.steps.filter(tool_name='get_forecast_status').exists())

    def test_new_tools_reject_public_viewer_and_unbounded_arguments(self):
        viewer=get_user_model().objects.create_user(username='health-viewer')
        for ctx in (ToolContext(public_only=True), ToolContext(viewer)):
            self.assertFalse(health.PRIVATE_TOOLS & {t['function']['name'] for t in definitions(ctx)})
            for name in health.PRIVATE_TOOLS:
                with self.assertRaisesRegex(AgentError, 'permission_denied'):
                    execute(name, {}, ctx)
        for name in health.PRIVATE_TOOLS:
            for arguments in ({'path':'logs'}, {'user_id':1}, {'limit':999}):
                with self.assertRaisesRegex(AgentError, 'invalid_arguments'):
                    execute(name, arguments, self.context)

    def test_queries_do_not_write_and_respect_the_read_deadline(self):
        from . import registry
        from .snapshots import readonly_deadline
        before = (Job.objects.count(), TrainingJob.objects.count(), ForecastRun.objects.count())
        for name in health.PRIVATE_TOOLS:
            execute(name, {}, self.context)
            self.assertEqual(before, (Job.objects.count(), TrainingJob.objects.count(), ForecastRun.objects.count()))
            with patch.object(registry, 'readonly_deadline', lambda: readonly_deadline(0)):
                with self.assertRaisesRegex(AgentError, 'tool_timeout'):
                    execute(name, {}, self.context)

    def test_three_language_diagnosis_queries_actual_state_and_has_citations(self):
        self.task.enabled=False; self.task.save()
        TrainingJob.objects.create(task=self.task, revision=self.task.revision, status='failed',
            error_code='training_failed', finished_at=timezone.now())
        for lang, question in [('zh','为什么预测没更新？'), ('en','Why is the forecast not updating?'),
                               ('ru','Почему прогноз не обновляется?')]:
            with self.subTest(language=lang), patch('assistant.config.load', side_effect=AssertionError('Do not read main key')):
                row=self.finish_run(self.submit(message=question, language=lang, event_context=''))
                self.assertEqual(row.status, 'succeeded', row.validation)
                names=set(row.steps.filter(kind='tool',status='succeeded').values_list('tool_name',flat=True))
                self.assertTrue({'get_system_status','get_forecast_status','get_measurements','get_error_summary'} <= names)
                answer=json.dumps(row.final_answer,ensure_ascii=False)
                self.assertIn(health.describe('training_failed', lang), answer)
                self.assertNotIn('training_failed', answer)
                error_data=row.steps.get(tool_name='get_error_summary').evidence.payload['data']
                self.assertIn('training_failed', [item['code'] for item in error_data['records']])
                self.assertTrue(all(item['citations'] for item in row.final_answer['observations']))

    def test_new_request_does_not_reuse_an_old_health_snapshot(self):
        first=self.finish_run(self.submit(message='检查当前系统状态',event_context=''))
        old=first.steps.get(tool_name='get_system_status').evidence.payload
        WorkerState.objects.filter(pk=1).update(status='stopped')
        self.task.enabled=False; self.task.save()
        second=self.finish_run(self.submit(message='检查当前系统状态',event_context='',
            conversation_id=first.conversation_id,parent_run_id=first.pk))
        self.assertEqual(second.status,'succeeded',second.validation)
        new=second.steps.get(tool_name='get_system_status').evidence.payload
        self.assertEqual(old['data']['services']['calculation']['status'],'ready')
        self.assertEqual(new['data']['services']['calculation']['status'],'unavailable')
        self.assertEqual(first.steps.get(tool_name='get_system_status').evidence.payload,old)

    def test_errors_only_route_reports_an_actual_saved_failure(self):
        job=self.calculation()
        row=self.finish_run(self.submit(message='查看近期错误摘要',event_context=''))
        self.assertEqual(row.status,'succeeded',row.validation)
        self.assertEqual(row.tool_calls,1)
        evidence=row.steps.get(tool_name='get_error_summary').evidence.payload
        self.assertEqual(evidence['data']['records'][0]['job_id'],str(job.pk))
        self.assertIn(health.describe('calculation_failed', 'zh'),json.dumps(row.final_answer,ensure_ascii=False))
        self.assertNotIn('calculation_failed',json.dumps(row.final_answer))
        self.assertEqual(row.steps.get(tool_name='get_error_summary').evidence.payload['data']['records'][0]['code'], 'calculation_failed')
