"""Repeatable evaluation of synthetic routing and the offline review workflow."""

import argparse
import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from statistics import median, quantiles
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4

from langgraph.checkpoint.sqlite import SqliteSaver
from sklearn.metrics import confusion_matrix, precision_recall_fscore_support

from payment_review.brief import get_brief
from payment_review.config import Settings
from payment_review.models import CaseInput, Queue
from payment_review.provider import OfflineProvider
from payment_review.retrieval import PolicyIndex, corpus
from payment_review.routing import QUEUES, Router, generate, rules
from payment_review.storage import Cases
from payment_review.telemetry import Telemetry
from payment_review.workflow import ReviewService, build_graph


@dataclass(frozen=True)
class ReviewCase:
    group: str
    intake: CaseInput
    gold_policy: str | None
    gold_reason: str | None = None


def review_holdout() -> list[ReviewCase]:
    result = []
    normal_cases = (
        (
            "dup-2026",
            "posted",
            {"repeated_posting": True},
            (
                "Two entries show the same transfer reference.",
                "Same amount booked twice.",
                "Customer reports a second transfer entry.",
            ),
        ),
        (
            "delay-2026",
            "pending",
            {},
            (
                "Transfer is waiting for settlement.",
                "Funds have yet to show at destination.",
                "Dispatch completed but settlement remains pending.",
            ),
        ),
        (
            "fail-2026",
            "rejected",
            {"rejection_record": True},
            (
                "Receiving bank returned a rejection.",
                "Payment shows a failed status.",
                "Transfer instruction was declined.",
            ),
        ),
        (
            "disp-2026",
            "posted",
            {"customer_denies": True},
            (
                "Customer does not recognise this transfer.",
                "Customer denies authorising payment.",
                "Posted transaction is disputed.",
            ),
        ),
    )
    for policy, status, signals, descriptions in normal_cases:
        for i in range(9):
            result.append(
                ReviewCase(
                    "routine",
                    CaseInput(
                        as_of=date(2026, 3, 10 + i),
                        status=status,
                        channel="standard",
                        age_hours=12 + i,
                        retry_count=i % 2,
                        description=descriptions[i % 3],
                        **signals,
                    ),
                    policy,
                )
            )
    for i in range(10):
        result.append(
            ReviewCase(
                "conflict",
                CaseInput(
                    as_of=date(2026, 5, i + 1),
                    status="posted",
                    channel="instant",
                    age_hours=i,
                    retry_count=0,
                    customer_denies=True,
                    description="Posted transfer disputed by the customer.",
                ),
                None,
                "conflicting_policy",
            )
        )
    for i in range(7):
        result.append(
            ReviewCase(
                "outside_coverage",
                CaseInput(
                    as_of=date(2024, 12, 12 + i),
                    status="pending",
                    channel="standard",
                    age_hours=72,
                    retry_count=0,
                    description="Earlier pending transfer.",
                ),
                None,
                "no_applicable_policy",
            )
        )
    for i in range(7):
        result.append(
            ReviewCase(
                "ambiguous",
                CaseInput(
                    as_of=date(2026, 3, i + 1),
                    status="posted",
                    channel="instant",
                    age_hours=1,
                    retry_count=1,
                    repeated_posting=True,
                    customer_denies=True,
                    description="Customer denies one of two apparent bookings.",
                ),
                None,
                "uncertain_queue",
            )
        )
    return result


def classifier_report(router: Router) -> dict:
    holdout = generate(529, 160, holdout=True)
    truth = [item.label for item in holdout]
    model = []
    rule = []
    for item in holdout:
        scores = router.score(item.case)
        model.append(max(scores, key=scores.__getitem__))
        rule.append(rules(item.case) or "manual_triage")

    def summarize(predictions: list[str]) -> dict:
        precision, recall, f1, _ = precision_recall_fscore_support(
            truth, predictions, labels=list(QUEUES), average=None, zero_division=0
        )
        labels = [*QUEUES, "manual_triage"]
        return {
            "macro_f1": round(float(f1.mean()), 4),
            "coverage": sum(item != "manual_triage" for item in predictions) / len(predictions),
            "correct": sum(a == b for a, b in zip(truth, predictions, strict=True)),
            "per_queue": {
                queue: {"precision": round(float(p), 4), "recall": round(float(r), 4)}
                for queue, p, r in zip(QUEUES, precision, recall, strict=True)
            },
            "confusion_matrix": confusion_matrix(truth, predictions, labels=labels).tolist(),
            "confusion_labels": labels,
        }

    return {"cases": len(truth), "rules": summarize(rule), "logistic": summarize(model)}


