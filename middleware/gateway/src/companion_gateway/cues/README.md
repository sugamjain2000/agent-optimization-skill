# Live Keyword Cue Service (`cueService`) & Demo Cartridge YAML Authoring Guide

The **Live Keyword Cue Service** (`companion_gateway.cues`) provides 100% deterministic demo control during **live voice, phone, and dual-composer chat calls** without relying on click-through replay or unpredictable upstream LLM latency.

When `cueService = ON` (`assist_source = "cues"`):
1. **Real Phone Call Audio & Live Speech-to-Text (STT) Stay 100% Active**: The Dialogflow BiDi WebSocket (`BidiRunSession` / `StreamingAnalyzeContent`) and audio media streams remain fully connected. Every spoken word is transcribed and rendered live on screen.
2. **Upstream AI Suggestions Are Cleanly Muted**: Incoming Pub/Sub `suggestion` events and inline BiDi `suggestionResults` are acknowledged and suppressed at the gateway ingress fence (`ProviderEventApplication`). No rogue or delayed LLM cards ever hit the screen.
3. **Single-Word Triggers Push Deterministic Events Instantly**: As live transcript turns commit or reactive inquiries arrive, `LiveCueService` scans each utterance against the active **Cue Bundle / Demo Cartridge** (`bundles/*.yaml`). When a single-word trigger matches, the service commits the configured canonical events (`guidance.upsert`, `workflow.update`, `tool.execution`, `reactive.answer`) to the durable event log and broadcasts them simultaneously to:
   - **React Cockpit** (via SSE `companion_event_v1`)
   - **Google UI Modules (`<agent-assist-companion-agent>`)** (via Socket.IO `UimNotifier`)

---

## Where bundles live

Cue bundles are **self-describing Demo Cartridges** stored as build fixtures, like replay packs. The service is always wired and off by default; the footer watermark activates it at runtime and switches between the loaded bundles.

- `[cues] library` names a directory of `*.yaml` bundles inside the current
  build — `<build>/live-companion/<library>/` — loaded at startup the way
  `[replay] library` loads its packs. Files starting with `_` are skipped
  (the scaffold ships a `_bundle-template.yaml` starter in
  `demo-build/03-build/live-companion/cue-bundles/`).
- `[cues] default_bundle` picks the active bundle at boot; it must exist in
  the loaded set.
- Unset, the service falls back to the example bundles shipped inside this
  package (`cues/bundles/*.yaml`).

A configured library that is missing or loads no usable bundles fails
startup — a broken storyboard never silently falls back.

---

## Canonical 3-Axis Ontology & Cartridge Metadata

Every cartridge declares its primary and supported **Assist source** values using the repository's canonical 3-axis ontology ([docs/guides/demo-configurations.md](../../../../docs/guides/demo-configurations.md)):

- **`AssistSource`**: `replay` | `cues` | `live` | `synthetic`
- **`Seating`**: `single-player` | `paired` | `telephony`
- **`Modality`**: `chat` | `voice`

```yaml
bundle_id: claims-substantiation
display_name: Optum Financial — Claims & Substantiation
description: Deterministic single-word live call cues for receipt substantiation, documentation review, reactive policy inquiry, and follow-up case creation.
recommended_mode: cues
supported_modes:
  - replay
  - cues
  - live
  - synthetic
```

| `AssistSource` | Proactive Assistance Behavior | Reactive Inquiry (`Ask Companion`) Behavior |
| :--- | :--- | :--- |
| **`replay`** | Compiled tape frames (`frames.json`) | Authored replay Q&A on checkpoint timeline |
| **`cues`** | `cueService = ON`: Upstream proactive suggestions suppressed; single-word transcript triggers fire authored cards | **`cueService` first, live provider fallback**: matches `speaker: reactive` cues first; if no cue matches and live Dialogflow is connected, forwards to live `:analyzeContent` |
| **`live`** | `cueService = OFF`: 100% live Dialogflow / CES Companion (sanitized via `uim/sanitize.py`) | 100% live Dialogflow / CES `:analyzeContent` (`preserve_on_topic_pivot=True`) |
| **`synthetic`** | Hermetic offline provider (`make offline`) | Hermetic offline synthetic response (or `cueService` when toggled ON) |

---

## Authoring Good Cue Service YAML (`bundles/*.yaml`)

### 1. Why Single-Word Regex Boundaries Beat Multi-Word Phrases in Live STT
Never use multi-word phrases for live voice triggers. Real-time speech-to-text engines frequently alter connecting words, contractions, or punctuation mid-utterance:
- Spoken: *"My card was declined at Walgreens"*
- Possible STT outputs: `"card declined walgreens"`, `"my card got declined at Walgreens"`, `"card was declined at Walgreen's"`

