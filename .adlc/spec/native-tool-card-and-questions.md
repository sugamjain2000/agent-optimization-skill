# Native tool card and questions

**Status:** approved · **Owner:** Bobby · **Roadmap:** [entry](../roadmap/voice-pilot-port-candidates.md)

---

## Definition of done

- **Kind of work:** the Kit's Google UI Modules host and adapter in
  `middleware/client/src/uim/`, the tool execution DTO shared by gateway and Kit,
  gateway configuration for which tool arguments to show, and Replay fixtures
  the DTO change recompiles.
- **Green at delivery:** `make check`, `make ci`. Runtime stage: local — `make ci`
  builds; no deploy.
- **Proof types the rows may claim:** Code.
- **Not proven here:** how Google's card renders a read-only argument; that is an
  open question answered from source before `10` is built.
- **Game-time tools:** the opt-in real-widget fixture spec
  (`frontend/acceptance/assist-view-fixtures.spec.ts`) for the numeric edit and
  locked argument cases; it is run on demand, not as a gate.

---

## Summary

Google's tool card is where the agent reviews and runs a proposed action. Today
an edited number is silently dropped, so Run approves the old value, and every
masked argument looks editable although edits to it vanish. The card also shows
a raw JSON result and a model-facing description. This spec forwards edited
values faithfully, shows the arguments that matter with edit controls only where
the server allows edits, and replaces raw results with a short receipt. It also
stops a slow answer to the agent's question from showing "could not answer" just
before the answer lands.

**Why now:** an approval that runs with a value the agent did not choose is the
worst failure a human-in-the-loop demo can show.

**Decided on September 14, 2026:** show every important tool argument so the
agent knows what will happen, with text boxes only on the ones the agent may
change. For questions, wait while Companion is still generating, then time out
40 seconds after generation stops, with a 120-second cap from the question.

---

## Assumptions

1. **Google's card sends numeric-looking edits as numbers** — shown on the real
   widget in the audit's Kit review (`count: 43`).
2. **Google's card merges agent edits into `inputParameters` only when Run
   fires** — traced from the bundle (`docs/reference/google-ui-modules/tools.md:203,425`).
3. **The card has an editable and a read-only variant of its parameter item** —
   traced from the bundle (`tools.md:425`); what selects the read-only variant is
   not known, so per-argument control before Run is unverified.
4. **The Kit reports when Companion is generating** — the pilot host keyed its
   timer on the Kit's `isGenerating` state (pilot
   `companion-kit/src/uim/host.ts:115-121`); the console Kit client has the same
   state.

---

## Scope

### Req matrix

| Req | Type | Shall | Acceptance | Verified |
|---|---|---|---|---|
| `09-native-edits-keep-their-values` | Code | When the agent edits a reviewed parameter in Google's tool card, the Kit host shall forward the edited value as a string or refuse the Run with a visible reason | A real-widget case editing 42 to 43 sends "43"; no approval proceeds with the original value after an edit | `middleware/client/tests/uim-host.test.ts` |
| `10-card-shows-arguments-edits-only-reviewed` | Code | The Kit adapter shall show the server-declared important tool arguments on Google's tool card, with edit controls only for server-declared review parameters and every other shown argument read-only | A real-widget case shows locked arguments without an edit control and reviewed ones with one; no shown argument can be edited and then dropped; raw JSON results and model-facing descriptions are not shown; a completed tool shows a short receipt | `middleware/client/tests/uim-adapter.test.ts` |
| `47-question-waits-while-generating` | Code | While Companion is still generating an answer to the agent's question, the Kit host shall keep waiting, and shall time out 40 seconds after generation stops or 120 seconds after the question, whichever comes first | A slow answer at 45 seconds during generation shows no error; a question with no state updates times out at 120 seconds; an answer after a timeout still renders | `middleware/client/tests/uim-host.test.ts` |

### Out of scope

- **Native summary feedback identity** — deferred until the open question on
  answer records is answered.
- **A decline control in Google's card** — see
  [tool approval lifecycle](tool-approval-lifecycle.md).

---

## Architecture and data flow

### Components

```text
gateway config: important arguments + review parameters per action
        │
        ▼
tool execution DTO (displayParameters, reviewParameters, resultReceipt)
        │  gateway events/models.py  ⇄  Kit core/types.ts
        ▼
Kit adapter ──> Google tool card: important arguments (editable only if reviewed)
        ▲
Kit host ◀── tool-action-requested (Run with merged inputParameters)
        │
        └──> onDecideGate(gateId, approved, edits as strings)
```

- **Edits:** the host keeps only string values for `reviewParameters` keys
  (`middleware/client/src/uim/host.ts:220-227`) and calls `onDecideGate` without
  edits when all are dropped. Convert number and boolean values on reviewed keys
  to strings; refuse the Run with a visible reason for any other type. The
  gateway accepts string overrides only (`gw/kit/models.py:136-153`).
- **Arguments shown:** the adapter forwards the raw preview, the tool
  description, and the masked parameter summary into the card
  (`middleware/client/src/uim/analyze-content-adapter.ts:100-128`). Gateway
  configuration declares, per action, the important arguments to show and the
  review parameters that are editable, following the review-field configuration
  (`gw/config.py:36-47`). The DTO carries both lists; the adapter shows the
  important arguments, gives edit controls only to reviewed ones, drops the raw
  preview and model-facing description, and shows `resultReceipt` after
  completion. Where the card has no read-only argument slot, locked arguments
  appear in the card's description text instead.
- **DTO change:** adding a field to the tool execution payload changes the
  contract revision, which moves compiled Replay IDs; update the affected
  fixtures and acceptance IDs in the same change, as the earlier rename did.
- **Question timeout:** the console host starts the 40-second timer when the
  question is asked (`middleware/client/src/uim/host.ts:200-211`). Start the
  40-second timer only once the Kit stops generating, fail at once when the
  question's operation fails, and keep a 120-second cap from the question so a
  host without state updates still times out.

`gw/` is `middleware/gateway/src/companion_gateway/`.

---

## Invariants

1. **What the agent saw is what runs** — an approval never proceeds with a value
   different from what the card showed after the agent's edit.
2. **No false edit affordance** — an argument the server will not accept edits
   for never shows an edit control.
3. **No raw results on the card** — tool results reach the card only as a
   bounded receipt.

---

## Verification

| Req | Design mapping | Method |
|---|---|---|
| `09-native-edits-keep-their-values` | Host edit conversion | UIM host test with number and boolean edits; real-widget fixture case on demand |
| `10-card-shows-arguments-edits-only-reviewed` | Configuration, DTO lists, adapter rendering | Adapter test; gateway normalizer test for the DTO; real-widget fixture case on demand |
| `47-question-waits-while-generating` | Timer keyed on generation with a cap | UIM host tests with fake timers for 45-second and no-update cases |

Run before candidate review:

```bash
make check
make ci
```

### Deviations

| Assumption or design point | What turned out true | What was done | Disposition |
|---|---|---|---|

---

## Open questions

| Question | Affects | Owner | Blocks | Finding |
|---|---|---|---|---|
| Can Google's tool card render a parameter read-only before Run, and what selects the read-only variant? If not, which card field shows plain text the host controls? | `10` | Source review | Nothing | From Google source review on 2026-09-15: the card's edit setting applies to the whole card, so every `inputParameters` item is editable or none is. Read-only arguments go in `toolDisplayDetails`, which is why `10` shows locked arguments in the card's description text. |
| Does Google's native summary feedback need Agent Assist's real answer record, or does it accept the console's local key? | Deferred native summary item | Source review | Nothing | |
