#!/usr/bin/env bash
# Deploy an immutable image to a private, pre-provisioned staging project.
set -euo pipefail

: "${GCP_PROJECT:?}"
: "${GCP_REGION:?}"
: "${CLOUD_RUN_SERVICE:?}"
: "${CLOUD_SQL_INSTANCE:?}"
: "${RUNTIME_SERVICE_ACCOUNT:?}"
: "${POLICY_SNAPSHOT_BUCKET:?}"
: "${DATABASE_SECRET_VERSION:?Set secret name:version}"
: "${REVIEW_SECRET_VERSION:?Set secret name:version}"

image=${1:?Pass an Artifact Registry image by digest}
[[ $image =~ ^[a-z0-9-]+-docker\.pkg\.dev/.+@sha256:[a-f0-9]{64}$ ]] || {
    echo "Expected an immutable Artifact Registry image digest" >&2
    exit 2
}
for secret in "$DATABASE_SECRET_VERSION" "$REVIEW_SECRET_VERSION"; do
    [[ $secret =~ ^[a-zA-Z0-9_-]+:[1-9][0-9]*$ ]] || {
        echo "Use numeric Secret Manager versions" >&2
        exit 2
    }
done

model_mode=${PAYMENT_MODEL_MODE:-offline}
[[ $model_mode == offline || $model_mode == vertex ]] || exit 2
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
source_file="$root/src/payment_review/data/policies.json"
policy_hash=$(sha256sum "$source_file" | cut -d ' ' -f1)
commit=$(git -C "$root" rev-parse HEAD)
digest=${image##*@sha256:}
archive="gs://$POLICY_SNAPSHOT_BUCKET/transfertrace"
manifest=$(mktemp)
trap 'rm -f -- "$manifest"' EXIT

archive_if_absent() {
    if ! gcloud storage objects describe "$2" >/dev/null 2>&1; then
        gcloud storage cp --if-generation-match=0 "$1" "$2"
    fi
}

archive_if_absent "$source_file" "$archive/policies/$policy_hash.json"
jq -n --arg hash "$policy_hash" --arg commit "$commit" --arg image "$image" \
    '{policy_sha256: $hash, commit: $commit, image: $image}' > "$manifest"
archive_if_absent "$manifest" "$archive/releases/$digest.json"

gcloud run deploy "$CLOUD_RUN_SERVICE" \
    --project "$GCP_PROJECT" --region "$GCP_REGION" --image "$image" \
    --service-account "$RUNTIME_SERVICE_ACCOUNT" --no-allow-unauthenticated \
    --set-cloudsql-instances "$CLOUD_SQL_INSTANCE" \
    --update-secrets "DATABASE_URL=$DATABASE_SECRET_VERSION,PAYMENT_REVIEW_PASSWORD=$REVIEW_SECRET_VERSION" \
    --update-env-vars "GOOGLE_CLOUD_PROJECT=$GCP_PROJECT,PAYMENT_MODEL_MODE=$model_mode" \
    --min-instances 0 --max-instances 2 --concurrency 4 --timeout 120 --memory 1Gi \
    --startup-probe "httpGet.path=/health/ready,timeoutSeconds=3,periodSeconds=10,failureThreshold=20"
