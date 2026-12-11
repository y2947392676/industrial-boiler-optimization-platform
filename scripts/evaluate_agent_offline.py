"""Create a new evaluation database; never use an existing or primary database."""
import argparse
import os
from pathlib import Path
import secrets
import sys

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    out=args.output.resolve();out.mkdir(parents=True,exist_ok=False)
    os.environ.update(BOILER_DATABASE_PATH=str(out/'isolated.sqlite3'),BOILER_RUNTIME_DIR=str(out/'run'),
        BOILER_SECRET_KEY=secrets.token_urlsafe(64),BOILER_AGENT_CLIENT='fake',BOILER_AGENT_OFFLINE_ISOLATED='1',
        BOILER_ASSISTANT_CONFIG=str(out/'no-provider.json'),BOILER_AGENT_POLICY=str(out/'policy.json'),DJANGO_SETTINGS_MODULE='config.settings')
    sys.path.insert(0,str(ROOT/'backend'))
    import django;django.setup()
    from django.core.management import call_command
    with (out/'migration.log').open('w',encoding='utf-8') as log:call_command('migrate',interactive=False,stdout=log)
    from industrial.models import DataSource,Asset,MeasurementPoint,ImportBatch,Observation
    from alerts.models import WarningRule,AlertEpisode
    from forecasting.models import ForecastTask
    source=DataSource.objects.create(key='evaluation',name='Synthetic evaluation fixture',nature='replay',metadata={'synthetic_faults':True,'public_agent_evidence':True})
    asset=Asset.objects.create(source=source,key='boiler',name='Fixture')
    point=MeasurementPoint.objects.create(source=source,asset=asset,key='steam_pressure',name='Fixture',unit='unknown')
    batch=ImportBatch.objects.create(source=source,idempotency_key='fixture',payload_sha256='0'*64,method='test')
    Observation.objects.bulk_create([Observation(point=point,batch=batch,identity=f'i:{i}',sample_index=i,value=float(i),quality='good') for i in range(160)])
    rule=WarningRule.objects.create(point=point,name='Fixture',kind='missing')
    episode=AlertEpisode.objects.create(rule=rule,source=source,asset=asset,point=point,scope='replay',trigger_key='i:120',
        trigger_position={'sample_index':120},last_position={'sample_index':120},rule_snapshot={'kind':'missing'})
    ForecastTask.objects.create(point=point,name='Fixture',enabled=False)
    from assistant.agent_eval.runner import evaluate
    report=evaluate(out,f'rule:{episode.pk}')
    print(f"Fake mechanism checks: {report['mechanism_passed']}/{report['cases']}; exact replay: {report['replayed_client_requests']}; live requests: {report['live_requests']}")


if __name__=='__main__':main()
