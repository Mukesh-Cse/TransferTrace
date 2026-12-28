from datetime import date

import pytest

from payment_review.config import Settings
from payment_review.provider import OfflineProvider
from payment_review.retrieval import PolicyIndex, corpus
from payment_review.storage import Cases


def test_policy_version_filter_conflict_and_reingestion(tmp_path):
    cases = Cases(Settings(data_dir=tmp_path))
    cases.setup()
    index = PolicyIndex(cases, OfflineProvider())
    index.setup()
    assert index.ingest(corpus()) == len(corpus())
    assert index.ingest(corpus()) == 0
    policy = corpus()[0].model_copy(update={"text": "Changed."})
    with pytest.raises(ValueError, match="changed in place"):
        index.ingest([policy])
    current, _ = index.evaluate("duplicate transfer", date(2026, 1, 1), queue="duplicate")
    archived, _ = index.evaluate("duplicate transfer", date(2025, 12, 31), queue="duplicate")
    assert [row.id for row in current] == ["dup-2026"]
    assert [row.id for row in archived] == ["dup-2025"]
    _, actions = index.evaluate("disputed", date(2026, 5, 10), queue="disputed", k=1)
    assert len(actions) == 2  # Conflict detection includes passages outside top-k.
    cases.engine.dispose()
