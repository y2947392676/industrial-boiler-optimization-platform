"""Regression checks for independently reproduced system-audit failures."""
import json
from datetime import datetime,timedelta,timezone as utc
from unittest.mock import Mock,patch
from django.test import TestCase
from django.utils import timezone
from django.contrib.auth import get_user_model
from alerts.models import AlertEpisode
from forecasting.models import ForecastTask,ForecastRun,ForecastEpisode
from assistant.models import AiAnalysis,AgentRun,AgentEvidence
from assistant.agent import options,service
from assistant.agent import tests as agent_fixture
from assistant.agent.registry import execute,definitions
from assistant.agent.policy import AgentError
from assistant.agent.answer import validate_answer,check_numbers
from assistant.agent.snapshots import encoded,digest
from assistant.agent.client import request_payload
from assistant.agent.prompts import FINISH


class AuditRepairTests(TestCase):
    setUp=agent_fixture.AgentRunTest.setUp
    submit=agent_fixture.AgentRunTest.submit

    def test_legacy_live_analysis_cannot_be_read_without_event_visibility(self):
        self.source.nature='live';self.source.save(update_fields=['nature'])
        AiAnalysis.objects.create(event_type='rule',episode_id=self.episode.pk,status='succeeded',
            response={'observations':[]},evidence_pack={'event':{'trigger':{'value':77}}})
        path='/api/assistant/analyses/?event=rule:'+str(self.episode.pk)
        self.assertEqual(self.client.get(path).status_code,404)
        self.client.force_login(self.operator)
        self.assertEqual(len(self.client.get(path).json()['analyses']),1)
        self.client.logout()
        self.source.nature='replay';self.source.save(update_fields=['nature'])
        self.assertEqual(len(self.client.get(path).json()['analyses']),1)
        self.assertEqual(self.client.get('/api/assistant/analyses/?event=rule:999999').status_code,404)

    def test_invalid_event_context_rejected_before_any_run_is_created(self):
        self.client.force_login(self.operator)
        for value in (False,[],{},0,None):
            with self.subTest(value=value):
                reply=self.client.post('/api/assistant/agent/runs/',json.dumps({'message':'核对证据','request_key':'bad-event','event_context':value}),content_type='application/json')
                self.assertEqual(reply.status_code,400)
        self.assertEqual(AgentRun.objects.count(),0)

    def test_large_observation_offset_is_client_error(self):
        for offset in ('9'*42,'-1','nan'):
            reply=self.client.get('/api/industrial/observations/',{'source':self.source.key,'point':self.point.key,'offset':offset})
            self.assertEqual(reply.status_code,400)
            self.assertEqual(reply.json()['error'],'invalid_pagination')

    def test_daily_run_cap_without_mysql_timezone_conversion(self):
        fixed=datetime(2026,10,23,21,1,tzinfo=utc.utc) # October 24 in Moscow.
        with patch('django.utils.timezone.now',return_value=fixed),patch('assistant.agent.options.load',return_value={**options.DEFAULT,'daily_run_cap':2}):
            old=self.submit();AgentRun.objects.filter(pk=old.pk).update(status='succeeded',created_at=fixed-timedelta(hours=2))
            for _ in range(2):
                row=self.submit();AgentRun.objects.filter(pk=row.pk).update(status='succeeded')
            with self.assertRaisesRegex(AgentError,'daily_run_cap'):self.submit()
        # This test also runs on the dedicated MySQL backend with no timezone tables.
        self.assertEqual(AgentRun.objects.count(),3)

    def test_new_heartbeat_during_query_is_ready_but_future_clock_is_not(self):
        from assistant.agent import health
        def heartbeat():return {'status':'ready','heartbeat_at':timezone.now().isoformat()}
        with patch.object(health,'monitor_snapshot',side_effect=heartbeat),patch.object(health,'trainer_snapshot',side_effect=heartbeat):
            result=execute('get_system_status',{},self.context)['data']
        for key in ('monitor','trainer'):self.assertEqual(result['services'][key]['status'],'ready')
        now=timezone.now()
        self.assertEqual(health.service_projection({'status':'ready','heartbeat_at':(now+timedelta(seconds=10)).isoformat()},now,set(),15)['status'],'unavailable')

    def test_full_payload_exceeding_budget_does_not_call_client(self):
        row=self.submit(event_context='');service.initialize(row)
        row.messages.append({'role':'user','content':'a'*(49000-len(encoded(row.messages))-30)})
        row.save(update_fields=['messages'])
        self.assertLess(len(encoded(row.messages)),options.DEFAULT['max_input_bytes'])
        self.assertGreater(len(encoded(request_payload({'model':'OFFLINE_FIXTURE'},row.messages,definitions(self.context)+[FINISH]))),options.DEFAULT['max_input_bytes'])
        client=Mock();service.advance(row,client)
        row.refresh_from_db();client.assert_not_called()
        self.assertEqual((row.status,row.error_code,row.model_requests),('limit_reached','context_limit',0))

    def test_unknown_unit_rejected_in_english_russian_and_chinese(self):
        for text in ('Pressure is 11.1 kPa','Pressure is 11.1 Pa','Давление 11.1 кПа','压力为11.1千帕','Pressure is 11.1 mPa','Temperature is 11.1 ° C'):
            self.assertIn('unit_not_cited',check_numbers(text,[11.1]),text)
        self.assertEqual(check_numbers('Pressure is 11.1 kPa',[11.1,'kPa']),[])
        self.assertEqual(check_numbers('Давление 11.1 МПа',[11.1,'MPa']),[])
        self.assertEqual(check_numbers('温度11.1摄氏度',[11.1,'degC']),[])

    def test_unit_must_be_an_actual_cited_scalar(self):
        row=self.submit(event_context='');service.initialize(row)
        payload=execute('get_measurements',{'point_id':self.point.pk,'start_index':110,'count':1},self.context)
        trace=service.step(row,'tool',tool_name='get_measurements')
        AgentEvidence.objects.create(step=trace,payload=payload,sha256=digest(payload))
        answer={'summary':'记录仍需人工核对。','observations':[{'text':'压力为11.1 kPa。','citations':[{'step':trace.index,'path':'data.observations[0].value'}]}],
          'possible_causes':[],'checks':[],'limitations':['历史回放含人工合成故障。'],'pending_actions':[]}
        self.assertIn('unit_not_cited',validate_answer(answer,row)['errors'])

    def test_combined_list_includes_newer_forecast_and_reports_more(self):
        for i in range(12):
            AlertEpisode.objects.create(rule=self.rule,source=self.source,asset=self.asset,point=self.point,scope='replay',trigger_key='audit-'+str(i))
        task=ForecastTask.objects.create(point=self.point,name='Synthetic forecast')
        run=ForecastRun.objects.create(task=task,status='anomaly',scope='replay',anomalous=True)
        forecast=ForecastEpisode.objects.create(task=task,source=self.source,asset=self.asset,point=self.point,trigger_run=run,last_run=run)
        result=execute('list_events',{'limit':10},self.context)['data']
        self.assertEqual(result['events'][0]['event'],'forecast:'+str(forecast.pk))
        self.assertTrue(result['has_more'])
        explicit=execute('list_events',{'limit':10,'kind':'forecast'},self.context)['data']
        self.assertFalse(explicit['has_more'])
