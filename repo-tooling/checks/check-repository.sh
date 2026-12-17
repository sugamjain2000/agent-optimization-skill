#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$repo_root"

required_files=(
  README.md
  AGENTS.md
  docs/guides/consumers.md
  Makefile
  console.config.toml
  configs/leave-behind.example.toml
  configs/firestore.example.toml
  docs/reference/state-and-persistence.md
  docs/guides/deployment.md
  docs/guides/demo-build.md
  demo-build/03-build/front-end/demo.toml
  demo-build/03-build/front-end/brand.json
  demo-build/03-build/companion-replay/replay-library.json
  demo-build/03-build/live-companion/configure/versions/companion-agent-v1.yaml
  demo-build/03-build/live-companion/configure/guidance/guidance-template.yaml
  demo-build/03-build/live-companion/configure/knowledge/article-template.md
  demo-build/03-build/live-companion/configure/knowledge/articles/.gitkeep
  demo-build/03-build/live-companion/configure/environments/dev.example.json
  demo-build/03-build/live-companion/configure/tools-app/app.json
  demo-build/03-build/live-companion/push/README.md
  .adlc/README.md
  .adlc/roadmap/ROADMAP.md
  .adlc/roadmap/single-operator-agent-assist-demo-console.md
  .adlc/spec/README.md
  .adlc/spec/single-operator-demo-console.md
  .adlc/spec/text-conversation-runtime.md
  .adlc/spec/voice-conversation-runtime.md
  .adlc/spec/source-extraction-and-security.md
  .adlc/spec/cockpit-ui-and-design-system.md
)

for path in "${required_files[@]}"; do
  if [[ ! -f "$path" ]]; then
    echo "check: missing required file: $path" >&2
    exit 1
  fi
done

if [[ -d packages ]]; then
  echo "check: customer build content belongs in demo-build, not root packages" >&2
  exit 1
fi

