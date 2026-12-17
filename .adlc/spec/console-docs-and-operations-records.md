# Console docs and operations records

**Status:** draft · **Scope:** approved · **Owner:** Bobby · **Roadmap:** [entry](../roadmap/voice-pilot-port-candidates.md)

---

## Definition of done

Existing console documentation, the repository theme drift check, and a read-only Cloud Run configuration record. Every quoted acceptance condition has its named evidence.
Run `make check` and `make ci` on the implementation candidate. This spec
authorizes no deployment. Browser, listening, and live-provider checks are
on-demand evidence, not new repository gates; they cannot be claimed from
unit tests. Keep unmet acceptance conditions unverified.

**Proof types:** Code, Platform, and Human. Runtime stage: none for this
documentation slice; row 49 readback completed 2026-09-16 — serving revision already complies.

---

## Summary

Correct documentation the pilot disproved, repair the theme check's stale path, and record the actual hosted CPU, concurrency, and credential-refresh behavior where operators already look.

---

## Assumptions

1. The audit's [docs record](../fix/voice-pilot-port-audit.md#docs-knowledge-and-tooling-pilot-findings-against-the-console) identifies stale statements and their evidence. Preserve the distinction between a source finding and a live observation.
2. `repo-tooling/checks/check-repository.sh` still points at the retired `loso-skills/skills/ui-design` theme path. The available bundle may have a different version; a new path alone does not prove matching bytes.
3. Deployment flags in Git describe intent, not the serving revision. Cloud readback is required for row 49; this planning pass does not claim it ran.

---

## Scope

### Req matrix

Quoted from [scope](../deliverable/scope.md); scope wins if they differ.

| Req | Type | Shall | Acceptance | Verified |
|---|---|---|---|---|
| `38-docs-match-verified-platform-facts` | Human | The console's Companion and Google UI Modules docs shall state the platform facts the pilot verified | The example tool schema no longer claims real session injection; the card approval doc says a pending tool has not run; the Kit README drops native Reject and string-only edits; `UIM-44` covers the timeout case; skill pointers name `aa-engineering`; the stale gap in `assessment/optum-leave-behind-extraction.md` is corrected | Doc review 2026-09-16 against pilot `af3b239` evidence (`companion-kit/docs/upstream-notes.md`, `docs/tool-calling-investigation/round2-context-and-inputs.md`, `tool-ui-contract.md`, `native-member-id-input.md`) and current console code: schema now states the literal `tool-execution-session-id` placeholder and the BFF placeholder mapping (`companion_tools/repository.py` `KNOWN_SESSION_PLACEHOLDERS`); the card doc says the pending operation has not run; `middleware/client/src/uim/README.md` and `docs/reference/google-ui-modules/tools.md` state no native Reject, edit-cancel semantics, the single-line hover/focus editor, and host string conversion of numeric/boolean edits (`host.ts`); UIM-44 names the timeout case; live skill pointers name `aa-engineering`; the F1 gap is marked stale on the console side |
| `39-theme-drift-check-current` | Code | When the repository check runs with the GECX design bundle present, it shall compare the vendored theme with the bundle's current location | The check reads the current bundle path, or the check is removed | `check-repository.sh` exercised 2026-09-16: the discovered bundle path is `loso-builds/skills/visual-design/gecx-design/assets/theme/widget-theme.css`; a matching explicit `GECX_THEME_SOURCE` passed, a changed source failed with the drift message, and an absent source skipped; the installed bundle (VERSION 1.11.0 vs vendored 1.8.1) reported the version mismatch and skipped the byte comparison; `make check` repo lane passed |
| `49-cloud-run-cpu-and-concurrency-recorded` | Platform | The console's Cloud Run service shall run with CPU allocated outside requests and a recorded concurrency setting | A dated record in `docs/guides/deployment.md` states the live CPU allocation, concurrency, and instance count by revision | `gcloud run` readback 2026-09-16: serving revision `agent-assist-demo-console-1-00003-nem` reports `cpu-throttling=false` (CPU allocated outside requests), concurrency `80`, `minScale=1`/`maxScale=1`; recorded in `docs/guides/deployment.md` |
| `50-credentials-expiry-documented` | Human | The deployment docs shall state that application default credentials and gcloud credentials expire independently and how to refresh each | The note is present where deploy steps are described | Note reviewed 2026-09-16 against installed `gcloud auth login` / `gcloud auth application-default login` help (two separate web flows and credential stores) and observed behavior the same day: `gcloud run services describe` failed reauth while ADC token printing also failed, and the pilot record shows a release shipping through ADC while the gcloud user credential was expired (pilot `docs/runbook.md`) — independent expiry confirmed; note sits under the deploy steps in `docs/guides/deployment.md` |

### Out of scope

The four `later` rows and deferred product/platform changes in scope remain
excluded. The voice pilot stays read-only.

---

## Architecture and data flow

