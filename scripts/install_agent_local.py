"""Explicit additive local installation with verified backup and protected snapshots."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--install',action='store_true');parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if not args.install:raise ValueError('Explicit --install is required')
    out=args.output.resolve();out.mkdir(parents=True,exist_ok=False)
    os.environ.pop('BOILER_DATABASE_PATH',None)
    os.environ['BOILER_DB_CONFIG']=str(ROOT/'.local/database.json')
    os.environ.setdefault('DJANGO_SETTINGS_MODULE','config.settings')
    sys.path.insert(0,str(ROOT/'backend'))
    import django;django.setup()
    from django.db import connection
    from django.core.management import call_command
    from django.core.serializers.json import DjangoJSONEncoder
    from industrial.models import Observation
    from api.models import Experiment
    from forecasting.models import ModelVersion,ForecastTask,ForecastEpisode,TrainingJob
    from alerts.models import AlertEpisode
    from jobs.models import Job
    from assistant.models import AiCall,AgentCall,AgentRun
    from assistant.agent.options import load
    from operations.backup import create_backup
    assert connection.vendor=='mysql','Refuse non-MySQL primary installation'
    if Job.objects.filter(status__in=('queued','running')).exists() or TrainingJob.objects.filter(status__in=('queued','running')).exists():
        raise RuntimeError('Active business work; installation deferred without stopping it')
    provider=ROOT/'.local/deepseek.json'
    stat_before=provider.stat() if provider.exists() else None  # Metadata only, never read the provider file.
    def protected_snapshot():
        models=list(ModelVersion.objects.filter(task__point__source__key='zhejiang_boiler_2025').order_by('id').values())
        model_hash=hashlib.sha256(json.dumps(models,sort_keys=True,cls=DjangoJSONEncoder,separators=(',',':')).encode()).hexdigest()
        return {'original_observations':Observation.objects.filter(point__source__key='zhejiang_boiler_2025').count(),
            'experiments':Experiment.objects.count(),'rule_events':AlertEpisode.objects.count(),'forecast_events':ForecastEpisode.objects.count(),
            'model_sha256':model_hash,'task_models':list(ForecastTask.objects.filter(point__source__key='zhejiang_boiler_2025').order_by('id').values_list('id','current_model_id')),
            'old_ai_calls':AiCall.objects.count()}
    before=protected_snapshot();(out/'before.json').write_text(json.dumps(before,indent=2),encoding='utf-8')
    backup=create_backup(directory=ROOT/'backups/2026-10-23-agent-implementation/database')
    (out/'database-backup.json').write_text(json.dumps(backup,ensure_ascii=False,indent=2),encoding='utf-8')
    with (out/'migration.log').open('w',encoding='utf-8') as log:call_command('migrate','assistant',interactive=False,stdout=log)
    after=protected_snapshot();(out/'after.json').write_text(json.dumps(after,indent=2),encoding='utf-8')
    if before!=after:raise RuntimeError('Protected records changed; preserve evidence and investigate')
    assert not load()['agent_live_enabled']
    stat_after=provider.stat() if provider.exists() else None
    unchanged=(stat_before is None and stat_after is None) or stat_before and stat_after and (stat_before.st_size,stat_before.st_mtime_ns)==(stat_after.st_size,stat_after.st_mtime_ns)
    assert unchanged,'Provider configuration metadata changed concurrently'
    proof={'status':'installed_disabled','scope':'additive Agent tables; no provider calls or primary fixture tasks',
           'protected_snapshot_equal':True,'provider_config_metadata_unchanged':bool(unchanged),'provider_file_read':False,
           'primary_agent_runs':AgentRun.objects.count(),'primary_live_agent_calls':AgentCall.objects.filter(mode='live').count(),
           'old_ai_calls':AiCall.objects.count(),'backup_restore_rehearsed':False}
    (out/'verification.json').write_text(json.dumps(proof,indent=2),encoding='utf-8')
    print(json.dumps(proof))


if __name__=='__main__':main()
