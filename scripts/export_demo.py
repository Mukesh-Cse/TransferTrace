"""Export a public static replay using reviewed snapshots from the Python app."""

import argparse
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import NAMESPACE_URL, uuid5

from fastapi.testclient import TestClient
from jinja2 import Environment, FileSystemLoader, select_autoescape

from payment_review.app import make_app
from payment_review.config import Settings

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "src/payment_review"


def export(output: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)
    env = Environment(loader=FileSystemLoader(APP / "templates"), autoescape=select_autoescape())
    html = env.get_template("index.html").render(
        asset_root="./static",
        mode="replay",
        mode_label="Public replay",
        docs_url="https://github.com/Mukesh-Cse/TransferTrace#run-the-demo",
        docs_label="Run the full app",
        footer_note=(
            "Public replay of three synthetic cases. The Python app produced the example briefs. "
            "Practice decisions stay in this browser."
        ),
    )
    (output / "index.html").write_text(html, encoding="utf-8")
    shutil.copytree(APP / "static", output / "static", dirs_exist_ok=True)

    result = {}
    with (
        TemporaryDirectory() as runtime,
        TestClient(make_app(Settings(data_dir=Path(runtime)))) as client,
    ):
        response = client.get("/api/examples")
        response.raise_for_status()
        examples = response.json()
        for key, example in examples.items():
            case_id = uuid5(NAMESPACE_URL, f"https://github.com/Mukesh-Cse/TransferTrace/{key}")
            response = client.put(f"/api/cases/{case_id}", json=example)
            response.raise_for_status()
            brief = response.json()
            result[key] = {
                field: brief[field] for field in ("brief", "evidence", "history", "revision")
            }
    (output / "snapshot.json").write_text(
        json.dumps({"examples": examples, "snapshots": result}, indent=2) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    export(parser.parse_args().out)
