# Single-operator Agent Assist demo console

2026-08-28 direction: retain this experience, but it no longer defines the only
host allowed in the repository. The [single-room leave-behind](single-room-customer-leave-behind.md)
and [shared BFF extraction](optum-companion-bff-extraction.md) add paired
customer use while preserving standalone controls and feature testing.

## Idea

Build a customer-neutral React console that lets one demoer run a complete
Google Agent Assist conversation without creating application users or pairing
separate Caller and Agent browsers. The same screen supplies both participant
turns and faithfully displays Agent Assist and Companion output.

Text is the first vertical slice. Voice is part of the product finish: one
microphone is routed to Caller or Agent through mutually exclusive
press-to-talk controls, with two provider participant streams inside one call.

## Why separate

The multi-user portal is a customer-testing product. Its lobby, role claims,
availability, routing, concurrency, feedback, and resilience contracts are
valuable there but are not useful to a single presenter. A demo-only mode in
that repository would keep the two products coupled and make both harder to
reason about.

## Known constraints

- Preserve the green Optum Agent Assist normalization and React surface
  semantics without copying customer content or resource configuration.
- Keep the application and its provider profile configurable and neutral.
- Protect the cloud deployment at the edge; the application itself has no user
  directory or login workflow.
- One process owns at most one active demo call in the first release.
- Text and voice require separate live acceptance evidence.
- The source vendor snapshot is inert and is removed after every required
  implementation slice has durable provenance.
