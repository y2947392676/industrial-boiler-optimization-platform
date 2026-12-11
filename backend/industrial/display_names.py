"""English and Russian display names for the public data sources (display_names.json).

The database keeps the imported names; the sources API returns, per source, a map from those names to their
translations so the interface can show them in the selected language. Unknown sources and keys get no entry.
"""
import json
from functools import lru_cache
from pathlib import Path

LANGUAGES = ("en", "ru")


@lru_cache(maxsize=1)
def table():
    data = json.loads((Path(__file__).with_name("display_names.json")).read_text(encoding="utf-8"))
    return {key: value for key, value in data.items() if not key.startswith("_")}


def _entry(value):
    if isinstance(value, dict) and all(isinstance(value.get(lang), str) and value[lang] for lang in LANGUAGES):
        return {lang: value[lang] for lang in LANGUAGES}
    return None


def for_source(source):
    """{database name: {"en": ..., "ru": ...}} for the source, its assets and its points."""
    spec = table().get(source.key)
    if not spec:
        return {}
    names = {}
    entry = _entry(spec.get("source"))
    if entry:
        names[source.name] = entry
    for kind, rows in (("assets", source.assets.all()), ("points", source.points.all())):
        translations = spec.get(kind) or {}
        for row in rows:
            entry = _entry(translations.get(row.key))
            if entry:
                names[row.name] = entry
    return names
