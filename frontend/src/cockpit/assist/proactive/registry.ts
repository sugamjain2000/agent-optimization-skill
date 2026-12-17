// The payload-type → component contract for assist surfaces, keyed by the
// kit's payload union. Every assist-surface payload type MUST have a
// registered component; when the kit union grows, the new type breaks
// this build until it is either registered here or added to the
// explicit renders-elsewhere list below (cockpit UI spec, acceptance 5).
// This file is a compile-time guard — nothing imports it at runtime.
import type { CompanionPayload, HostExtensionPayload } from "@gecx/companion-kit/replay";
import type { ComponentType } from "react";

import { GateCard } from "./GateCard";
import { GuidanceCard } from "./GuidanceCard";
import { SentimentIndicator } from "./SentimentIndicator";
import { SmartReplies } from "./SmartReplies";
import { StatusNotice } from "./StatusNotice";
import { SummaryCard } from "./SummaryCard";
import { WorkflowCard } from "./WorkflowCard";

type CorePayloadType = Exclude<CompanionPayload, HostExtensionPayload>["type"];

/** Payload types that deliberately render outside the proactive feed:
 * human_message / conversation_state / participant_media are chrome
 * (panel-owned), companion_message + operator_inquiry render through
 * the reactive thread, operation_update is state (kit operations map /
 * running indicator), translation renders through the transcript's
 * MessageTail, tool_execution through the derived Tool history view,
 * and blackboard_update is state-only. */
type RendersElsewhereType =
  | "conversation_state"
  | "participant_media"
  | "human_message"
  | "companion_message"
  | "operator_inquiry"
  | "operation_update"
  | "translation"
  | "tool_execution"
  | "blackboard_update";

export type AssistSurfaceType = Exclude<CorePayloadType, RendersElsewhereType>;

export const SURFACE_COMPONENTS = {
  proactive_guidance: GuidanceCard,
  smart_reply: SmartReplies,
  sentiment: SentimentIndicator,
  summary: SummaryCard,
  companion_status: StatusNotice,
  workflow_state: WorkflowCard,
  gate_pending: GateCard,
} satisfies Record<AssistSurfaceType, ComponentType<never>>;
