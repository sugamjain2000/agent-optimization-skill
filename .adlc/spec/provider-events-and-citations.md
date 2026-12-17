# Provider events and citations

**Status:** draft · **Scope:** approved · **Owner:** Bobby · **Roadmap:** [entry](../roadmap/voice-pilot-port-candidates.md)

---

## Definition of done

The live gateway normalizer, correlation repository, and pushed/inline inquiry outcomes. Every quoted acceptance condition has its named evidence.
Run `make check` and `make ci` on the implementation candidate. This spec
authorizes no deployment. Browser, listening, and live-provider checks are
on-demand evidence, not new repository gates; they cannot be claimed from
unit tests. Keep unmet acceptance conditions unverified.

**Proof types:** Code. Runtime stage: local candidate build; no cloud release.
Any listening or live-provider acceptance remains separate evidence.

---

## Summary

Preserve valid sources, suppress actual duplicate content, fail the correct inquiry when the provider reports an error, and stop retrying pushes that cannot be correlated after a bounded wait.

**Re-baseline (2026-09-16):** under the [UIM connector transport](uim-connector-transport.md)
port, ingress is pull-only. Provider events arrive through the pull worker and
enter exclusively via `ProviderEventApplication.ingest` (plus the BiDi
variants); after the durable commit the notifier relay delivers the raw payload
to the bound conversation's UIM room. Nothing in this unit adds a push
endpoint. Requirements below that say "push" mean a provider delivery, whatever
its transport.

---

## Assumptions

1. `middleware/gateway/src/companion_gateway/provider_events/normalizer.py` is the live path; article parsing in `provider/normalizer.py` alone does not fix live delivery.
2. Current gate registration happens before the delivery commit in `provider_events/application.py::_commit`. Content deduplication must coordinate with the approval lifecycle spec, not add a second competing gate-state policy.
3. Observed source shapes are recorded in the audit and existing Google module references. Their frequency in live traffic remains unmeasured.

---

## Scope

### Req matrix

Quoted from [scope](../deliverable/scope.md); scope wins if they differ.

| Req | Type | Shall | Acceptance | Verified |
|---|---|---|---|---|
| `16-native-article-sources` | Code | When a live suggestion carries knowledge article title or URL fields, the gateway shall show them as sources, labelled "Article" when only a URL exists | A normalizer test with `knowledgeArticleTitle` and `knowledgeArticleUrl` yields a source; a URL without a title keeps the source | `test_provider_events_normalizer.py::test_knowledge_article_fields_yield_sources_and_url_only_labels_article` |
| `17-proactive-grounding-sources` | Code | When proactive guidance carries grounding metadata, the gateway shall add its valid sources to the card and shall not mark the card unsupported | Guidance with grounding chunks yields capped, deduplicated HTTPS sources and no "cannot display" status; malformed chunks are ignored | `test_provider_events_normalizer.py::test_guidance_grounding_chunks_become_typed_sources_without_unsupported_status` (web/document `source_kind`, dedup, malformed chunks); over-cap chunk bound covered by the 50-source cap in `_knowledge_sources` but not separately named |
| `18-same-content-not-duplicated` | Code | When Pub/Sub delivers content already recorded under a different message ID, the gateway shall not append it again | A second delivery with a new message ID adds no guidance, tool, or pending gate events | `test_provider_events_repository.py::test_identical_content_under_a_new_delivery_id_appends_no_events` (same anchor dropped; different anchor and changed content still commit). Concurrent-duplicate and gate.pending-specific cases not separately tested |
| `19-reactive-error-fails-inquiry` | Code | When Agent Assist reports an error for the agent's question, the gateway shall fail that question's operation | A pushed or inline reactive error produces a failed operation event with a fixed message | `test_provider_events_repository.py::test_pushed_provider_error_fails_the_correlated_operation_once`, `::test_error_registered_as_failed_never_fails_the_operation_again`; `test_provider_events_application.py::test_pushed_provider_error_fails_the_correlated_inquiry_with_a_fixed_message`; `test_kit_contract.py::test_inline_provider_error_fails_the_inquiry_and_pre_resolves_the_pushed_twin`; `test_provider_events_normalizer.py::test_suggestion_results_report_error_only_when_no_reactive_answer_survives` |
| `20-uncorrelatable-push-gives-up` | Code | If a push cannot be correlated within a bounded time, then the gateway shall acknowledge it and record one audit entry | A push for an unbound conversation, or naming a message the gateway never registered, stops retrying after the bound in memory and Firestore modes | `test_provider_events_repository.py::test_uncorrelatable_delivery_keeps_first_seen_then_expires_with_one_audit_record`, `::test_expired_delivery_without_a_binding_records_no_audit_event`; `test_provider_events_application.py::test_expired_pending_delivery_commits_one_audit_record_and_is_observed`, `::test_ephemeral_restart_drops_pending_delivery_when_no_live_call_remains` — memory backend only; Firestore-mode expiry is not verified by a named test |

