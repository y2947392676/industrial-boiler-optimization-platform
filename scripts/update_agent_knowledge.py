"""Check knowledge fingerprints; --write refreshes them after a human source review."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / 'backend'))
from assistant.knowledge.loader import ROOT, DOCUMENTS, SOURCE_FILES, SCHEMA, load_bundle


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true', help='Only after reviewing documents against changed sources')
    parser.add_argument('--version', default='platform-2026-10-24.2')
    parser.add_argument('--reviewed-on', default='2026-10-24')
    args = parser.parse_args()
    path = ROOT / 'manifest.json'
    if args.write:
        manifest = {'schema': SCHEMA, 'version': args.version, 'reviewed_on': args.reviewed_on,
                    'toolset_version': 'operator-tools-v3-rootcause',
                    'documents': {name: hashlib.sha256((ROOT / (name + '.json')).read_bytes()).hexdigest() for name in DOCUMENTS},
                    'sources': {name: hashlib.sha256((PROJECT / name).read_bytes()).hexdigest() for name in SOURCE_FILES}}
        if path.exists():
            old = json.loads(path.read_text('utf-8'))
            if old != manifest and old['version'] == manifest['version']:
                parser.error('Changed content or sources requires a new --version; retain old run snapshots.')
        path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    manifest, documents, _ = load_bundle()
    print(json.dumps({'status': 'verified', 'version': manifest['version'], 'documents': len(documents),
                      'source_files': len(manifest['sources']), 'provider_calls': 0}, ensure_ascii=False))


if __name__ == '__main__':
    main()
