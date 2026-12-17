# Native Companion UI Module checks

This harness mounts Google's real `agent-assist-companion-agent` and connector
against a local REST/Socket.IO fixture server. It exercises the Kit's UIM host,
binding, and theme code without credentials or provider generation.

```bash
fnm exec --using 24 npm ci --prefix companion-kit/testing/uim
fnm exec --using 24 npm test --prefix companion-kit/testing/uim
```

Run from the source or exported package's repository root, adjusting the
package prefix for the consumer. Playwright starts and stops Vite on
`127.0.0.1:5197`; keep that port free. Browser results and screenshots go to
ignored `results/` and `test-results/`. Tests capture loaded asset hashes and
proxy requests and refuse requests outside the local fixture origin and
Google asset/font hosts.

The five cases cover standby/bind/reset, theme changes, edited approval and
cancelled edits, private inquiry with guidance persistence, and a ready summary
with request deduplication and reset. Summary requests wait for the bound
conversation to render. The native JSON parameter editor parses a numeric edit
as a JSON number; the approval assertion checks that exact submitted value.

[capabilities.yaml](capabilities.yaml) records the remaining variations. These
checks establish native rendering and transport behavior with controlled
responses; they do not qualify Google generation, business execution, or a
deployed application. The upstream asset checker is a separate observation,
not an automatic approval to update vendor versions.

`fnm exec --using 24 npm run upstream:check --prefix companion-kit/testing/uim`
observes the exact default loader pair from `src/uim/assets.ts`. It writes a
candidate report and caches downloaded bytes without changing the reviewed
baseline. A changed hash or URL, or an unreviewed baseline, exits with status
2. The baseline currently records Common v1.17 and Companion v1.0; the
standalone coaching comparison remains the first check before a v1.1 upgrade.
