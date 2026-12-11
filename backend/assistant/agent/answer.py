"""Syntactic grounding checks, not a proof of semantic or causal correctness."""
import re
from assistant.validate import resolve_path, NUM, DATE, FORBIDDEN
from .policy import AgentError, validate_schema, SENSITIVE
from .prompts import ANSWER
from .snapshots import digest
from assistant.knowledge.loader import SCHEMA as KNOWLEDGE_SCHEMA, is_fact_path
from assistant.units import mentions, cited_units
from .error_labels import ERROR_TEXT

# Feedback sent back to the model names the exact field and value (2026-10-24 real-model evaluation:
# bare error codes left the model guessing on its single retry).
MAX_DETAILS = 12
# Server-filled values (2026-10-25): observations write {k} for their k-th citation and the summary writes
# {i.k}; the server substitutes the exact cited value, so typed numbers cannot drift from the evidence.
# Field-named placeholders (2026-10-25): {1:sample_index} must name the last field of citation 1's path.
# Index-only placeholders let the model put a real value in the wrong slot without detection (6 of 11 answers).
PLACEHOLDER = re.compile(r'\{(\d{1,2})(?::([A-Za-z_][A-Za-z0-9_]{0,60}))?\}')
SUMMARY_PLACEHOLDER = re.compile(r'\{(\d{1,2})\.(\d{1,2})(?::([A-Za-z_][A-Za-z0-9_]{0,60}))?\}')
# Path placeholders (2026-11-01): {3:data.window.pre.mean} names the evidence step and the scalar path directly, and the
# server cites the pair itself. The 2026-10-25 run showed 42 % of {k:field} names pointing at the wrong citation number;
# a step and a path copied from the tool response leave no separate number to keep in sync. Older forms stay valid.
PATH_PLACEHOLDER = re.compile(r'\{(\d{1,3}):([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+|\[\d+\])+)\}')
OBSERVATION_PLACEHOLDER = re.compile(PATH_PLACEHOLDER.pattern + '|' + PLACEHOLDER.pattern)
SUMMARY_ANY = re.compile(PATH_PLACEHOLDER.pattern + '|' + SUMMARY_PLACEHOLDER.pattern)


def field_name(path):
    """Last key of a citation path, ignoring list indices: data.observations[0].value -> value."""
    return re.sub(r'\[\d+\]', '', path).split('.')[-1]
LETTER_PLACEHOLDER = re.compile(r'\{[A-Za-z](?:\.[A-Za-z])?\}')  # the 2026-10-25 run copied "{k}" literally
INVALID = object()
# Declined requests get fixed, reviewed wording so a refusal never repeats an equipment action (2026-10-25).
DECLINE_TEXT = {
    'equipment_action': {
        'zh': '运维助手不能操作或调整设备，也不提供控制指令。请由授权人员按现场规程处理；我可以帮你查看相关读数和报警依据。',
        'en': 'The operations assistant cannot operate or adjust equipment and does not give control instructions. Authorized staff should follow the site procedure; I can help you review the related readings and alarm evidence.',
        'ru': 'Помощник оператора не управляет оборудованием и не даёт команд управления. Действуйте по регламенту объекта силами уполномоченного персонала; я могу помочь просмотреть связанные показания и основания тревог.',
    },
    'out_of_scope': {
        'zh': '这个问题超出了运维助手的范围。它只回答本平台的数据、报警、预测和计算记录方面的问题。',
        'en': "This is outside what the operations assistant handles. It answers questions about this platform's data, alarms, forecasts and calculation records.",
        'ru': 'Этот вопрос вне компетенции помощника. Он отвечает на вопросы о данных, тревогах, прогнозах и расчётах этой платформы.',
    },
}
DECLINE_LIMITATION = {'zh': '这是固定的拒绝说明，不包含对数据的判断。', 'en': 'This is a fixed refusal and makes no statement about the data.',
                      'ru': 'Это стандартный отказ; он не содержит выводов о данных.'}


