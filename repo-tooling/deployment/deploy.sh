#!/usr/bin/env bash
# deploy.sh — build, container-smoke, and deploy Agent Assist Demo Console to Cloud Run.
#
# Supports two explicit Cloud Run profiles from one codebase:
#   1. Internal IAP Demo (default when --tenant / AA_DEMO_TENANT is unset):
#      Direct *.run.app service with Cloud Run Native IAP (--ingress=all
#      --no-allow-unauthenticated --iap), zero Load Balancer / Serverless NEG / DNS
#      dependencies, single instance (--min-instances 1 --max-instances 1
#      --no-cpu-throttling --session-affinity), and AA_DEMO_TENANT unset.
#      Pass --iap-inherited in shared org projects with project-level IAP bindings.
#   2. Customer Tenant Leave-Behind (--tenant <slug> or AA_DEMO_TENANT=<slug>):
#      Sets AA_DEMO_TENANT=<slug> (enforcing fail-closed tenant isolation, 3-tier RBAC,
#      and 7-day HMAC /invite/<token> links), mounts CONSOLE_SESSION_SIGNING_KEY, and
#      supports either Cloud Run --iap or --public (authenticated at the app edge via
#      TENANT_ADMINS + TENANT_BOOTSTRAP_CODE / /invite/<token>).
#
#   repo-tooling/deployment/deploy.sh --project <PROJECT_ID> [--region us-central1]
#       [--service agent-assist-demo-console] [--tenant <TENANT_SLUG>] [--public]
#       [--iap-inherited] [--iap-members <CSV>] [--load-balancer --origin https://HOST]
#       [--build-dir demo-build/03-build] [--image <EXISTING_IMAGE>] [--allow-dirty]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

PROJECT="${GCP_PROJECT:-${GOOGLE_CLOUD_PROJECT:-}}"
REGION="${GCP_REGION:-us-central1}"
SERVICE="${SERVICE:-agent-assist-demo-console}"
REPOSITORY="${AR_REPOSITORY:-demo-apps}"
BUILD_DIR="${CONSOLE_BUILD_DIR:-demo-build/03-build}"
TENANT="${AA_DEMO_TENANT:-}"
RUNTIME_SA="${RUNTIME_SA:-}"
ORIGIN_OVERRIDE="${CANONICAL_ORIGIN:-}"
IMAGE_OVERRIDE="${IMAGE_OVERRIDE:-}"
BUILD_SA="${CLOUD_BUILD_SA:-}"
IAP_MEMBERS="${IAP_MEMBERS:-${GECX_IAP_MEMBERS:-}}"
IAP_INHERITED="${IAP_INHERITED:-false}"
PUBLIC=false
LOAD_BALANCER=false
ALLOW_DIRTY=false

while [[ $# -gt 0 ]]; do
  case "$1" in
    --project) PROJECT="$2"; shift 2 ;;
    --region) REGION="$2"; shift 2 ;;
    --service) SERVICE="$2"; shift 2 ;;
    --repository) REPOSITORY="$2"; shift 2 ;;
    --build-dir) BUILD_DIR="$2"; shift 2 ;;
    --tenant) TENANT="$2"; shift 2 ;;
    --runtime-sa) RUNTIME_SA="$2"; shift 2 ;;
    --origin) ORIGIN_OVERRIDE="${2%/}"; shift 2 ;;
    --image) IMAGE_OVERRIDE="$2"; shift 2 ;;
    --build-sa) BUILD_SA="$2"; shift 2 ;;
    --iap-members) IAP_MEMBERS="$2"; shift 2 ;;
    --iap-inherited) IAP_INHERITED=true; shift ;;
    --public) PUBLIC=true; shift ;;
    --load-balancer) LOAD_BALANCER=true; shift ;;
    --allow-dirty) ALLOW_DIRTY=true; shift ;;
    -h|--help) sed -n '2,23p' "$0"; exit 0 ;;
    *) echo "deploy: unknown argument: $1" >&2; exit 2 ;;
  esac
done

if [[ -z "$PROJECT" ]]; then
  echo "deploy: pass --project <PROJECT_ID> or set GCP_PROJECT" >&2
  exit 2
fi

if [[ "$LOAD_BALANCER" == true && -z "$ORIGIN_OVERRIDE" ]]; then
  echo "deploy: --load-balancer requires --origin https://<HOSTNAME>" >&2
  exit 2
