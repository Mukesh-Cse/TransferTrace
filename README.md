# TransferTrace · Which rule applied when the payment happened?

**Turn a payment exception into a dated, cited review brief. When the evidence conflicts, stop the approval and show the analyst why.**

A customer disputes a transfer. Two procedures were active on the payment date, and they send the case to different teams. A search result can find either instruction. TransferTrace shows both, withholds a recommendation, and gives the analyst a place to record the next step.

**[Try the live app](https://transfertrace-demo.onrender.com)** · [Instant replay](https://transfertrace.soaringcypress1024.chatgpt.site) · [Results](#what-the-tests-show) · [Run locally](#run-it-yourself)

**24 of 24 escalation cases caught** with explicit policy checks, up from **7 of 24** with single-pass retrieval on the same synthetic benchmark. The live Render app runs the full FastAPI and LangGraph workflow in offline mode with fictional procedures and synthetic cases. [Benchmark data](eval/offline-results.json)

![TransferTrace displaying two conflicting procedures, a manual-review recommendation and a disabled Approve brief action](docs/screenshots/conflicting-procedures.png)

## A plausible rule can still be wrong

Payment-operations analysts handle delayed, duplicate, rejected and disputed transfers. For each exception, they have to establish what happened, find the procedure in force on that date, and leave a decision someone else can reconstruct. A keyword search can return a superseded procedure. A ranked AI answer can quote a real passage and still overlook a conflicting one. Either can send a case to the wrong queue, create a second handoff, or leave the next analyst guessing why the recommendation was made.

**Our insight is to separate finding evidence, deciding whether it supports a recommendation, and recording the human decision.** Ranking helps an analyst inspect relevant text. Eligibility checks decide which procedures count. The analyst owns the disposition. The application cannot move funds or change a payment.

## Try the decision, then try the conflict

| Try this in the [live reviewer workspace](https://transfertrace-demo.onrender.com) | What you can see | Why it matters |
|---|---|---|
| **Delayed transfer → Prepare review brief** | The brief suggests payment tracing and cites `delay-2026`. The current procedure calls for a dispatch timestamp and settlement status. | The analyst sees which evidence to collect and which dated procedure supports the suggestion. |
| **Conflicting procedures → Prepare review brief** | The usual disputes desk and a temporary special desk both apply to the May case. Both passages are visible, and **Approve brief** is disabled. | A lower-ranked conflicting instruction still blocks approval. The service will also reject approval at the API. |
| **Incomplete intake → Prepare review brief** | The brief shows manual triage when the intake cannot establish a queue. | A case can remain unresolved with an explicit reason. |
| **Add a reviewer note, decide, then reopen the case** | Approve a ready brief, request a revision, or defer. The case retains its revision and the decision history. | The next reviewer can see what was decided. An identical API retry returns the saved result, and stale decisions are rejected. |

The [instant replay](https://transfertrace.soaringcypress1024.chatgpt.site) starts with exported briefs from the Python app and stores practice decisions in your browser. Use Render to submit your own synthetic intake and exercise the server-side workflow. Free Render instances may take time to wake and can lose demo records on restart or deployment. [Fixture policies](src/payment_review/data/policies.json) · [API docs](https://transfertrace-demo.onrender.com/docs)

## What the tests show

### The policy checks caught 17 more escalation cases

We ran three versions over **60 labelled synthetic fixtures**, with 36 routine cases, 10 policy conflicts, seven dates outside policy coverage and seven ambiguous intakes. The same fixture labels and offline provider were used for all three versions. [Evaluation method](docs/evaluation.md) · [Raw results and failures](eval/offline-results.json)

| Workflow | Escalations caught | Expected citation on routine cases | False escalations on routine cases | Local p95 to brief |
|---|---:|---:|---:|---:|
| Single-pass retrieval and drafting | 7/24 | 36/36 | 0/36 | 1.18 ms |
| Flat workflow with explicit checks | **24/24** | 36/36 | 0/36 | 1.13 ms |
| LangGraph with the same checks and stored review state | **24/24** | 36/36 | 0/36 | 56.92 ms |

**The checks explain the accuracy gain.** Flat code and LangGraph made identical decisions on these fixtures. The graph took longer locally and added a checkpointed pause, resume and recovery path for human review. Graph timing includes SQLite intake and checkpoint writes. Flat timing excludes those writes. These are sequential local timings with zero paid model calls. Hosted latency and analyst handling time remain unmeasured.

### Two checks kept the ML claims in proportion

- **Queue routing.** On 160 seeded synthetic holdout cases, logistic regression reached **0.9074 macro-F1** at 100% coverage. Rules reached **0.8024** at 72.5% coverage. The classifier score alone does not determine the live workflow’s decision. TransferTrace gives clear rules priority, uses the classifier as a fallback, and holds conflicting intake for manual triage.
- **Evidence retrieval.** On 36 whole-corpus fixture queries, Recall@3 was **0.667 lexical**, **0.750 dense**, and **0.750 hybrid**. Dense retrieval also led on MRR@3. The corpus contains seven fictional procedures. The experiment provides a baseline for comparing search methods as the corpus grows. [Raw metrics](eval/offline-results.json)

### The deployed workflow works end to end

On the public Render service, a synthetic delayed transfer produced the expected citation and the approval appeared in history. The conflict fixture rejected approval, and a separate browser session could not open the saved case. **13 tests passed** in GitHub Actions, alongside the Docker smoke test. The tests cover SQLite and PostgreSQL, restarting before approval, concurrent duplicate decisions, provider timeout and recovery after an interrupted worker. [Live app](https://transfertrace-demo.onrender.com) · [Verified CI run](https://github.com/Mukesh-Cse/TransferTrace/actions/runs/52365306428)

## How we built it

```mermaid
flowchart LR
    A["Analyst submits a payment exception"] --> B["FastAPI validates intake"]
    B --> C["LangGraph case worker suggests a queue"]
    C --> D["Policy worker filters by date and ranks evidence"]
    D --> E{"Missing, conflicting, or uncertain?"}
    E -->|Yes| F["Hold with reasons and available evidence"]
    E -->|No| G["Validate the quoted passage and derive the action"]
    F --> H["Checkpoint and pause for analyst review"]
    G --> H
    H -->|Request revision| C
    H -->|Approve eligible brief or defer| I["Record decision against the case revision"]
    J[("Versioned policy corpus")] --- D
    K[("SQLite or PostgreSQL")] --- H
```

| Design decision | Why we made it |
|---|---|
| **Filter before ranking** | The policy worker restricts candidates to the suggested queue and the payment date before combining lexical and dense rankings. The conflict check evaluates all applicable actions, even when one sits outside the visible top results. |
| **Ground actions in the selected policy record** | The brief must supply a valid passage ID and an exact quote. The action comes from the source record. Render uses deterministic extractive drafting. The optional Gemini adapter can draft a note from selected evidence and limited case facts. Quote verification establishes provenance. The reviewer still checks whether the generated note follows from the source. |
| **Pause the workflow at a real review boundary** | LangGraph hands work to bounded case and policy workers, then stops at a human-review interrupt. The API serializes decisions for each case and checks the expected revision and operation ID. SQLite supports a small demo. PostgreSQL uses per-case locks, and pgvector supports exact vector search on the local Compose path. |

FastAPI provides the reviewer interface and API. scikit-learn handles queue triage. Docker packages both storage paths, and GitHub Actions exercises the service with PostgreSQL and checks the container boots. [Detailed architecture](docs/architecture.md) · [Operations and deployment](docs/operations.md)

## What this could change in a real payments team

A reviewer could spend less time comparing procedure versions and hand off a case with its evidence and decision intact. We have demonstrated those workflow mechanics on synthetic data. We have yet to measure time saved, routing errors prevented, or analyst agreement on actual work.

The next test is a **paired analyst study** on the same authorized cases using the existing workflow and TransferTrace. Measure median time to a defensible decision, wrong-queue assignments, missed conflicts, unsupported draft claims, and how often the next reviewer can reconstruct the decision. For a wider pilot, add individual identities, role-based access and retention rules. Move policy ingestion out of application startup and measure retrieval as the corpus grows. Report cold and warm latency and provider costs separately before making scale claims. [Evaluation protocol](docs/evaluation.md)

## Run it yourself

**Docker Compose with PostgreSQL and pgvector**

```bash
docker compose up --build --wait
```

**Python 3.12 with uv and local SQLite**

```bash
uv sync --locked
uv run uvicorn payment_review.app:app --host 127.0.0.1 --port 8080
```

Open [the workspace](http://127.0.0.1:8080) or [the API docs](http://127.0.0.1:8080/docs). Reproduce the benchmark and tests with the locked dependencies:

```bash
uv run pytest -q
uv run python -m payment_review.evaluate --out /tmp/transfertrace-results.json
```

GitHub Actions supplies PostgreSQL for integration testing. Locally, set `TEST_DATABASE_URL` to a disposable database with pgvector to include that test. For a browser-local export, run `uv run python scripts/export_demo.py --out dist`. [Render Blueprint](render.yaml) · [Walkthrough](docs/portfolio.md)

**Project by [Mukesh Gangalapuram](https://github.com/Mukesh-Cse).** The scenarios and policies were created for this demo.
