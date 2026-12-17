# Companion Kit consumer

GECX Demo Console owns this package at `companion-kit/`. This directory is a
managed source export; `companion-kit.toml` at the AA repository root records
its source commit and inventory. Make reusable client, reducer, React, replay,
or native UIM changes in GECX, qualify them there, then refresh this consumer.

From the AA root:

```bash
uv run --no-project python repo-tooling/distribution/companion-kit.py check
uv run --no-project python repo-tooling/distribution/companion-kit.py check --verify-source
uv run --no-project python repo-tooling/distribution/companion-kit.py sync --ref <GECX-commit>
```

The normal check compares the local receipt without network access. The source
check fetches its recorded commit. Sync refuses local edits. Add
`--source /path/to/gecx-demo-console` to use a local source checkout. See
[consumer guidance](../../docs/guides/consumers.md).

This consumer-owned file stays outside the export. AA's gateway DTO and golden
recording compatibility tests live in `frontend/src/kit-consumer/`. The package
README and portable tests come from GECX. Follow the root AA instructions for
toolchains, presentation, provider privacy, and application verification.
