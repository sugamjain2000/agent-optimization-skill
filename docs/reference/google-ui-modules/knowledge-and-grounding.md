# Knowledge & Grounding

How Agent Assist UI Modules carry citations, knowledge-article sources, and Gemini/Google-Search grounding metadata from the `analyze-content-response-received` bus event down to the rendered `companion-agent-grounding` component. Covers the full `knowledgeSources` / `suggestedQueriesAndAnswers` / `groundingMetadata` shapes, how a citation superscript is anchored to a span of answer text, the `chat-mode` vs `proactive-mode` split, and the trust/sanitization path for the Google-provided search-entry-point HTML.

Reverse-engineered from two minified Angular bundles:
- **connector** = `v1common.js` (392KB) — owns the DOM event bus, REST calls, and the `search-knowledge-*` events.
- **element** = `v1companion.js` (1.26MB) — owns the generated proto-ish decode classes for `knowledgeSources` / `suggestedQueriesAndAnswers` / `groundingMetadata`, and the `companion-agent-grounding` / `companion-agent-search-entry-point` render components.

## Events

| Event | Direction | When it fires |
|---|---|---|
| `analyze-content-requested` | host → connector | Host asks the connector to analyze a message/turn (drives the whole suggestion pipeline this domain sits under). |
| `analyze-content-response-received` | connector → host | Dialogflow's `analyzeContent`/`participants.analyzeContent`-style REST call resolves; fired once per correlated request, carries `humanAgentSuggestionResults[]` (and therefore `groundingMetadata`, `knowledgeSources`, `suggestedQueriesAndAnswers`) when present. |
| `search-knowledge-requested` | host → connector | Host asks the connector to run a Dialogflow ES `suggestions.searchKnowledge` call (a separate, older FAQ/document-search flow — not wired to citation/grounding rendering). |
| `search-knowledge-response-received` | connector → host | The `searchKnowledge` REST call resolves. |

### `analyze-content-response-received` detail (READ FROM BUNDLE — fuller than the previously-verified minimal shape)

