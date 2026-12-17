#!/usr/bin/env bash
# Start the gateway and the console together on 127.0.0.1; Ctrl-C stops both.
# MODE=live talks to Agent Assist through CONSOLE_CONFIG (or console.config.local.toml).
# MODE=offline runs the gateway with its Agent Assist connection replaced and no credentials.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
build_dir="${BUILD_DIR:-demo-build/03-build}"
gateway_port="${GATEWAY_PORT:-8181}"
frontend_port="${CONSOLE_PORT:-5173}"
pids=()

if [[ "${MODE:-live}" == "live" && -f "$repo_root/.env.local" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$repo_root/.env.local"
  set +a
fi

if [[ "${MODE:-live}" == "live" && -z "${CONSOLE_CONFIG:-}" && -f "$repo_root/console.config.local.toml" ]]; then
  export CONSOLE_CONFIG="$repo_root/console.config.local.toml"
fi

cleanup() {
  trap - EXIT INT TERM
  kill "${pids[@]}" 2>/dev/null || true
  wait "${pids[@]}" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

pen_url_bin="${UBERPROXY_PEN_URL_BIN:-$(command -v pen_url.sh 2>/dev/null || true)}"
if [[ -n "$pen_url_bin" && -x "$pen_url_bin" ]]; then
  "$pen_url_bin" -p "$frontend_port" --allow_cors '*' >/dev/null 2>&1 &
  pids+=("$!")
  "$pen_url_bin" -p "$gateway_port" --allow_cors '*' >/dev/null 2>&1 &
  pids+=("$!")
  echo "Web proxy active for console (:$frontend_port) and gateway (:$gateway_port)."
fi

cd "$repo_root/middleware/gateway"
case "${MODE:-live}" in
  live)
    CONSOLE_BUILD_DIR="$build_dir" uv run uvicorn companion_gateway.main:create_app \
      --factory --host 127.0.0.1 --port "$gateway_port" --ws websockets --reload &
    ;;
  offline)
    CONSOLE_BUILD_DIR="$build_dir" \
      CLOUDSDK_CONFIG=/__offline_no_gcloud__ \
      GOOGLE_APPLICATION_CREDENTIALS=/__offline_no_credentials__ \
      uv run uvicorn acceptance.hermetic_app:create_app \
      --factory --host 127.0.0.1 --port "$gateway_port" --ws websockets --reload &
    ;;
  *)
    echo "dev: MODE must be live or offline" >&2
    exit 2
    ;;
esac
pids+=("$!")
gateway_pid="$!"

cd "$repo_root/frontend"
CONSOLE_BUILD_DIR="$build_dir" npm run dev -- --host 127.0.0.1 --port "$frontend_port" --strictPort &
pids+=("$!")
frontend_pid="$!"

echo "Console: http://127.0.0.1:${frontend_port} (director: /demo.html, fixtures: /catalog.html). Ctrl-C stops both."
while kill -0 "$gateway_pid" 2>/dev/null && kill -0 "$frontend_pid" 2>/dev/null; do
  sleep 1
done
echo "dev: one process exited; stopping the other" >&2
exit 1