fi

if [[ "$LOAD_BALANCER" == true && "$PUBLIC" == true ]]; then
  echo "deploy: --load-balancer and --public are mutually exclusive" >&2
  exit 2
fi

if [[ "$PUBLIC" == true && -z "$TENANT" ]]; then
  echo "deploy: --public requires --tenant <TENANT_SLUG> (anonymous billable sessions are forbidden)" >&2
  exit 2
fi

if [[ "$ALLOW_DIRTY" != true && -n "$(git status --porcelain)" ]]; then
  echo "deploy: commit the deployment candidate before building its image (or pass --allow-dirty)" >&2
  exit 1
fi

GCLOUD_BIN="gcloud"
if command -v gcloud-corp >/dev/null 2>&1 && [[ "${GCP_AUTH_ENV:-}" == "corp" || "$PROJECT" == google.com:* ]]; then
  GCLOUD_BIN="gcloud-corp"
fi
g() { "$GCLOUD_BIN" --project "$PROJECT" --quiet "$@"; }

SA="${RUNTIME_SA:-aa-demo-console-runtime@${PROJECT}.iam.gserviceaccount.com}"
NUMBER="$(g projects describe "$PROJECT" --format='value(projectNumber)')"

if [[ -n "$ORIGIN_OVERRIDE" ]]; then
  CANONICAL_URL="$ORIGIN_OVERRIDE"
else
  EXISTING_URL="$(g run services describe "$SERVICE" --region="$REGION" --format='value(status.url)' 2>/dev/null || true)"
  CANONICAL_URL="${EXISTING_URL:-https://${SERVICE}-${NUMBER}.${REGION}.run.app}"
fi

COMMIT_SHA="$(git rev-parse HEAD)"
SHORT_SHA="$(git rev-parse --short HEAD)$([[ -n "$(git status --porcelain)" ]] && echo -dirty || true)"
IMAGE="${IMAGE_OVERRIDE:-${REGION}-docker.pkg.dev/${PROJECT}/${REPOSITORY}/${SERVICE}:${SHORT_SHA}}"

if [[ -z "$IMAGE_OVERRIDE" ]]; then
  echo "== Cloud Build + container smoke ($IMAGE)"
  BUILD_ARGS=(
    builds submit .
    --region="$REGION"
    --config=cloudbuild.yaml
    --substitutions="_COMMIT=${SHORT_SHA},_SERVICE=${SERVICE},_REGION=${REGION},_REPOSITORY=${REPOSITORY},_ORIGIN=${CANONICAL_URL},_BUILD_DIR=${BUILD_DIR}"
  )
  if [[ -n "$BUILD_SA" ]]; then
    BUILD_ARGS+=(--service-account="projects/${PROJECT}/serviceAccounts/${BUILD_SA}")
  fi
  g "${BUILD_ARGS[@]}"
else
  echo "== Using existing image $IMAGE"
fi

SECRET_MOUNTS=()
for pair in \
  "CONSOLE_SESSION_SIGNING_KEY=${SERVICE}-signing-key:latest" \
  "UIM_NOTIFIER_SECRET=${SERVICE}-uim-notifier:latest"; do
  sec_ref="${pair#*=}"
  sec_name="${sec_ref%:*}"
  if g secrets describe "$sec_name" >/dev/null 2>&1; then
    SECRET_MOUNTS+=("$pair")
  fi
done
if [[ -n "$TENANT" ]] && g secrets describe "${SERVICE}-bootstrap-code" >/dev/null 2>&1; then
  SECRET_MOUNTS+=("TENANT_BOOTSTRAP_CODE=${SERVICE}-bootstrap-code:latest")
