from payment_review.models import CaseInput
from payment_review.routing import EXAMPLES, Router, generate, rules


def test_reproducibility_and_review_routing():
    assert generate(417, 20) == generate(417, 20)
    assert generate(417, 20) != generate(418, 20, holdout=True)
    router = Router()
    pending = CaseInput.model_validate(EXAMPLES["pending"])
    assert rules(pending) == router.analyse(pending)["queue"] == "delayed"
    assert abs(sum(router.score(pending).values()) - 1) < 1e-8
    ambiguous = pending.model_copy(update={"customer_denies": True})
    assert router.analyse(ambiguous)["queue"] is None
