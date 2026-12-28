from dataclasses import dataclass
from datetime import date
from random import Random
from typing import get_args

from sklearn.feature_extraction import DictVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline

from payment_review.models import CaseInput, Queue

QUEUES: tuple[Queue, ...] = get_args(Queue)
TERMS = {
    "duplicate": ("duplicate", "double", "twice", "repeated"),
    "delayed": ("delayed", "pending", "waiting", "late"),
    "failed": ("rejected", "failed", "error", "declined"),
    "disputed": ("dispute", "unrecognised", "unknown", "unauthorised"),
}


def features(case: CaseInput) -> dict[str, str | float]:
    return {
        "channel": case.channel,
        "status": case.status,
        "age_days": min(case.age_hours, 168) / 24,
        "retry_count": min(case.retry_count, 4),
        "repeated_posting": float(case.repeated_posting),
        "customer_denies": float(case.customer_denies),
        "rejection_record": float(case.rejection_record),
    }


def rules(case: CaseInput) -> Queue | None:
    signals: list[Queue] = []
    if case.customer_denies:
        signals.append("disputed")
    if case.repeated_posting:
        signals.append("duplicate")
    if case.rejection_record or case.status == "rejected":
        signals.append("failed")
    if case.status == "pending" and case.age_hours >= 4:
        signals.append("delayed")
    return signals[0] if len(signals) == 1 else None


@dataclass(frozen=True)
class SyntheticCase:
    label: Queue
    case: CaseInput


def generate(seed: int, n: int, *, holdout: bool = False) -> list[SyntheticCase]:
    rng = Random(seed)
    result = []
    status = {
        "duplicate": "posted",
        "delayed": "pending",
        "failed": "rejected",
        "disputed": "posted",
    }
    for i in range(n):
        queue = QUEUES[i % len(QUEUES)]
        description = TERMS[queue][2 if holdout else 0]
        case = CaseInput(
            as_of=date(2026, 3, 10),
            channel=rng.choice(("instant", "standard")),
            status=status[queue] if rng.random() < 0.79 else rng.choice(tuple(status.values())),
            age_hours=rng.randint(10, 65) if queue == "delayed" else rng.randint(0, 30),
            retry_count=rng.randint(0, 3) if queue in {"duplicate", "failed"} else 0,
            repeated_posting=rng.random() < (0.79 if queue == "duplicate" else 0.08),
            customer_denies=rng.random() < (0.86 if queue == "disputed" else 0.04),
            rejection_record=rng.random() < (0.75 if queue == "failed" else 0.05),
            description=f"Synthetic transfer reported as {description}.",
        )
        result.append(SyntheticCase(queue, case))
    rng.shuffle(result)
    return result


class Router:
    def __init__(self) -> None:
        data = generate(417, 320)
        self.model = make_pipeline(DictVectorizer(), LogisticRegression(random_state=417))
        self.model.fit([features(item.case) for item in data], [item.label for item in data])

    def score(self, case: CaseInput) -> dict[str, float]:
        probabilities = self.model.predict_proba([features(case)])[0]
        return dict(zip(self.model.classes_.tolist(), map(float, probabilities), strict=True))

    def analyse(self, case: CaseInput) -> dict:
        probabilities = self.score(case)
        best = max(probabilities, key=probabilities.__getitem__)
        rule = rules(case)
        active_signals = sum(
            (
                case.customer_denies,
                case.repeated_posting,
                case.rejection_record or case.status == "rejected",
                case.status == "pending" and case.age_hours >= 4,
            )
        )
        # Conflicting intake signals need manual triage even when the model is confident.
        candidate = None if active_signals > 1 else rule
        if active_signals <= 1 and candidate is None and probabilities[best] >= 0.8:
            candidate = best
        return {"queue": candidate, "rule": rule, "scores": probabilities}


EXAMPLES = {
    "pending": {
        "as_of": "2026-03-15",
        "channel": "standard",
        "status": "pending",
        "age_hours": 22,
        "retry_count": 0,
        "description": "Synthetic transfer is still pending settlement.",
    },
    "conflict": {
        "as_of": "2026-05-15",
        "channel": "instant",
        "status": "posted",
        "age_hours": 2,
        "retry_count": 0,
        "customer_denies": True,
        "description": "Customer reports an unrecognised transfer.",
    },
    "missing": {
        "as_of": "2026-03-15",
        "channel": "instant",
        "status": "unknown",
        "age_hours": 0,
        "retry_count": 0,
        "description": "Customer cannot confirm posting or settlement.",
    },
}
