#!/usr/bin/env bash
# Which check lanes a change touches, from the paths that differ from BASE_REF
# (default origin/main): committed on this branch, staged, unstaged, or
# untracked. Prints lane names on one line; prints nothing for no change.
#
#   docs/, .adlc/, .github/, deploy files, top-level Markdown,
#   demo authoring prose (01-intake, 02-spec, 04-review notes)   -> repo
#   frontend/                                                    -> repo frontend distribution
#   middleware/client/                                           -> repo kit frontend distribution
#   repo-tooling/distribution/                                   -> repo distribution
#   middleware/gateway/, middleware/replay/, other demo-build/,
#   Makefile, .node-version and every other root file            -> every lane
#
# Gateway and Replay changes run every lane: the frontend typecheck regenerates
# its API schema from gateway source, Kit tests compare the recording schema
# with gateway models, the gateway installs Replay, and Replay packages gateway
# models.
set -euo pipefail

all="repo gateway replay kit frontend distribution"
base="${BASE_REF:-origin/main}"
if ! merge_base="$(git merge-base "$base" HEAD 2>/dev/null)"; then
  echo "lanes: cannot resolve $base; running every lane (set BASE_REF)" >&2
  echo "$all"
  exit 0
fi

# --no-renames lists both sides of a move, so moving a file out of a package
# still checks the package it left.
files="$(
  {
    git diff --no-renames --name-only "$merge_base" HEAD
    git diff --no-renames --name-only HEAD
    git ls-files --others --exclude-standard
  } | sort -u
)"

lanes=""
add() {
  local lane
  for lane in "$@"; do
    case " $lanes " in *" $lane "*) ;; *) lanes="$lanes $lane" ;; esac
  done
}

while IFS= read -r f; do
  [ -n "$f" ] || continue
  case "$f" in
    docs/*|.adlc/*|.github/*|verify/*|evals/*|testing/*|deployment/*) add repo ;;
    Dockerfile|cloudbuild.yaml|.dockerignore|.gcloudignore|repo-tooling/deployment/*) add repo ;;
    repo-tooling/dev.sh|repo-tooling/verify-live.sh|repo-tooling/checks/*|repo-tooling/headless-offline.sh) add repo ;;
    demo-build/README.md|demo-build/*01-intake/*|demo-build/*02-spec/*|demo-build/*04-review/*.md) add repo ;;
    frontend/*) add repo frontend distribution ;;
    middleware/client/*) add repo kit frontend distribution ;;
    repo-tooling/distribution/*|companion-kit.toml) add repo distribution ;;
    middleware/gateway/*|middleware/replay/*|demo-build/*) add $all ;;
    *.md) add repo ;;
    *) add $all ;;
  esac
done <<< "$files"

echo "${lanes# }"
