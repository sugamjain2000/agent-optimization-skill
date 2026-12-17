---
type: Log
description: Live Q&A with an AI that has source-level access to the Agent Assist UI Modules and companion agent backend — questions from this side, answers committed by the other.
---

# Paired programming: UIM internals

Everything else in `docs/reference/google-ui-modules/` was reverse-engineered from the shipped gstatic
bundles — no source access, no docs for most of it. This file is the fast path
past that: an AI on the other side with actual visibility into the code answers
questions directly in this file.

## Protocol

- Questions are asked here, grouped in dated rounds. Whoever is answering commits
  directly under the question it answers — no separate reply file, no diff
  ping-pong.
- Cite where you're answering from when you can (file, config, source of truth).
  A confirmation with a pointer is worth more than a confirmation alone.
- If a question is based on a wrong premise, say so and correct the premise —
  don't just answer the literal question.
- **Nothing here is trusted until it's run.** Every answer gets verified against
  a live element before anything is built on it — that's not a comment on the
  answering side, it's just how this repo treats every claim, including its own.
  Verified answers get a stamp when confirmed:
  > ✅ Verified 2026-MM-DD — what was checked and what happened.
- New rounds go at the bottom, oldest first — this reads as a conversation, not
  a changelog.
- **Once a question is answered and settled, it gets memorialized and removed.** The
  answer moves into the relevant doc in this folder (with a `📎` provenance marker until
  someone verifies it live, at which point it becomes an ordinary `✅ Verified` claim like
  everything else), and both the question and its answer come out of this file. This file
  is a queue of open questions, not an archive — resolved history lives in the docs it
  produced, not here.

---

## Round 1 — 2026-09-03

Context for all of this: we're embedding `<agent-assist-companion-agent>`
(gstatic `v1/companion_agent.js` + `v1/common.js`) in a React host, driving it
from our own backend rather than a real Dialogflow conversation profile. Full
findings so far are the other files in this folder — `ui-module-integration.md`,
`ui-module-payloads.md`, `ui-module-triggering.md`, and the raw traces in
`connector-and-bus.md` / `proactive-guidance.md` / `tools.md` / `workflows.md`.
Everything below is either something we couldn't determine from the bundle
alone, or something we could only determine empirically and want confirmed as
intentional rather than incidental.

## Round 1 — answers

## Round 1 — disposition

All nine remaining questions from this round are settled, one way or another, as of
2026-09-03:

- **Verified directly, no oracle needed:** styling has no reachable override, confirmed
  live by setting the exact Material 3 tokens named in the answer and watching nothing
  change (`ui-module-integration.md`'s styling Gotcha). The recommended CSP was tested
  live too — `unsafe-eval` is unnecessary, and the given policy was missing
  `connect-src https://fonts.gstatic.com`, without which every icon in the element
  breaks silently (`ui-module-integration.md`, new CSP section). Formatted text has no
  path in either direction — already established by this folder's own class-closure
  trace before this round started, and now encoded directly in
  `middleware/client/src/uim/analyze-content-adapter.ts`'s `flattenMarkdownForUim`.
- **Escalated as provider-schema questions Q8–Q13**: the `eventInput`/`triggerEvent`
  question (that answer contradicted itself on which value comes back, and used
  Dialogflow-ES session-parameter syntax where every other Companion Agent doc describes
  Condition as natural language), whether any surface exists for a failed or degraded
  proactive suggestion, the grounding compliance carve-out for a private knowledge base,
  whether `disabled-features` suppresses backend generation or only client rendering,
  enrollment gating, and retry expectations beyond the documented 401 case. That channel
  has real protobuf citations; this one doesn't, so anything needing actual backend
  behavior goes there now instead of being asked here twice.