```ts
interface AnalyzeContentResponseReceivedDetail {
  conversationName: string;
  payload: {
    nonce: string;                 // correlates to the analyze-content-requested that triggered it
    type: unknown;                 // request-type discriminator, not decoded by this domain
    response: AnalyzeContentResponse; // see Shapes — this is where humanAgentSuggestionResults[] lives
    participant: { name: string; [k: string]: unknown };
    request: unknown;              // echo of the original request body
  };
}
```
Uncorrelated responses (nonce doesn't match a pending request) are dropped silently (established, not re-derived here).

`AnalyzeContentResponse.humanAgentSuggestionResults[]` is where this domain's data lives — see `SM`/`NN`/`CN` in Shapes.

### `search-knowledge-requested` detail

Breadcrumb: connector effect subscribes via `ef("search-knowledge-requested", ...).subscribe(a.pa)`; `a.pa` resolves `conversationProfile`/`parent` and calls the generated REST client's `.pa()` (`dialogflow.projects.locations.conversations.suggestions.searchKnowledge` or the stateless `...locations.suggestions.searchKnowledge` variant), then re-emits the response.

```ts
interface SearchKnowledgeRequestedDetail {
  request: {
    // fields the connector itself reads/mutates before the REST call (READ FROM BUNDLE):
    conversationProfile?: string;  // resource name; connector fills this in from `conversation` or from
                                    // config.conversationProfileName if omitted
    conversation?: string;         // resource name; if present, uses the stateful conversations.suggestions API
    parent?: string;               // resource name; auto-set from config when `conversation` is absent (stateless path)
    // remaining fields are passed through untyped to the REST body — this bundle does not decode/whitelist
    // them the way it does for knowledgeSources/suggestedQueriesAndAnswers. INFERRED from Dialogflow ES's
    // public SearchKnowledgeRequest: query (TextInput), sessionId, endUserMetadata, exactSearch, queryTimeRange.
    [k: string]: unknown;
  };
  nonce: string;
}
```

### `search-knowledge-response-received` detail

```ts
interface SearchKnowledgeResponseReceivedDetail {
  request: SearchKnowledgeRequestedDetail["request"]; // the same object, echoed back
  response: unknown; // opaque — no local decode class found for this response anywhere in either bundle.
                      // INFERRED (Dialogflow ES public docs) to be a SearchKnowledgeResponse:
                      // { answers: SearchKnowledgeAnswer[], rewrittenQuery?: string }, itself not proven here.
  nonce: string;
}
```
This flow does **not** carry `groundingMetadata` in any form found in the bundle — no occurrence of `rewrittenQuery`, `answerSources`, `SearchKnowledgeAnswer`, or any grounding field name near this code path. Treat it as a separate, legacy knowledge-search mechanism from the Gemini-grounded `companionSuggestion` path this domain otherwise documents.

## Shapes

All classes below follow the decoder pattern: `keys` = full field list; a field name inside `L` = repeated `message<Class>`; inside `A` = singular `message<Class>`; a field in `keys` but neither `L` nor `A` = scalar (or scalar array, for a field that is known to be a JSON array, e.g. `groundingChunkIndices`, `webSearchQueries`).

### Suggestion envelope (context — not this domain's centerpiece, but the path down to it)

| Class (breadcrumb) | Field | Type | Drives |
|---|---|---|---|
| `SM` (humanAgentSuggestionResults element) | `generateCompanionSuggestionsResponse` | message\<`NN`\> | the Gemini/Companion suggestion path this domain covers |
| | `error`, `generateSuggestionsResponse`, `suggestArticlesResponse`, `suggestConversationGuidancesResponse`, `suggestDialogflowAssistsResponse`, `suggestEntityExtractionResponse`, `suggestFaqAnswersResponse`, `suggestKnowledgeAssistResponse`, `suggestSmartRepliesResponse` | message\<various\> | sibling suggestion types, out of this domain's scope |
| `NN` (generateCompanionSuggestionsResponse) | `companionSuggestion` | message\<`CN`\> | the actual guidance/reactive-response payload |
| | `answerRecord` | scalar (string) | must be non-empty for the suggestion to be eligible for rendering (established) |
| | `latestMessage` | scalar (string) | — |
| | `suggestionIndex` | scalar (number) | — |
| `CN` (companionSuggestion) | `guidances` | repeated\<`yN`\> | one or more proactive/chat guidance cards |
| | `reactiveResponse` | message\<`BN`\> | the free-form chat-mode answer (also grounding-capable) |

### `yN` (guidance) — the object that actually carries knowledge + grounding

| Field | Type | Drives |
|---|---|---|
| `groundingMetadata` | message\<`zN`\> | citations/sources rendered by `companion-agent-grounding` for this guidance |
| `knowledgeSources` | repeated\<`lN`\> | "Article"-style source cards |
| `suggestedQueriesAndAnswers` | repeated\<`mN`\> | Q&A-style suggestion cards |
| `instructionSource` | message\<`AN`\> | out of domain (guidance display metadata: displayName, displayDetails, condition, actions, metadata, triggerEvent) |
| `suggestedAction` | scalar (string) | out of domain |
| `suggestedReply` | scalar (string) | out of domain |
| `suggestedWorkflows` | repeated\<`nN`\> {`workflow`, `displayName`, `description`} | out of domain (workflow suggestion cards, not knowledge/grounding) |
| `toolCalls` | repeated\<`wN`\> | out of domain |
| `workflowState` | message\<`xN`\> | out of domain |

### `BN` (reactiveResponse)

| Field | Type | Drives |
|---|---|---|
| `response` | scalar (string) | the chat-mode answer text — this is the `text()` input fed to `companion-agent-grounding` for segmenting/citing |
| `groundingMetadata` | message\<`zN`\> | same shape and same renderer as on `yN` |
| `toolCalls` | repeated\<`wN`\> | out of domain |

### `lN` (knowledgeSources element) — READ FROM BUNDLE: exactly 3 fields, no more

| Field | Type | Drives |
|---|---|---|
| `knowledgeArticleUrl` | scalar (string) | href for the "Article" citation/source-card |
| `knowledgeArticleTitle` | scalar (string) | title text; falls back to a generic "Article" label if empty (see `AR` constant in `companion-agent-grounding`) |
| `knowledgeSnippet` | scalar (string) | excerpt text |

### `mN` (suggestedQueriesAndAnswers element) — READ FROM BUNDLE: exactly 2 fields, no more

| Field | Type | Drives |
|---|---|---|
| `query` | scalar (string) | the suggested question text |
| `answer` | scalar (string) | the answer text for that question |

See **Confidence** — the established live-verified field list for this element (`workflow`, `displayName`, `description`, `id`, `title`, `subtitle`) does not match a single decode class in the bundle; those field names belong to two *different, sibling* classes (`nN` for `suggestedWorkflows`, `oN` for a workflow-step's `details`) and would be silently dropped if attached to a `suggestedQueriesAndAnswers` item, because the deserializer (`tK`/`CK` in the bundle) copies only the fields named in a class's own `keys` list — anything else in the raw JSON for that field is discarded, never passed through as an extra property.

### `zN` (groundingMetadata) — same shape wherever it appears (`guidance.groundingMetadata`, `reactiveResponse.groundingMetadata`)

| Field | Type | Drives |
|---|---|---|
| `groundingChunks` | repeated\<`YN`\> | the "Sources" list (every chunk gets a source-card row, numbered `index+1`) |
| `groundingSupports` | repeated\<`ZN`\> | the citation superscripts inline in the answer text |
| `searchEntryPoint` | message\<`$N`\> | the Google-provided "search suggestions" HTML widget |
| `webSearchQueries` | scalar array (string[]) | not rendered by `companion-agent-grounding` in this bundle (no read site found) |

### `YN` (groundingChunks element) — a union: exactly one of `web` / `retrievedContext` populated per chunk

| Field | Type | Drives |
|---|---|---|
| `web` | message\<`XN`\> | web-search-backed chunk |
| `retrievedContext` | message\<`WN`\> | knowledge-store/document-backed chunk |

`XN` (web): `domain` (scalar), `title` (scalar), `uri` (scalar) — source-card icon is `s%google`, label default is `"Web Search Result"`.
`WN` (retrievedContext): `text` (scalar), `title` (scalar), `uri` (scalar) — source-card icon is `s%article%default`, label default is `"Article"`.

Rendering precedence for a citation link's `href`: `chunk.web?.uri || chunk.retrievedContext?.uri`.

### `ZN` (groundingSupports element)

| Field | Type | Drives |
|---|---|---|
| `segment` | message\<`aO`\> | which span of the answer text this support anchors to |
| `groundingChunkIndices` | scalar array (number[]) | **0-based indices into `groundingMetadata.groundingChunks`** — these are the chunks that back this text span |

### `aO` (segment)

| Field | Type | Drives |
|---|---|---|
| `startIndex` | scalar (number) | only used to *sort* supports before walking the text (not used to slice) |
| `endIndex` | scalar (number) | the character offset in the answer text where this support's citation marker(s) get inserted |
| `text` | scalar (string) | the cited substring, present for display/redundancy — the actual slicing at render time uses `text().substring(cursor, endIndex)`, not this field |

### `$N` (searchEntryPoint)

| Field | Type | Drives |
|---|---|---|
| `renderedContent` | scalar (string) | a complete, Google-generated HTML fragment (the "Grounding with Google Search" suggestion-chips widget) |

**Confirmed: single field, no other keys.** This *is* the Google-provided HTML snippet the task asked me to confirm.

### How a citation is anchored to a span of text (breadcrumb: `lU(text, groundingMetadata)` in `v1companion.js`)

```
function lU(a, b) {                      // a = answer text, b = groundingMetadata
  if (no groundingSupports) return [{text: a, vq:false}];   // vq = "this is a citation marker" flag
  sort groundingSupports by segment.startIndex ascending (default 0);
  cursor = 0; out = [];
  for each support in sorted order:
    end = support.segment?.endIndex ?? 0;
    if (end > cursor) out.push({ text: a.substring(cursor, end), vq: false });   // plain text run
    if (support.groundingChunkIndices?.length)
      out.push({ vq: true, citationIndices: support.groundingChunkIndices.map(i => i + 1) }); // 1-based!
    cursor = end;
  if (cursor < a.length) out.push({ text: a.substring(cursor), vq: false });     // trailing text
  return out;
}
```
Each citation marker becomes a `<sup class="citation-links">` containing one `<a class="citation-link" target="_blank">` per index in `citationIndices`; the anchor's visible text is the (1-based) number itself, and its `href` is `groundingChunks[index-1].web?.uri || groundingChunks[index-1].retrievedContext?.uri`. The same 1-based numbering scheme is reused for the "Sources" list rows below the text, so citation number *N* and source-card row *N* always refer to the same chunk.

**This is the entire anchoring mechanism.** Overlapping or duplicate `segment` ranges are not deduplicated — they'd simply run through the same walk in sorted order.

## `companion-agent-grounding`: `chat-mode` vs `proactive-mode`

Both modes are driven by the **same** `groundingMetadata`/`text` inputs and the same `lU()` segmenting logic — the difference is purely presentational, and **`mode` is not part of the payload** (see What you can push):

- `mode` input default is `"chat"` (`this.mode = kt.apply(null, ["chat"], ...)`), used unconditionally by the chat-transcript message-bubble template — no explicit `mode` attribute is set there.
- `mode="proactive"` is a hardcoded literal attribute only in the "next-best-action" / proactive-suggestion-panel template.
- CSS: `.grounding-text-wrapper.proactive-mode` is a flex row, space-between, padded, with a `mat-sys-surface-container` background (renders as a card/chip). `.grounding-text-wrapper.chat-mode` has no chrome — it's plain inline body text matching the surrounding chat bubble.
- `proactive-mode` additionally renders an `<ng-content select="[action-buttons]">` projection slot after the grounded text (host-supplied accept/dismiss-style buttons); `chat-mode` does not project this slot.
- Everything else — the "Sources" collapsible header/list, the `companion-agent-search-entry-point` iframe — renders identically in both modes, gated only by `groundingChunks.length > 0 || searchEntryPoint?.renderedContent` truthy.

## What the search entry point renders, and whether it's sanitized

Confirmed: `searchEntryPoint.renderedContent` is a raw HTML string that is rendered **unsanitized**, wrapped in a sandboxed `<iframe [srcdoc]>`:

- `companion-agent-search-entry-point`'s template is `<iframe sandbox="allow-popups allow-popups-to-escape-sandbox allow-same-origin" class="search-entry-point" [srcdoc]="...">`.
- The `srcdoc` value is built by concatenating (a) a hardcoded `<style>` block that forces the widget's background to `var(--mat-sys-surface)`, strips border-radius on `.carousel/.container/.headline/.gradient-container`, and hides `.gradient`, with (b) the `renderedContent` string itself — both wrapped via `Ru(...)`, an internal `SafeHtml`/TrustedTypes `createHTML` wrapper (Closure's "unchecked conversion" pattern), **not** Angular's default `DomSanitizer`.
- The wrapping call sites carry literal justification strings required by Google's internal unchecked-conversion lint (`LK(...)`, throws if the string is empty): *"Static CSS style applied to iframe content with no user input."* and *"Renders HTML provided by the trusted GwGS \[Grounding with Google Search\] API. This API is trusted because it only generates HTML from internal, safe sources."*
- `bypassSecurityTrustHtml` does not appear anywhere in the bundle — this is not Angular's sanitizer bypass API, it's a lower-level Closure trusted-types wrapper, but it has the same practical effect: **no runtime HTML sanitization is applied to `renderedContent`.** Trust is based entirely on the assumption that this string only ever comes from Google's own backend; nothing in the client checks that.
- Interesting naming quirk: the parent (`companion-agent-grounding`) pre-extracts the string via an `*ngLet`-style computed (`groundingMetadata()?.searchEntryPoint?.renderedContent`) and passes **that string** — not a `groundingMetadata` message — into the child's input that happens to also be named `groundingMetadata`. Inside `companion-agent-search-entry-point`, `this.groundingMetadata()` is the HTML string itself.
- `theme` (light/dark) is separately applied by writing `colorScheme` onto the iframe's own `<style>`/`contentWindow.document.documentElement` and copying the host's computed `--mat-sys-surface` custom property into the iframe — i.e. theming is pushed in imperatively after load, not part of the HTML string.

## What you can push

**A host controls only the data**, never the presentation context:

- `mode` (chat vs proactive), `theme`, and `isLatestMessage` are all determined by which internal container mounts `companion-agent-grounding` and by the console's own theme — none of these come from `analyze-content-response-received`'s payload. You cannot make a guidance render in "proactive" card style by anything in the event detail.
- Everything under `guidance.knowledgeSources`, `guidance.suggestedQueriesAndAnswers`, `guidance.groundingMetadata` (or `reactiveResponse.groundingMetadata`) is host-controllable by shaping the `analyze-content-response-received` detail's `payload.response`, since decoding just walks the declared `keys` — there's no server-side signature/validation visible in this client bundle.
- **Fields beyond the declared `keys` list are silently dropped**, not passed through — do not rely on extra properties on `knowledgeSources` or `suggestedQueriesAndAnswers` items surviving to the DOM (see Shapes note on `mN`/`lN`).
- `searchEntryPoint.renderedContent` renders **unsanitized** — a host pushing raw HTML there gets it rendered as-is inside a sandboxed iframe (sandbox flags allow same-origin and popups, but block top-level navigation/script-outside-sandbox in the usual iframe-sandbox sense). This is real attack surface if a host or an untrusted upstream can populate this field.

### Minimal shape needed for a citation to render

Only three things are load-bearing (per `lU()` and the `YN`/`ZN`/`aO` walk):

```js
{
  groundingMetadata: {
    groundingChunks: [ { web: { uri: "https://…" } } ],       // or { retrievedContext: { uri: "…" } }
    groundingSupports: [
      { segment: { endIndex: 42 }, groundingChunkIndices: [0] }
    ]
  }
}
```
`text` (the guidance's `suggestedReply`/`reactiveResponse.response`, passed as the component's `text` input) must be at least `endIndex` characters long for the slice to make sense. `startIndex` and `segment.text` are cosmetic/sort-only — omitting them does not break rendering. Everything else in `zN`/`YN`/`ZN` (`searchEntryPoint`, `webSearchQueries`, chunk `title`/`domain`/`text`) is optional polish, not required for a citation marker + working link to appear.

## Fully populated example

Plausible healthcare-payer content (plan documents, formulary, deductible policy). This is the full `analyze-content-response-received` detail a host would receive (or could synthesize) with every field in this domain populated — copy-pasteable.

```js
const detail = {
  conversationName: "projects/acme-health-plan/locations/us/conversations/c-90210",
  payload: {
    nonce: "nonce-7f3a1c",
    type: "SUGGEST_ARTICLES", // request-type echo, not decoded by this domain
    request: { /* the original analyze-content-requested body, echoed back */ },
    participant: { name: "projects/acme-health-plan/locations/us/conversations/c-90210/participants/p-1" },
    response: {
      humanAgentSuggestionResults: [
        {
          generateCompanionSuggestionsResponse: {
            answerRecord:
              "projects/acme-health-plan/locations/us/answerRecords/ar-556677", // must be non-empty
            latestMessage:
              "projects/acme-health-plan/locations/us/conversations/c-90210/messages/m-42",
            suggestionIndex: 0,
            companionSuggestion: {
              guidances: [
                {
                  // scalars (out of domain, included for shape completeness)
                  suggestedAction: null,
                  suggestedReply:
                    "Your plan's annual in-network deductible is $1,500 for an individual " +
                    "and $3,000 for a family. Preventive care is covered at 100% and does " +
                    "not count toward the deductible. Tier 2 formulary drugs have a $40 " +
                    "copay once the deductible is met.",

                  // repeated<lN> — knowledge-article sources
                  knowledgeSources: [
                    {
                      knowledgeArticleUrl:
                        "https://kb.acmehealthplan.com/articles/deductible-policy-2026",
                      knowledgeArticleTitle: "2026 Annual Deductible Policy",
                      knowledgeSnippet:
                        "In-network deductible: $1,500 individual / $3,000 family. " +
                        "Preventive services are exempt from the deductible per ACA " +
                        "preventive care mandates."
                    },
                    {
                      knowledgeArticleUrl:
                        "https://kb.acmehealthplan.com/articles/formulary-tier-guide",
                      knowledgeArticleTitle: "Prescription Drug Formulary — Tier Guide",
                      knowledgeSnippet:
                        "Tier 2 (preferred brand) drugs: $40 copay after deductible is met. " +
                        "Tier 1 (generic): $10 copay, not subject to deductible."
                    }
                  ],

                  // repeated<mN> — suggested Q&A
                  suggestedQueriesAndAnswers: [
                    {
                      query: "What is my annual deductible?",
                      answer: "$1,500 individual / $3,000 family, in-network."
                    },
                    {
                      query: "Does preventive care count toward my deductible?",
                      answer: "No — preventive care is covered at 100% and is exempt from the deductible."
                    }
                  ],

                  // message<zN> — full grounding metadata
                  groundingMetadata: {
                    webSearchQueries: [
                      "Acme Health Plan 2026 annual deductible",
                      "Acme Health Plan tier 2 formulary copay"
                    ],
                    searchEntryPoint: {
                      renderedContent:
                        "<div class=\"container\"><div class=\"headline\">Search suggestions</div>" +
                        "<div class=\"carousel\">" +
                        "<a class=\"chip\" href=\"https://www.google.com/search?q=Acme+Health+Plan+deductible+2026\">" +
                        "Acme Health Plan deductible 2026</a>" +
                        "<a class=\"chip\" href=\"https://www.google.com/search?q=Acme+Health+Plan+formulary+tier+2\">" +
                        "Acme Health Plan formulary tier 2</a>" +
                        "</div><div class=\"gradient-container\"><div class=\"gradient\"></div></div></div>"
                    },
                    groundingChunks: [
                      {
                        // index 0 — retrievedContext (internal knowledge-store document)
                        retrievedContext: {
                          uri: "https://kb.acmehealthplan.com/articles/deductible-policy-2026",
                          title: "2026 Annual Deductible Policy",
                          text:
                            "In-network deductible: $1,500 individual / $3,000 family. " +
                            "Preventive services are exempt from the deductible."
                        }
                      },
                      {
                        // index 1 — web (public search result)
                        web: {
                          uri: "https://www.healthcare.gov/glossary/deductible/",
                          title: "Deductible - Glossary | HealthCare.gov",
                          domain: "healthcare.gov"
                        }
                      },
                      {
                        // index 2 — retrievedContext (formulary document)
                        retrievedContext: {
                          uri: "https://kb.acmehealthplan.com/articles/formulary-tier-guide",
                          title: "Prescription Drug Formulary — Tier Guide",
                          text: "Tier 2 (preferred brand) drugs: $40 copay after deductible is met."
                        }
                      }
                    ],
                    groundingSupports: [
                      {
                        // anchors to "...for a family." (endIndex = 100 in suggestedReply above)
                        segment: {
                          startIndex: 0,
                          endIndex: 100,
                          text:
                            "Your plan's annual in-network deductible is $1,500 for an " +
                            "individual and $3,000 for a family."
                        },
                        groundingChunkIndices: [0, 1] // -> citation superscripts "1" "2"
                      },
                      {
                        // anchors to "...deductible." (preventive-care sentence)
                        segment: {
                          startIndex: 101,
                          endIndex: 176,
                          text:
                            "Preventive care is covered at 100% and does not count toward " +
                            "the deductible."
                        },
                        groundingChunkIndices: [1] // -> citation superscript "2"
                      },
                      {
                        // anchors to the final formulary-copay sentence
                        segment: {
                          startIndex: 177,
                          endIndex: 259,
                          text:
                            "Tier 2 formulary drugs have a $40 copay once the deductible is met."
                        },
                        groundingChunkIndices: [2] // -> citation superscript "3"
                      }
                    ]
                  }
                }
              ],

              // message<BN> — the chat-mode reactive answer, independently grounded
              reactiveResponse: {
                response:
                  "Based on your plan documents, the annual deductible is $1,500 for an " +
                  "individual and $3,000 for a family, and preventive care doesn't count " +
                  "toward it.",
                toolCalls: [],
                groundingMetadata: {
                  webSearchQueries: [],
                  searchEntryPoint: null,
                  groundingChunks: [
                    {
                      retrievedContext: {
                        uri: "https://kb.acmehealthplan.com/articles/deductible-policy-2026",
                        title: "2026 Annual Deductible Policy",
                        text: "In-network deductible: $1,500 individual / $3,000 family."
                      }
                    }
                  ],
                  groundingSupports: [
                    {
                      segment: { startIndex: 0, endIndex: 128, text: "Based on your plan documents, the annual deductible is $1,500 for an individual and $3,000 for a family, and preventive care doesn't count toward it." },
                      groundingChunkIndices: [0]
                    }
                  ]
                }
              }
            }
          }
        }
      ]
    }
  }
};

window._uiModuleEventTarget.dispatchEvent(
  new CustomEvent("analyze-content-response-received", { detail })
);
```

## Confidence

### VERIFIED (given as ground truth, not re-derived)
- Bus is `window._uiModuleEventTarget`.
- `analyze-content-response-received` is nonce-correlated to a pending `analyze-content-requested`; uncorrelated responses are dropped silently.
- Suggestion path down to `companionSuggestion.guidances[]` and `reactiveResponse`, gated on non-empty `answerRecord`.
- `companion-agent-grounding` mounts live and renders `grounding-text`/`grounding-text-wrapper`, with distinct `proactive-mode`/`chat-mode` renderings.
- `companion-agent-search-entry-point` exists.
- `search-knowledge-requested`/`search-knowledge-response-received` exist as connector events.
- Grounding with Google Search is not covered by CMEK/DRZ/VPC-SC/AXT (Google docs, not re-verified against the bundle — no compliance/region-gating code found in either bundle for this field, consistent with but not proof of that doc statement).

### READ FROM BUNDLE (this session, both files)
- Full `zN`/`YN`/`XN`/`WN`/`ZN`/`aO`/`$N` class shapes (groundingMetadata and every nested class), including that `groundingChunks` is a `web`/`retrievedContext` union and `searchEntryPoint` is exactly `{renderedContent: string}`.
- The `lU()` citation-segmenting algorithm: `groundingSupports` sorted by `segment.startIndex`, sliced by `segment.endIndex`, citation numbers are `groundingChunkIndices.map(i => i+1)`.
- `mode` defaults to `"chat"` in the component itself; `"proactive"` is a hardcoded template literal in exactly one place (the next-best-action panel) — not part of any event payload.
- `renderedContent` is rendered via a Closure trusted-types `createHTML` wrapper into a sandboxed `<iframe srcdoc>`, not Angular's `DomSanitizer`; `bypassSecurityTrustHtml` does not appear in the bundle.
- `lN` (knowledgeSources) has exactly 3 fields (`knowledgeArticleUrl`, `knowledgeArticleTitle`, `knowledgeSnippet`) and `mN` (suggestedQueriesAndAnswers) has exactly 2 (`query`, `answer`) — single, unambiguous definitions in the whole bundle, confirmed via the deserializer (`tK`/`CK`) which copies only a class's declared `keys` and discards anything else.
- `search-knowledge-requested`/`-response-received` carry an opaque `request`/`response` — no decode class, no field names (`rewrittenQuery`, `answerSources`, `SearchKnowledgeAnswer`, etc.) appear anywhere in either bundle.

### INFERRED (not found in bundle; from public docs or reasonable deduction, flagged as such above)
- The full field list of a Dialogflow ES `SearchKnowledgeRequest`/`SearchKnowledgeResponse` beyond `conversationProfile`/`conversation`/`parent` — the bundle passes these through untyped.
- `webSearchQueries` has no read site in the companion element — likely rendered elsewhere (e.g. a different panel) or reserved for future use; not proven either way.

### UNRESOLVED / discrepancy worth flagging explicitly
The task's established facts list `knowledgeSources` as also having `query`/`answer`, and `suggestedQueriesAndAnswers` as also having `workflow`/`displayName`/`description`/`id`/`title`/`subtitle`. I could not find a single class in either bundle with that combined field list. What I did find: `nN` (`suggestedWorkflows` element: `workflow`, `displayName`, `description`) and `oN` (a workflow-*step*'s `details`: `id`, `title`, `subtitle`) are real, separate classes elsewhere in the guidance object graph — their field names line up suspiciously well with the extra fields attributed to `suggestedQueriesAndAnswers`. My best explanation: the live verification likely inspected the raw wire/network payload (or a different guidance's sibling fields) rather than what the companion element's own decoder exposes for that specific field; per the deserializer's mechanics, any such extra fields on an actual `suggestedQueriesAndAnswers`/`knowledgeSources` item would be silently dropped by this bundle's decode, not exposed. I did not invent a resolution — flagging it here for the parent to confirm against the live capture.