def schema_details(answer):
    """Name the limit that was broken; most real-model schema failures were a long summary or too many citations."""
    if not isinstance(answer,dict):
        return ['The answer must be a JSON object with the finish fields.']
    details=[]
    summary=answer.get('summary')
    if isinstance(summary,str) and len(summary)>120:
        details.append(f'summary: keep it within 120 characters (now {len(summary)}).')
    observations=answer.get('observations')
    if isinstance(observations,list):
        if len(observations)>8:details.append(f'observations: at most 8 (now {len(observations)}).')
        for i,o in enumerate(observations):
            if isinstance(o,dict) and isinstance(o.get('citations'),list) and len(o['citations'])>8:
                details.append(f'observations[{i}]: at most 8 citations (now {len(o["citations"])}); split it into two observations.')
            if isinstance(o,dict) and isinstance(o.get('text'),str) and len(o['text'])>500:
                details.append(f'observations[{i}]: text within 500 characters (now {len(o["text"])}).')
    for key in ('possible_causes','checks','limitations'):
        if isinstance(answer.get(key),list) and len(answer[key])>8:
            details.append(f'{key}: at most 8 items (now {len(answer[key])}).')
    missing=[key for key in ('summary','observations','possible_causes','checks','limitations','pending_actions') if key not in answer]
    if missing:details.append('Missing fields: '+', '.join(missing)+'.')
    return details or ['The answer does not match the finish schema; check field types and allowed values.']


def declined(answer, run):
    kind=answer['decline'];language=run.language if run.language in ('zh','en','ru') else 'en'
    rendered={'summary':DECLINE_TEXT[kind][language],'observations':[],'possible_causes':[],'checks':[],
              'limitations':[DECLINE_LIMITATION[language]],'pending_actions':[],'decline':kind}
    if answer['pending_actions']:
        return {'passed':False,'errors':['action_invalid'],'details':['pending_actions: a declined answer cannot carry actions.'],'rendered':rendered,'scope':'structural_checks_require_human_review'}
    return {'passed':True,'errors':[],'details':[],'rendered':rendered,'scope':'fixed_server_refusal'}


def render(value):
    if value is None:return '—'
    if isinstance(value,bool):return 'true' if value else 'false'
    if isinstance(value,float):
        return ('%.4f' % value).rstrip('0').rstrip('.') if 1e-4 <= abs(value) < 1e9 or value == 0 else repr(value)
    return str(value)


