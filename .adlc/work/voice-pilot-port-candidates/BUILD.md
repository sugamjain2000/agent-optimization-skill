# Build: Voice pilot ports

- **Status:** resumed 2026-09-16 under the [UIM connector transport build](../uim-connector-transport/BUILD.md); units 06-11 re-baseline after the transport merges
- **Goal:** Implement the selected reusable voice-pilot fixes in Agent Assist
  Demo Console, preserving the shared cockpit, native Google renderer, and Replay.
- **Finish:** All selected scope rows have their acceptance evidence in the
  eleven specs, deviations and source questions have dispositions, `make ci`
  passes on the candidate, and Bobby has reviewed it. Unmeasured platform
  behavior stays explicitly unverified. Stop condition: open PR to main; do not merge PR or deploy.
- **Workers:** the supervisor runs worker subagents in isolated worktrees under
  `../worktrees/<unit-name>`, one package per unit. Each worker runs targeted tests
  and its package lane, then reports; the supervisor reviews the branch, merges it
  into `integration/voice-pilot-ports`, and runs `make ci` once per candidate.

---

## Read first

1. [Scope](../../deliverable/scope.md): 54 `v1` rows, four `later` rows, and exclusions.
2. [Spec index](../../spec/README.md#voice-pilot-port-batch): eleven work items in
   dependency order, including the prior session's four specs.
3. [Port audit](../../fix/voice-pilot-port-audit.md): evidence
   against console `16ffaaa` and pilot `af3b239` from baseline `47911d4`.

---

## Authority

- **Handoff delivery:** PR #16 merged into `main`.
- **Implementation assignment:** Bobby assigned the build with subagent workers in
  isolated worktrees reporting back for code review before pulling into the integration
  branch, ultimately delivering via PR to `main` without merging or deploying.
- **Delivery stop:** open PR to `main` with verification evidence. No PR merge or deploy.
- **Ask before:** changing selected product promises or deferred dispositions;
  modifying approved `docs/requirements/` registers; pushing, opening/merging a
  PR, deploying, or changing shared Google resources without that authority.
- **Must not:** modify the voice pilot, import pilot-specific behavior, discard
  existing work, or mark source-dependent behavior verified from mocks.

---

## Current state

- **Source:** `main` at `d6fdebc` holds units 01–05 (PR #17). The integration
  branch `integration/voice-pilot-ports` was cut again from it; its first commit,
  `0058e6c`, makes `make check` and `make ci` run only the lanes a change touches.
- **Source investigations resolved:**
  - Row 02 approval-reference transport: Dialogflow/Agent Assist reactive and proactive
    confirmation handlers forward gateway-supplied parameters from `suggestion_input.parameters`
    directly into tool execution arguments.
  - Row 10 native read-only display: the tool card's edit setting applies to every
    `inputParameters` item. Read-only parameters are shown in `toolDisplayDetails`.
  - Row 58 CANCEL behavior: on `SuggestionInput.Action.CANCEL`, Agent Assist clears the
    pending confirmation, marks the tool call cancelled with the error
    `"User cancelled tool execution."`, resumes the agent with a cancelled function
    response, and skips tool execution (`docs/reference/qa-log.md` UIM-88).
- **Units 01–05 review:** every check lane passes on the merged code. Row by row:
  - Met: 01, 02, 03, 06, 07, 08, 09, 10, 12, 13, 14, 15, 24, 25, 30, 31, 33, 47,
    51, 58.
  - Repairs in `unit/r1-review-repairs-gateway`: 04 and 05 have no tests; 05 hard-codes
    its runnable actions; 22 marks a failed late-setup completion as done; 23 never
    expires a summary at its deadline; 29 does not publish a 503 known failure; 40 and
    46 lack gateway tests; 07 keeps an unused duplicate release method.
  - Repairs in `unit/r2-review-repairs-console`: 32's summary poll times out without
    an error; 53's Summary tab lookup may miss Google's rendered tab.
  - 11: an unknown outcome re-enables Confirm and Reject. The server refuses a
    duplicate run, so it stays as is.
  - The unit 01, 02 and 04 specs cite 19 test names that do not exist. Verified cells
    are corrected when the repairs merge.
- **Paused state:** local branch `integration/voice-pilot-ports` (not pushed) holds lane-scoped
  checks, the one-screen Makefile, offline testing requirements
  (`docs/requirements/offline-testing.md`), removal of the voice acceptance suites, and
  `[presenter] local_admission` so `make dev` drives live Agent Assist. Unit 06's partial
  voice work is merged but unwatched. No worktrees remain.
- **Live chat run (2026-09-15, `make dev`, Cymbal Health script):** start, turns, guidance
  cards with live tool data, the `order_new_card` proposal, End and summary all worked.
  Approving the tool failed: the gateway refused Google's tool call with 403
  `TOOL_APPROVAL_REQUIRED`, because the live Companion's tool schema has no
  `approval_reference` (added in the repo by Unit 01 only). The console showed no error.
- **Open decision:** remove the approval-reference guard (Agent Assist already calls the tool
  only after Run) or push the updated tool schema to the live Companion.
- **Deferred (`later`):** rows 27, 28, 44, 45.
