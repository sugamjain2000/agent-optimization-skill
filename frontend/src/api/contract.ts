// Friendly names over the generated OpenAPI schema — ROUTE types only.
// Event payload types come from @gecx/companion-kit (the canonical
// companion_event_v1 contract); the backend schema is the source of the
// request/response shapes around them. Regenerate with
// `npm run api:generate` — never edit schema.d.ts.
import type { components } from "./schema";

export type EventReplayResponse = components["schemas"]["EventReplayResponse"];
export type CurrentConversationResponse = components["schemas"]["CurrentConversationResponse"];
export type StartConversationRequest = components["schemas"]["StartConversationRequest"];
export type HumanTurnRequest = components["schemas"]["HumanTurnRequest"];
export type ReactiveQueryRequest = components["schemas"]["ReactiveQueryRequest"];
export type SummaryRequest = components["schemas"]["SummaryRequest"];
export type DemoDescriptorResponse = components["schemas"]["DemoDescriptorResponse"];
export type DemoCallerCharacterResponse = components["schemas"]["DemoCallerCharacterResponse"];
export type DemoCallerScenarioResponse = components["schemas"]["DemoCallerScenarioResponse"];
