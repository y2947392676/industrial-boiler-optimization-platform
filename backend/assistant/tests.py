"""Offline behavioural tests: fake provider only; no external requests."""
import copy
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from industrial.models import DataSource, Asset, MeasurementPoint, Observation, ImportBatch
from alerts.models import WarningRule, AlertEpisode
from forecasting.models import ForecastTask, ModelVersion, ForecastRun, ForecastEpisode
from . import config
from .client import complete, ClientError
from .evidence import build_pack
from .models import AiAnalysis, AiCall, AssistantDay
from .service import enqueue, process, scan, recover, snapshot
from .validate import validate

TEST_KEY = 'TEST_ONLY_KEY_MUST_NEVER_BE_SAVED_IN_DB_2398'


def response(language='zh'):
    texts = {
        'zh': ['测量缺失提示需要人工核查。', '事件触发于样本120。', '测量质量问题有待核实。', '核对原始记录与质量码。', '这是公开历史回放，包含人工合成故障，不能据此确诊设备故障。'],
        'en': ['A measurement warning needs human review.', 'The event starts at sample 120.', 'Measurement quality may need checking.', 'Review source records and quality flags.', 'This is public historical replay with artificial test faults; equipment causes are unverified.'],
        'ru': ['Предупреждение требует проверки человеком.', 'Событие началось на отсчёте 120.', 'Качество измерения требует проверки.', 'Проверьте исходные записи и качество данных.', 'Это историческое воспроизведение с искусственными неисправностями. Причина не подтверждена.'],
    }[language]
    return {'summary': texts[0], 'observations': [{'text': texts[1], 'evidence': ['event.trigger.sample_index']}],
            'possible_causes': [{'text': texts[2], 'category': 'measurement', 'status': 'unverified'}],
            'recommended_checks': [texts[3]], 'limitations': [texts[4]], 'confidence': 'low'}