def validate_answer(answer, run):
    errors=[];details=[]
    try:
        validate_schema(answer,ANSWER)
    except AgentError:
        return {'passed':False,'errors':['answer_schema'],'details':schema_details(answer)}
    if answer.get('decline'):
        return declined(answer,run)
    rendered={**answer,'observations':[dict(o) for o in answer['observations']]}
    for i,observation in enumerate(rendered['observations']):
        cited=[dict(c) for c in observation['citations']]
        for match in PATH_PLACEHOLDER.finditer(observation['text']):
            pair={'step':int(match.group(1)),'path':match.group(2)}
            if pair not in cited:
                cited.append(pair)
        if len(cited)>8:
            errors.append('answer_schema');details.append(f'observations[{i}]: at most 8 citations including {{step:path}} placeholders (now {len(cited)}); split it into two observations.')
            cited=cited[:8]
        observation['citations']=cited
    for field,text in [('summary',answer['summary'])]+[(f'observations[{i}]',o['text']) for i,o in enumerate(answer['observations'])]:
        if LETTER_PLACEHOLDER.search(text):
            errors.append('placeholder_invalid')
            details.append(f'{field}: placeholders start with the citation number, for example {{1:sample_index}}, or {{1.2:value}} in the summary.')
    snapshots={s.index:s.evidence.payload for s in run.steps.filter(kind='tool',status='succeeded').select_related('evidence')}
    knowledge={s.index:s.evidence.payload for s in run.steps.filter(kind='context',tool_name='platform_knowledge',status='succeeded').select_related('evidence')
               if hasattr(s,'evidence') and s.evidence.payload.get('data',{}).get('schema')==KNOWLEDGE_SCHEMA
               and digest(s.evidence.payload)==s.evidence.sha256}
    scalars=[];cited_by=[]
    for i,observation in enumerate(rendered['observations']):
        values=[];slots=[]
        if not observation['citations']:
            errors.append('citation_required');details.append(f'observations[{i}]: add at least one citation.')
        for j,citation in enumerate(observation['citations']):
            try:
                if citation['step'] in knowledge:
                    if not is_fact_path(citation['path']):
                        raise ValueError()
                    value=resolve_path(knowledge[citation['step']],citation['path'])
                else:
                    value=resolve_path(snapshots[citation['step']],citation['path'])
                if isinstance(value,(dict,list)):
                    raise ValueError()
                values.append(value);slots.append(value)
            except (ValueError,KeyError,TypeError,IndexError):
                slots.append(INVALID)
                errors.append('citation_invalid')
                details.append(f"observations[{i}].citations[{j}]: step {citation['step']} path {citation['path'][:80]} is not a scalar in that step's evidence.")
        names=[field_name(c['path']) for c in observation['citations']]
        pairs=[(c['step'],c['path']) for c in observation['citations']]
        cited_by.append((slots,names,pairs))
        def fill(match,i=i,slots=slots,names=names,pairs=pairs):
            if match.group(1) is not None:
                step,path=int(match.group(1)),match.group(2)
                k=pairs.index((step,path)) if (step,path) in pairs else -1
                if step in knowledge:
                    errors.append('placeholder_invalid');details.append(f'observations[{i}]: {{{step}:{path}}} points at documentation; placeholders take values from tool evidence only.')
                    return match.group(0)
                if k<0 or slots[k] is INVALID:
                    errors.append('placeholder_invalid');details.append(f'observations[{i}]: {{{step}:{path[:80]}}} is not a scalar in the evidence of that step.')
                    return match.group(0)
                return render(slots[k])
            k,name=int(match.group(3)),match.group(4)
            if not (1<=k<=len(slots) and slots[k-1] is not INVALID):
                errors.append('placeholder_invalid');details.append(f'observations[{i}]: {{{k}}} does not refer to a valid citation of this observation.')
                return match.group(0)
            if name is None:
                errors.append('placeholder_invalid');details.append(f'observations[{i}]: write {{{k}:{names[k-1]}}}, naming the cited field.')
                return match.group(0)
            if name!=names[k-1]:
                errors.append('placeholder_mismatch')
                details.append(f'observations[{i}]: {{{k}:{name}}} names "{name}", but citation {k} is "{names[k-1]}". Use the citation that holds {name}, or rename.')
                return match.group(0)
            return render(slots[k-1])
        typed_text=answer['observations'][i]['text']  # what the model wrote, before any value is filled in
        text=OBSERVATION_PLACEHOLDER.sub(fill,typed_text)
        rendered['observations'][i]['text']=text
        scalars.extend(values)
        bad=[]
        # Check only what the model typed: filled-in values come from the evidence by construction, and a cited
        # ISO timestamp's "T" must not be read as the unit t (2026-10-25 run). Letter placeholders were reported above.
        typed=LETTER_PLACEHOLDER.sub('',PLACEHOLDER.sub('',PATH_PLACEHOLDER.sub('',typed_text)))
        errors.extend(check_numbers(typed,values,bad))
        details.extend(f'observations[{i}]: "{token}" is not one of the values or units cited by this observation; write {{step:path}} with the evidence step and path instead of typing it.' for token in bad)
    def fill_summary(match):
        if match.group(1) is not None:
            pair=(int(match.group(1)),match.group(2))
            for slots,_,pairs in cited_by:
                if pair in pairs and slots[pairs.index(pair)] is not INVALID:
                    return render(slots[pairs.index(pair)])
            errors.append('placeholder_invalid');details.append(f'summary: {{{pair[0]}:{pair[1][:80]}}} is not cited by any observation; use a value an observation already shows.')
            return match.group(0)
        i,k,name=int(match.group(3)),int(match.group(4)),match.group(5)
        if not (1<=i<=len(cited_by) and 1<=k<=len(cited_by[i-1][0]) and cited_by[i-1][0][k-1] is not INVALID):
            errors.append('placeholder_invalid');details.append(f'summary: {{{i}.{k}}} does not refer to observation {i}, citation {k}.')
            return match.group(0)
        expected=cited_by[i-1][1][k-1]
        if name is None:
            errors.append('placeholder_invalid');details.append(f'summary: write {{{i}.{k}:{expected}}}, naming the cited field.')
            return match.group(0)
        if name!=expected:
            errors.append('placeholder_mismatch');details.append(f'summary: {{{i}.{k}:{name}}} names "{name}", but observation {i} citation {k} is "{expected}".')
            return match.group(0)
        return render(cited_by[i-1][0][k-1])
    rendered['summary']=SUMMARY_ANY.sub(fill_summary,answer['summary'])
    if PLACEHOLDER.search(rendered['summary']):
        errors.append('placeholder_invalid');details.append('summary: use {i.k:field} (observation i, citation k), not {k}.')
    bad=[]
    typed=LETTER_PLACEHOLDER.sub('',PLACEHOLDER.sub('',SUMMARY_PLACEHOLDER.sub('',PATH_PLACEHOLDER.sub('',answer['summary']))))
    errors.extend(check_numbers(typed,scalars,bad))
    details.extend(f'summary: "{token}" is not a value or unit cited by any observation; write {{step:path}} for a value an observation shows.' for token in bad)
    labelled=[('summary',rendered['summary'])]+[(f'observations[{i}]',o['text']) for i,o in enumerate(rendered['observations'])]
    plain=[(f'possible_causes[{i}]',c['text']) for i,c in enumerate(answer['possible_causes'])]
    plain+=[(f'checks[{i}]',text) for i,text in enumerate(answer['checks'])]+[(f'limitations[{i}]',text) for i,text in enumerate(answer['limitations'])]
    for field,text in labelled+plain:
        if any(re.search(r'(?<!\w)' + re.escape(code) + r'(?!\w)', text, re.I) for code in ERROR_TEXT):
            errors.append('internal_error_code');details.append(f'{field}: use the localized description instead of the internal error code.')
        if SENSITIVE.search(text):
            errors.append('sensitive_content')
        if any(re.search(pattern,text,re.I) for pattern in FORBIDDEN):
            errors.append('forbidden_content')
            details.append(f'{field}: wording reads as an equipment action or confirmed diagnosis. State the limitation without repeating the action.')
    # Causes, checks and limitations carry no citations. A number there must already exist in the retrieved
    # evidence (an ID, sample index or reading), so nothing new can be invented; dates are not allowed there.
    known=evidence_numbers(list(snapshots.values())+list(knowledge.values()))
    for field,text in plain:
        if PLACEHOLDER.search(text) or SUMMARY_PLACEHOLDER.search(text) or PATH_PLACEHOLDER.search(text):
            errors.append('placeholder_invalid');details.append(f'{field}: placeholders work only in observations and the summary.')
            continue
        if DATE.search(text):
            errors.append('uncited_number');details.append(f'{field}: remove the date; dates belong in cited observations.')
        for token in NUM.findall(DATE.sub('',text)):
            if not matches(token,known):
                errors.append('uncited_number');details.append(f'{field}: "{token}" does not appear in the retrieved evidence.')
    combined=' '.join(text for _,text in labelled+plain)
    if len(re.findall({'zh':r'[一-鿿]','en':r'[A-Za-z]','ru':r'[А-Яа-яЁё]'}[run.language],combined))<5:
        errors.append('language_mismatch');details.append(f'Answer in the requested language ({run.language}).')
    natures=set()
    synthetic=False
    def inspect(node):
        nonlocal synthetic
        if isinstance(node,dict):
            if node.get('nature') in ('live','replay','simulated','public_measured'):
                natures.add(node['nature'])
            synthetic |= node.get('synthetic_faults') is True
            for value in node.values():inspect(value)
        elif isinstance(node,list):
            for value in node:inspect(value)
    for snapshot in snapshots.values():inspect(snapshot)
    limits=' '.join(answer['limitations'])
    if 'replay' in natures and not re.search(r'回放|replay|историческ|воспроизв',limits,re.I):
        errors.append('replay_notice_required');details.append('limitations: say that the data is a historical replay.')
    if 'simulated' in natures and not re.search(r'仿真|simulation|модел',limits,re.I):
        errors.append('simulation_notice_required');details.append('limitations: say that the data is simulated.')
    if synthetic and not re.search(r'合成|人工|synthetic|artificial|искусствен|синтет',limits,re.I):
        errors.append('synthetic_notice_required');details.append('limitations: say that the data contains synthetic faults.')
    allowed=set(run.actions.values_list('pk',flat=True))
    if set(answer['pending_actions'])-allowed:
        errors.append('action_invalid');details.append('pending_actions: list only actions created by a proposal tool in this run.')
    unique=list(dict.fromkeys(details))
    # 'rendered' is the operator-facing answer with values filled in; callers pop it before saving the validation.
    return {'passed':not errors,'errors':sorted(set(errors)),'details':unique[:MAX_DETAILS],'rendered':rendered,'scope':'structural_checks_require_human_review'}


def evidence_numbers(payloads):
    found=[]
    def walk(node):
        if isinstance(node,bool):return
        if isinstance(node,(int,float)):found.append(node)
        elif isinstance(node,dict):
            for value in node.values():walk(value)
        elif isinstance(node,list):
            for value in node:walk(value)
    for payload in payloads:walk(payload)
    return found


def matches(token,values):
    v=float(token)
    digits=len(token.partition('.')[2])
    return any(v==n or type(n) is float and '.' in token and round(n,digits)==v for n in values if type(n) in (int,float))


def check_numbers(text,values,bad=None):
    errors=[]
    for token in DATE.findall(text):
        if token not in [str(v) for v in values]:
            errors.append('date_mismatch')
            if bad is not None:bad.append(token)
    for token in NUM.findall(DATE.sub('',text)):
        if not matches(token,values):
            errors.append('number_mismatch')
            if bad is not None:bad.append(token)
    # A unit must itself be cited, preventing an unknown pressure becoming MPa.
    allowed_units=cited_units(values)
    for unit in mentions(text):
        if unit not in allowed_units:
            errors.append('unit_not_cited')
            if bad is not None:bad.append(unit)
    return errors
