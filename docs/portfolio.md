# Portfolio walkthrough

## Three-minute demo

1. **0:00–0:35 — Intake.** Explain why policy version and review ownership matter. Start the delayed-transfer example. Show the suggested queue and the payment-date filter.
2. **0:35–1:20 — Evidence and approval.** Show the dated policy source, suggested action and draft note. Explain that an exact quote verifies provenance while the reviewer judges the model’s interpretation. Record a decision.
3. **1:20–2:10 — Conflict and recovery.** Open the conflicting-procedures example and point out why approval is unavailable. Restart the application and reopen the saved case, then defer it with a reason.
4. **2:10–3:00 — Evidence.** Open the benchmark. Explain the flat workflow’s lower latency, the identical escalation result once both implementations share guards, and the checkpoint and reviewer guarantees tested in CI.

[Desktop reviewer screenshot](screenshots/reviewer.png) · [Mobile conflict screenshot](screenshots/conflict-mobile.png) · [Benchmark](../eval/offline-results.json)

## Nordea alignment

| Posting signal | Project evidence |
|---|---|
| Foundational Python, maintainable delivery | Typed FastAPI contracts, separate model and storage interfaces, bounded inputs, tests and a versioned container |
| ML implementation | Rules and logistic regression compared on a defined routing holdout, with explicit limitations |
| Desirable agent framework experience | LangGraph worker subgraphs, checkpointer, interrupt/resume and idempotent review history |
| Generative AI and production learning | Versioned hybrid retrieval, schema-bound drafting, tested fallback and an observed comparison with flat alternatives |
| Cloud and testing | Compose/PostgreSQL integration, GitHub CI, private Cloud Run deployment configuration and a staging runbook |
| Collaboration and business case | A reviewer workflow and acceptance criteria. External analyst feedback and real-workload validation remain open. |

## CV and LinkedIn wording

**CV** — “Built TransferTrace, a FastAPI and LangGraph prototype for synthetic payment-exception review. Implemented dated policy retrieval with pgvector and durable human review. On 60 synthetic workflow cases, the guarded graph escalated all 24 cases requiring review and matched the guarded flat baseline.”

**LinkedIn** — “TransferTrace prepares a cited brief for a payment-operations analyst. In a 60-case synthetic benchmark, policy guardrails caught 24 of 24 escalation cases. LangGraph preserved review state across restarts. The repository includes the flat comparison, failures, screenshots, and a private Cloud Run staging workflow.”

## Interview questions

- **Why a deterministic supervisor?** The order is known. Policy retrieval depends on the case worker’s queue. Fixed delegation keeps the available routes inspectable and leaves model output outside orchestration decisions.
- **What did LangGraph improve?** Durable analyst pause/resume and recoverable execution. The guarded flat baseline matched its offline fixture decisions and was faster. The escalation improvement came from explicit policy rules.
- **How do you prevent using obsolete procedures?** Query by effective interval before ranking. Check all applicable actions for conflict and refuse to prepare a ready brief if they disagree. Versioned IDs cannot be overwritten with changed text.
- **How would you measure readiness for live use?** First run paid Vertex inference on frozen cases and annotate each generated claim. Then assess reviewer corrections, realistic data authority and scope, and hosted latency/cost under a controlled trial.
