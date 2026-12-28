import sqlite3
from uuid import uuid4

from payment_review.config import Settings
from payment_review.storage import WORKSPACE, Cases


def test_preexisting_case_migrates_to_workspace_owner(tmp_path):
    case_id = uuid4()
    with sqlite3.connect(tmp_path / "app.db") as db:
        db.execute(
            "CREATE TABLE cases (id TEXT PRIMARY KEY, payload TEXT NOT NULL, "
            "created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP)"
        )
        db.execute("INSERT INTO cases (id, payload) VALUES (?, ?)", (str(case_id), "{}"))

    cases = Cases(Settings(data_dir=tmp_path))
    try:
        cases.setup()
        cases.setup()
        assert cases.ids() == [str(case_id)]
        assert cases.owns(case_id, WORKSPACE)
        assert not cases.owns(case_id, "a-public-session")
    finally:
        cases.engine.dispose()
