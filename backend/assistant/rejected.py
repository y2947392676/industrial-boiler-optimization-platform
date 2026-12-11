"""Private evaluation-only excerpts, separate from logs and public APIs."""
import json
from . import config
from operations.state_file import write_json_atomic


def archive(analysis, call_id, result, configuration):
    # Only manually requested, explicitly labelled faults-evaluation events.
    # No HTTP envelope, request header, reasoning trace, or private configuration.
    if analysis.trigger != 'manual' or analysis.event_type not in ('rule', 'forecast'):
        return
    from industrial.models import DataSource
    source = DataSource.objects.filter(key=analysis.source_key).only('metadata').first()
    if not source or source.metadata.get('variant') != 'faults':
        return
    text = result.get('model_text')
    if not isinstance(text, str):
        text = json.dumps(result.get('data'), ensure_ascii=False)
    key = configuration.get('api_key')
    key_redacted = bool(key and key in text)
    if key:
        text = text.replace(key, '[REDACTED]')
    # Bound diagnostic size; the report explicitly says if truncated/redacted.
    value = {'analysis_id': analysis.pk, 'call_id': call_id, 'model_text': text[:16000],
             'truncated': len(text) > 16000, 'key_redacted': key_redacted,
             'purpose': 'unvalidated evaluation excerpt; never shown in operator UI'}
    folder = config.path().parent/'assistant-evaluation'/'rejected'
    folder.mkdir(parents=True, exist_ok=True)
    target = folder/f'{analysis.pk}-{call_id}.json'
    if not write_json_atomic(target, value):
        raise OSError('evaluation_excerpt_write_failed')
    target.chmod(0o600)


def excerpts(analysis):
    folder = config.path().parent/'assistant-evaluation'/'rejected'
    for call in analysis.calls.filter(status='failed_validation').order_by('id'):
        target = folder/f'{analysis.pk}-{call.pk}.json'
        if target.exists() and target.stat().st_size <= 100000:
            value = json.loads(target.read_text('utf-8'))
            if value.get('analysis_id') == analysis.pk and value.get('call_id') == call.pk:
                yield value