### Out of scope

The four `later` rows and deferred product/platform changes in scope remain
excluded. The voice pilot stays read-only.

---

## Architecture and data flow

**Sources.** Extend the live normalizer to read
`knowledgeArticleTitle` and `knowledgeArticleUrl` as well as its existing
aliases. Use “Article” for a URL-only source. Admit `groundingMetadata` as
supported guidance metadata and map its valid chunks through the console's
existing guarded source parser. Deduplicate sources and cap them at 50; ignore
malformed chunks without discarding valid guidance. Preserve source kind through
the gateway DTO and Kit projection; avoid a second fixture-only implementation.

**Content identity.** Put the semantic duplicate decision and all its side
effects inside the repository transaction. Scope identity to the conversation,
provider anchor, surface/entity, state, and normalized content, excluding the
Pub/Sub delivery ID. Identical text in a different conversational context and a
new tool state are not duplicates. Share this transaction with
[tool approval lifecycle](tool-approval-lifecycle.md), so skipped content cannot
rewrite a gate record before being skipped.

**Reactive errors.** Normalize both inline inquiry results and pushed errors
into a fixed, safe failure for the exact correlated inquiry operation. Update
`kit/provider.py`, the live normalizer, and
`provider_events/repository.py::_correlated_events` together. Do not guess an
inquiry from the latest question or fail an unrelated one. Preserve terminal
success if an older error is redelivered.

**Uncorrelatable pushes.** Retain the first-seen timestamp for an authenticated
delivery in the shared repository, in memory and Firestore modes. Use a
120-second initial correlation window. Before expiry, return the existing
retry outcome; after expiry, atomically acknowledge/drop and record one safe
audit outcome. A retry with the same delivery identity does not restart the
clock. Storage failures remain retryable and are never acknowledged as if a
drop were recorded. Do not retain raw payloads just to implement the clock.

---

## Invariants

1. Correlation never crosses conversations or assigns an error to the newest question by guesswork.
2. Deduplication suppresses duplicate side effects, not legitimate later state.
3. Invalid source fragments cannot discard otherwise supported guidance.
4. Acknowledgement after expiry requires a persisted terminal disposition.

---

## Verification

| Req | Design mapping | Method |
|---|---|---|
| `16-native-article-sources` | Live article aliases | `test_provider_events_normalizer.py`: title and URL, URL-only, invalid URL, and existing aliases. |
| `17-proactive-grounding-sources` | Grounding parser | Normalizer tests for valid, mixed malformed, duplicate, and over-cap chunks; native fixture inspection on demand. |
| `18-same-content-not-duplicated` | Transactional semantic identity | Provider repository/application tests with different delivery IDs, concurrent duplicates, state changes, and identical text on different anchors. |
| `19-reactive-error-fails-inquiry` | Exact inquiry failure correlation | Provider application and Kit inquiry tests for inline/pushed errors, foreign anchors, and stale errors after success. |
| `20-uncorrelatable-push-gives-up` | Persisted correlation expiry | Repository/routes tests in memory and Firestore test backends with controlled time, redelivery, restart, and persistence failure. |

### Deviations

| Assumption or design point | What turned out true | What was done | Disposition |
|---|---|---|---|
