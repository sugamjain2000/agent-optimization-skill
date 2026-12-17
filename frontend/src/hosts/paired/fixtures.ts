// Neutral, presentation-only rehearsal content. No customer records or runtime
// bindings: a room fixture never chooses a package, profile, or provider
// behavior. The caller seat's private briefs (characters and scenarios) are
// package content now — see `GET /api/v1/demo`'s `callerBriefs`
// (companion-design-library invariant 4).
interface RoomFixture {
  label: string;
  callerTaken: boolean;
  agentTaken: boolean;
  agentReady: boolean;
  blocked: boolean;
  notice?: string;
}

export const roomFixtures = {
  open: { label: "Both seats open", callerTaken: false, agentTaken: false, agentReady: false, blocked: false },
  "agent-ready": { label: "Agent ready", callerTaken: false, agentTaken: true, agentReady: true, blocked: false },
  "caller-taken": { label: "Caller seat taken", callerTaken: true, agentTaken: false, agentReady: false, blocked: false },
  "agent-taken": { label: "Agent seat taken", callerTaken: false, agentTaken: true, agentReady: false, blocked: false },
  busy: { label: "Call in progress", callerTaken: true, agentTaken: true, agentReady: false, blocked: true, notice: "A call is in progress. This room can host one Caller and one Agent at a time." },
  unavailable: { label: "Room unavailable", callerTaken: false, agentTaken: false, agentReady: false, blocked: true, notice: "Room status is unavailable. Joining stays disabled until availability can be confirmed." },
  "tab-conflict": { label: "Another tab owns the session", callerTaken: false, agentTaken: false, agentReady: false, blocked: true, notice: "This session is active in another tab. Return to that tab to continue." },
} satisfies Record<string, RoomFixture>;

export type RoomFixtureKey = keyof typeof roomFixtures;

export function isRoomFixtureKey(value: string): value is RoomFixtureKey {
  return Object.hasOwn(roomFixtures, value);
}
