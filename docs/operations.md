# Private GCP staging

The repository includes an opt-in staging workflow. Local verification uses the offline model with SQLite and Compose/PostgreSQL. A GCP project, attached identities and billing are required to run the hosted workflow or test live Vertex inference.

## Provision once

1. Enable Cloud Run, Artifact Registry, Cloud SQL, Secret Manager and Cloud Storage in the staging project. Enable Vertex AI only for Vertex mode. Use a project with an agreed billing budget.
2. Create a regional Docker Artifact Registry repository, a PostgreSQL Cloud SQL database that supports pgvector, and a private staging snapshot bucket. Use retention and lifecycle settings appropriate for synthetic artifacts. The app creates its tables and LangGraph checkpoint schema at startup. Enable the `vector` extension beforehand if the app role lacks permission to create it.
3. Store the database URL and a dedicated reviewer password of at least 16 characters as versioned secrets. For the Cloud SQL Unix socket use a URL such as `postgresql://APP_USER:URL_ENCODED_PASSWORD@/transfertrace?host=/cloudsql/PROJECT:REGION:INSTANCE`. Give the app database role ownership of its own staging schema and enough connections for two Cloud Run instances. Use staging-specific credentials.
4. Configure Workload Identity Federation for this repository’s main branch and staging environment. Create separate deployment, runtime and smoke-test service accounts. Scope the deployer to writing the artifact repository and snapshot objects, deploying the service and acting as the runtime identity. Give the runtime Cloud SQL Client and secret access on the two required secrets, plus Vertex AI User in Vertex mode. Give the smoke identity Cloud Run Invoker on this service. Do not assign standing service-account keys to GitHub.
5. In GitHub, create the `staging` environment and configure its variables from [the workflow](../.github/workflows/staging.yml). `DATABASE_SECRET_VERSION` and `REVIEW_SECRET_VERSION` contain references such as `transfertrace-db:1`, not secret values. Configure required reviewers on the environment when appropriate.
6. Dispatch **Deploy private GCP staging** from main. Start with `offline`. Verify the workflow’s IAM-authenticated health check. Re-dispatch with `vertex` after confirming model availability in your Vertex region. The deploy script archives the fixture snapshot and release manifest by SHA and deploys a digest-addressed image.

## Smoke test, monitoring and rollback

- To use the reviewer UI, connect to the private service via an approved authenticated Cloud Run proxy and sign in as the configured reviewer. For an API client carrying both credentials, put the Cloud Run ID token in `X-Serverless-Authorization` and send HTTP Basic authentication using `Authorization`. Keep both credentials out of command history and logs.
- The deployed app writes `event=brief_result outcome=...` and stage timings without case content. To create a Cloud Logging alert, filter the Cloud Run service and match `outcome=retrieval_unavailable` or `outcome=draft_unavailable`. Connect the intended notification channel. Exercise that alert in staging with a deliberately unavailable **test revision**, or verify delivery with a staging-only test log clearly labelled as simulated. The application also exposes authenticated Prometheus histograms and token/outcome counters for a scraper.
- List previous revisions with `gcloud run revisions list --service "$CLOUD_RUN_SERVICE" --region "$GCP_REGION"`. For a known healthy revision, route traffic back with `gcloud run services update-traffic "$CLOUD_RUN_SERVICE" --region "$GCP_REGION" --to-revisions "$PREVIOUS_REVISION=100"`. Check readiness and an existing paused synthetic case. Keep schema changes backward-compatible across revisions before relying on image rollback.
- Local persistence is in `.runtime/` for SQLite or the Compose `reviews` volume for PostgreSQL. `docker compose down` retains demo data. Use a separate disposable database in tests.

## Build behind a TLS-inspecting proxy

If your approved proxy's CA is absent from the container trust store, pass the trusted combined CA bundle as the Docker BuildKit secret `build_ca`. The Dockerfile uses it only during dependency installation. Keep TLS verification enabled.

```bash
docker build --secret id=build_ca,src=/path/to/trusted-ca-bundle.pem -t transfertrace .
```
