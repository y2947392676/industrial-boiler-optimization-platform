"""Exact request replay. Synthetic records never become live model evidence."""
import json
from pathlib import Path
from django.conf import settings
from .snapshots import digest,encoded
from .policy import AgentError,SENSITIVE


def request_value(configuration,messages,tools):
    return {'model':configuration.get('model','OFFLINE_FIXTURE'),'messages':messages,'tools':tools,
            'thinking':False,'format':'native-tools-v1'}


class RecordingClient:
    def __init__(self,client,path,origin='synthetic_fake'):
        self.client,self.path,self.origin=client,Path(path),origin
        self.path.parent.mkdir(parents=True,exist_ok=True)

    def __call__(self,configuration,messages,tools):
        result=self.client(configuration,messages,tools)
        request=request_value(configuration,messages,tools)
        if SENSITIVE.search(encoded(result).decode()):raise AgentError('recording_contains_sensitive_output')
        response={'message':result['message'],'usage':result.get('usage',{})}
        record={'version':1,'origin':self.origin,'request':request,'request_sha256':digest(request),
                'response':response,'response_sha256':digest(response)}
        with self.path.open('a',encoding='utf-8') as stream:stream.write(json.dumps(record,ensure_ascii=False)+'\n')
        return result


class ReplayClient:
    def __init__(self,path):
        self.records={}
        for line in Path(path).read_text('utf-8').splitlines():
            row=json.loads(line)
            if row.get('version')!=1 or digest(row['request'])!=row['request_sha256'] or digest(row['response'])!=row.get('response_sha256'):raise AgentError('replay_integrity_failed')
            key=row['request_sha256']
            if key in self.records and self.records[key]!=row['response']:raise AgentError('ambiguous_replay')
            self.records[key]=row['response']

    @classmethod
    def from_settings(cls):
        path=getattr(settings,'AGENT_REPLAY_PATH',None)
        if not path:raise AgentError('replay_path_required')
        return cls(path)

    def __call__(self,configuration,messages,tools):
        key=digest(request_value(configuration,messages,tools))
        if key not in self.records:raise AgentError('replay_miss')
        return json.loads(json.dumps(self.records[key],ensure_ascii=False))
