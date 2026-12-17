# Requirements and verification — Companion Agent portal

Requirements in EARS, each bound to its acceptance evidence. The canonical
record is the registers under `requirements/` plus the customer demo requirements (`demo-build/02-spec/requirements.md`); `docs/reference/qa-log.md` holds the gotchas behind the live requirements and
`docs/specs/live-portal-spec.md` holds the build plan.

For the live runtime and Kit registers, **Verified** means reproduced against live infrastructure, not read in a
document. **Built** means the code and suites are green but the behaviour has
not yet been exercised live. **Corrected** entries preserve claims
that were written down, believed, and wrong. They stay visible because the
wrong version is what someone re-derives otherwise. Group I comes from the
reactive-only copilot spike — `docs/research/reactive-copilot-spike.md`.

| Register | What it answers | Rows |
|---|---|---|
| [`requirements/provider-contract.md`](provider-contract.md) | what Agent Assist does — the Companion Agent API and Pub/Sub feed, and Google's UI module | Current row status is in the register |
| [`requirements/gateway-requirements.md`](gateway-requirements.md) | live gateway behavior and runtime compatibility | Current row status is in the register |
| [`requirements/frontend-requirements.md`](frontend-requirements.md) | shared client Kit, live hosts and runtime mode lifecycle | Current row status is in the register |

The original 78 EARS rows that used to live in this file are now in those three
registers (every id kept; split rows carry `-r` / `-f` suffixes and a
"Depends on" link), so a failure traces symptom → frontend row → gateway row →
contract row → QA row. See [`requirements/README.md`](README.md)
for the split and its judgment calls. This file keeps the vocabulary, the
target, and the conversation table below.

Replay has its own [Companion Replay requirements](companion-replay.md)
register for the service, player, authoring and replay integration in Demo
Console and EXEC. Its status and completion totals are separate from the live
runtime and Kit registers above. Shared dependencies are links to their owning
registers, not duplicate Replay rows.

EARS keywords carry the requirement type: **WHEN** an event trigger, **WHILE** a
system state, **IF…THEN** unwanted behaviour, **WHERE** an optional
configuration, and a bare *shall* for something always true.

"Companion Agent shall" describes the platform's observed contract — what
Google does. "The portal shall" is an obligation on our own system.

Historical live baseline: project `losoya-demo-1`, location `us`, companion
`Optum Financial Companion 2`, profile `optum-financial-pilot-2`. The live
Optum pilot was never modified.

Current configuration is selected through `CONSOLE_CONFIG`; the checked-in
profile has no live provider configured. The historical matrix covers the paired
text portal (`join.html` / `join-uim.html`). **Voice is in scope** (decision 2026-09-06, Bobby): the gateway carries
the pilot's voice subsystem behind a feature flag, and the pilot repository
(its own checkout; it is no longer vendored here) may hold a fuller audio
path. A voice pass starts with that comparison and adds a voice group to
each register. The presenter host (`/demo.html`) and the guided demo
(`/guided.html`) remain out of scope of the live matrix. Their Replay behavior
is covered by the [Companion Replay register](companion-replay.md),
whose completion rules distinguish real replay acceptance from live provider
proof. Demo Console supports both runtimes; Replay does not replace its backend.

---

## Historical live conversation observations

These observations belong to the historical profile above. Consult the owning
register for later corrections and the current build for demo content.

| The caller says | What comes back | Holds up? |
|---|---|---|
| "This is member M-4471982 calling about my HSA card." | Member pull-up card, plus a `get_member_context` tool call with the id extracted | ✅ Yes — REQ-C3 |
| "It was declined at the pharmacy this morning." | Declined-card guidance with the steps to work it | ✅ Yes |
| "I think my account is suspended — I got a letter about documentation." | Card status and suspension guidance, plus claims and documents | ✅ Yes |
| "Before we wrap up, can you order me a replacement card?" | Wrap-up card, `order_new_card` awaiting confirmation, and Approve executes it | ✅ Yes — REQ-C6a (completion was subsequently corrected; see UIM-72 and REQ-C6b) |
| "I think we need to order a replacement card" — said mid-call | Nothing. The condition is the wrap-up moment, not the request | ❌ No |
| "This is member OF-40218 …" — any turn that names a synthetic member | `get_member_context` runs against this BFF over the tunnel and the card quotes the real fixture (card status, claim, decline) | ✅ Yes — REQ-C3 |
| Any long call, past roughly turn six | Silence on most turns, then a card at wrap-up | ✅ Expected |
| "Walk me through getting the suspension lifted" then answer its questions | `start_workflow` → SOP stepper 1/3 in the native panel; a stated rejection reason is captured as a step variable and the workflow advances | ✅ Yes — REQ-E2 (gateway-owned workflow; Google module stepper support is documented in `docs/reference/google-ui-modules/workflows.md`) |

A readable view of this same record is published at
`https://claude.ai/code/artifact/48a4dbe7-4d74-40d6-8bfb-d42bd836ad05`.
That published view is historical. Current row status belongs to the registers.
