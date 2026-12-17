#!/usr/bin/env bash
# verify-live.sh — run live verification scripts in verify/ against a running console.
#
#   repo-tooling/verify-live.sh                        make dev / make offline on 127.0.0.1:8181
#   repo-tooling/verify-live.sh --to cloud             AA_CLOUD_URL (or verify/results/.deploy-target.json),
#                                                      through IAP as AA_IAP_SERVICE_ACCOUNT
#   repo-tooling/verify-live.sh --check uim_connector  select specific check(s) (repeatable)
#
# Screenshots and per-check logs land in verify/results/ (gitignored).
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

TO="local"
SELECTED=()

while [[ $# -gt 0 ]]; do
  case "$1" in
    --to) TO="$2"; shift 2 ;;
    --check) SELECTED+=("$2"); shift 2 ;;
    -h|--help) sed -n '2,9p' "$0"; exit 0 ;;
    *) echo "verify-live: unknown argument: $1" >&2; exit 2 ;;
  esac
done

export GOOGLE_CLOUD_LOCATION="${GOOGLE_CLOUD_LOCATION:-global}"

case "$TO" in
  local)
    export VERIFY_BASE_URL="${AA_LOCAL_URL:-${GECX_LOCAL_URL:-http://127.0.0.1:8181}}"
    ;;
  cloud)
    CLOUD_URL="${AA_CLOUD_URL:-${GECX_CLOUD_URL:-}}"
    if [[ -z "$CLOUD_URL" && -f "verify/results/.deploy-target.json" ]]; then
      CLOUD_URL="$(python3 -c 'import json; d=json.load(open("verify/results/.deploy-target.json")); print(d.get("url",""))')"
      if [[ -z "${AA_IAP_SERVICE_ACCOUNT:-${GECX_IAP_SERVICE_ACCOUNT:-}}" ]]; then
        export AA_IAP_SERVICE_ACCOUNT="$(python3 -c 'import json; d=json.load(open("verify/results/.deploy-target.json")); print(d.get("iap_service_account",""))')"
      fi
    fi
    : "${CLOUD_URL:?set AA_CLOUD_URL (or run make deploy first) for --to cloud}"
    export VERIFY_BASE_URL="$CLOUD_URL"
    ;;
  *)
    export VERIFY_BASE_URL="$TO"
    ;;
esac

DEFAULT_CHECKS=(
  uim_connector
  desktop_reset
  desktop_offer_during_replay
  assist_text_delivery
  desktop_browser_voice
)

if [[ ${#SELECTED[@]} -gt 0 ]]; then
  for check in "${SELECTED[@]}"; do
    if [[ ! -f "verify/${check}.py" ]]; then
      echo "verify-live: unknown check verify/${check}.py" >&2
      exit 2
    fi
  done
  CHECKS=("${SELECTED[@]}")
else
  CHECKS=("${DEFAULT_CHECKS[@]}")
fi

NEEDS_SERVER=false
for check in "${CHECKS[@]}"; do
  if [[ "$check" != "uim_connector" ]]; then
    NEEDS_SERVER=true
  fi
done

if [[ "$NEEDS_SERVER" == true && "$TO" == "local" ]]; then
  if ! curl -fsS -o /dev/null --max-time 5 "$VERIFY_BASE_URL/healthz" 2>/dev/null; then
    echo "verify-live: nothing answers at $VERIFY_BASE_URL/healthz; start the console with make dev or make offline" >&2
    exit 2
  fi
fi

mkdir -p verify/results
failed=0
skipped=0
echo "verify-live: $VERIFY_BASE_URL"

for check in "${CHECKS[@]}"; do
  if [[ "$check" == "desktop_browser_voice" ]] \
    && ! command -v say >/dev/null 2>&1 \
    && ! command -v espeak-ng >/dev/null 2>&1 \
    && ! command -v espeak >/dev/null 2>&1; then
    printf '  SKIP  %-30s needs macOS say or espeak-ng\n' "$check"
    skipped=$((skipped + 1))
    continue
  fi
  log="verify/results/${check}.log"
  start="$(date +%s)"
  if VERIFY_SCREENSHOT="verify/results/${check}.png" uv run "verify/${check}.py" >"$log" 2>&1; then
    printf '  PASS  %-30s %3ss\n' "$check" "$(( $(date +%s) - start ))"
  else
    failed=$((failed + 1))
    summary="$(grep -E 'AssertionError|RuntimeError|Error|FAIL' "$log" | tail -1 | cut -c1-110)"
    printf '  FAIL  %-30s %3ss  %s\n' "$check" "$(( $(date +%s) - start ))" "$summary"
  fi
done

if [[ "$failed" -gt 0 ]]; then
  echo "verify-live: $failed failed, $skipped skipped; logs in verify/results/"
elif [[ "$skipped" -gt 0 ]]; then
  echo "verify-live: completed checks passed; $skipped skipped"
else
  echo "verify-live: selected checks passed"
fi
exit "$failed"
