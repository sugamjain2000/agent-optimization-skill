# Warm handoff, audio/UIM hardening, and Cymbal vertical seeds

**Status:** complete · **Owner:** Bobby · **From:** [Voice pilot improvements for Demo Console](../roadmap/ROADMAP.md)

---

## Definition of done

- **Kind of work:** Gateway provider lifecycle & warm handoff (`middleware/gateway/src/companion_gateway/provider/` ported from `gecx-demo-console/backend/conversations/dialogflow_relay.py`), voice media streaming (`middleware/gateway/src/companion_gateway/media/provider_stream.py` ported from `gecx-demo-console/backend/telephony/media.py`), UIM client connector (`middleware/client/src/uim/` synced from `gecx-demo-console/companion-kit/src/uim/`), and Cymbal vertical seeds (`demo-build/brands/{cymbal-bank,cymbal-mobile,cymbal-direct}/`)
- **Moves:** "Native `AUTOMATED_AGENT` Warm Handoff, Audio/UIM Hardening, and Cymbal Vertical Seeds" in [deliverable/scope.md](../deliverable/scope.md#outcome)
- **Checks:** `make check LANES="repo gateway kit frontend"`. Runtime stage: local — boots by hand with `make dev`
- **Proof types the rows may claim:** Code
- **Not verified here:** Live 2-minute continuous microphone capture against production `BidiStreamingAnalyzeContent` (verified on demand via `verify/`)
- **Verify scripts:** `verify/verify_localhost_console.py`

---

## Summary

Brings `agent-assist-demo-console` to full parity with the verified October 6–7, 2026 runtime hardening in `gecx-demo-console` and the three Cymbal starter verticals from `external/aa-demo`. First, it ports `seed_warm_handoff`, `build_warm_handoff_batch_messages`, and `format_consolidated_va_transcript` from `gecx-demo-console/backend/conversations/dialogflow_relay.py`: when a CXAS virtual agent escalates (`session_escalated=true`) or a scenario seeds an automated-agent handoff, the gateway consolidates Leg 1 Virtual Agent turns into a single `AUTOMATED_AGENT` message in `messages:batchCreate` (`consolidate=True`, 1 message per request so Companion's internal state graph never raises HTTP 500 `"Graph is already started"`), ingests structured handoff context (`conversations:ingestContextReferences` with `updateMode: "OVERWRITE"`), transitions `conversationStage = HUMAN_ASSIST_STAGE`, and triggers initial `:analyzeContent` (`eventInput.name = "human_agent_assigned"`). Second, it ports `gecx-demo-console/backend/telephony/media.py` (`ROTATION_SECONDS = 95.0`, `ROTATION_GRACE_SECONDS = 15.0`, `SPEAKING_KEEPALIVE_SECONDS = 0.25`, `IDLE_KEEPALIVE_SECONDS = 3.0`, and cached `ParticipantsAsyncClient`) and syncs `middleware/client/src/uim/*` with `gecx-demo-console/companion-kit/src/uim/*` (`v1.17/common.js` + `v1.0/companion_agent.js` coaching pin, `subscribeToConversation` join guard, persistent element mount + `active-conversation-selected` dispatch, `synchronizeUimSummary`, and `suggested-message-selected` composer bridge). Finally, it bundles the 3 self-contained Cymbal verticals (`cymbal-bank` Jordan Lee, `cymbal-mobile` Alex Morgan, `cymbal-direct` Sam Rivera) with 17 inline CXAS Python tools, 9 Private GA workflows across all 5 step types, and Virtual Customer personas with Director Steering chips.

**Why now:** Long voice demos fail at ~120s under the old 840s rotation timer, multi-message `batchCreate` fails with HTTP 500 `"Graph is already started"`, and customer leave-behind deployments need self-contained, zero-webhook Cymbal vertical seeds out of the box.

---

## Assumptions

1. **Single-message `messages:batchCreate` (`1 message per call`)** — Sending $\ge 2$ messages in a single `messages:batchCreate` request on a Companion-enabled conversation triggers concurrent graph starts in the Companion backend (`HTTP 500 INTERNAL: Graph is already started`). Sequential 1-message `batchCreate` calls with monotonically increasing `sendTime` ($t_0 + 2\text{s} \cdot i$) complete cleanly and trigger initial proactive guidance on the human leg (verified 2026-10-06 in `.adlc/findings.md`).
2. **Gemini ASR 120-second `BidiStreamingAnalyzeContent` ceiling** — `BidiStreamingAnalyzeContent` streams backed by Gemini ASR terminate near 120 seconds regardless of the legacy 15-minute Classic Speech limit; rotating proactively at `95.0s` (`110.0s` hard cap) with `0.25s` active silence primers eliminates mid-sentence drops (verified 2026-10-06 in `.adlc/findings.md`).

---

## Requirements

- `27-provider-clients-closed` — [requirements › Voice media reliability](../deliverable/requirements.md#voice-media-reliability)
- `75-native-automated-agent-warm-handoff` — [requirements › Warm handoff, audio/UIM hardening, and Cymbal vertical seeds](../deliverable/requirements.md#warm-handoff-audio-hardening-and-cymbal-vertical-seeds)
- `76-bidi-asr-95s-rotation-and-silence-primers` — [requirements › Warm handoff, audio/UIM hardening, and Cymbal vertical seeds](../deliverable/requirements.md#warm-handoff-audio-hardening-and-cymbal-vertical-seeds)
- `77-uim-voice-channel-and-suggested-message-bridge` — [requirements › Warm handoff, audio/UIM hardening, and Cymbal vertical seeds](../deliverable/requirements.md#warm-handoff-audio-hardening-and-cymbal-vertical-seeds)
- `78-cymbal-bank-mobile-direct-vertical-seeds` — [requirements › Warm handoff, audio/UIM hardening, and Cymbal vertical seeds](../deliverable/requirements.md#warm-handoff-audio-hardening-and-cymbal-vertical-seeds)

### Not in this change

- **External OpenAPI webhook servers for Cymbal tools** — all 17 Cymbal tools across `cymbal-bank`, `cymbal-mobile`, and `cymbal-direct` run as self-contained CXAS inline `pythonFunction` tools provisioned from `<brand>/tools.py`.

---

## Architecture and data flow

### Components

```text
Act 1 (CXAS Virtual Agent or Pre-Call Handoff Seed)
  └──► provider/dialogflow.py (warm_handoff_to_human_assist)
         ├── 1. POST conversations (conversationStage = VIRTUAL_AGENT_STAGE)
         ├── 2. POST participants (END_USER) + POST participants (AUTOMATED_AGENT)
         ├── 3. Sequential POST messages:batchCreate (1 message per call, sendTime = t0 + 2s*i)
         ├── 4. POST conversations:ingestContextReferences (updateMode = OVERWRITE)
         ├── 5. PATCH conversations?updateMask=conversationStage (HUMAN_ASSIST_STAGE)
         └── 6. POST participants (HUMAN_AGENT)

Act 2 Live Voice & UIM Assist
  ├──► media/provider_stream.py
  │      ├── DEFAULT_ROTATION_SECONDS = 95.0 (ROTATION_GRACE_SECONDS = 15.0, hard cap 110.0s)
  │      ├── 0.25s silence primer (8000 zero bytes @ 16kHz LINEAR16) when active speaker is quiet
  │      └── cached ParticipantsAsyncClient per (endpoint, quota_project_id)
  └──► middleware/client/src/uim/connector.ts
         ├── UiModulesConnector.init({ channel: 'voice' }) + <agent-assist-companion-agent channel={sessionChannel}>
         └── window.addAgentAssistEventListener('suggested-message-selected', ...) ──► composer stage/send
```

### Schemas

#### Warm Handoff Seed & Escalation Payload (`middleware/gateway/src/companion_gateway/provider/`)

```python
from typing import Literal
from pydantic import BaseModel, Field

class WarmHandoffTurn(BaseModel):
    role: Literal["END_USER", "AUTOMATED_AGENT"]
    text: str = Field(min_length=1)
    language_code: str = "en-US"

class WarmHandoffContext(BaseModel):
    turns: list[WarmHandoffTurn] = Field(default_factory=list)
    context_references: dict[str, str] = Field(default_factory=dict)
```

#### Cymbal Vertical Seeds (`demo-build/brands/`)

| Brand | Customer Persona | CXAS Inline Python Tools (`tools.py`) | Private GA `companionAgentWorkflows` (`workflows/*.json`) |
|---|---|---|---|
| `cymbal-bank` | **Jordan Lee** (`ACCT-88412`, Platinum Checking & Visa Signature) | `lookup_customer_profile`, `lookup_transactions`, `file_transaction_dispute`, `issue_provisional_credit`, `reissue_card`, `waive_fee` (6 tools) | `cymbal-bank-dispute-transaction`, `cymbal-bank-card-replacement`, `cymbal-bank-fee-waiver` (3 workflows) |
| `cymbal-mobile` | **Alex Morgan** (`MOB-44910`, Unlimited Plus 3-line family plan) | `lookup_subscriber`, `check_network_outage`, `apply_bill_credit`, `provision_international_pass`, `troubleshoot_esim`, `upgrade_plan` (6 tools) | `cymbal-mobile-billing-dispute`, `cymbal-mobile-roaming-pass`, `cymbal-mobile-esim-activation` (3 workflows) |
| `cymbal-direct` | **Sam Rivera** (`DIR-77204`, Cymbal+ Member, Order `#ORD-90214`) | `lookup_order_status`, `check_carrier_tracking`, `issue_replacement_order`, `process_instant_refund`, `apply_loyalty_credit` (5 tools) | `cymbal-direct-damaged-item-replacement`, `cymbal-direct-late-delivery-refund`, `cymbal-direct-return-exchange` (3 workflows) |

Each brand folder under `demo-build/brands/<brand>/` contains:
- `brand.json` — brand metadata, default language, and voice configuration
- `tools.py` — self-contained deterministic Python functions with embedded seed records (`ast`-extractable with zero third-party imports)
- `virtual_agent.json` & `virtual_agent_instruction.txt` — Act 1 CXAS `Root_agent` configuration that greets the customer, verifies identity, handles Tier-1 lookups, and invokes `end_session` with `session_escalated=true` and `params: {account_id, customer_name, verified, urgency, intent, handoff_summary}` for Tier-2 specialist workflows
- `workflows/*.json` — 3 Private GA `companionAgentWorkflows` JSON definitions per brand covering `SYSTEM_ACTION`, `INFORMATION_COLLECTION`, `MANUAL_ACTION`, `INFORMATIONAL_MESSAGE` (`verbatim: true`), and `END_WORKFLOW`
- `persona.json` — Virtual Customer persona brief, opening line, facts to share, and `director_chips` (e.g., `"Push back on fee"`, `"Ask for expedited shipping"`, `"Confirm last 4 digits"`, `"Accept resolution"`)

---

## Invariants

1. **Strictly 1 message per `messages:batchCreate` request** — `warm_handoff_to_human_assist` never batches multiple messages into a single `batchCreate` RPC call on a Companion conversation.
2. **Cached `ParticipantsAsyncClient` across stream rotations** — `provider/dialogflow.py` and `media/provider_stream.py` reuse a cached `ParticipantsAsyncClient` keyed by `(endpoint, quota_project_id)` and close cached clients only on gateway shutdown.
3. **`BidiStreamingAnalyzeContent` rotation stays $\le 110\text{s}$** — `DEFAULT_ROTATION_SECONDS` is `95.0` and `DEFAULT_ROTATION_SECONDS + ROTATION_GRACE_SECONDS` is `110.0`, strictly under the 120s Gemini ASR stream limit.

---

## Verification

| Req | Design mapping | Check |
|---|---|---|
| `27-provider-clients-closed` | `middleware/gateway/src/companion_gateway/provider/dialogflow.py`, `middleware/gateway/src/companion_gateway/media/provider_stream.py` | `uv run --directory middleware/gateway pytest tests/test_provider_stream_rotation.py` |
| `75-native-automated-agent-warm-handoff` | `middleware/gateway/src/companion_gateway/provider/dialogflow.py` | `uv run --directory middleware/gateway pytest tests/test_warm_handoff.py` |
| `76-bidi-asr-95s-rotation-and-silence-primers` | `middleware/gateway/src/companion_gateway/media/provider_stream.py` | `uv run --directory middleware/gateway pytest tests/test_provider_stream_rotation.py` |
| `77-uim-voice-channel-and-suggested-message-bridge` | `middleware/client/src/uim/connector.ts` | `npm --prefix middleware/client test -- tests/uim-connector.test.ts` |
| `78-cymbal-bank-mobile-direct-vertical-seeds` | `demo-build/brands/{cymbal-bank,cymbal-mobile,cymbal-direct}/` | `uv run --directory middleware/gateway pytest tests/test_cymbal_seeds.py` |

Run before candidate review:

```bash
make check LANES="repo gateway kit frontend"
```

### Deviations

| Assumption or design point | What turned out true | What was done | Disposition |
|---|---|---|---|
