from fastapi import FastAPI

from payment_review.models import CaseInput

app = FastAPI(title="Payment Exception Review Assistant")


@app.get("/health/live")
def live() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/validate")
def validate_case(case: CaseInput) -> CaseInput:
    return case
