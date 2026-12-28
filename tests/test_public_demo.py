import json
import subprocess
import sys
from pathlib import Path


def test_public_export_replays_actual_cases_without_application_state(tmp_path):
    root = Path(__file__).resolve().parents[1]
    command = [sys.executable, str(root / "scripts/export_demo.py"), "--out", str(tmp_path)]
    subprocess.run(command, cwd=root, check=True, timeout=30)

    html = (tmp_path / "index.html").read_text()
    assert 'data-mode="replay"' in html
    assert "./static/review.js" in html
    assert (tmp_path / "static/style.css").is_file()
    data = json.loads((tmp_path / "snapshot.json").read_text())
    assert set(data["examples"]) == {"pending", "conflict", "missing"}
    snapshots = data["snapshots"]
    assert snapshots["pending"]["brief"]["citation"]["id"] == "delay-2026"
    assert snapshots["conflict"]["brief"]["reason"] == "conflicting_policy"
    assert snapshots["missing"]["brief"]["reason"] == "uncertain_queue"
    for snapshot in snapshots.values():
        assert snapshot["history"] == []
        assert "case" not in snapshot
        assert "id" not in snapshot
