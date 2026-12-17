# Agent Assist demo console scope

**Release:** customer tenant & private GA workflows reconciliation · **Owner:** Bobby

---

## Outcome

`agent-assist-demo-console` is the **customer leave-behind and dedicated customer-tenant** reference console for Google Agent Assist + CXAS (distinct from `gecx-demo-console`, which serves as the multi-workspace internal GTM demo platform). A presenter or customer team running a live Agent Assist demonstration or dedicated tenant deployment gets:

1. **Work-system and diff-scoped verification alignment** — `.adlc/` deliverables, diff-scoped `make check` lanes (`repo`, `gateway`, `replay`, `kit`, `frontend`, `distribution`), and isolated `verify/` scripts for live/browser checks without brittle AST or git-history tests in `tests/`.
2. **Customer Tenant Identity Gate, Email Attribution, Role-Play Invite Links & External Hygiene Gate** — `AA_DEMO_TENANT` isolation guards, 3-tier RBAC (`caller`, `agent`, `admin`), revocable 7-day HMAC-SHA256 personal invite links (`/invite/<token>`) that authenticate non-Google-email customer users with full `user_email` attribution on sessions and `CompletedCallBundle` (`calls/{call_id}`), a `People & Invites` roster tab inside `BackplaneView`, one-click `Invite a Caller` links in the Agent waiting room (`RoomPreview`), and a 3-layer public repo hygiene gate.
3. **Private GA `CompanionAgentWorkflows` End-to-End Delivery** — UIM view-slot precedence (`xz() = tH() || Ll()`) and `suggestedWorkflows` header title binding in `uim/sanitize.py` so `<companion-agent-active-workflow>` mounts cleanly alongside the native React `WorkflowCard` stepper (`stepType`, `verbatim` compliance badge, and unmasked dynamic CXAS Python tool execution parameters/results).
4. **Native `AUTOMATED_AGENT` Warm Handoff, Audio/UIM Hardening, and Cymbal Vertical Seeds** — Act 1 (`VIRTUAL_AGENT_STAGE`) to Act 2 (`HUMAN_ASSIST_STAGE`) warm handoff via single-message `messages:batchCreate` (`1 message per call`) and `ingestContextReferences`, 95s/110s `BidiStreamingAnalyzeContent` Gemini ASR rotation with `0.25s` active silence primers and cached `ParticipantsAsyncClient`, UIM `suggested-message-selected` composer bridging, and bundled `cymbal-bank`, `cymbal-mobile`, and `cymbal-direct` vertical seeds.

**Sources:** the voice pilot port audit in [voice pilot port audit](../fix/voice-pilot-port-audit.md), the October 6, 2026 audit of `external/aa-demo` and "GECX Agent Assist Demo Guide (v2)" (`1QpsgIHLqgEli0FL9yhoXuRqe7ebupHek6E2Wp5oKN8A`), and verified platform findings in [findings.md](../findings.md).

---

## Standing invariants

1. **Pilot-specific stays in the pilot** — Optum data, the fixed caller identity, single-agent occupancy, Twilio configuration, and pilot-only customer deliverables are not ported unless a reusable abstraction is demonstrated.
2. **Agent-only data stays on the agent seat** — tool arguments, results, receipts, answer records, and provider resource names never reach the caller seat or a recording meant for it.
3. **Customer tenant isolation fails closed** — when `AA_DEMO_TENANT` is set, shared internal Google GCP projects, state buckets, and internal OAuth clients are rejected at startup and on brand configuration writes, and public hygiene checks block internal project IDs, LDAPs, and corp URLs.
4. **Replay keeps working** — existing recordings, pinned evidence bytes, and the Replay distribution stay compatible; a contract change that moves compiled IDs updates its fixtures in the same change.
5. **Gates stay mechanical and diff-scoped** — `make check` runs only the lanes touched by the current diff (`repo`, `gateway`, `replay`, `kit`, `frontend`, `distribution`), never `LANES=all` by default; browser, live server, and GCP verification scripts live under `verify/` and run on demand.
6. **Source findings carry conclusions only** — a finding from Google source records what was learned and when in `.adlc/findings.md`, never internal code, service names, or change numbers.

---

## Requirements

Every requirement row lives in [requirements.md](requirements.md).

---

## Deferred and out of scope

| Item | Disposition | Reason | What exists instead |
|---|---|---|---|
| Fail-closed tool session binding (CK-03) | Deferred until the source finding in `agent-only-tool-data` | Failing closed alone would break console reads while CES sends a placeholder session | Visible fallback to the current call, row `12` |
| Member lookup input contract (CK-05) | Deferred until the same source finding | Depends on what CES can pass to tools | Model-supplied lookups |
| Verified member binding per conversation | Deferred until the same source finding | The console has no such concept; six pilot tests depend on it | None |
| Draining late transcripts before completing Google on End | Deferred until the source finding in `call-end-and-summary` | Overturns a tested console policy; late-transcript timing is unknown | Late deliveries dropped after End |
| Native summary answer record | Deferred until the source finding in `native-tool-card-and-questions` | The console's local key is deliberate; unknown whether native feedback needs the real record | Local answer-record key |
| Retrying a failed approval | Out | Decided: a retry risks a duplicate write, and a fresh proposal is the known recovery | Row `11`; row `07` unblocks the next proposal |
| Success record with an error field stays completed (CK-07 variant) | Out | The pilot rule marks real failures completed; its only case is invented | Console fails closed |
| Real-widget checks beyond rows `09`, `10`, and `17` | Deferred | Opt-in checks, never gates; add when a row needs them | Opt-in fixture spec and Kit replay suite |
| Pilot style gate | Out | Conflicts with mechanical-only gates | Repository check rules |
| Companion card language principle | Deferred | Authoring guidance, not console behavior | Guidance authoring README |
| Multi-workspace internal GTM hub & workspace switcher | Out of this repository | Owned by `gecx-demo-console`; `agent-assist-demo-console` is a single-console customer leave-behind and dedicated customer tenant | `console.config.toml` and `AA_DEMO_TENANT` mode |

---

## Done

This deliverable is complete when:

- Every `v1` row in [requirements.md](requirements.md) is covered by a spec in [../spec/README.md](../spec/README.md)
- Each Code row's `Verified` cell names the test node or `verify/` script that passed, and each Platform and Human row names its dated record or review
- Diff-scoped `make check` and full `make ci` pass with zero brittle AST/source-string or git-subprocess tests in `tests/`
- Public hygiene verification passes with zero internal corp identifiers or credentials