read_storage_value() {
  local key="$1"
  awk -v key="$key" '
    /^\[storage\][[:space:]]*$/ { in_storage = 1; next }
    /^\[/ { in_storage = 0 }
    in_storage && $0 ~ "^[[:space:]]*" key "[[:space:]]*=" {
      value = $0
      sub("^[^=]*=[[:space:]]*", "", value)
      sub("[[:space:]]*#.*$", "", value)
      sub("[[:space:]]*$", "", value)
      print value
      found += 1
    }
    END { if (found != 1) exit 2 }
  ' console.config.toml
}

if ! checked_storage_mode="$(read_storage_value mode)"; then
  echo "check: console.config.toml must declare one [storage].mode" >&2
  exit 1
fi
if [[ "$checked_storage_mode" != '"memory"' ]]; then
  echo "check: checked-in storage mode must be exactly memory" >&2
  exit 1
fi
if ! checked_firestore_project="$(read_storage_value firestore_project)"; then
  echo "check: console.config.toml must declare one [storage].firestore_project" >&2
  exit 1
fi
if [[ "$checked_firestore_project" != '""' ]]; then
  echo "check: checked-in configuration cannot select a Firestore project" >&2
  exit 1
fi

# Any vendored source must stay source-only and carry no customer material.
# Upstream ownership and consumer pins are described in docs/guides/consumers.md.
if [[ -d vendor ]]; then
  if find vendor -type d \( \
    -name .venv -o -name node_modules -o -name dist -o \
    -name __pycache__ -o -name .pytest_cache -o -name .mypy_cache -o \
    -name .ruff_cache -o -name playwright-report -o -name test-results \
  \) -print -quit | grep -q .; then
    echo "check: generated dependency, cache, or build directory is vendored" >&2
    exit 1
  fi

  for forbidden in \
    vendor/optum-portal-source/pilot.config.toml \
    vendor/optum-portal-source/pilot-contracts \
    vendor/optum-portal-source/scripts \
    vendor/optum-portal-source/deployment \
    vendor/optum-portal-source/02-build \
    vendor/optum-portal-source/03-qa \
    vendor/optum-portal-source/00-discovery \
    vendor/optum-portal-source/01-requirements \
    vendor/optum-portal-source/04-uat \
    vendor/optum-portal-source/05-handoff \
    vendor/optum-portal-source/frontend/src/dev \
    vendor/optum-portal-source/frontend/public/workflows.json; do
    if [[ -e "$forbidden" ]]; then
      echo "check: forbidden customer or deployment source is vendored: $forbidden" >&2
      exit 1
    fi
  done
fi

if git ls-files | grep -E '(^|/)(\.codex|\.claude)(/|$)' >/dev/null; then
  echo "check: .codex/ and .claude/ must remain local-only" >&2
  exit 1
fi

if git ls-files | grep -E '(^|/)\.env($|\.)' | grep -vE '\.env\.example$' >/dev/null; then
  echo "check: tracked environment secret file detected" >&2
  exit 1
fi

# Lockfiles must resolve from public registries only; an internal proxy
# makes the tree uninstallable off-network and leaks provenance.
if git grep -lE 'uplink\.goog|airlock-proxy' -- '*package-lock.json' '*.npmrc' >/dev/null 2>&1; then
  echo "check: lockfile or npmrc resolves from a non-public registry" >&2
  exit 1
fi

# The demo project itself is not a customer identifier: the isolated twin
# stack (REQ-H3) lives in it and the QA record names it. The pilot's own
# profile, push subscription and secret names below stay forbidden.
customer_profile='UpRtKqgJQ427rWTw5K7''-EQ'
customer_push='optum-financial-pilot-''push'
customer_secret='optum-financial-aa-pilot-session-''signing-key'
demo_profile='sc1nzrZGQIaIM_hDUl_''dFg'
demo_companion='NzczOTE1NDQ4NDY1OTQ4''Njcz'
if git grep -nF \
  -e "$customer_profile" \
  -e "$customer_push" \
  -e "$customer_secret" \
  -e "$demo_profile" \
  -e "$demo_companion" \
  -- ':!vendor/**' >/dev/null; then
  echo "check: customer deployment identifier escaped the inert vendor boundary" >&2
  exit 1
fi

# Styling stays in the design system: repository-authored frontend code
# never carries raw hex colors (tokens are the only styling door), and
# type sizes come from the ramp utilities, never arbitrary pixel values.
# The vendored theme is generated — excluded here, drift-checked below.
if git grep -nE '#[0-9a-fA-F]{6}' -- 'frontend/src' ':!frontend/src/design-system-gecx/**' \
  | grep -vE '(/\*|^[^:]*:[0-9]+: *\*)' >/dev/null; then
  echo "check: raw hex color authored in frontend source (use theme tokens)" >&2
  exit 1
fi
if git grep -nE 'text-\[[0-9.]+px\]' -- 'frontend/src' ':!frontend/src/design-system-gecx/**' >/dev/null; then
  echo "check: arbitrary pixel font size in frontend source (use the type ramp utilities)" >&2
  exit 1
fi

# Vendored theme drift: the vendored artifact must be byte-identical to
# the GECX design bundle's generated widget-theme.css (past the 5-line
# vendor header). The canonical source is the visual-design gecx-design
# bundle under loso-builds/skills; its consumer contract makes a refresh an
# explicit, reviewed re-copy and never a dependency on the installed skill,
# so when the installed bundle's VERSION differs from the version the
# vendored header records, the mismatch is reported and the byte comparison
# skipped — re-vendoring is a deliberate change this check does not force.
# An explicit GECX_THEME_SOURCE is authoritative and always compares.
# Skipped when the bundle is absent (fresh CI).
vendored_theme="frontend/src/design-system-gecx/gecx-theme.css"
ds_theme="${GECX_THEME_SOURCE:-$HOME/Projects/loso-builds/skills/visual-design/gecx-design/assets/theme/widget-theme.css}"
if [ -f "$ds_theme" ]; then
  vendored_version="$(grep -oE 'GECX design system [0-9]+\.[0-9]+\.[0-9]+' "$vendored_theme" | head -1 | grep -oE '[0-9]+\.[0-9]+\.[0-9]+')"
  bundle_version=""
  if [ -f "$(dirname "$ds_theme")/VERSION" ]; then
    bundle_version="$(tr -d '[:space:]' < "$(dirname "$ds_theme")/VERSION")"
  fi
  if [ -z "${GECX_THEME_SOURCE:-}" ] && [ -n "$bundle_version" ] && [ -n "$vendored_version" ] && [ "$bundle_version" != "$vendored_version" ]; then
    echo "check: installed gecx-design bundle is $bundle_version but the vendored theme records $vendored_version; a refresh is an explicit re-copy, so the drift comparison is skipped" >&2
  elif ! tail -n +6 "$vendored_theme" | diff -q - "$ds_theme" >/dev/null; then
    echo "check: vendored gecx-theme.css drifted from the gecx-design bundle's widget-theme.css (re-vendor)" >&2
    exit 1
  fi
fi

# Portability boundary: the portable units (cockpit, state, baseline)
# are copy-paste source for other demos and must never import from the
# host layer or fixtures (tests excepted — tests do not port).
if git grep -nE 'from "\.\..*/(hosts|fixtures)/' -- \
  'frontend/src/cockpit' 'frontend/src/state' 'frontend/src/baseline' \
  ':!*.test.*' >/dev/null; then
  echo "check: portable source imports from hosts/ or fixtures/ (breaks copy-paste porting)" >&2
  exit 1
fi

# UIM / React core separation boundary: provider_events/normalizer.py and
# @gecx/companion-kit/core must not import uim, and @gecx/companion-kit/uim
# must not import core or synthesize analyze-content DOM events.
if git grep -nF 'companion_gateway.uim' -- \
  'middleware/gateway/src/companion_gateway/provider_events/normalizer.py' >/dev/null; then
  echo "check: provider_events/normalizer.py must not import companion_gateway.uim" >&2
  exit 1
fi
if git grep -nE '(\.\./uim|/uim/)' -- 'middleware/client/src/core' >/dev/null; then
  echo "check: middleware/client/src/core must not import uim" >&2
  exit 1
fi
if git grep -nE '(from ['\''"][^'\''"]*/core/|analyze-content-(requested|response-received))' -- \
  'middleware/client/src/uim' >/dev/null; then
  echo "check: middleware/client/src/uim must not import core or fabricate analyze-content events" >&2
  exit 1
fi

python3 "$repo_root/repo-tooling/checks/check-source-boundaries.py" --quiet-warnings
uv run --frozen --project middleware/gateway python -m pytest \
  repo-tooling/checks/tests \
  testing/replay/tests \
  -q

git diff --check
git diff --cached --check

python3 "$repo_root/repo-tooling/checks/check_model_hygiene.py"
python3 "$repo_root/repo-tooling/checks/check_public_hygiene.py"

echo "check: scaffold, provenance boundary, and tracked-file safety passed"
