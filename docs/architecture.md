# Architecture and implementation

```mermaid
flowchart TD
    Intake["Typed synthetic case"] --> API["FastAPI and reviewer workspace"]
    API --> Lock["Case ID and database lock"]
    Lock --> S["LangGraph supervisor"]
    S --> C["Case worker · rules and logistic score"]
    C --> P["Policy worker · date filter and hybrid retrieval"]
    P --> D["Structured brief and exact citation check"]
    D --> H["Checkpoint and human review interrupt"]
    H -->|Request revision| S
    H -->|Approve or defer| A["Recorded disposition"]
    DB[("PostgreSQL and pgvector")] --- P
    DB --- Lock
    DB --- H
```

## Interfaces and state

- `PUT /api/cases/{uuid}` creates a case with a client-generated ID. Retrying the same payload and UUID returns the existing result. Reusing the ID with different intake returns HTTP 409.
- `GET /api/cases/{uuid}` reads the last completed brief or paused review. A failed stage that left a partial checkpoint returns a retryable conflict until intake is retried.
- `POST /api/cases/{uuid}/review` takes the expected revision, decision, reviewer note and an operation ID. The service locks the case before resuming the graph. The checkpoint contains the operation ID, actor and timestamp. Identical retries return the saved state. Stale revisions and changed payloads return HTTP 409.
- The supervisor dispatches the case worker before the policy worker because lookup depends on the suggested queue. Both workers are subgraphs with a bounded interface. The graph pauses at a real LangGraph interrupt. Requesting a revision runs the workers again with the reviewer’s note available to the model. The brief may be revised twice. A held brief can be deferred or revised.

The case index and graph checkpoints use separate persistence. SQLite stores them in two local files and serializes writes while a review is in progress. This keeps the offline demo simple. PostgreSQL locks one case row per operation so different cases can proceed independently. Graph checkpoint writes are separate from that lock transaction. After a partial failure, the retry path reconciles from the durable checkpoint. Tests cover a worker crashing before the brief and duplicate approval after resume.

## Retrieval and model contract

Dates use the case’s payment date with a half-open validity interval. A compiled policy snapshot is bundled with each image. The database key also includes the embedding-provider version. Policy IDs are versioned identifiers and changed payloads under an existing identifier are rejected.

The SQLite path uses token overlap and an alias-aware hashed vector. PostgreSQL uses native full-text search and exact pgvector distance. The candidate lists are fused by reciprocal rank. The policy worker checks all applicable actions for the selected queue, including instructions outside the visible top results. The corpus is small enough for exact search and automatic startup ingestion. A larger corpus would need a separate ingestion job and measured index tuning.

The Gemini adapter receives structured case facts and candidate passages. It returns a passage ID, verbatim quote and model-authored review note. The application rejects a quote that differs from the selected passage and derives the action from the source record. A human judges whether the note follows from the source. Provider failures produce a reviewable held brief. No model output can expand the available tools or write to a payment system.

## From local prototype to staging

- Core code is under `src/payment_review/`; tests exercise the normal HTTP and database paths. [CI](../.github/workflows/ci.yml)
- JSON-only state-changing requests, bounded input size, configured Basic authentication and a browser content policy protect the demo workspace. Cloud Run adds private IAM ingress and a scoped service identity. The demo has one shared reviewer role. A wider roll-out would require individual identities, role and case-level authorisation, and a retention policy.
- Request-stage histograms and low-cardinality outcome/token counters are served at `/metrics`. Stage logs leave out case text and policy passages. A staging alert and latency/cost experiments depend on a working cloud deployment. [Operations](operations.md)
