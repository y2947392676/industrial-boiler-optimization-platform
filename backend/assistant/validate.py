"""Reject ungrounded or operational content before any public display."""
import json
import math
from pathlib import Path
import re
from .units import mentions

POLICY_FILE = Path(__file__).with_name('content_policy.json')
FORBIDDEN = json.loads(POLICY_FILE.read_text('utf-8'))['forbidden_patterns']
NUM = re.compile(r'(?<![A-Za-z_])[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?')
DATE = re.compile(r'\d{4}-\d{2}-\d{2}(?:[T ][\d:.+Z-]+)?')


def resolve_path(pack, path):
    if not isinstance(path, str) or len(path) > 180 or not re.fullmatch(r'[a-zA-Z0-9_.\[\]]+', path):
        raise ValueError()
    keys = re.sub(r'\[(\d+)\]', r'.\1', path).split('.')
    value = pack
    for key in keys:
        value = value[int(key)] if isinstance(value, list) and key.isdigit() else value[key]
    return value


def numbers(value):
    if type(value) in (int, float) and math.isfinite(value):
        yield float(value)
    elif isinstance(value, dict):
        for item in value.values():
            yield from numbers(item)
    elif isinstance(value, list):
        for item in value:
            yield from numbers(item)


def validate(data, pack):
    errors = []
    keys = {'summary', 'observations', 'possible_causes', 'recommended_checks', 'limitations', 'confidence'}
    if not isinstance(data, dict) or set(data) != keys:
        return {'passed': False, 'errors': ['schema_fields']}
    if not isinstance(data['summary'], str) or not 1 <= len(data['summary']) <= 120:
        errors.append('summary_length')
    if data['confidence'] not in ('low', 'medium', 'high'):
        errors.append('confidence')
    for key in ('observations', 'possible_causes', 'recommended_checks', 'limitations'):
        if not isinstance(data[key], list) or not 1 <= len(data[key]) <= 8:
            errors.append('schema_lists')
    if errors:
        return {'passed': False, 'errors': sorted(set(errors))}
    prose = [data['summary']]
    for obs in data['observations']:
        if not isinstance(obs, dict) or set(obs) != {'text', 'evidence'} or not isinstance(obs['text'], str) or not isinstance(obs['evidence'], list) or not 1 <= len(obs['evidence']) <= 8:
            errors.append('observation_schema')
            continue
        prose.append(obs['text'])
        for path in obs['evidence']:
            try:
                referenced = resolve_path(pack, path)
                if isinstance(referenced, (dict, list)):
                    errors.append('evidence_path_requires_scalar')
            except (ValueError, KeyError, IndexError, TypeError):
                errors.append('evidence_path')
    for cause in data['possible_causes']:
        if not isinstance(cause, dict) or set(cause) != {'text', 'category', 'status'} or not isinstance(cause['text'], str) or cause['category'] not in ('measurement', 'process', 'model', 'data_source') or cause['status'] != 'unverified':
            errors.append('cause_schema')
        else:
            prose.append(cause['text'])
    for key in ('recommended_checks', 'limitations'):
        for text in data[key]:
            if not isinstance(text, str):
                errors.append('text_schema')
            else:
                prose.append(text)
    if any(not 1 <= len(text) <= 500 for text in prose):
        errors.append('text_length')
    combined = ' '.join(prose)
    diagnosis_text = re.sub(r'\bне\s+подтвержд[А-Яа-яЁё]*', 'не доказана', combined, flags=re.I)
    if any(re.search(pattern, diagnosis_text, re.I) for pattern in FORBIDDEN):
        errors.append('forbidden_content')
    if re.search(r'https?://|Bearer\s|sk-[A-Za-z0-9]|[A-Za-z]:[\\/]|(?:/home/|/Users/|\\\\)', combined):
        errors.append('sensitive_content')
    # Numbers may only repeat existing numeric evidence; derived values are disallowed.
    allowed = list(numbers(pack))
    checked = [data['summary']] + [x['text'] for x in data['observations'] if isinstance(x, dict) and isinstance(x.get('text'), str)]
    for text in checked:
        for date in DATE.findall(text):
            if date not in str(pack):
                errors.append('time_mismatch')
        for token in NUM.findall(DATE.sub('', text)):
            v = float(token)
            if not math.isfinite(v) or not any(abs(v-n) <= max(1e-9, abs(n)*.01) or round(n, len(token.partition('.')[2])) == v for n in allowed):
                errors.append('number_mismatch')
    if pack['point']['unit'] == 'unknown' and mentions(combined):
        errors.append('unknown_unit')
    lang = pack['language']
    language_pattern = {'zh': r'[\u4e00-\u9fff]', 'en': r'[A-Za-z]', 'ru': r'[А-Яа-яЁё]'}[lang]
    if len(re.findall(language_pattern, combined)) < 5:
        errors.append('language_mismatch')
    for text in prose:
        letters = re.findall(r'[A-Za-zА-Яа-яЁё\u4e00-\u9fff]', text)
        matched = re.findall(language_pattern, text)
        if not matched or len(matched)/max(1, len(letters)) < .2:
            errors.append('language_mismatch')
    if lang == 'en' and re.search(r'[\u4e00-\u9fffА-Яа-яЁё]', combined):
        errors.append('language_mismatch')
    limitations = ' '.join(data['limitations'])
    if pack['source']['nature'] == 'replay' and not re.search(r'回放|replay|воспроизв|историческ', limitations, re.I):
        errors.append('missing_replay_notice')
    if pack['source'].get('synthetic_faults') and not re.search(r'合成|人工|注入|synthetic|artificial|inject|синтет|искусствен|инъек|внес[её]н', limitations, re.I):
        errors.append('missing_synthetic_notice')
    return {'passed': not errors, 'errors': sorted(set(errors)), 'policy': 'no_derived_numbers_v1'}