fi
if [[ ${#SECRET_MOUNTS[@]} -gt 0 ]]; then
  SECRET_FLAGS=(--set-secrets "$(IFS=,; echo "${SECRET_MOUNTS[*]}")")
else
  SECRET_FLAGS=(--clear-secrets)
fi

ENV_PAIRS=(
  "GOOGLE_CLOUD_PROJECT=${PROJECT}"
  "GOOGLE_CLOUD_LOCATION=${GOOGLE_CLOUD_LOCATION:-global}"
  "CONSOLE_FIRESTORE_PROJECT=${PROJECT}"
  "CONSOLE_ALLOWED_ORIGIN=${CANONICAL_URL}"
  "CONSOLE_BUILD_DIR=${BUILD_DIR}"
)
if [[ -n "$TENANT" ]]; then
  ENV_PAIRS+=("AA_DEMO_TENANT=${TENANT}")
  if [[ -n "${TENANT_ADMINS:-}" ]]; then
    ENV_PAIRS+=("TENANT_ADMINS=${TENANT_ADMINS}")
  fi
  REMOVE_ENV_FLAGS=()
else
  ENV_PAIRS+=("OPERATOR_AUTH=iap")
  REMOVE_ENV_FLAGS=(--remove-env-vars AA_DEMO_TENANT,TENANT_ID)
fi

if [[ "$LOAD_BALANCER" == true ]]; then
  ACCESS_FLAGS=(--no-iap --ingress internal-and-cloud-load-balancing --no-invoker-iam-check)
elif [[ "$PUBLIC" == true ]]; then
  ACCESS_FLAGS=(--allow-unauthenticated --no-iap --ingress all --invoker-iam-check)
else
  ACCESS_FLAGS=(--no-allow-unauthenticated --iap --ingress all --invoker-iam-check)
fi

echo "== Deploying candidate revision for $SERVICE ($REGION)"
g run deploy "$SERVICE" \
  --image="$IMAGE" \
  --region="$REGION" \
  --service-account="$SA" \
  --min-instances=1 \
  --max-instances=1 \
  --cpu=2 \
  --memory=2Gi \
  --concurrency=80 \
  --no-cpu-throttling \
  --session-affinity \
  --timeout=3600 \
  --no-traffic \
  --tag=candidate \
  --update-labels="commit-sha=${COMMIT_SHA:0:12},deployment-source=cloud-build" \
  "${ACCESS_FLAGS[@]}" \
  --update-env-vars="^;^$(IFS=';'; echo "${ENV_PAIRS[*]}")" \
  "${REMOVE_ENV_FLAGS[@]}" \
  "${SECRET_FLAGS[@]}"

REVISION="$(g run services describe "$SERVICE" --region="$REGION" --format='value(status.latestReadyRevisionName)')"
g run services update-traffic "$SERVICE" --region="$REGION" --to-revisions="${REVISION}=100" --format=none

TARGET_FILE="${DEPLOY_TARGET_FILE:-$ROOT/verify/results/.deploy-target.json}"
mkdir -p "$(dirname "$TARGET_FILE")"
cat > "$TARGET_FILE" <<EOF
{
  "iap_service_account": "$SA",
  "project": "$PROJECT",
  "region": "$REGION",
  "service": "$SERVICE",
  "tenant": "$TENANT",
  "url": "$CANONICAL_URL"
}
EOF

if [[ "$PUBLIC" == true ]]; then
  echo "== Deployed $REVISION at $CANONICAL_URL (tenant=$TENANT, app-edge RBAC)"
  exit 0
fi

if [[ "$IAP_INHERITED" == true ]]; then
  echo "== Deployed $REVISION at $CANONICAL_URL (project-level IAP inherited)"
  exit 0
fi

if [[ "$LOAD_BALANCER" != true ]]; then
  echo "== Binding Cloud Run IAP invoker & accessors"
  g run services add-iam-policy-binding "$SERVICE" --region="$REGION" \
    --member="serviceAccount:service-${NUMBER}@gcp-sa-iap.iam.gserviceaccount.com" \
    --role=roles/run.invoker --format=none
  ACTIVE_ACCOUNT="$("$GCLOUD_BIN" config get-value account 2>/dev/null || true)"
  DEFAULT_MEMBER="${ACTIVE_ACCOUNT:+user:${ACTIVE_ACCOUNT}}"
  EFFECTIVE_MEMBERS="${IAP_MEMBERS:-$DEFAULT_MEMBER}"
  IFS=',' read -ra MEMBER_LIST <<< "${EFFECTIVE_MEMBERS}${EFFECTIVE_MEMBERS:+,}serviceAccount:${SA}"
  for member in "${MEMBER_LIST[@]}"; do
    [[ -n "$member" ]] || continue
    g iap web add-iam-policy-binding \
      --resource-type=cloud-run --service="$SERVICE" --region="$REGION" \
      --member="$member" --role=roles/iap.httpsResourceAccessor --format=none
  done
fi

echo "== Deployed $REVISION at $CANONICAL_URL"