**Correct existing owners.** Edit the example tools-app schema's session
description, `docs/reference/google-ui-modules/tools.md`,
`middleware/client/README.md`, `docs/reference/qa-log.md` entry UIM-44, stale skill
pointers, and `.adlc/roadmap/optum-leave-behind-extraction.md` at the cited
claims. State that a pending tool has not run, native Reject is not established,
and numeric edits require host conversion. Keep the source finding distinct
from whether the port has been implemented. Record conclusions and the source
version/date without copying internal source.

**Theme check.** In `repo-tooling/checks/check-repository.sh`, retain
`GECX_THEME_SOURCE` as the explicit override and discover the current installed
GECX bundle path. Confirm the expected generated artifact and vendor-header
handling. If the current bundle version differs, report the version mismatch;
do not silently re-vendor the entire visual system to make this small fix pass.
If no stable source contract can be supported, remove this optional comparison
as scope allows. Keep the existing token checks.

**Operations record.** Read the console service's current revision, CPU
throttling, container concurrency, and service/revision instance settings.
Write a dated record in `docs/guides/deployment.md`. Reuse the console deployment
target documented there; never substitute the voice pilot's service. If CPU is
request-only, record the mismatch and obtain deployment authority before
changing it. Row 49 verified 2026-09-16: the serving revision already complies.

**Credentials.** In that same deployment document, distinguish
`gcloud auth login` from `gcloud auth application-default login`. Explain
which identity path failed, how to refresh it locally, and that either can
expire independently. Cloud Run service-account credentials follow the runtime
identity; do not upload local credential files.

---

## Invariants

1. Deployment records name an observed revision, not an assumed default.
2. Documentation cannot turn an unmeasured Google behavior into a verified fact.
3. Fixing a drift check does not authorize a theme upgrade or a deployment.

---

## Verification

| Req | Design mapping | Method |
|---|---|---|
| `38-docs-match-verified-platform-facts` | Corrections at existing doc owners | Review each scope-listed claim against its cited evidence; record the completed review in the Verified cell. |
| `39-theme-drift-check-current` | Current bundle location or deliberate removal | Exercise the repository check with a matching source, a changed source, and an absent optional source; keep `make check` mechanical. |
| `49-cloud-run-cpu-and-concurrency-recorded` | Read-only service/revision readback | Dated Cloud Run readback in `docs/guides/deployment.md`: CPU outside requests, concurrency, instance bounds, and revision. Unmeasured stays unverified. |
| `50-credentials-expiry-documented` | Separate credential refresh instructions | Review the deployment note against the installed gcloud help and the two credential paths; do not print tokens. |

### Deviations

| Assumption or design point | What turned out true | What was done | Disposition |
|---|---|---|---|---|
| Design names `middleware/client/README.md` and `.adlc/assessment/optum-leave-behind-extraction.md` | The cited claims live in `middleware/client/src/uim/README.md` and `.adlc/roadmap/optum-leave-behind-extraction.md` | Corrected the files that carry the claims | Done |
| Five stale skill pointers (audit K13) | A sixth live pointer existed in `.adlc/roadmap/repository-navigation.md`; a seventh sits in `middleware/replay/recording-shapes/sources/contracts/tool-contract.md`, which is a byte-pinned snapshot of `docs/requirements/provider-contract.md` at `b828f76` (`catalog.json` `sourceSha256`, enforced by `test_contract_snapshots_are_exact_bytes_from_the_pinned_git_source`) | Fixed all six live pointers; left the pinned snapshot untouched — it records what the register said at that commit | Done; pinned snapshot is historical evidence, not a live pointer |
| `docs/requirements/provider-contract.md` `context-session-id-is-a-constant-without-a-flag` still claims the `companion_agent_context_reference` flag escapes the placeholder | Pilot evidence leaves the flag unproven (custom `$context.variables.*` drops the header; ingested `gka_end_user_metadata` does not reach tool parameters); the audit marks `docs/requirements/` contract changes as needing Bobby | Updated the qa-log claims (UIM-13, UIM-41) and the stale pointer in the same register; left the register row's SHALL text for Bobby | Open for Bobby: amend or retire the flag clause |
| Fix the drift check at the new bundle path | The installed bundle is 1.11.0 against vendored 1.8.1, and the bundle's consumer contract forbids a CI dependency on the installed skill — a refresh is an explicit, reviewed re-copy | The check discovers the current path, reports a version mismatch and skips the byte comparison on it, and always byte-compares an explicit `GECX_THEME_SOURCE`; token checks unchanged; vendored header now names the current source | Done; no re-vendor performed |
| Row 49 needed readback of the existing cloud revision | `gcloud run` readback succeeded 2026-09-16 after credential refresh: `agent-assist-demo-console-1-00003-nem` reports `cpu-throttling=false`, concurrency `80`, `minScale=1`/`maxScale=1` — the required posture is already live | `docs/guides/deployment.md` records the observed values by revision; no service change needed | Resolved — row 49 verified |