To guarantee 100% trigger reliability, **every cue rule uses a single unique anchor word (`word`) matched against a case-insensitive whole-word boundary regex (`\b<word>\b`)**:
- `word: walgreens` matches `"at Walgreens"`, `"Walgreens pharmacy"`, or `"WALGREENS"`, but will never match partial substrings inside unrelated words.

### 2. Three Speaker Channels (`caller`, `agent`, `reactive`) & Teleprompter Prompts (`prompt`)
Each rule specifies:
- `match.speaker`: `"caller"` | `"agent"` | `"reactive"` | `"any"`
- `match.word`: the single-word regex trigger
- `match.prompt`: the full scripted teleprompter utterance containing `word`

In single-player mode (`seating = "single-player"`, `composers = "both"`), the next unfired rule's `prompt` surfaces as the clickable **Teleprompter Chip** for that channel (`caller` composer, `agent` composer, or `reactive` Companion ask bar). Clicking the chip (or speaking `word` into the mic) fires the rule and advances the teleprompter cursor to the next unfired rule.

### 3. Choosing High-Selectivity Anchor Words
Because single-word matching is sensitive, **pick domain-specific nouns or distinct adjectives** that will not be spoken accidentally during casual greetings or small talk:

| Avoid (Too Common / High False-Positive Risk) | Recommended (High-Selectivity Anchor Words) | Why It Works |
| :--- | :--- | :--- |
| `card`, `help`, `problem`, `issue` | **`walgreens`** (or **`declined`**) | Specific merchant or event that opens the decline scenario. |
| `rule`, `question`, `check` | **`prescription`** (or **`copay`**) | Naturally spoken when discussing why the pharmacy charge occurred. |
| `new`, `send`, `order` | **`expedited`** (or **`replacement`**) | Spoken when offering or requesting the replacement card shipping tier. |
| `done`, `thanks`, `okay` | **`tracking`** (or **`resolved`**) | Spoken at wrap-up when confirming shipment tracking or resolution. |

### 4. Sequential Storyboard Arming (`after_rule_id`)
Use **`after_rule_id`** to enforce strict storyboard progression across proactive and reactive turns:
```yaml
rules:
  - id: cue_claim_receipt
    label: "1. Claim Documentation & Substantiation Review"
    match:
      word: receipt
      speaker: caller
      prompt: "Hi, I uploaded a credit card receipt for my $245 dental claim last week and it is still on hold."
      fire_once: true
    emit:
      - kind: guidance.upsert
        payload: { ... }

  - id: cue_claim_policy_ask
    label: "2. Reactive Policy Inquiry (IRS Substantiation Window)"
    match:
      word: deadline
      speaker: reactive
      prompt: "What is the member deadline to submit an itemized dental statement before the card is suspended?"
      after_rule_id: cue_claim_receipt
      fire_once: true
    emit:
      - kind: reactive.answer
        payload:
          answer: "Members have 45 calendar days from the initial substantiation notice to upload an itemized provider statement before temporary card suspension takes effect."
          sources:
            - title: "SOP-210 Section 4: Substantiation Grace Period & Card Holds"
              uri: "https://kb.optum.example/sop-210#grace-period"
```

---

## WebSocket, Pub/Sub, and Call Lifecycle Behavior

### Mid-Call Toggle (`cueService = ON` vs `OFF`)
- **Zero WebSocket Reconnection**: Toggling `cueService = ON` or `OFF` in the bottom-left footer watermark updates `LiveCueService` state in memory immediately. The Dialogflow BiDi WebSocket and audio streams are **never disconnected or restarted**, ensuring zero dropped audio frames.
- **Pub/Sub Queue Hygiene**: When `cueService = ON`, incoming Pub/Sub `suggestion` deliveries are immediately acknowledged (`200 OK` / `ACK`) and dropped before reaching the event log. Because they are acknowledged, Google Cloud Pub/Sub does **not** accumulate a retry backlog—switching back to `cueService = OFF` resumes live AI suggestions cleanly from the next utterance forward.

### Call Start / End & Bundle Switching
- **Automatic Per-Call Isolation**: Fired rules (`fired_rule_ids`) are tracked per `application_conversation_id`. Starting a new phone call automatically starts with a clean slate (`fired_rule_ids = []`).
- **Bundle Switch / Reset**: Selecting a different bundle in the bottom-left quick-pick menu (`[optum-voice-pilot]`) or clicking `[reset]` clears `fired_rule_ids` for the active call so all rules can be triggered again immediately.
- **Silent Manual Fallback (`[fire]`)**: Clicking any rule row in the bottom-left quick-pick menu calls `POST /api/v1/cues/trigger/{rule_id}`, firing that cue's events immediately even if the keyword was never spoken.
