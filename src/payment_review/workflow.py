from datetime import UTC, datetime
from typing import TypedDict
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from payment_review.brief import LIMIT, get_brief
from payment_review.models import CaseInput, ReviewInput
from payment_review.provider import DependencyFailure, Provider
from payment_review.retrieval import PolicyIndex
from payment_review.routing import Router
from payment_review.storage import WORKSPACE, Cases
from payment_review.telemetry import Telemetry, log


class State(TypedDict, total=False):
    case: dict
    analysis: dict
    policy: dict
    brief: dict
    revision: int
    history: list[dict]
    disposition: str


class WorkflowError(Exception):
    def __init__(self, status: int, code: str) -> None:
        self.status = status
        self.code = code


def build_graph(
    index: PolicyIndex, router: Router, provider: Provider, checkpoint, metrics: Telemetry
):
    def analyse(state: State) -> dict:
        with metrics.stage("case_worker"):
            return {"analysis": router.analyse(CaseInput.model_validate(state["case"]))}

    def find_policy(state: State) -> dict:
        with metrics.stage("policy_worker"):
            case = CaseInput.model_validate(state["case"])
            queue = state["analysis"]["queue"]
            if queue is None:
                return {"policy": {"reason": "uncertain_queue", "passages": []}}
            try:
                policies, actions = index.evaluate(
                    f"{queue} {case.description}", case.as_of, queue=queue
                )
            except DependencyFailure:
                return {"policy": {"reason": "retrieval_unavailable", "passages": []}}
            reason = None
            if len(actions) > 1:
                reason = "conflicting_policy"
            elif not policies:
                reason = "no_applicable_policy"
            return {"policy": {"reason": reason, "passages": [p.passage() for p in policies]}}

    def draft(state: State) -> dict:
        with metrics.stage("draft"):
            history = state.get("history", [])
            note = history[-1]["note"] if history else ""
            brief = get_brief(
                CaseInput.model_validate(state["case"]),
                state["analysis"],
                state["policy"],
                provider,
                note,
            )
            outcome = brief["reason"] or "ready_for_review"
            metrics.briefs.labels(outcome).inc()
            log.info("event=brief_result outcome=%s", outcome)
            for kind, count in brief["tokens"].items():
                metrics.tokens.labels(kind).inc(count)
            return {"brief": brief, "revision": state.get("revision", 0) + 1}

    def review(state: State) -> dict:
        decision = interrupt(
            {
                "revision": state["revision"],
                "status": state["brief"]["status"],
                "reason": state["brief"]["reason"],
            }
        )
        return {
            "history": [*state.get("history", []), decision],
            "disposition": decision["decision"],
        }

    def supervisor(state: State) -> dict:
        # Fixed delegation order. Policy lookup depends on the case worker's queue.
        return {"disposition": "in_progress"}

    case_worker = StateGraph(State)
    case_worker.add_node("classify", analyse)
    case_worker.add_edge(START, "classify")
    case_worker.add_edge("classify", END)
    policy_worker = StateGraph(State)
    policy_worker.add_node("search", find_policy)
    policy_worker.add_edge(START, "search")
    policy_worker.add_edge("search", END)

    graph = StateGraph(State)
    graph.add_node("supervisor", supervisor)
    graph.add_node("case_worker", case_worker.compile())
    graph.add_node("policy_worker", policy_worker.compile())
    graph.add_node("draft", draft)
    graph.add_node("review", review)
    graph.add_edge(START, "supervisor")
    graph.add_edge("supervisor", "case_worker")
    graph.add_edge("case_worker", "policy_worker")
    graph.add_edge("policy_worker", "draft")
    graph.add_edge("draft", "review")
    graph.add_conditional_edges(
        "review",
        lambda state: "retry" if state["disposition"] == "revise" else "finish",
        {"retry": "supervisor", "finish": END},
    )
    return graph.compile(checkpointer=checkpoint)


class ReviewService:
    def __init__(self, cases: Cases, graph, metrics: Telemetry) -> None:
        self.cases = cases
        self.graph = graph
        self.metrics = metrics

    @staticmethod
    def config(case_id: UUID) -> dict:
        return {"configurable": {"thread_id": str(case_id)}, "recursion_limit": 40}

    def _invoke(self, value: dict | Command | None, config: dict) -> None:
        with self.metrics.stage("workflow"):
            self.graph.invoke(value, config)

    def _recover(self, config: dict):
        state = self.graph.get_state(config)
        if state.next and not state.interrupts:
            self._invoke(None, config)
        return self.graph.get_state(config)

    def _view(self, case_id: UUID, snapshot) -> dict:
        if not snapshot.values.get("brief") or (snapshot.next and not snapshot.interrupts):
            raise WorkflowError(409, "workflow_incomplete_retry_intake")
        values = snapshot.values
        disposition = values["disposition"]
        return {
            "id": str(case_id),
            "case": values["case"],
            "phase": "awaiting_review" if snapshot.interrupts else disposition,
            "analysis": values["analysis"],
            "evidence": values["policy"]["passages"],
            "brief": values["brief"],
            "history": values.get("history", []),
            "revision": values["revision"],
        }

    def create(self, case_id: UUID, case: CaseInput, owner: str = WORKSPACE) -> dict:
        payload = case.model_dump(mode="json")
        self.cases.ensure(case_id, payload, owner)
        with self.cases.lock(case_id, owner) as stored:
            if stored is None:
                raise WorkflowError(404, "case_not_found")
            if stored != payload:
                raise WorkflowError(409, "case_id_reused_with_different_input")
            config = self.config(case_id)
            snapshot = self._recover(config)
            if not snapshot.values:
                self._invoke({"case": payload, "history": []}, config)
                snapshot = self.graph.get_state(config)
            return self._view(case_id, snapshot)

    def get(self, case_id: UUID, owner: str = WORKSPACE) -> dict:
        if not self.cases.owns(case_id, owner):
            raise WorkflowError(404, "case_not_found")
        snapshot = self.graph.get_state(self.config(case_id))
        if not snapshot.values:
            raise WorkflowError(404, "case_not_found")
        return self._view(case_id, snapshot)

    def review(
        self, case_id: UUID, review: ReviewInput, actor: str, owner: str = WORKSPACE
    ) -> dict:
        with self.cases.lock(case_id, owner) as stored:
            if stored is None:
                raise WorkflowError(404, "case_not_found")
            config = self.config(case_id)
            snapshot = self._recover(config)
            values = snapshot.values
            if not values.get("brief"):
                raise WorkflowError(409, "workflow_incomplete_retry_intake")
            payload = review.model_dump() | {"actor": actor}
            for previous in values.get("history", []):
                if previous["operation_id"] == review.operation_id:
                    if {key: previous[key] for key in payload} != payload:
                        raise WorkflowError(409, "operation_id_reused_with_different_input")
                    return self._view(case_id, snapshot)
            if not snapshot.interrupts or values["revision"] != review.expected_revision:
                raise WorkflowError(409, "stale_review")
            if review.decision == "approve" and values["brief"]["status"] != "ready_for_review":
                raise WorkflowError(409, "brief_requires_revision_or_deferral")
            if review.decision == "revise" and values["revision"] > LIMIT:
                raise WorkflowError(409, "revision_limit_reached")
            event = payload | {"recorded_at": datetime.now(UTC).isoformat()}
            self._invoke(Command(resume=event), config)
            return self._view(case_id, self.graph.get_state(config))
