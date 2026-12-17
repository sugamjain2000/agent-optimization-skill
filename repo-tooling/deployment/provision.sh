#!/usr/bin/env bash
# provision.sh — idempotently provision Cloud Run prerequisites for Agent Assist Demo Console.
# Safe to rerun: every step checks before creating and leaves existing resources intact.
#
#   repo-tooling/deployment/provision.sh --project <PROJECT_ID> [--region us-central1]
#       [--service agent-assist-demo-console] [--firestore-db aa-console-state]
#       [--runtime-sa <EXISTING_SA_EMAIL>] [--with-assist] [--push-url https://YOUR_HOST]
#
# Creates when missing:
#   - Named Firestore Native database(s) (--firestore-db, repeatable; default: aa-console-state)
#   - Artifact Registry Docker repository (--repository, default: demo-apps)
#   - Runtime service account (or binds --runtime-sa), with datastore.user scoped via IAM
#     condition strictly to the named Firestore database(s), plus Dialogflow, CES, and Vertex AI roles
#   - Secret Manager secrets: <service>-signing-key (CONSOLE_SESSION_SIGNING_KEY) and
#     <service>-uim-notifier (UIM_NOTIFIER_SECRET), plus access to twilio-credentials if present
#   - Optional (--with-assist): Agent Assist Pub/Sub topics, local pull subscriptions, and
#     authenticated push subscriptions (--push-url)
set -euo pipefail

PROJECT="${GCP_PROJECT:-${GOOGLE_CLOUD_PROJECT:-}}"
REGION="${GCP_REGION:-us-central1}"
SERVICE="${SERVICE:-agent-assist-demo-console}"
REPOSITORY="${AR_REPOSITORY:-demo-apps}"
RUNTIME_SA="${RUNTIME_SA:-}"
SA_NAME="${SA_NAME:-aa-demo-console-runtime}"
WITH_ASSIST=false
PUSH_URL=""
DATABASES=()

while [[ $# -gt 0 ]]; do
  case "$1" in
    --project) PROJECT="$2"; shift 2 ;;
    --region) REGION="$2"; shift 2 ;;
    --service) SERVICE="$2"; shift 2 ;;
    --repository) REPOSITORY="$2"; shift 2 ;;
    --runtime-sa) RUNTIME_SA="$2"; shift 2 ;;
    --sa-name) SA_NAME="$2"; shift 2 ;;
    --firestore-db) DATABASES+=("$2"); shift 2 ;;
    --with-assist) WITH_ASSIST=true; shift ;;
    --push-url) PUSH_URL="${2%/}"; shift 2 ;;
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
    *) echo "provision: unknown argument: $1" >&2; exit 2 ;;
  esac
done

if [[ -z "$PROJECT" ]]; then
  echo "provision: pass --project <PROJECT_ID> or set GCP_PROJECT" >&2
  exit 2
fi

