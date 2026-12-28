from fastapi.testclient import TestClient

from payment_review.app import app

CASE = {
    "as_of": "2026-03-15",
    "channel": "instant",
    "status": "pending",
    "age_hours": 20,
    "retry_count": 1,
    "description": "Synthetic transfer still pending.",
}


def test_health_and_typed_intake():
    with TestClient(app) as client:
        assert client.get("/health/live").json() == {"status": "ok"}
        response = client.post("/api/validate", json=CASE)
        assert response.status_code == 200
        assert response.json()["market"] == "EEA"
        for changed in ({"age_hours": -1}, {"unknown": "value"}, {"channel": "cash"}):
            assert client.post("/api/validate", json=CASE | changed).status_code == 422
