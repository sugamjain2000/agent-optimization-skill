#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
backend_pid=""

cleanup() {
  if [[ -n "${backend_pid}" ]]; then
    kill "${backend_pid}" 2>/dev/null || true
    wait "${backend_pid}" 2>/dev/null || true
  fi
}
trap cleanup EXIT

cd "${repo_root}/middleware/gateway"
env \
  CONSOLE_BUILD_DIR=demo-build/demo-example/03-build \
  CLOUDSDK_CONFIG=/__headless_no_gcloud__ \
  GOOGLE_APPLICATION_CREDENTIALS=/__headless_no_credentials__ \
  uv run uvicorn acceptance.hermetic_app:create_app --factory \
    --host 127.0.0.1 --port 8182 --no-access-log --log-level warning &
backend_pid=$!

for _attempt in {1..100}; do
  if curl --fail --silent http://127.0.0.1:8182/api/readyz >/dev/null; then
    break
  fi
  if ! kill -0 "${backend_pid}" 2>/dev/null; then
    echo "Headless hermetic backend exited before readiness." >&2
    exit 1
  fi
  sleep 0.1
done

curl --fail --silent http://127.0.0.1:8182/api/readyz >/dev/null
runner=(uv run python -m companion_gateway.acceptance.headless \
  --origin http://127.0.0.1:8182 \
  --tenant-slug demo-tenant \
  --room-slug demo-room \
  --deadline 10 \
  --poll-interval 0.1 \
  --hermetic)

# The second run uses the same process and room. Passing twice proves that the
# first run's End + session cleanup reclaimed both seats.
"${runner[@]}" >/dev/null
"${runner[@]}"
