# TransferTrace

**Review a payment exception with the procedure that applied on the payment date.** TransferTrace suggests a review queue, retrieves versioned policy evidence and drafts a brief for an analyst. A reviewer can approve the brief, request a revision or defer the case. Each decision is tied to a case revision and recorded in its history.

[Public demo](https://transfertrace.soaringcypress1024.chatgpt.site) · [Get started](#run-the-demo) · [Evaluation](#measured-results) · [Architecture](docs/architecture.md) · [Cloud staging](docs/operations.md) · [Portfolio walkthrough](docs/portfolio.md)

The demo uses synthetic payment cases and fictional procedures. It has no connection to live payment systems. Approval records an analyst’s review of a brief.

## Public demo

[Open TransferTrace](https://transfertrace.soaringcypress1024.chatgpt.site). Choose a synthetic scenario, inspect the dated policy evidence and practice approving, revising or deferring the brief. The public site replays three snapshots exported from the offline Python service. Practice decisions live in browser storage. The full app below accepts custom synthetic intake and persists LangGraph review checkpoints on its server.

Build the same static export with `uv run python scripts/export_demo.py --out dist`. The output can be served by any static host and needs no credentials.

## Run the demo

**With Docker Compose** (PostgreSQL and pgvector):

```bash
docker compose up --build --wait
```

Open [the reviewer workspace](http://127.0.0.1:8080). Select **Delayed transfer**, prepare the brief, inspect its policy passage and record a decision. Select **Conflicting procedures** to see two active instructions and the disabled approval action. **Open saved case** reopens the latest 40 cases. A paused review survives an application restart.

**With uv** (Python 3.12 and SQLite, no Docker or credentials):

```bash
uv sync --locked
uv run uvicorn payment_review.app:app --host 127.0.0.1 --port 8080
```

Offline mode uses deterministic feature-hash embeddings and an extractive template. Vertex mode uses a configured Gemini model and Vertex embeddings. The exact deployed provider and implementation limits are described in [the operations guide](docs/operations.md). [API docs](http://127.0.0.1:8080/docs) and `/health/ready` are available in either mode.

## Measured results

The committed [offline report](eval/offline-results.json) contains the inputs’ scope, counts, model comparison, latency percentiles and failed reviews.

| Evidence | Recorded result |
|---|---|
| Routing on 160 independently seeded synthetic cases | Logistic regression macro-F1 **0.9074**. Rules **0.8024** with **72.5%** coverage. Results measure the synthetic generator’s signal design. |
| Whole-corpus retrieval on 36 labelled fixture queries | Recall@3 **0.667 lexical**, **0.750 dense**, **0.750 hybrid**. Dense had the highest MRR@3 on this small corpus. |
| Review workflow on 60 labelled fixtures | Single-pass RAG flagged **7/24** cases requiring escalation. Adding policy guards flagged **24/24** with flat code and **24/24** with LangGraph. All three cited the expected procedure on **36/36** routine fixtures. |
| Durability | Integration tests exercise restarting before review, concurrent duplicate approval, conflicting policy, timeout, and recovery after an interrupted worker. PostgreSQL and SQLite were both tested. |

LangGraph and the guarded flat baseline had the same fixture decisions. The graph adds durable checkpoints and a recoverable analyst handoff. The flat path has lower local latency. The run used zero paid provider calls. Generated prose support, live costs and hosted latency require a separate Vertex evaluation. See [evaluation notes](docs/evaluation.md).

## Verify and reproduce

```bash
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run pytest -q
uv run python -m payment_review.evaluate --out /tmp/transfertrace-results.json
```

Set `TEST_DATABASE_URL` to a disposable PostgreSQL database that permits the pgvector extension to include the Postgres test. GitHub CI supplies one. The local Docker Compose build and health check also run in CI.

## Repository map

| Path | Contents |
|---|---|
| `src/payment_review/` | FastAPI, reviewer UI, LangGraph orchestration, storage, retrieval, model providers and telemetry |
| `src/payment_review/data/policies.json` | Synthetic, versioned playbook fixtures with effective dates |
| `tests/` | Intake, classifier, retrieval, brief, checkpoint, failure and access tests |
| `eval/` | Recorded offline benchmark |
| `deploy/` and `.github/workflows/` | Immutable image staging, CI and an authenticated deployment smoke check |
| `docs/` | Design decisions, evaluation scope, screenshots, walkthrough and operations |

## Run the full app on Render

[Deploy the Render Blueprint](https://render.com/deploy?repo=https://github.com/Mukesh-Cse/TransferTrace). It uses the free Docker web service and the offline provider. To create the service manually, select `main`, the Docker runtime and the Free instance plan, then set `PAYMENT_MODEL_MODE=offline` and `PAYMENT_PUBLIC_DEMO=true`. The readiness path is `/health/ready`.

The public backend uses an HTTPS-only browser session to isolate reviews. Use synthetic cases only. Render’s free service can sleep on inactivity, and its ephemeral SQLite files can reset on restart or deployment. The [public replay](https://transfertrace.soaringcypress1024.chatgpt.site) remains available as a browser-local demo.

Cloud deployment requires a configured GCP project and scoped identities. The included staging workflow targets private Cloud Run with Cloud SQL, Secret Manager and Cloud Storage. See [deployment and rollback](docs/operations.md).
