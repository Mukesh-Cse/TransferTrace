from payment_review.brief import get_brief
from payment_review.models import CaseInput
from payment_review.provider import DependencyFailure, Draft, OfflineProvider
from payment_review.routing import EXAMPLES

EVIDENCE = [{"id": "p1", "text": "Check the latest status.", "action": "trace"}]


def test_draft_validation_and_dependency_failure():
    case = CaseInput.model_validate(EXAMPLES["pending"])
    analysis = {"queue": "delayed"}
    policy = {"passages": EVIDENCE}
    assert get_brief(case, analysis, policy, OfflineProvider())["suggested_action"] == "trace"

    class Invalid(OfflineProvider):
        def draft(self, facts, evidence):
            return Draft(policy_id="p1", quote="Unverified", review_note="Review."), {}

    class Unavailable(OfflineProvider):
        def draft(self, facts, evidence):
            raise DependencyFailure("timeout")

    assert get_brief(case, analysis, policy, Invalid())["reason"] == "invalid_citation"
    assert get_brief(case, analysis, policy, Unavailable())["reason"] == "draft_unavailable"
    assert (
        get_brief(case, analysis, policy | {"reason": "conflicting_policy"}, OfflineProvider())[
            "suggested_action"
        ]
        is None
    )
