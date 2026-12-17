# This repo is the canonical home of the Agent Assist companion pair

## Summary

`companion-kit` exists in at least five repositories. It was copied, not
depended on, and the copies have diverged into a version ladder rather than a
fork — which is worse, because a fork is deliberate and a ladder is an
accident.

Measured against this repo's copy: `gecx-executive-demo` and
`iag-motor-claims-demo` are each about 850 lines ahead in `core/client.ts`, and
they are byte-identical to each other in `core/types.ts`. The only difference
between those two is one loosened type annotation. `optum-financial-aa-pilot`
is ahead of both again, adding `WorkflowToolStatus` and a workflow ack.

So the same improvement was made once and pasted, or made twice identically,
and this repo — the nominal source — never received it. That is the whole
problem in one sentence.

Make this repo the source in fact, not just in name. No new repositories,
nothing published. Consumers keep their copies until they choose to sync, and
a sync becomes a copy from one known place instead of a guess about which of
five is newest.

## Scope

### In

- One naming ontology for the companion contract, its client, and its server.
- Reconciling `companion-kit` so this repo's copy is the newest, not the
  oldest — including Optum's workflow additions.
- Reconciling the provider-events relay against Optum's, which is the other
  real implementation.
- Recording, per consumer, the commit it last synced from.

### Out

- Extraction to a standalone repository. Later, if it earns itself.
- Publishing. A private git dependency breaks every handoff to anyone outside
  the org, which is what these demos are for.
- Migrating any consumer. Optum is a live pilot: read from it, do not move it.
- The exec-demo click-thru emitter. How a demo builds envelopes from its own
  pack format is that demo's business, and it is the part that legitimately
  differs.

## The ontology

The rule: `@gecx` says whose, `aa` says which product, and the suffix says what
kind of thing it is.

| | Name |
|---|---|
| npm package | `@gecx/aa-companion-kit` |
| Python distribution | `aa-companion-relay` |
| Python module | `aa_companion_relay` |
| React entry | `<CompanionProvider>` + `useCompanion()` |

**`relay`, not `gateway`, and the distinction is real.** A CXAS gateway sits in
the request path: a browser asks, the request passes through to CES, a response
comes back. Nobody asks the companion server for anything. Agent Assist pushes
events at it and its job is to catch them and pass them on. The word should say
which direction initiates, because that is what confuses people.

There is no `useCompanionSession()`. The hooks take no arguments and open
nothing — a provider establishes the stream and the hooks subscribe. A name
implying otherwise would lie about how the package is used.

## Architecture and data flow

```text
Agent Assist
  ↓ Pub/Sub push to an authenticated endpoint
aa_companion_relay      subscribe → map → sequence → fan out
  ↓ companion_event_v1, replay then live
@gecx/aa-companion-kit  contract + headless client + reader hooks
  ↓
the cockpit UI
```

Only the first step is source-specific. Mapping, sequencing, and fan-out are
identical whether events arrive from Pub/Sub push, from an inline
`analyze-content` stream, or from a demo pack. The existing
`source: Literal["canned", "gemini", "analyze-content", "bidi", "pubsub"]`
union already says this; the relay should be built so that union is a real
seam rather than a description.

Push, not pull. Google posts to an authenticated HTTPS endpoint, so there is no
long-lived subscriber and the service still scales to zero. Delivery is
at-least-once, so idempotency is a requirement, not a refinement.

Events are mapped to `companion_event_v1` before fan-out, never relayed raw.
Pass Google's payloads through and Google owns the browser's data shape; a
field rename then breaks every deployed demo at once.

## Reconciliation, before any of this is true

This repo is currently the oldest copy of the kit and one of two relay
implementations. Both must be settled first, and neither is a merge that can be
done by picking the bigger file.

**The kit.** Take the union: exec-demo and iag's shared 850 lines, plus Optum's
`WorkflowToolStatus` and workflow ack. Then reconcile the *deletions*
separately — exec-demo removed the headless speech-input and audio-activity
seams because its cockpit is text-only, and that was a decision for that repo,
not a version bump. Newest-wins is the wrong rule for a subtraction.

**The relay, and only the relay.** Optum's backend is 56,503 lines, and almost
none of it is in scope. It is a contact-center product: `routing/` (8,235
lines) owns agent presence, heartbeat, caller queueing, and the call
accept/decline/end lifecycle over Firestore; `media/` (2,220 lines) handles
provider media streams. None of that is shared, and none of it belongs in a
package.

The shared piece is `provider_events/` (422 lines: `auth`, `routes`) plus the
`agent_assist/` decoding package (948 lines) and the `conversation_events/`
fan-out. That is the relay: receive a push, decode, map, sequence, fan out. It
holds no domain state and makes no routing decisions.

This repo has the same responsibility arranged differently — `provider_events/`
as `auth`, `decoder`, `models`, `application` (770 lines). Both are real and
shipping. Which structure survives is a design decision this spec does not
settle: read both, decide, and record why.

The word is deliberate. A CXAS gateway sits in a request path. A relay catches
what arrives and passes it on. Optum's backend *contains* a relay; it is not
one, and the difference is exactly what must not get pulled into the package.

Optum is the only repo with a live customer integration. Where the two
disagree on behavior rather than structure, Optum is the evidence.

## Invariants

- Contract and client change in one commit. Nothing in either toolchain will
  tell you they have drifted.
- Google's payload shapes never reach the browser.
- The relay is idempotent. Pub/Sub delivers at-least-once and a duplicated
  envelope is a visible defect in the cockpit.
- A source the relay does not implement fails loudly at startup. It never
  degrades to a stream that silently carries nothing.
- No consumer is migrated as part of this work, and no live pilot is touched.

## Verification

- This repo's existing gate is green.
- The kit here is a superset of every consumer's copy: diff against exec-demo,
  iag, and Optum, with the only remaining differences being recorded
  deliberate deletions.
- A relay test that replays a captured Agent Assist push payload end to end and
  asserts the `companion_event_v1` envelopes, so a mapping change fails in CI.
- A duplicate-delivery test: the same Pub/Sub message id twice produces one
  envelope.
- `docs/guides/consumers.md` names this repo as upstream and records each
  consumer's last synced commit.
