# Requirement design history

These designs preserve the rationale behind requirement groups. Current build
and verification status belongs to the [owning registers](../requirements/README.md),
not the original sequencing below. Start with the [source map](../README.md)
before scheduling work described here.

| Spec | Requirements | Area |
|---|---|---|
| [01 · Assist panel fidelity](01-assist-panel-fidelity.md) | C5, B6, C6, D4, theming | normalizer, kit gate, companion-kit reducer, styles — C5/B6/C6 verified live end to end 2026-09-05 (UIM-69..74 record the module facts learned on the way) |
| [02 · Module composer bridge](02-module-composer-bridge.md) | G4 | `cockpit/assist/uim` |
| [03 · Seat robustness](03-seat-robustness.md) | G7, offer lifetime, G6 live check | `calls/`, `hosts/paired` |
| [04 · Environments](04-environments.md) | H1, H2, H3 | `deployment/`, config |
| [06 · Demo experience decisions](06-demo-experience-decisions.md) | G8b, G9b, G16-f, C5b-f, V1, G15, G17-f — decided 2026-09-06, not built | gateway, host, bridge, tooling |
| [05 · Middleware layout and traceability](05-middleware-layout-and-traceability.md) | moved 2026-09-06; owner clauses became the registers; steps 4–5 open | `middleware/{gateway,client}` move, owner clauses on seam-crossing rows, 800-line ceiling |

Rules that apply to every spec: fail loud over silent fallback; no provider
resource names or raw provider JSON reach the browser (`event-contract.md`);
one narrow `updateMask` per companion write (`companion-cli`); tests before
live, live before "Verified".
