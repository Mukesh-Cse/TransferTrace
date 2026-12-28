from payment_review.models import CaseInput
from payment_review.provider import DependencyFailure, Provider

LIMIT = 2


def get_brief(
    case: CaseInput,
    analysis: dict,
    policy: dict,
    provider: Provider,
    prior_review: str = "",
) -> dict:
    evidence = policy["passages"]
    reason = policy.get("reason")
    result = {
        "status": "needs_review",
        "reason": reason,
        "queue": analysis["queue"],
        "suggested_action": None,
        "citation": None,
        "review_note": None,
        "model": provider.generation_version,
        "tokens": {},
    }
    if reason:
        return result
    try:
        # Keep unnecessary intake fields out of the model call.
        facts = {
            "status": case.status,
            "channel": case.channel,
            "queue": analysis["queue"],
            "reviewer_feedback": prior_review,
        }
        draft, tokens = provider.draft(facts, evidence)
    except DependencyFailure:
        return result | {"reason": "draft_unavailable"}
    result["tokens"] = tokens
    passage = next((p for p in evidence if p["id"] == draft.policy_id), None)
    if passage is None or draft.quote != passage["text"]:
        return result | {"reason": "invalid_citation"}
    return result | {
        "status": "ready_for_review",
        "suggested_action": passage["action"],
        "citation": passage,
        # The model note remains subject to human review. Action is source-derived.
        "review_note": draft.review_note,
    }