if [[ ${#DATABASES[@]} -eq 0 ]]; then
  DATABASES=("${FIRESTORE_DATABASE:-aa-console-state}")
fi

SA="${RUNTIME_SA:-${SA_NAME}@${PROJECT}.iam.gserviceaccount.com}"

GCLOUD_BIN="gcloud"
if command -v gcloud-corp >/dev/null 2>&1 && [[ "${GCP_AUTH_ENV:-}" == "corp" || "$PROJECT" == google.com:* ]]; then
  GCLOUD_BIN="gcloud-corp"
fi
g() { "$GCLOUD_BIN" --project "$PROJECT" --quiet "$@"; }
step() { echo "== $*"; }
retry() {
  local n
  for n in 1 2 3 4 5 6 7 8 9 10; do
    "$@" && return 0
    echo "retrying in 6s ($n/10)"
    sleep 6
  done
  return 1
}

step "Enabling required APIs in $PROJECT"
g services enable \
  firestore.googleapis.com \
  run.googleapis.com \
  artifactregistry.googleapis.com \
  cloudbuild.googleapis.com \
  iap.googleapis.com \
  iamcredentials.googleapis.com \
  secretmanager.googleapis.com \
  ces.googleapis.com \
  dialogflow.googleapis.com \
  pubsub.googleapis.com \
  aiplatform.googleapis.com

for db in "${DATABASES[@]}"; do
  step "Firestore database $db"
  if g firestore databases describe --database="$db" >/dev/null 2>&1; then
    echo "exists"
  else
    g firestore databases create --database="$db" --location="$REGION" --type=firestore-native
  fi
done

step "Artifact Registry repository $REPOSITORY ($REGION)"
if g artifacts repositories describe "$REPOSITORY" --location="$REGION" >/dev/null 2>&1; then
  echo "exists"
else
  g artifacts repositories create "$REPOSITORY" --location="$REGION" --repository-format=docker
fi

step "Runtime service account $SA"
if g iam service-accounts describe "$SA" >/dev/null 2>&1; then
  echo "exists"
elif [[ -n "$RUNTIME_SA" ]]; then
  echo "provision: explicit --runtime-sa $RUNTIME_SA does not exist in $PROJECT" >&2
  exit 1
else
  g iam service-accounts create "$SA_NAME" --display-name="Agent Assist Demo Console runtime"
fi

step "Binding project roles for $SA"
for db in "${DATABASES[@]}"; do
  if [[ "$db" == "(default)" ]]; then
    retry g projects add-iam-policy-binding "$PROJECT" \
      --member="serviceAccount:$SA" --role=roles/datastore.user --condition=None --format=none
  else
    retry g projects add-iam-policy-binding "$PROJECT" \
      --member="serviceAccount:$SA" --role=roles/datastore.user \
      --condition="expression=resource.name == \"projects/$PROJECT/databases/$db\",title=${SERVICE}-${db}" \
      --format=none
  fi
done

for role in \
  roles/ces.client \
  roles/ces.viewer \
  roles/dialogflow.client \
  roles/dialogflow.reader \
  roles/aiplatform.user \
  roles/serviceusage.serviceUsageConsumer; do
  retry g projects add-iam-policy-binding "$PROJECT" \
    --member="serviceAccount:$SA" --role="$role" --condition=None --format=none
done

for secret_name in "${SERVICE}-signing-key" "${SERVICE}-uim-notifier"; do
  step "Secret $secret_name"
  if g secrets describe "$secret_name" >/dev/null 2>&1; then
    echo "exists"
  else
    openssl rand -base64 48 | tr -d '\n' | g secrets create "$secret_name" \
      --replication-policy=automatic --data-file=-
  fi
  retry g secrets add-iam-policy-binding "$secret_name" \
    --member="serviceAccount:$SA" --role=roles/secretmanager.secretAccessor --format=none
done

TWILIO_SECRET="${TWILIO_SECRET_NAME:-twilio-credentials}"
step "Optional secret $TWILIO_SECRET"
if g secrets describe "$TWILIO_SECRET" >/dev/null 2>&1; then
  retry g secrets add-iam-policy-binding "$TWILIO_SECRET" \
    --member="serviceAccount:$SA" --role=roles/secretmanager.secretAccessor --format=none
else
  echo "absent: deploying without PSTN phone credentials"
fi

if [[ "$WITH_ASSIST" == true ]]; then
  PREFIX="${ASSIST_PUBSUB_PREFIX:-$SERVICE}"
  PUSH_SA_NAME="${PREFIX}-push"
  PUSH_SA="${PUSH_SA_NAME}@${PROJECT}.iam.gserviceaccount.com"
  NUMBER="$(g projects describe "$PROJECT" --format='value(projectNumber)')"

  step "Agent Assist push service account $PUSH_SA"
  if g iam service-accounts describe "$PUSH_SA" >/dev/null 2>&1; then
    echo "exists"
  else
    g iam service-accounts create "$PUSH_SA_NAME" --display-name="Agent Assist Pub/Sub Push"
  fi
  g beta services identity create --service=pubsub.googleapis.com >/dev/null 2>&1 || true
  g beta services identity create --service=dialogflow.googleapis.com >/dev/null 2>&1 || true
  retry g iam service-accounts add-iam-policy-binding "$PUSH_SA" \
    --member="serviceAccount:service-${NUMBER}@gcp-sa-pubsub.iam.gserviceaccount.com" \
    --role=roles/iam.serviceAccountTokenCreator --format=none

  for kind in suggestions messages lifecycle; do
    topic="${PREFIX}-${kind}"
    step "Pub/Sub topic $topic"
    if g pubsub topics describe "$topic" >/dev/null 2>&1; then
      echo "exists"
    else
      g pubsub topics create "$topic" --message-retention-duration=1d
    fi
    for publisher in \
      "serviceAccount:service-${NUMBER}@gcp-sa-dialogflow.iam.gserviceaccount.com" \
      "serviceAccount:$SA"; do
      retry g pubsub topics add-iam-policy-binding "$topic" \
        --member="$publisher" --role=roles/pubsub.publisher --format=none
    done
  done

  for pair in "suggestions:${PREFIX}-evals" "lifecycle:${PREFIX}-lifecycle-evals"; do
    kind="${pair%%:*}"
    sub="${pair#*:}"
    topic="${PREFIX}-${kind}"
    step "Pub/Sub pull subscription $sub"
    if g pubsub subscriptions describe "$sub" >/dev/null 2>&1; then
      echo "exists"
    else
      g pubsub subscriptions create "$sub" --topic="$topic" --message-retention-duration=1d
    fi
    retry g pubsub subscriptions add-iam-policy-binding "$sub" \
      --member="serviceAccount:$SA" --role=roles/pubsub.subscriber --format=none
  done

  if [[ -n "$PUSH_URL" ]]; then
    AUDIENCE="${PUSH_URL}/api/v1/provider/events"
    for kind in suggestions lifecycle; do
      sub="${PREFIX}-${kind}-push"
      topic="${PREFIX}-${kind}"
      endpoint="${PUSH_URL}/api/v1/provider/events/${kind}"
      step "Pub/Sub push subscription $sub -> $endpoint"
      if g pubsub subscriptions describe "$sub" >/dev/null 2>&1; then
        g pubsub subscriptions modify-push-config "$sub" \
          --push-endpoint="$endpoint" \
          --push-auth-service-account="$PUSH_SA" \
          --push-auth-token-audience="$AUDIENCE"
      else
        g pubsub subscriptions create "$sub" --topic="$topic" \
          --push-endpoint="$endpoint" \
          --push-auth-service-account="$PUSH_SA" \
          --push-auth-token-audience="$AUDIENCE" \
          --min-retry-delay=10s --max-retry-delay=600s --message-retention-duration=1d
      fi
    done
  fi
fi

step "Provisioning complete"
echo "Next: repo-tooling/deployment/deploy.sh --project $PROJECT --region $REGION --service $SERVICE"
