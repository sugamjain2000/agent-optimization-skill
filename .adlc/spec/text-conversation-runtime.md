# Text conversation runtime

Scope update, 2026-08-28: the proposed
[BFF extraction](optum-companion-bff-extraction.md) preserves these standalone
controls through compatibility adapters over one durable shared runtime. It
owns the new Kit/provider/async contract and the paired host's role-bound text
path. This document does not certify the current live-text implementation.

## Outcome

One demoer completes one real, customer-neutral Agent Assist text conversation
from a single browser and sees correct assistance without any participant
pairing workflow.

## Runtime sequence

1. The browser selects **Text** and requests Start with an idempotency key.
2. The backend validates effective configuration and creates exactly one Agent
   Assist conversation using the configured profile.
3. The backend creates or identifies the Caller and Agent participants required
   by the provider and records only bounded opaque correlation identifiers.
4. **Send as Caller** sends one validated customer participant turn.
5. **Send as Agent** sends one validated human-agent participant turn.
6. Synchronous analysis and authenticated provider callbacks normalize into the
   same typed event stream.
7. The transcript and Agent workspace update in order. Agent-only content never
   appears as Caller transcript content.
8. End finalizes the provider conversation when supported, terminates local
   streaming/callback ownership, and leaves a resettable terminal screen.

## API boundary

The initial API is narrow and typed:

- `POST /api/demo/conversations`
- `GET /api/demo/conversations/current`
- `POST /api/demo/conversations/{id}/turns`
- `POST /api/demo/conversations/{id}/reactive-query`
- `POST /api/demo/conversations/{id}/summary`
- `POST /api/demo/conversations/{id}/end`
- `POST /api/demo/reset`
- one same-origin event stream for ordered safe browser events

IDs are opaque application identifiers. Browser requests never contain full
provider resource names. Every mutating request is idempotent and rejects an
expired or mismatched presenter session.

## Input and failure behavior

- Text is trimmed, nonempty, UTF-8, and bounded by configuration.
- Unknown speaker values fail validation.
- Input is rendered as text, never HTML.
- Provider setup, analysis, callback, tool, knowledge, and summary failures
  remain separate typed states.
- A setup failure creates no active local call. Reconciliation is attempted and
  reported without logging provider messages or resource names.
- Late callbacks after End are ignored or recorded as safe terminal diagnostics;
  they never reopen the call.

## Text acceptance

A passing live run proves all of the following from one browser:

- one and only one provider conversation is created;
- at least two Caller turns and one Agent turn appear in correct order;
- the configured Companion produces proactive guidance or an explicit typed
  no-guidance result;
- a reactive Agent query returns an answer or an explicit typed unavailable or
  failed result;
- configured tool and knowledge activity appears with safe status and
  provenance when invoked;
- summary generation returns content or an explicit typed failure;
- End and Reset succeed; and
- a second conversation can start without restarting the service.

The live run, not a canned payload, is acceptance. Synthetic data is required.
