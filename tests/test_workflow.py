import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from payment_review.app import make_app
from payment_review.config import Settings
from payment_review.provider import DependencyFailure, OfflineProvider
from payment_review.routing import EXAMPLES


def submit(client, example="pending", case_id=None):
    response = client.put(f"/api/cases/{case_id or uuid4()}", json=EXAMPLES[example])
    assert response.status_code == 200, response.text
    return response.json()


def decide(client, value, decision="approve", operation=None):
    return client.post(
        f"/api/cases/{value['id']}/review",
        json={
            "operation_id": operation or str(uuid4()),
            "expected_revision": value["revision"],
            "decision": decision,
            "note": "Checked synthetic evidence.",
        },
    )


def test_checkpoint_survives_restart_and_duplicate_review(tmp_path):
    settings = Settings(data_dir=tmp_path)
    with TestClient(make_app(settings)) as client:
        value = submit(client)
        assert value["phase"] == "awaiting_review"
        assert value["brief"]["citation"]["id"] == "delay-2026"
        assert submit(client, case_id=value["id"]) == value
        modified = EXAMPLES["pending"] | {"age_hours": 100}
        assert client.put(f"/api/cases/{value['id']}", json=modified).status_code == 409
    with TestClient(make_app(settings)) as client:
        assert client.get(f"/api/cases/{value['id']}").json() == value
        operation = str(uuid4())
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(
                pool.map(lambda _: decide(client, value, operation=operation), range(2))
            )
        assert [outcome.status_code for outcome in outcomes] == [200, 200]
        done = outcomes[0].json()
        assert done == outcomes[1].json()
        assert done["phase"] == "approve"
        assert len(done["history"]) == 1
        assert decide(client, value).status_code == 409
        assert decide(client, value, "defer", operation).status_code == 409
        assert "transfertrace_stage_seconds" in client.get("/metrics").text


def test_conflicting_policy_cannot_be_approved(tmp_path):
    with TestClient(make_app(Settings(data_dir=tmp_path))) as client:
        value = submit(client, "conflict")
        assert value["brief"]["reason"] == "conflicting_policy"
        assert len(value["evidence"]) == 2
        assert decide(client, value).status_code == 409
        revised = decide(client, value, "revise").json()
        assert revised["revision"] == 2
        assert revised["phase"] == "awaiting_review"
        assert decide(client, revised, "defer").json()["phase"] == "defer"


def test_retrieval_timeout_remains_reviewable(tmp_path):
    class TimeoutProvider(OfflineProvider):
        def embed(self, texts, *, task):
            if task == "RETRIEVAL_QUERY":
                raise DependencyFailure("simulated timeout")
            return super().embed(texts, task=task)

    with TestClient(make_app(Settings(data_dir=tmp_path), TimeoutProvider())) as client:
        value = submit(client)
        assert value["brief"]["reason"] == "retrieval_unavailable"
        assert decide(client, value, "defer").status_code == 200


def test_recover_after_graph_worker_exception(tmp_path):
    class CrashOnce(OfflineProvider):
        failed = False

        def draft(self, facts, evidence):
            if not self.failed:
                self.failed = True
                raise RuntimeError("simulated interrupted worker")
            return super().draft(facts, evidence)

    settings = Settings(data_dir=tmp_path)
    identifier = uuid4()
    with TestClient(make_app(settings, CrashOnce()), raise_server_exceptions=False) as client:
        assert client.put(f"/api/cases/{identifier}", json=EXAMPLES["pending"]).status_code == 500
    with TestClient(make_app(settings)) as client:
        assert submit(client, case_id=identifier)["revision"] == 1


def test_access_and_bounded_requests(tmp_path):
    settings = Settings(data_dir=tmp_path, password="only-a-demo-password")
    with TestClient(make_app(settings)) as client:
        path = f"/api/cases/{uuid4()}"
        assert client.get("/api/cases").status_code == 401
        assert client.get("/metrics").status_code == 401
        assert client.get("/health/live").status_code == 200
        assert client.put(path, json=EXAMPLES["pending"]).status_code == 401
        assert client.put(path, content="anything").status_code == 415
        assert (
            client.put(
                path, content=" " * 16385, headers={"content-type": "application/json"}
            ).status_code
            == 413
        )
        assert (
            client.put(
                path, json=EXAMPLES["pending"], headers={"sec-fetch-site": "cross-site"}
            ).status_code
            == 403
        )
        client.auth = ("reviewer", settings.password)
        assert client.get("/").status_code == 200
        assert submit(client)["revision"] == 1


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="requires PostgreSQL with pgvector")
def test_postgres_checkpoint_store(tmp_path):
    settings = Settings(data_dir=tmp_path, database_url=os.environ["TEST_DATABASE_URL"])
    with TestClient(make_app(settings)) as client:
        value = submit(client)
        assert value["brief"]["citation"]["id"] == "delay-2026"
        assert submit(client, "conflict")["brief"]["reason"] == "conflicting_policy"
    with TestClient(make_app(settings)) as client:
        assert decide(client, value).json()["phase"] == "approve"


def test_public_demo_isolates_browser_sessions(tmp_path):
    settings = Settings(data_dir=tmp_path, public_demo=True)
    with TestClient(make_app(settings), base_url="https://testserver") as client:
        response = client.get("/")
        cookie = response.headers["set-cookie"]
        assert "__Host-transfertrace=" in cookie
        assert "HttpOnly" in cookie and "Secure" in cookie and "SameSite=lax" in cookie
        case = submit(client)
        owner_cookies = dict(client.cookies)
        assert client.get("/api/cases").json() == {"ids": [case["id"]]}
        client.cookies.clear()
        assert client.get("/api/cases").json() == {"ids": []}
        path = f"/api/cases/{case['id']}"
        assert client.get(path).status_code == 404
        assert client.put(path, json=EXAMPLES["pending"]).status_code == 404
        assert decide(client, case).status_code == 404
        assert client.get("/metrics").status_code == 404
        client.cookies.clear()
        client.cookies.update(owner_cookies)
        assert client.get(path).status_code == 200
        assert decide(client, case).json()["phase"] == "approve"