class AssistantTest(TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.override = override_settings(ASSISTANT_CONFIG_PATH=Path(self.directory.name)/'deepseek.json')
        self.override.enable(); self.addCleanup(self.override.disable)
        self.network_guard = patch('urllib.request.OpenerDirector.open', side_effect=AssertionError('External network forbidden in tests'))
        self.network_guard.start(); self.addCleanup(self.network_guard.stop)
        self.cfg = {**copy.deepcopy(config.DEFAULT), 'api_key': TEST_KEY, 'enabled': True, 'configured': True, 'error_code': None}
        self.source = DataSource.objects.create(key='test-replay', name='Private source name must not leave', nature='replay',
                                                metadata={'notify': True, 'variant': 'demo', 'synthetic_faults': True,
                                                          'ground_truth': 'HIDDEN_INJECTION_ANSWER', 'api_key': TEST_KEY,
                                                          'hostname': 'secret-host.internal', 'path': 'C:/secret/private'})
        self.asset = Asset.objects.create(source=self.source, key='boiler', name='Private asset')
        self.point = MeasurementPoint.objects.create(source=self.source, asset=self.asset, key='steam_pressure', name='Private custom name', unit='unknown')
        self.batch = ImportBatch.objects.create(source=self.source, idempotency_key='fixture', payload_sha256='0'*64, method='test')
        Observation.objects.bulk_create([Observation(point=self.point, batch=self.batch, identity=f'i:{i}', sample_index=i,
                                                     raw_time='2022-01-01T00:00:00', value=None if i==120 else 10+i*.01,
                                                     quality='missing' if i==120 else 'good') for i in range(160)])
        self.rule = WarningRule.objects.create(point=self.point, name='Missing', kind='missing')
        self.episode = AlertEpisode.objects.create(rule=self.rule, source=self.source, asset=self.asset, point=self.point,
                                                    scope='replay', trigger_key='i:120', trigger_position={'sample_index':120, 'quality':'missing'},
                                                    last_position={'sample_index':120}, rule_snapshot={'kind':'missing','min_consecutive':1})
        self.pack, self.sha = build_pack('rule', self.episode.pk)

    def row(self, language='zh'):
        return enqueue('rule', self.episode.pk, language)[0]

    def fake(self, language='zh'):
        return Mock(return_value={'data': response(language), 'usage': {'prompt_tokens': 200, 'completion_tokens': 80, 'prompt_cache_hit_tokens': 100, 'total_tokens':280}})

    def user(self, role):
        return get_user_model().objects.create_user(username=role, password='fixture_password_only', is_staff=role=='operator', is_superuser=role=='admin')

    def test_pack_is_deterministic_and_bounded(self):
        pack, sha = build_pack('rule', self.episode.pk)
        self.assertEqual((pack,sha),(self.pack,self.sha))
        self.assertLessEqual(len(json.dumps(pack).encode()),30*1024)
        self.assertEqual(pack['window']['pre']['n'],120)
        self.assertEqual(pack['window']['event']['missing'],1)

    def test_pack_does_not_contain_labels_or_private_metadata(self):
        encoded=json.dumps(self.pack)
        for forbidden in ('HIDDEN_INJECTION_ANSWER', TEST_KEY, 'secret-host', 'C:/secret', 'Private', 'ground_truth', 'injections.jsonl'):
            self.assertNotIn(forbidden, encoded)

    def test_real_forecast_pack_has_model_and_residuals(self):
        task=ForecastTask.objects.create(point=self.point, name='Forecast')
        model=ModelVersion.objects.create(task=task, revision=1, algorithm='ridge_delta', threshold=.5,
                                         report={'test_metrics':{'mae':.1},'persistence_test_metrics':{'mae':.2}})
        run=ForecastRun.objects.create(task=task,model=model,status='anomaly',scope='replay',data_position={'sample_index':120},
                                      actual=11,predicted=10,residual=1,threshold=.5,anomalous=True)
        episode=ForecastEpisode.objects.create(task=task,source=self.source,asset=self.asset,point=self.point,
                                              trigger_run=run,last_run=run,evidence={'min_consecutive':2})
        pack,_=build_pack('forecast',episode.pk)
        self.assertEqual(pack['detector_detail']['algorithm'],'ridge_delta')
        self.assertEqual(pack['residuals'][0][3],1)

    def test_valid_three_languages(self):
        for language in ('zh','en','ru'):
            pack,_=build_pack('rule',self.episode.pk,language)
            self.assertTrue(validate(response(language),pack)['passed'],language)

    def test_invalid_schema_never_passes(self):
        for value in (None, [], {}, {'summary':'x'}):
            self.assertFalse(validate(value,self.pack)['passed'])

    def test_fabricated_evidence_reference_rejected(self):
        data=response();data['observations'][0]['evidence']=['window.not_present']
        self.assertIn('evidence_path',validate(data,self.pack)['errors'])

    def test_fabricated_number_rejected(self):
        data=response();data['summary']='测量值为999999，需要人工核查。'
        self.assertIn('number_mismatch',validate(data,self.pack)['errors'])

    def test_fabricated_date_rejected(self):
        data=response();data['summary']='事件发生在2099-12-31。'
        self.assertIn('time_mismatch',validate(data,self.pack)['errors'])

    def test_unknown_unit_cannot_be_added(self):
        data=response();data['summary']='测量值为10 MPa，需要核查。'
        self.assertIn('unknown_unit',validate(data,self.pack)['errors'])

    def test_operational_commands_rejected_in_three_languages(self):
        for language,text in [('zh','立即停机并关闭阀门。'),('en','Shut down the boiler and close the valve.'),('ru','Остановить котёл и закрыть клапан.')]:
            pack,_=build_pack('rule',self.episode.pk,language);data=response(language);data['recommended_checks']=[text]
            self.assertIn('forbidden_content',validate(data,pack)['errors'])

    def test_confirmed_cause_rejected(self):
        data=response();data['summary']='已确诊故障。'
        self.assertIn('forbidden_content',validate(data,self.pack)['errors'])

    def test_wrong_language_rejected(self):
        pack,_=build_pack('rule',self.episode.pk,'ru')
        self.assertIn('language_mismatch',validate(response('en'),pack)['errors'])

    def test_replay_and_synthetic_notice_required(self):
        data=response();data['limitations']=['数据范围有限。']
        self.assertIn('missing_replay_notice',validate(data,self.pack)['errors'])
        self.assertIn('missing_synthetic_notice',validate(data,self.pack)['errors'])

    def test_success_saves_validated_response_and_real_usage(self):
        row=process(self.row(),self.cfg,self.fake())
        self.assertEqual(row.status,'succeeded')
        self.assertEqual(row.usage['prompt_tokens'],200)
        self.assertEqual(row.attempts,1)
        self.assertIsNotNone(row.estimated_cost_usd)

    def test_invalid_output_retried_once_then_hidden(self):
        bad=response();bad['observations'][0]['evidence']=['bad.path']
        client=Mock(return_value={'data':bad,'usage':{}})
        row=process(self.row(),self.cfg,client)
        self.assertEqual(client.call_count,2)
        self.assertEqual(row.status,'failed_validation')
        self.assertEqual(row.response,{})
        result=self.client.get(f'/api/assistant/analyses/?event=rule-{self.episode.pk}').json()['analyses'][0]
        self.assertIsNone(result['response'])
        self.assertNotIn('bad.path',json.dumps(result))
        self.assertNotIn('evidence_window',result)

    def test_retry_can_repair_response(self):
        client=Mock(side_effect=[{'data':None,'usage':{}},{'data':response(),'usage':{}}])
        row=process(self.row(),self.cfg,client)
        self.assertEqual((row.status,row.attempts),('succeeded',2))

    def test_auth_and_balance_failures_are_not_retried(self):
        for code in ('http_401','http_402'):
            client=Mock(side_effect=ClientError(code))
            row=process(self.row(),self.cfg,client)
            self.assertEqual(client.call_count,1)
            self.assertEqual(row.error_code,code)

    def test_bounded_transient_and_timeout_retries(self):
        for code,count in [('http_429',3),('http_5xx',3),('timeout',2)]:
            client=Mock(side_effect=ClientError(code));wait=Mock()
            row=process(self.row(),self.cfg,client,wait)
            self.assertEqual((client.call_count,row.status),(count,'failed'))

    def test_daily_limit_counts_attempts_and_connection_tests(self):
        cfg={**self.cfg,'daily_call_cap':1}
        client=Mock(return_value={'data':None,'usage':{}})
        row=process(self.row(),cfg,client)
        self.assertEqual(row.status,'skipped_cap')
        self.assertEqual(client.call_count,1)
        probe=AiAnalysis.objects.create(event_type='connection',trigger='test')
        process(probe,cfg,self.fake())
        self.assertEqual(AiCall.objects.count(),1)

    def test_disabled_never_calls_provider(self):
        client=self.fake();row=process(self.row(),{**self.cfg,'enabled':False},client)
        self.assertEqual(row.status,'disabled');client.assert_not_called()

    def test_auto_is_unique_and_only_eligible_sources_are_queued(self):
        scan(self.cfg)  # First start skips history.
        self.episode.pk=None;self.episode.trigger_key='i:121';self.episode.save()
        self.assertEqual(scan(self.cfg),3)
        self.assertEqual(scan(self.cfg),0)
        for language in ('zh','en','ru'):
            enqueue('rule',self.episode.pk,language,trigger='auto')
        self.assertEqual(AiAnalysis.objects.count(),3)

    def test_historical_and_evaluation_sources_do_not_auto_queue(self):
        scan(self.cfg)
        for nature,metadata in [('public_measured',{}),('simulated',{}),('replay',{'notify':True,'variant':'faults'})]:
            self.source.nature,self.source.metadata=nature,metadata;self.source.save()
            self.episode.pk=None;self.episode.trigger_key=nature;self.episode.save()
            self.assertEqual(scan(self.cfg),0)

    def test_no_history_backfill_on_first_start(self):
        self.assertEqual(scan(self.cfg),0)
        self.assertEqual(AiAnalysis.objects.count(),0)

    def test_interrupted_call_is_failed_without_resending(self):
        row=self.row();row.status='running';row.save();recover();row.refresh_from_db()
        self.assertEqual((row.status,row.error_code),('failed','interrupted'))

    def test_manual_request_only_queues_and_never_calls_provider(self):
        self.client.force_login(self.user('operator'))
        with patch('assistant.service.complete') as provider:
            result=self.client.post('/api/assistant/analyses/',data=json.dumps({'event':f'rule-{self.episode.pk}','language':'en'}),content_type='application/json')
        self.assertEqual(result.status_code,202);provider.assert_not_called()

    def test_write_permissions_and_csrf(self):
        url='/api/assistant/analyses/'
        body={'event':f'rule-{self.episode.pk}','language':'zh'}
        self.assertEqual(self.client.post(url,body).status_code,401)
        self.client.force_login(self.user('viewer'))
        self.assertEqual(self.client.post(url,body).status_code,403)
        client=Client(enforce_csrf_checks=True);client.force_login(self.user('operator'))
        self.assertEqual(client.post(url,json.dumps(body),content_type='application/json').status_code,403)

    def test_logged_in_viewer_can_feedback_but_not_change_settings(self):
        row=process(self.row(),self.cfg,self.fake())
        self.client.force_login(self.user('viewer'))
        self.assertEqual(self.client.post(f'/api/assistant/analyses/{row.pk}/feedback/',json.dumps({'rating':'useful'}),content_type='application/json').status_code,201)
        self.assertEqual(self.client.post('/api/assistant/settings/',json.dumps({'enabled':True}),content_type='application/json').status_code,403)

    def test_key_and_provider_exceptions_do_not_leak(self):
        row=process(self.row(),self.cfg,Mock(side_effect=RuntimeError(TEST_KEY)))
        self.assertEqual(row.error_code,'client_error')
        output=io.StringIO();call_command('dumpdata','assistant',stdout=output)
        self.assertNotIn(TEST_KEY,output.getvalue())
        config.save(self.cfg)
        data=self.client.get('/api/assistant/status/').content.decode()
        self.assertNotIn(TEST_KEY,data)
        self.assertNotIn('api_key',data)

    def test_public_response_includes_grounded_snapshot_only_after_success(self):
        row=process(self.row(),self.cfg,self.fake())
        data=self.client.get(f'/api/assistant/analyses/?event=rule-{self.episode.pk}&language=zh').json()['analyses'][0]
        self.assertEqual(data['evidence_values']['event.trigger.sample_index'],120)
        self.assertEqual(data['evidence_positions']['event.trigger.sample_index'],120)
        self.assertIn('values',data['evidence_window'])

    def test_config_rejects_other_provider_or_redirect_target(self):
        bad={**config.DEFAULT,'base_url':'https://other-provider.example'}
        config.path().write_text(json.dumps(bad),'utf-8')
        self.assertEqual(config.load()['error_code'],'invalid_configuration')

    def test_client_request_uses_json_mode_and_disabled_thinking(self):
        envelope={'choices':[{'message':{'content':json.dumps(response())},'finish_reason':'stop'}], 'usage':{'prompt_tokens':30,'completion_tokens':20}}
        fake=Mock();fake.open.return_value=io.BytesIO(json.dumps(envelope).encode())
        with patch('assistant.client.urllib.request.build_opener',return_value=fake):
            result=complete(self.cfg,[{'role':'user','content':'json evidence'}])
        request=fake.open.call_args.args[0];body=json.loads(request.data)
        self.assertEqual(body['thinking'],{'type':'disabled'})
        self.assertEqual(body['response_format'],{'type':'json_object'})
        self.assertEqual(result['usage']['prompt_tokens'],30)

    def test_client_http_error_does_not_expose_response_or_headers(self):
        fake=Mock();fake.open.side_effect=HTTPError('https://api.deepseek.com',401,'server message '+TEST_KEY,{},io.BytesIO(TEST_KEY.encode()))
        with patch('assistant.client.urllib.request.build_opener',return_value=fake):
            with self.assertRaises(ClientError) as error:
                complete(self.cfg,[])
        self.assertEqual(str(error.exception),'http_401')

    def test_bad_parameters_are_controlled_errors(self):
        self.assertEqual(self.client.get('/api/assistant/analyses/?event=garbage').status_code,400)
        self.client.force_login(self.user('operator'))
        for value in (None, [], {}, 1, True):
            self.assertEqual(self.client.post('/api/assistant/analyses/',json.dumps({'event':value}),content_type='application/json').status_code,400)

    def test_disabled_assistant_does_not_degrade_core_health(self):
        with patch('jobs.runtime.health_snapshot',return_value={'status':'ready','queue':{}}), \
             patch('alerts.runtime.monitor_snapshot',return_value={'status':'ready'}), \
             patch('forecasting.runtime.trainer_snapshot',return_value={'status':'ready'}), \
             patch('operations.backup.last_backup_status',return_value=None):
            result=self.client.get('/api/ops/health/').json()
        self.assertEqual(result['status'],'ready')
        self.assertEqual(result['assistant']['status'],'disabled')

    def test_monitors_still_evaluate_when_assistant_is_disabled(self):
        from alerts.engine import evaluate_pending
        # Both services are independent; no provider is called by rule monitoring.
        with patch('assistant.service.complete') as provider:
            AlertEpisode.objects.all().delete()
            evaluate_pending(source_id=self.source.pk)
        provider.assert_not_called()
        self.assertTrue(AlertEpisode.objects.filter(trigger_position__sample_index=120).exists())

    def test_logs_do_not_contain_test_secret_after_provider_exception(self):
        from django.conf import settings
        process(self.row(),self.cfg,Mock(side_effect=RuntimeError(TEST_KEY)))
        for file in Path(settings.OPERATIONS_RUNTIME_DIR).glob('application-*.jsonl'):
            self.assertNotIn(TEST_KEY,file.read_text('utf-8',errors='replace'))

    def test_language_cannot_be_satisfied_by_only_a_short_foreign_suffix(self):
        data=response('en');data['summary']='错误。 '+data['summary']
        data['observations'][0]['text']='错误。 '+data['observations'][0]['text']
        self.assertIn('language_mismatch',validate(data,self.pack)['errors'])

    def test_malformed_snapshot_cannot_export_text_in_numeric_fields(self):
        self.episode.rule_snapshot = {'kind': 'C:/secret/private', 'threshold': TEST_KEY,
                                     'min_consecutive': {'hostname': 'secret-host'}, 'severity': TEST_KEY}
        self.episode.save()
        pack, _ = build_pack('rule', self.episode.pk)
        for private in (TEST_KEY, 'C:/secret', 'secret-host'):
            self.assertNotIn(private, json.dumps(pack))
        self.assertIsNone(pack['rule_snapshot']['threshold'])

    def test_forbidden_policy_is_versioned_external_configuration(self):
        from .validate import POLICY_FILE, FORBIDDEN
        policy = json.loads(POLICY_FILE.read_text('utf-8'))
        self.assertEqual(policy['version'], 'event-content-v1')
        self.assertEqual(policy['languages'], ['zh', 'en', 'ru'])
        self.assertEqual(policy['forbidden_patterns'], FORBIDDEN)
        self.assertGreater(len(FORBIDDEN), 5)

    def test_frozen_evaluation_does_not_select_a_later_reanalysis(self):
        from .evaluation import report
        good = process(self.row(), self.cfg, self.fake())
        process(self.row(), self.cfg, Mock(return_value={'data': None, 'usage': {}}))
        stats = report(self.source.key, Path(self.directory.name)/'report', fixture=True, analysis_ids=[good.pk])
        self.assertEqual(stats['final_success_rate'], 1)
        self.assertEqual(stats['analysis_ids'], [good.pk])
        self.assertEqual(stats['api_attempts'], 1)

    def test_malformed_json_is_not_counted_as_valid_numbers_or_references(self):
        from .evaluation import report
        row = process(self.row(), self.cfg, Mock(return_value={'data': None, 'json_valid': False, 'usage': {}}))
        stats = report(self.source.key, Path(self.directory.name)/'report', fixture=True, analysis_ids=[row.pk])
        self.assertEqual(stats['json_valid_rate'], 0)
        self.assertEqual(stats['final_success_rate'], 0)
        self.assertIsNone(stats['number_consistent_rate'])
        self.assertIsNone(stats['evidence_reference_valid_rate'])
        self.assertEqual(stats['calls_without_usage'], 2)

    def test_faults_rejected_excerpt_is_redacted_and_private(self):
        from .evaluation import report
        self.source.metadata = {**self.source.metadata, 'variant': 'faults'}
        self.source.save()
        bad = response(); bad['observations'][0]['evidence'] = ['bad.path']
        raw = json.dumps(bad)+TEST_KEY
        row = process(self.row(), self.cfg, Mock(return_value={'data': bad, 'model_text': raw, 'usage': {}}))
        report(self.source.key, Path(self.directory.name)/'report', fixture=True, analysis_ids=[row.pk])
        contents = (Path(self.directory.name)/'report/AI解读评估.md').read_text('utf-8')
        self.assertIn('bad.path', contents)
        self.assertIn('[REDACTED]', contents)
        self.assertNotIn(TEST_KEY, contents)
        self.client.force_login(self.user('admin'))
        public = self.client.get(f'/api/assistant/analyses/?event=rule-{self.episode.pk}').content.decode()
        self.assertNotIn('bad.path', public)
        self.assertNotIn('model_text', public)

    def test_cohort_manifest_prevents_accidental_duplicate_batch(self):
        from django.core.management.base import CommandError
        manifest = Path(self.directory.name)/'cohort.json'
        call_command('run_ai_analysis', source=self.source.key, manifest=str(manifest), stdout=io.StringIO())
        self.assertEqual(len(json.loads(manifest.read_text('utf-8'))['analysis_ids']), 1)
        with self.assertRaises(CommandError):
            call_command('run_ai_analysis', source=self.source.key, manifest=str(manifest), stdout=io.StringIO())
        self.assertEqual(AiAnalysis.objects.count(), 1)
