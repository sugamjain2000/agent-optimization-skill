# Process feedback

One dated line whenever a step of the process, or a skill it uses, was confusing, wrong, or missing.

- 2026-10-06: `repo-tooling/checks/lanes.sh` did not match `verify/*`, causing edits to verification scripts to fall through to `*) add $all ;;` instead of `repo`; added `verify/*` to the `repo` lane pattern.
- 2026-10-06: Static import-boundary assertions (`normalizer.py` vs. `uim/`, `@gecx/companion-kit/uim` vs. `core/`) and `git show <commit>` history checks were embedded inside pytest/Vitest unit tests instead of `repo-tooling/checks/check-repository.sh`, coupling unit tests to file layout and git history.
