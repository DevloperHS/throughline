import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "fetch_multihop.py"


@pytest.fixture(scope="module")
def fetch():
    spec = importlib.util.spec_from_file_location("fetch_multihop", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


CFG = (
    '[dataset.files.corpus]\nname = "corpus.json"\nsha256 = ""\n\n'
    '[dataset.files.queries]\nname = "q.json"\nsha256 = "old"\n'
)


def test_record_hash_sets_only_the_named_file(fetch):
    out = fetch.record_hash(CFG, "corpus", "abc")
    assert 'name = "corpus.json"\nsha256 = "abc"' in out
    assert 'sha256 = "old"' in out


def test_record_hash_unknown_key_raises(fetch):
    with pytest.raises(ValueError):
        fetch.record_hash(CFG, "nope", "abc")
