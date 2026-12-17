# Adopt Optum's versioned Companion Agent YAML

Bring the Companion Agent YAML format and versioning conventions established
in `optum-financial-aa-pilot` into the Agent Assist Demo Console. This is R6 of
the [active runtime port](../work/full-agent-assist-port/RUN.md). Audit the
format against the pinned source before implementation; the format itself has
not yet been audited for this entry.

Customer leave-behinds must ship with a real, configured Companion. The
versioned definition must make clear which Companion configuration belongs to
each shipped experience. Caller scenarios, knowledge, guidance, and tools must
agree with that configuration. Canned events remain useful for rehearsal and
UI testing, but do not satisfy live Companion acceptance.

## Known constraints

- Adopt the reusable format and versioning approach without copying Optum
  customer content, resource identifiers, or secrets into the default demo.
- One complete fictional reference demo pack is a candidate starting point.
  Shared versus customer-specific Companion configuration remains undecided.
- R1–R5 must establish the real conversation runtime first. This entry does not
  authorize copying customer YAML or provisioning resources.

## Open questions

- Which Companion configuration can a reference pack reuse, and which parts
  need to be authored for each customer leave-behind?