def retrieval_report(index: PolicyIndex) -> dict:
    # Gold identifies the applicable section. Whole-corpus search has no route filter.
    retrieval_holdout = [item for item in review_holdout() if item.gold_policy]
    scores = {}
    for mode in ("lexical", "dense", "hybrid"):
        ranks = []
        for item in retrieval_holdout:
            passages, _ = index.evaluate(item.intake.description, item.intake.as_of, method=mode)
            ids = [row.id for row in passages]
            ranks.append(ids.index(item.gold_policy) + 1 if item.gold_policy in ids else 0)
        scores[mode] = {
            "recall_at_3": round(sum(rank > 0 for rank in ranks) / len(ranks), 4),
            "mrr_at_3": round(sum(1 / rank for rank in ranks if rank) / len(ranks), 4),
        }
    return {"cases": len(retrieval_holdout), "metrics": scores}


def flat(
    case: CaseInput, router: Router, index: PolicyIndex, provider: OfflineProvider, *, guarded: bool
) -> dict:
    analysis = router.analyse(case)
    queue: Queue | None = analysis["queue"]
    rows, actions = index.evaluate(f"{queue} {case.description}", case.as_of, queue=queue)
    reason = "no_applicable_policy" if not rows else None
    if guarded and queue is None:
        reason = "uncertain_queue"
    elif guarded and len(actions) > 1:
        reason = "conflicting_policy"
    return get_brief(
        case,
        analysis,
        {
            "reason": reason,
            "passages": [row.passage() for row in rows],
        },
        provider,
    )


def generate_report() -> dict:
    holdout = review_holdout()
    reports: dict[str, dict] = {}
    with TemporaryDirectory() as runtime:
        settings = Settings(data_dir=Path(runtime))
        database = Cases(settings)
        provider = OfflineProvider()
        index = PolicyIndex(database, provider)
        database.setup()
        index.setup()
        index.ingest(corpus())
        router = Router()
        routing = classifier_report(router)
        retrieval = retrieval_report(index)
        with SqliteSaver.from_conn_string(str(settings.data_dir / "graph.db")) as checkpoint:
            metrics = Telemetry()
            graph = build_graph(index, router, provider, checkpoint, metrics)
            service = ReviewService(database, graph, metrics)
            for name in ("single_pass", "guarded_flat", "langgraph"):
                latencies = []
                outcomes = []
                for item in holdout:
                    started = perf_counter()
                    if name == "langgraph":
                        brief = service.create(uuid4(), item.intake)["brief"]
                    else:
                        brief = flat(
                            item.intake, router, index, provider, guarded=name == "guarded_flat"
                        )
                    latencies.append((perf_counter() - started) * 1000)
                    cited = brief["citation"]
                    outcomes.append(
                        {
                            "group": item.group,
                            "expected_citation": item.gold_policy,
                            "expected_escalation": item.gold_reason,
                            "actual_citation": cited["id"] if cited else None,
                            "actual_escalation": brief["reason"],
                        }
                    )
                escalations = [row for row in outcomes if row["expected_escalation"]]
                normal = [row for row in outcomes if not row["expected_escalation"]]
                reports[name] = {
                    "evidence_selection_correct": sum(
                        row["actual_citation"] == row["expected_citation"] for row in normal
                    ),
                    "evidence_selection_expected": len(normal),
                    "escalations_detected": sum(
                        bool(row["actual_escalation"]) for row in escalations
                    ),
                    "reason_correct": sum(
                        row["actual_escalation"] == row["expected_escalation"]
                        for row in escalations
                    ),
                    "escalations_expected": len(escalations),
                    "false_escalations": sum(bool(row["actual_escalation"]) for row in normal),
                    "p50_ms": round(median(latencies), 2),
                    "p95_ms": round(quantiles(latencies, n=20, method="inclusive")[18], 2),
                    "failures": [
                        row
                        for row in outcomes
                        if row["actual_escalation"] != row["expected_escalation"]
                        or row["actual_citation"] != row["expected_citation"]
                    ],
                }
        database.engine.dispose()
    return {
        "scope": "Synthetic holdout and deterministic offline provider, sequential local process.",
        "hosted_latency_measured": False,
        "provider_calls": 0,
        "provider_cost_usd": 0,
        "basis": [
            "The classifier's fixed seed and input families differ from the holdout.",
            "Review labels are expected fixture policy IDs or escalation reasons.",
            "The guarded flat baseline shares policy checks with the graph.",
            "Graph timing includes SQLite intake and checkpoint writes and stops at human review.",
            "Offline exact citations are fixture checks. Generated claim support is unmeasured.",
        ],
        "routing": routing,
        "retrieval": retrieval,
        "workflow_cases": len(holdout),
        "workflow": reports,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    output = json.dumps(generate_report(), ensure_ascii=False, indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(output, encoding="utf-8")
    else:
        print(output, end="")


if __name__ == "__main__":
    main()
