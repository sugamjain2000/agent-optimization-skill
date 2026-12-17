# 06 · Demo experience decisions (grill-me, 2026-09-06)

Status: **decided, specified.** Each decision is a row in the registers
under `docs/requirements/`; the buildable specification is
[`.adlc/spec/demo-experience.md`](../../.adlc/spec/demo-experience.md). Order of build is the order below.

| # | Decision | Rows | Owner |
|---|---|---|---|
| 1 | The call cap is our own runaway guard, so warn for the last five minutes and let the agent extend; the cap ends the call as a normal completion, not a failure | `REQ-G8b`, `REQ-G8b-f` | gateway + host |
| 2 | Provider slow or down: caller unaffected, agent-only "catching up" banner, retry only on a real failure | `REQ-G9b`, `REQ-G9b-f` | gateway + host |
| 3 | Google's example prompts in the module are replaced with three prompts from the demo pack; the host surfaces a missing slot instead of falling back to Google's copy | `REQ-G16-f` | host |
| 4 | A tool update with no new card rides the latest real guidance card; no synthetic "Tools" card | `REQ-C5b-f` | host (bridge) |
| 5 | Voice is in scope. First step is a source comparison of `middleware/gateway/.../media/` against the pilot's audio path, then a voice group in all three registers, then the build | `REQ-V1`, `REQ-V1-f` | gateway + host |
| 6 | The module is an unpinned bundle that will keep changing: `make module-drift` (hash + headless probe suite that re-checks the *library types* and *probe* contract rows), run on a schedule, plus a boot-time badge on the seat | `REQ-G15` | host + tooling |
| 7 | End of call: the agent stays in the cockpit and is steered to the Summary tab; once a summary is saved, a prompt offers Return to lobby; the caller sees a short end line and returns to the brief | `REQ-G17-f` | host |

## Not asked, kept as is

- Tab Recovery: a lapsed lease under this tab's own id reclaims silently;
  a genuine other tab still needs an explicit take-over (`REQ-G10`).
- The provenance footer copy ("Grounded by …", "Sources: N", "Answered
  without a tool or source") stands until a demo audience reacts to it.
- Offer lifetime stays at 60 s (90 s locally).

## Proof

Each decision is Verified when its rows are: a unit test per owner clause
and one live two-browser run that crosses the seams the row names
(`docs/specs/05` "Built / Verified" rule).
