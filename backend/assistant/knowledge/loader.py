"""Bounded, localized documentation context. No repository scan or chat learning."""
import hashlib
import json
import re
from pathlib import Path
from django.utils import timezone
from assistant.agent.policy import AgentError
from assistant.agent.snapshots import encoded

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parents[2]
SCHEMA = 'platform-knowledge-v1'
DOCUMENTS = ('platform_profile', 'navigation', 'data_dictionary', 'prediction_workflow',
             'jobs_and_simulation', 'troubleshooting')
SOURCE_FILES = (
    'frontend/src/App.vue', 'frontend/src/navigation.ts', 'frontend/src/v2/router.ts', 'frontend/src/v2/components/LoginDialog.vue',
    'frontend/src/v2/components/AccountsPanel.vue', 'frontend/src/v2/components/DispatchPanel.vue', 'frontend/src/v2/components/DemandForecastPanel.vue',
    'backend/optimization/demand.py',
    'frontend/src/components/AgentLauncher.vue', 'frontend/src/components/EquipmentWarnings.vue',
    'frontend/src/components/AutoForecastPanel.vue',
    'frontend/src/components/OperatorWorkspace.vue','frontend/src/components/SettingsWorkspace.vue',
    'frontend/src/ui-preferences.ts',
    'backend/operations/permissions.py', 'backend/industrial/models.py',
    'backend/forecasting/models.py', 'backend/forecasting/monitor.py', 'backend/forecasting/training.py',
    'backend/jobs/models.py', 'backend/assistant/agent/registry.py',
    'backend/assistant/agent/adapters.py', 'backend/assistant/agent/actions.py',
    'docs/工业数据来源_2026-10-09.md', 'sources/public_data_manifest.json', 'scripts/verify_agent.py',
    'backend/assistant/agent/health.py', 'backend/assistant/agent/error_labels.py', 'backend/alerts/runtime.py',
    'backend/forecasting/runtime.py', 'backend/alerts/detectors.py', 'backend/alerts/rootcause.py', 'backend/industrial/indicators.py',
)
MAX_CONTEXT_BYTES = 12288


def read_document(path):
    raw = path.read_bytes()
    if len(raw) > 32768:
        raise AgentError('knowledge_invalid', 503)
    return raw, json.loads(raw)


def load_bundle(root=ROOT, project=PROJECT, toolset='operator-tools-v3-rootcause'):
    """Fail closed for missing, corrupt or source-stale docs, before a model call."""
    try:
        manifest_raw, manifest = read_document(root / 'manifest.json')
        if (manifest['schema'] != SCHEMA or manifest['toolset_version'] != toolset
                or not re.fullmatch(r'[a-zA-Z0-9_.-]{1,60}', manifest['version'])
                or set(manifest['documents']) != set(DOCUMENTS)
                or set(manifest['sources']) != set(SOURCE_FILES)):
            raise AgentError('knowledge_invalid', 503)
        for source in SOURCE_FILES:
            if hashlib.sha256((project / source).read_bytes()).hexdigest() != manifest['sources'][source]:
                raise AgentError('knowledge_source_changed', 503)
        documents = {}
        for name in DOCUMENTS:
            raw, document = read_document(root / (name + '.json'))
            if hashlib.sha256(raw).hexdigest() != manifest['documents'][name]:
                raise AgentError('knowledge_hash_mismatch', 503)
            if (document['id'] != name or not document['facts'] or len(document['facts']) > 8
                    or not set(document['sources']) <= set(SOURCE_FILES)
                    or not document['sources'] or len(document['keywords']) > 40
                    or any(not isinstance(k, str) or not 1 <= len(k) <= 40 for k in document['keywords'])):
                raise AgentError('knowledge_invalid', 503)
            for fact, localized in document['facts'].items():
                if (not re.fullmatch(r'[a-z_]{1,50}', fact) or set(localized) != {'zh', 'en', 'ru'}
                        or any(not isinstance(v, str) or not 1 <= len(v) <= 500 for v in localized.values())):
                    raise AgentError('knowledge_invalid', 503)
            documents[name] = document
        return manifest, documents, hashlib.sha256(manifest_raw).hexdigest()
    except AgentError:
        raise
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        raise AgentError('knowledge_unavailable', 503) from None


def context(question, language, toolset='operator-tools-v3-rootcause'):
    if language not in ('zh', 'en', 'ru'):
        raise AgentError('knowledge_language', 503)
    manifest, documents, manifest_sha = load_bundle(toolset=toolset)
    question = question.casefold()
    # Fixed-topic keyword retrieval, deterministic tie order; no vector/RAG claim.
    tie_order = ('troubleshooting', 'prediction_workflow', 'data_dictionary', 'jobs_and_simulation', 'navigation')
    ranked = sorted(DOCUMENTS[1:], key=lambda name: (-sum(
        keyword.casefold() in question for keyword in documents[name]['keywords']), tie_order.index(name)))
    selected = ['platform_profile'] + [name for name in ranked if any(
        keyword.casefold() in question for keyword in documents[name]['keywords'])][:2]
    value = payload(manifest, documents, manifest_sha, selected, language)
    if len(encoded(value)) > MAX_CONTEXT_BYTES:
        raise AgentError('knowledge_context_limit', 503)
    return value


def payload(manifest, documents, manifest_sha, selected, language):
    """The context loaded into a run for the selected documents; tests size every possible selection with it."""
    return {
        'data': {'schema': SCHEMA, 'version': manifest['version'], 'manifest_sha256': manifest_sha,
                 'reviewed_on': manifest['reviewed_on'], 'language': language,
                 'scope': 'platform_documentation_not_current_runtime_evidence',
                 'selection': 'always_core_plus_at_most_two_keyword_topics',
                 'documents': [{'id': name, 'sha256': manifest['documents'][name],
                                'sources': documents[name]['sources'],
                                'source_sha256': {source: manifest['sources'][source] for source in documents[name]['sources']},
                                'facts': {key: text[language] for key, text in documents[name]['facts'].items()}}
                               for name in selected]},
        'captured_at': timezone.now().isoformat(), 'truncated': False,
    }


def is_fact_path(path):
    # Versions, hashes, file names and arbitrary metadata are not answer evidence.
    return bool(re.fullmatch(r'data\.documents\[\d+\]\.facts\.[a-z_]+', path))
