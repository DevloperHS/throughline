"""Skip tests marked `spacy` when the spaCy English model is not installed (CI has none)."""

from __future__ import annotations

import pytest


def pytest_collection_modifyitems(config, items) -> None:
    marked = [i for i in items if "spacy" in i.keywords]
    if not marked:
        return
    from throughline.ingest.candidates import spacy_available

    if spacy_available():
        return
    skip = pytest.mark.skip(reason="spaCy model en_core_web_sm is not installed")
    for item in marked:
        item.add_marker(skip)
