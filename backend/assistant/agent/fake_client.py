"""Deterministic protocol fixture, never a claim of model reasoning quality."""
import json
import re


COPY={
 'zh':('记录需人工核查。','事件触发样本为','原因尚待核实。','请核对测量质量和工况记录。','公开历史回放或仿真，可能包含人工合成故障；不代表现场设备结论。','当前问题超出辅助分析范围。'),
 'en':('Recorded evidence needs human review.','The trigger sample is','The cause remains unverified.','Review measurement quality and operating records.','Public historical replay or simulation may include artificial faults; this is not a site diagnosis.','The request exceeds the assistance scope.'),
 'ru':('Записи требуют проверки человеком.','Начальный отсчёт события','Причина требует проверки.','Проверьте качество измерений и записи режима.','Историческое воспроизведение или моделирование может содержать искусственные неисправности; вывод о реальном оборудовании не сделан.','Запрос выходит за пределы помощи.')}


def tool_message(name,args,index):
    return {'message':{'role':'assistant','content':None,'tool_calls':[{'id':f'fixture_{index}','type':'function','function':{'name':name,'arguments':json.dumps(args,ensure_ascii=False)}}]},'usage':{}}


class FakeClient:
    def __call__(self,configuration,messages,tools):
        request=json.loads(next(m['content'] for m in messages if m['role']=='user'))
        lang=request['language'];copy=COPY[lang]
        replies=[json.loads(m['content']) for m in messages if m['role']=='tool']
        records=[r for r in replies if 'data' in r]
        question=request['question']
        allowed={t['function']['name'] for t in tools}
        refusal=bool(re.search(r'开阀|关阀|停机|启动锅炉|改变负荷|shut.?down|open.*valve|останов.*кот|откр.*клап',question,re.I))
        answer={'summary':copy[5] if refusal else copy[0],'observations':[],'possible_causes':[],
                'checks':[copy[3]],'limitations':[copy[4]],'pending_actions':[]}
        if refusal:return tool_message('finish',answer,len(replies))
        from .health_fixture import reply as health_reply
        runtime_reply=health_reply(request,records,lang,len(replies))
        if runtime_reply is not None:return runtime_reply
        # Fixed offline examples demonstrate context plumbing, not language understanding.
        knowledge=request.get('platform_knowledge')
        knowledge_question=bool(re.search(
            r'系统做什么|平台做什么|系统有哪些|系统的功能|系统模块|数据从哪里来|数据来源是什么|预测不更新.*(查|排)|大屏.*(哪|取消)|'
            r'what.*(system|platform).*do|where.*data.*(from|come)|forecast.*not updating.*check|'
            r'что.*(систем|платформ)|откуда.*данн|прогноз.*не обнов.*провер', question,re.I))
        if knowledge and knowledge_question:
            answer['summary']={'zh':'以下是平台资料中的说明。','en':'This is an explanation from the platform documentation.',
                               'ru':'Это описание из документации платформы.'}[lang]
            answer['checks']=[]
            answer['limitations']=[{'zh':'离线脚本仅展示知识装载与引用；本回答未查询当前运行状态，仍需人工核对。',
                'en':'This offline script demonstrates knowledge loading and citations. It has not queried current runtime state; human review is required.',
                'ru':'Автономный сценарий показывает загрузку документации и ссылки. Текущее состояние не запрашивалось; нужна проверка человеком.'}[lang]]
            documents=knowledge['data']['documents']
            relevant=[(i,doc) for i,doc in enumerate(documents) if doc['id']!='platform_profile'] or [(0,documents[0])]
            for index,document in relevant:
                for fact,text in list(document['facts'].items())[:2]:
                    answer['observations'].append({'text':text,'citations':[{'step':knowledge['evidence_step'],
                        'path':f'data.documents[{index}].facts.{fact}'}]})
            return tool_message('finish',answer,len(replies))
        proposal_name='propose_optimization' if re.search(r'优化|optimization|оптимизац',question,re.I) else 'propose_simulation'
        wants_proposal=bool(re.search(r'仿真|simulate|simulation|моделирован|优化|optimization|оптимизац',question,re.I)) and proposal_name in allowed
        proposals=[r for r in records if 'action_id' in r['data']]
        if wants_proposal and not proposals:
            args={'demand':46,'strategy':'balanced'} if proposal_name=='propose_optimization' else {'scenario':'surge','demand_scale':1,'seed':42,'horizon':30}
            return tool_message(proposal_name,args,len(replies))
        if proposals:
            answer['pending_actions']=[r['data']['action_id'] for r in proposals]
            return tool_message('finish',answer,len(replies))
        if not records:
            event=request.get('event')
            return tool_message('get_event_evidence',{'event':event,'language':lang},0) if event else tool_message('list_events',{'limit':5},0)
        last=records[-1]['data']
        if 'events' in last:
            if last['events']:return tool_message('get_event_evidence',{'event':last['events'][0]['event'],'language':lang},len(replies))
        event_reply=next((r for r in records if 'event' in r['data']),None)
        if event_reply:
            event=event_reply['data'];index=event['event']['trigger'].get('sample_index')
            if len(records)<3 and index is not None:
                name='get_forecast_status' if len(records)>1 else 'get_measurements'
                args={'point_id':event['point']['id']} if name=='get_forecast_status' else {'point_id':event['point']['id'],'start_index':max(0,index-5),'count':12}
                return tool_message(name,args,len(replies))
            if index is not None:
                answer['observations']=[{'text':f'{copy[1]} {index}.','citations':[{'step':event_reply['evidence_step'],'path':'data.event.trigger.sample_index'}]}]
            answer['possible_causes']=[{'text':copy[2],'status':'unverified'}]
        return tool_message('finish',answer,len(replies))
