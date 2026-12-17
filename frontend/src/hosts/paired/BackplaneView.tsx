import {
  Activity,
  ArrowLeft,
  ArrowUpRight,
  CheckCircle2,
  ClipboardCheck,
   Layers,
  RefreshCw,
  Save,
  ShieldCheck,
  Sliders,
  Sparkles,
  Users,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { Button, buttonVariants } from "@/baseline/components/ui/button";
import { Input } from "@/baseline/components/ui/input";
import { Select } from "@/baseline/components/ui/select";
import { cn } from "@/baseline/lib/utils";

import type { CompanionUiMode } from "../../cockpit/assist/companionUi";
import { EmptyState, panelClass, StatusChip } from "../../cockpit/chrome/primitives";
import {
  storeSurfaceFlag,
  surfaceFlags,
  type SurfaceFlags,
} from "../replay/surfaceFlags";

export type PresetId =
  | "replay_showcase"
  | "solo_chat_live"
  | "solo_voice_dual_mic"
  | "paired_co_sell"
  | "customer_tenant_pilot"
  | "twilio_phone_desk"
  | "custom";

export type BrandId = "default" | "cymbal-bank" | "cymbal-mobile" | "cymbal-direct";
type AuthMode = "open" | "invite_rbac";
type AssistSourceMode = "live" | "cues" | "synthetic" | "replay";

type JourneyId =
  | "desktop_text"
  | "desktop_voice"
  | "paired_text"
  | "paired_voice"
  | "phone_direct_agent"
  | "phone_va_first"
  | "replay_cockpit";

type ReadinessState = "ready" | "blocked" | "unverified" | "stale" | "unchecked";
type CheckStatus = "ready" | "missing" | "wrong" | "no_access" | "unchecked";

interface JourneyReadinessCheck {
  key: string;
  label: string;
  state: "passed" | "failed" | "warning" | "unknown";
  status: CheckStatus;
  required: boolean;
  evidence_kind: "configuration" | "provider_lookup" | "rehearsal";
  message: string;
  next_action: string;
  action_key?: string;
}

interface JourneyReadinessItem {
  demo_slug: string;
  workspace_version: number;
  journey: JourneyId;
  state: ReadinessState;
  checked_at: number;
  expires_at: number;
  checks: JourneyReadinessCheck[];
}

interface ModalityPresetItem {
  id: PresetId;
  label: string;
  summary: string;
  journey: JourneyId;
  seating: "single-player" | "paired" | "telephony";
  transport: SurfaceFlags["transport"];
  composers: SurfaceFlags["composers"];
  companion_ui: CompanionUiMode;
  assist_source: AssistSourceMode;
  auth_mode: AuthMode;
  warm_handoff_enabled: boolean;
  qa_judge_enabled: boolean;
}

const DEFAULT_MODALITY_PRESETS: ModalityPresetItem[] = [
  {
    id: "replay_showcase",
    label: "1. Zero-Risk Pitch (Replay / Guided)",
    summary: "Deterministic replay tapes and guided walkthroughs with zero cloud credentials required.",
    journey: "replay_cockpit",
    seating: "single-player",
    transport: "browser",
    composers: "agent-only",
    companion_ui: "uim",
    assist_source: "replay",
    auth_mode: "open",
    warm_handoff_enabled: false,
    qa_judge_enabled: false,
  },
  {
    id: "solo_chat_live",
    label: "2. Solo Presenter — 2-Way Chat",
    summary: "One presenter types both Caller and Agent turns in a single browser window.",
    journey: "desktop_text",
    seating: "single-player",
    transport: "browser",
    composers: "both",
    companion_ui: "uim",
    assist_source: "live",
    auth_mode: "open",
    warm_handoff_enabled: false,
    qa_judge_enabled: true,
  },
  {
    id: "solo_voice_dual_mic",
    label: "3. Solo Presenter — 2-Mic Voice (Caller | Muted | Agent)",
    summary: "One presenter speaks both sides using the 3-position Caller | Muted | Agent microphone crossfader.",
    journey: "desktop_voice",
    seating: "single-player",
    transport: "browser",
    composers: "none",
    companion_ui: "uim",
    assist_source: "live",
    auth_mode: "open",
    warm_handoff_enabled: false,
    qa_judge_enabled: true,
  },
  {
    id: "paired_co_sell",
    label: "4. 2-Browser Live Role-Play (Co-Sell / Internal)",
    summary: "Two browsers join Caller and Agent seats via the waiting room with character briefs.",
    journey: "paired_text",
    seating: "paired",
    transport: "chooser",
    composers: "agent-only",
    companion_ui: "uim",
    assist_source: "live",
    auth_mode: "open",
    warm_handoff_enabled: false,
    qa_judge_enabled: true,
  },
  {
    id: "customer_tenant_pilot",
    label: "5. Customer Tenant Leave-Behind (Invite-RBAC)",
    summary: "7-day personal HMAC invite links (/invite/<token>), caller < agent < admin RBAC, and Post-Call Gemini QA Judge.",
    journey: "paired_text",
    seating: "paired",
    transport: "chooser",
    composers: "agent-only",
    companion_ui: "uim",
    assist_source: "live",
    auth_mode: "invite_rbac",
    warm_handoff_enabled: true,
    qa_judge_enabled: true,
  },
  {
    id: "twilio_phone_desk",
    label: "6. Twilio Phone-In Desk (Direct or VA Warm Handoff)",
    summary: "Real PSTN caller dials a Twilio number into the Agent desktop with optional CES VA warm handoff.",
    journey: "phone_direct_agent",
    seating: "telephony",
    transport: "phone",
    composers: "none",
    companion_ui: "uim",
    assist_source: "live",
    auth_mode: "open",
    warm_handoff_enabled: true,
    qa_judge_enabled: true,
  },
];

const JOURNEY_TITLES: Record<JourneyId, string> = {
  desktop_text: "Agent Desktop text (2-Way Chat)",
  desktop_voice: "Agent Desktop voice (2-Mic Voice)",
  paired_text: "2-Browser Paired Room (Text)",
  paired_voice: "2-Browser Paired Room (Voice)",
  phone_direct_agent: "Phone, direct to agent",
  phone_va_first: "Phone, virtual agent first",
  replay_cockpit: "Replay & Guided Walkthrough",
};

const ALL_JOURNEY_IDS: JourneyId[] = [
  "desktop_text",
  "desktop_voice",
  "paired_text",
  "paired_voice",
  "phone_direct_agent",
  "phone_va_first",
  "replay_cockpit",
];

const STATUS_WORDS: Record<CheckStatus, string> = {
  ready: "ready",
  missing: "missing",
  wrong: "wrong",
  no_access: "no access",
  unchecked: "couldn't check",
};

function overallJourneyState(journeys: JourneyReadinessItem[]): ReadinessState {
  const states = new Set(journeys.map(j => j.state));
  for (const state of ["blocked", "unverified", "stale", "unchecked"] as const) {
    if (states.has(state)) return state;
  }
  return journeys.length ? "ready" : "unchecked";
}

function blockerCheck(readiness: JourneyReadinessItem): JourneyReadinessCheck | undefined {
  const required = readiness.checks.filter(c => c.required);
  return required.find(c => c.state === "failed") ?? required.find(c => c.state === "unknown");
}

function sayJourneyReadiness(readiness: JourneyReadinessItem): string {
  if (readiness.state === "unchecked") return "Not checked yet";
  if (readiness.state === "stale") return "Checked before runtime profile last changed. Check again.";
  if (readiness.state === "ready") return "Ready";
  const why = blockerCheck(readiness);
  const what = readiness.state === "blocked" ? "Blocked" : "Could not be confirmed";
  return why ? `${what}: ${why.label}. ${why.message}` : what;
}

interface ArchivedTurnRecord {
  speaker: "CALLER" | "AGENT" | "SYSTEM";
  text: string;
  timestamp?: string | null | undefined;
}

interface ArchivedJudgeFinding {
  category:
    | "guidance_relevance"
    | "grounding_faithfulness"
    | "tool_accuracy"
    | "agent_adherence";
  severity: "pass" | "info" | "warning" | "critical";
  observation: string;
}

interface ArchivedCallEvaluation {
  overall_score: number;
  guidance_relevance_score: number;
  grounding_faithfulness_score: number;
  tool_accuracy_score: number;
  passed: boolean;
  summary_rationale: string;
  findings: ArchivedJudgeFinding[];
  evaluated_at?: string | null | undefined;
  model?: string | undefined;
}

interface ArchivedCallBundle {
  call_id: string;
  started_at?: string | null | undefined;
  ended_at: string;
  modality: "chat" | "voice";
  seating: "single-player" | "paired" | "telephony";
  agent_email?: string | null | undefined;
  caller_email?: string | null | undefined;
  transcript: ArchivedTurnRecord[];
  companion_guidances: Array<Record<string, unknown>>;
  tool_calls: Array<Record<string, unknown>>;
  summary?: Record<string, unknown> | null | undefined;
  evaluation?: ArchivedCallEvaluation | null | undefined;
}

type TenantRole = "caller" | "agent" | "admin";

interface TenantPersonRecord {
  email: string;
  role: TenantRole;
  added_by: string;
  added_at: string;
}

interface TenantRosterResponse {
  tenant_id: string;
  tenant_name: string;
  people: Record<string, TenantPersonRecord>;
}

interface ReadinessCheckItem {
  id: string;
  title?: string;
  label?: string;
  status: string;
  passed?: boolean;
  detail: string;
}

export interface BackplaneSavePayload {
  flags: SurfaceFlags;
  renderer: CompanionUiMode;
  presetId?: PresetId;
  activeBrand?: BrandId;
}

interface BackplaneViewProps {
  initialFlags: SurfaceFlags;
  initialRenderer: CompanionUiMode;
  canSwitchRenderer: boolean;
  packageName?: string | undefined;
  onSaveAndReturn: (saved: BackplaneSavePayload) => void;
  onClose: () => void;
}

type BackplaneTab = "surface" | "judge" | "people";

export function BackplaneView({
  initialFlags,
  initialRenderer,
  canSwitchRenderer,
  packageName,
  onSaveAndReturn,
  onClose,
}: BackplaneViewProps) {
  const [activeTab, setActiveTab] = useState<BackplaneTab>("surface");
  const [presets, setPresets] = useState<ModalityPresetItem[]>(DEFAULT_MODALITY_PRESETS);
  const [profileVersion, setProfileVersion] = useState<number>(1);
  const [presetId, setPresetId] = useState<PresetId>(
    initialFlags.seating === "paired" ? "paired_co_sell" : "solo_chat_live",
  );
  const [activeBrand, setActiveBrand] = useState<BrandId>("default");
  const [seating, setSeating] = useState<SurfaceFlags["seating"]>(initialFlags.seating);
  const [transport, setTransport] = useState<SurfaceFlags["transport"]>(initialFlags.transport);
  const [composers, setComposers] = useState<SurfaceFlags["composers"]>(initialFlags.composers);
  const [renderer, setRenderer] = useState<CompanionUiMode>(initialRenderer);
  const [assistSource, setAssistSource] = useState<AssistSourceMode>("live");
  const [authMode, setAuthMode] = useState<AuthMode>("open");
  const [warmHandoffEnabled, setWarmHandoffEnabled] = useState<boolean>(false);
  const [qaJudgeEnabled, setQaJudgeEnabled] = useState<boolean>(true);
  const [savedBanner, setSavedBanner] = useState(false);
  const [profileNotice, setProfileNotice] = useState<string | null>(null);

  const [journeys, setJourneys] = useState<JourneyReadinessItem[]>([]);
  const [evaluatingJourneys, setEvaluatingJourneys] = useState(false);

  const [calls, setCalls] = useState<ArchivedCallBundle[]>([]);
  const [selectedCallId, setSelectedCallId] = useState<string | null>(null);
  const [loadingCalls, setLoadingCalls] = useState(false);
  const [evaluatingCallId, setEvaluatingCallId] = useState<string | null>(null);
  const [judgeError, setJudgeError] = useState<string | null>(null);

  const [companionAgentInput, setCompanionAgentInput] = useState("");
  const [conversationProfileInput, setConversationProfileInput] = useState("");
  const [bindingMessage, setBindingMessage] = useState<string | null>(null);
  const [readinessChecks, setReadinessChecks] = useState<ReadinessCheckItem[]>([]);
  const [readinessPassed, setReadinessPassed] = useState<boolean | null>(null);

  const [rosterPeople, setRosterPeople] = useState<TenantPersonRecord[]>([]);
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState<TenantRole>("caller");
  const [lastInviteUrl, setLastInviteUrl] = useState<string | null>(null);
  const [rosterNotice, setRosterNotice] = useState<string | null>(null);

  const loadJourneysReadiness = useCallback(async () => {
    try {
      const res = await fetch("/api/v1/backplane/journeys/readiness");
      if (!res.ok) return;
      const body = (await res.json()) as { journeys?: JourneyReadinessItem[] };
      if (Array.isArray(body.journeys)) {
        setJourneys(body.journeys);
      }
    } catch {
      // Offline preview fallback
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    void fetch("/api/v1/backplane/presets")
      .then(async res => {
        if (!res.ok || cancelled) return;
        const body = (await res.json()) as { presets?: ModalityPresetItem[] };
        if (!cancelled && Array.isArray(body.presets) && body.presets.length > 0) {
          setPresets(body.presets);
        }
      })
      .catch(() => {});

    void fetch("/api/v1/backplane/runtime-profile")
      .then(async res => {
        if (!res.ok || cancelled) return;
        const prof = (await res.json()) as {
          version?: number;
          preset_id?: PresetId;
          active_brand?: BrandId;
          seating?: "single-player" | "paired" | "telephony";
          transport?: SurfaceFlags["transport"];
          composers?: SurfaceFlags["composers"];
          companion_ui?: CompanionUiMode;
          assist_source?: AssistSourceMode;
          auth_mode?: AuthMode;
          warm_handoff_enabled?: boolean;
          qa_judge_enabled?: boolean;
          companion_agent_name?: string;
          conversation_profile?: string;
        };
        if (cancelled || typeof prof.version !== "number") return;
        setProfileVersion(prof.version);
        if (prof.preset_id) setPresetId(prof.preset_id);
        if (prof.active_brand) setActiveBrand(prof.active_brand);
        if (prof.seating) {
          setSeating(prof.seating === "paired" ? "paired" : "single-player");
        }
        if (prof.transport) setTransport(prof.transport);
        if (prof.composers) setComposers(prof.composers);
        if (prof.companion_ui && canSwitchRenderer) setRenderer(prof.companion_ui);
        if (prof.assist_source) setAssistSource(prof.assist_source);
        if (prof.auth_mode) setAuthMode(prof.auth_mode);
        if (typeof prof.warm_handoff_enabled === "boolean") {
          setWarmHandoffEnabled(prof.warm_handoff_enabled);
        }
        if (typeof prof.qa_judge_enabled === "boolean") {
          setQaJudgeEnabled(prof.qa_judge_enabled);
        }
        if (prof.companion_agent_name) setCompanionAgentInput(prof.companion_agent_name);
        if (prof.conversation_profile) setConversationProfileInput(prof.conversation_profile);
      })
      .catch(() => {});

    void loadJourneysReadiness();
    return () => {
      cancelled = true;
    };
  }, [canSwitchRenderer, loadJourneysReadiness]);

  const loadArchivedCalls = useCallback(async () => {
    setLoadingCalls(true);
    setJudgeError(null);
    try {
      const response = await fetch("/api/v1/call-archives");
      if (!response.ok) {
        setJudgeError("Could not load archived calls from the gateway.");
        return;
      }
      const data = (await response.json()) as { calls?: ArchivedCallBundle[] };
      const list = Array.isArray(data.calls) ? data.calls : [];
      setCalls(list);
      setSelectedCallId(current => {
        if (current && list.some(item => item.call_id === current)) return current;
        return list[0]?.call_id ?? null;
      });
    } catch {
      setJudgeError("Archived call history is not available in offline preview.");
    } finally {
      setLoadingCalls(false);
    }
  }, []);

  const loadRoster = useCallback(async () => {
    setRosterNotice(null);
    try {
      const response = await fetch("/api/v1/tenant/people");
      if (!response.ok) {
        setRosterNotice("Administrator role is required to view or manage the tenant roster.");
        return;
      }
      const data = (await response.json()) as TenantRosterResponse;
      setRosterPeople(Object.values(data.people ?? {}));
    } catch {
      setRosterNotice("Tenant roster is not available in offline preview.");
    }
  }, []);

  useEffect(() => {
    if (activeTab === "judge") {
      void loadArchivedCalls();
    } else if (activeTab === "people") {
      void loadRoster();
    }
  }, [activeTab, loadArchivedCalls, loadRoster]);

  async function persistRuntimeProfile(overrides?: {
    preset_id?: PresetId;
    active_brand?: BrandId;
    seating?: "single-player" | "paired" | "telephony";
    transport?: SurfaceFlags["transport"];
    composers?: SurfaceFlags["composers"];
    companion_ui?: CompanionUiMode;
    assist_source?: AssistSourceMode;
    auth_mode?: AuthMode;
    warm_handoff_enabled?: boolean;
    qa_judge_enabled?: boolean;
  }): Promise<number> {
    setProfileNotice(null);
    const payload = {
      expected_version: profileVersion,
      preset_id: overrides?.preset_id ?? presetId,
      active_brand: overrides?.active_brand ?? activeBrand,
      seating: overrides?.seating ?? seating,
      transport: overrides?.transport ?? transport,
      composers: overrides?.composers ?? composers,
      companion_ui: overrides?.companion_ui ?? renderer,
      assist_source: overrides?.assist_source ?? assistSource,
      auth_mode: overrides?.auth_mode ?? authMode,
      warm_handoff_enabled: overrides?.warm_handoff_enabled ?? warmHandoffEnabled,
      qa_judge_enabled: overrides?.qa_judge_enabled ?? qaJudgeEnabled,
      companion_agent_name: companionAgentInput,
      conversation_profile: conversationProfileInput,
    };
    try {
      const res = await fetch("/api/v1/backplane/runtime-profile", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (res.status === 409) {
        const err = (await res.json()) as { message?: string; current_version?: number };
        if (typeof err.current_version === "number") {
          setProfileVersion(err.current_version);
        }
        setProfileNotice(err.message ?? "Runtime profile version conflict.");
        return err.current_version ?? profileVersion;
      }
      if (!res.ok) return profileVersion;
      const updated = (await res.json()) as { version?: number; preset_id?: PresetId };
      const nextVer = typeof updated.version === "number" ? updated.version : profileVersion;
      setProfileVersion(nextVer);
      if (updated.preset_id) setPresetId(updated.preset_id);
      await loadJourneysReadiness();
      return nextVer;
    } catch {
      return profileVersion;
    }
  }

  function handleSelectPreset(preset: ModalityPresetItem) {
    const resolvedSeating: SurfaceFlags["seating"] =
      preset.seating === "paired" ? "paired" : "single-player";
    setPresetId(preset.id);
    setSeating(resolvedSeating);
    setTransport(preset.transport);
    setComposers(preset.composers);
    if (canSwitchRenderer) setRenderer(preset.companion_ui);
    setAssistSource(preset.assist_source);
    setAuthMode(preset.auth_mode);
    setWarmHandoffEnabled(preset.warm_handoff_enabled);
    setQaJudgeEnabled(preset.qa_judge_enabled);
    storeSurfaceFlag("seating", resolvedSeating);
    storeSurfaceFlag("transport", preset.transport);
    storeSurfaceFlag("composers", preset.composers);
    void persistRuntimeProfile({
      preset_id: preset.id,
      seating: preset.seating,
      transport: preset.transport,
      composers: preset.composers,
      companion_ui: preset.companion_ui,
      assist_source: preset.assist_source,
      auth_mode: preset.auth_mode,
      warm_handoff_enabled: preset.warm_handoff_enabled,
      qa_judge_enabled: preset.qa_judge_enabled,
    });
  }

  async function handleEvaluateJourneys(checkProviders: boolean) {
    setEvaluatingJourneys(true);
    try {
      const results = await Promise.all(
        ALL_JOURNEY_IDS.map(async journey => {
          try {
            const res = await fetch("/api/v1/backplane/journeys/readiness", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                journey,
                expected_version: profileVersion,
                check_providers: checkProviders,
              }),
            });
            return res.ok ? ((await res.json()) as JourneyReadinessItem) : null;
          } catch {
            return null;
          }
        }),
      );
      const valid = results.filter((item): item is JourneyReadinessItem => item !== null);
      if (valid.length > 0) {
        setJourneys(valid);
      }
    } finally {
      setEvaluatingJourneys(false);
    }
  }

  async function handleResolveBinding() {
    setBindingMessage(null);
    try {
      const response = await fetch("/api/v1/backplane/companion-binding/resolve", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          companion_agent_name: companionAgentInput,
          conversation_profile: conversationProfileInput,
        }),
      });
      if (!response.ok) {
        setBindingMessage("Could not resolve Companion binding.");
        return;
      }
      const data = (await response.json()) as {
        status?: string;
        match_status?: string;
        companion_agent_name?: string;
        conversation_profile?: string;
        message?: string;
      };
      if (data.companion_agent_name) setCompanionAgentInput(data.companion_agent_name);
      if (data.conversation_profile) setConversationProfileInput(data.conversation_profile);
      setBindingMessage(
        data.message ?? `Binding status: ${data.status ?? data.match_status ?? "resolved"}`,
      );
    } catch {
      setBindingMessage("Binding resolution is not available in offline preview.");
    }
  }

  async function handleRunReadiness() {
    setBindingMessage(null);
    try {
      const response = await fetch("/api/v1/backplane/readiness", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          companion_agent_name: companionAgentInput,
          conversation_profile: conversationProfileInput,
        }),
      });
      if (!response.ok) {
        setBindingMessage("Could not run readiness diagnostics.");
        return;
      }
      const data = (await response.json()) as {
        ready?: boolean;
        checks?: ReadinessCheckItem[];
      };
      setReadinessChecks(Array.isArray(data.checks) ? data.checks : []);
      setReadinessPassed(Boolean(data.ready));
    } catch {
      setBindingMessage("Readiness diagnostics are not available in offline preview.");
    }
  }

  async function handleUpsertPerson() {
    if (!inviteEmail.trim()) return;
    setRosterNotice(null);
    try {
      const response = await fetch("/api/v1/tenant/people", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action: "upsert",
          email: inviteEmail.trim(),
          role: inviteRole,
        }),
      });
      if (!response.ok) {
        setRosterNotice("Could not save roster entry.");
        return;
      }
      const data = (await response.json()) as {
        roster?: TenantRosterResponse;
        invite_url?: string | null;
      };
      if (data.roster?.people) {
        setRosterPeople(Object.values(data.roster.people));
      }
      setLastInviteUrl(data.invite_url ?? null);
      setInviteEmail("");
    } catch {
      setRosterNotice("Roster update failed.");
    }
  }

  async function handleMutatePerson(action: "rotate_nonce" | "remove", email: string) {
    setRosterNotice(null);
    try {
      const response = await fetch("/api/v1/tenant/people", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action, email }),
      });
      if (!response.ok) {
        setRosterNotice("Could not update roster entry.");
        return;
      }
      const data = (await response.json()) as {
        roster?: TenantRosterResponse;
        invite_url?: string | null;
      };
      if (data.roster?.people) {
        setRosterPeople(Object.values(data.roster.people));
      }
      if (data.invite_url) {
        setLastInviteUrl(data.invite_url);
      }
    } catch {
      setRosterNotice("Roster update failed.");
    }
  }

  async function handleRunEvaluation(callId: string) {
    setEvaluatingCallId(callId);
    setJudgeError(null);
    try {
      const response = await fetch(`/api/v1/call-archives/${encodeURIComponent(callId)}/evaluate`, {
        method: "POST",
      });
      if (!response.ok) {
        setJudgeError("Gemini QA evaluation could not complete for this call.");
        return;
      }
      const updated = (await response.json()) as ArchivedCallBundle;
      setCalls(current =>
        current.map(item => (item.call_id === callId ? updated : item)),
      );
    } catch {
      setJudgeError("Gemini QA evaluation request failed.");
    } finally {
      setEvaluatingCallId(null);
    }
  }

  function handleSave() {
    storeSurfaceFlag("seating", seating);
    storeSurfaceFlag("transport", transport);
    storeSurfaceFlag("composers", composers);
    const resolved = surfaceFlags({ seating, transport, composers });
    setSavedBanner(true);
    void persistRuntimeProfile();
    onSaveAndReturn({ flags: resolved, renderer, presetId, activeBrand });
  }

  const selectedCall = calls.find(item => item.call_id === selectedCallId) ?? calls[0] ?? null;
  const matrixOverallState = evaluatingJourneys ? "loading" : overallJourneyState(journeys);

  return (
    <section className="flex flex-col gap-6" aria-label="Operator Backplane">
      <header className={cn(panelClass, "flex flex-wrap items-center justify-between gap-4 p-6 shadow-none")}>
        <div className="flex flex-col gap-1">
          <div className="flex items-center gap-2">
            <Activity className="size-5 text-primary" aria-hidden="true" />
            <h2 className="text-page-title font-medium">
              Backplane · {packageName ?? "Agent Assist Demo Console"}
            </h2>
            <StatusChip>v{profileVersion} · {presetId}</StatusChip>
          </div>
          <p className="text-sm text-muted-foreground">
            Configure server-persisted demo and leave-behind modalities, audio transport, Companion UI renderer, and inspect Journey Readiness & Post-Call Gemini QA evaluations.
          </p>
        </div>
        <div className="flex items-center gap-3">
          <Button variant="outline" onClick={onClose}>
            <ArrowLeft data-icon="inline-start" aria-hidden="true" />
            Back to Lobby
          </Button>
          <Button onClick={handleSave}>
            <Save data-icon="inline-start" aria-hidden="true" />
            Save & Apply to Lobby
          </Button>
        </div>
      </header>

      {savedBanner ? (
        <div role="status" className="flex items-center gap-2 rounded-lg border bg-card px-4 py-3 text-sm">
          <CheckCircle2 className="size-4 text-primary" aria-hidden="true" />
          <span>Saved configuration applied to the gateway and main lobby screen.</span>
        </div>
      ) : null}

      {profileNotice ? (
        <div role="alert" className="rounded-lg border bg-card px-4 py-3 text-xs text-muted-foreground">
          {profileNotice}
        </div>
      ) : null}

      <div className="flex items-center gap-2 border-b pb-3" role="tablist" aria-label="Backplane sections">
        <Button
          role="tab"
          aria-selected={activeTab === "surface"}
          variant={activeTab === "surface" ? "default" : "outline"}
          size="sm"
          onClick={() => setActiveTab("surface")}
        >
          <Sliders data-icon="inline-start" aria-hidden="true" />
          Surface & Experience Setup
        </Button>
        <Button
          role="tab"
          aria-selected={activeTab === "judge"}
          variant={activeTab === "judge" ? "default" : "outline"}
          size="sm"
          onClick={() => setActiveTab("judge")}
        >
          <ClipboardCheck data-icon="inline-start" aria-hidden="true" />
          Call History & Gemini QA Judge
        </Button>
        <Button
          role="tab"
          aria-selected={activeTab === "people"}
          variant={activeTab === "people" ? "default" : "outline"}
          size="sm"
          onClick={() => setActiveTab("people")}
        >
          <Users data-icon="inline-start" aria-hidden="true" />
          People & Invites
        </Button>
      </div>

      {activeTab === "surface" ? (
        <div className="grid gap-5 lg:grid-cols-3">
          <section className={cn(panelClass, "flex flex-col gap-4 p-6 shadow-none lg:col-span-3")}>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <div className="flex items-center gap-2">
                  <Layers className="size-4 text-primary" aria-hidden="true" />
                  <h3 className="text-section-title font-medium">
                    Demo & Leave-Behind Modality Presets
                  </h3>
                  <StatusChip>{presetId}</StatusChip>
                </div>
                <p className="text-sm text-muted-foreground">
                  Select one of the 6 canonical engagement archetypes to configure server-persisted surface metas across all connected browsers.
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-3">
                <label className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
                  Brand Pack
                  <Select
                    aria-label="Active Brand Pack"
                    value={activeBrand}
                    onChange={event => setActiveBrand(event.target.value as BrandId)}
                  >
                    <option value="default">Default (Cymbal Health)</option>
                    <option value="cymbal-bank">Cymbal Bank (Retail Banking)</option>
                    <option value="cymbal-mobile">Cymbal Mobile (Telecom Support)</option>
                    <option value="cymbal-direct">Cymbal Direct (E-Commerce)</option>
                  </Select>
                </label>
                <label className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
                  Auth Mode
                  <Select
                    aria-label="Authentication Mode"
                    value={authMode}
                    onChange={event => setAuthMode(event.target.value as AuthMode)}
                  >
                    <option value="open">Open / Cloud IAP</option>
                    <option value="invite_rbac">Customer Invite-RBAC (/invite/&lt;token&gt;)</option>
                  </Select>
                </label>
              </div>
            </div>

            <div
              data-testid="backplane-presets-grid"
              className="grid gap-3 md:grid-cols-2 lg:grid-cols-3"
              role="group"
              aria-label="Modality presets"
            >
              {presets.map(preset => {
                const active = presetId === preset.id;
                return (
                  <button
                    key={preset.id}
                    type="button"
                    data-testid={`backplane-preset-${preset.id}`}
                    aria-pressed={active}
                    onClick={() => handleSelectPreset(preset)}
                    className={cn(
                      "flex flex-col justify-between gap-2.5 rounded-lg border p-4 text-left text-xs transition-colors",
                      active ? "border-primary bg-muted" : "bg-card hover:bg-muted/50",
                    )}
                  >
                    <div className="flex flex-col gap-1.5">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-semibold text-foreground">{preset.label}</span>
                        {active ? <StatusChip>Active</StatusChip> : null}
                      </div>
                      <p className="text-muted-foreground leading-5">{preset.summary}</p>
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5 pt-1">
                      <StatusChip>{preset.seating}</StatusChip>
                      <StatusChip>{preset.transport}</StatusChip>
                      <StatusChip>{preset.auth_mode === "invite_rbac" ? "Invite-RBAC" : "Open"}</StatusChip>
                    </div>
                  </button>
                );
              })}
            </div>
          </section>

          <section className={cn(panelClass, "flex flex-col gap-4 p-6 shadow-none")}>
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-section-title font-medium">1. Seating & Room Topology</h3>
              <StatusChip>{seating === "paired" ? "Two-Seat Room" : "Solo Presenter"}</StatusChip>
            </div>
            <p className="text-sm leading-6 text-muted-foreground">
              Choose whether the main lobby invites two participants (Caller + Agent) or launches a single-operator presenter console.
            </p>
            <div className="flex flex-col gap-2" role="group" aria-label="Seating mode">
              <Button
                variant={seating === "paired" ? "default" : "outline"}
                className="justify-start"
                onClick={() => setSeating("paired")}
              >
                Paired Room (Join as Caller + Join as Agent)
              </Button>
              <Button
                variant={seating === "single-player" ? "default" : "outline"}
                className="justify-start"
                onClick={() => setSeating("single-player")}
              >
                Solo Presenter (Single Browser / Both Roles)
              </Button>
            </div>
          </section>

          <section className={cn(panelClass, "flex flex-col gap-4 p-6 shadow-none")}>
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-section-title font-medium">2. Companion UI Renderer</h3>
              <StatusChip>{renderer === "uim" ? "Google UI Modules" : "Custom React"}</StatusChip>
            </div>
            <p className="text-sm leading-6 text-muted-foreground">
              Pick which Agent Assist UI renders in the Agent workspace: the custom React kit or Google’s hosted web components.
            </p>
            <div className="flex flex-col gap-2" role="group" aria-label="Assist UI renderer">
              <Button
                variant={renderer === "react" ? "default" : "outline"}
                className="justify-start"
                disabled={!canSwitchRenderer}
                onClick={() => setRenderer("react")}
              >
                Custom React Kit (@gecx/companion-kit)
              </Button>
              <Button
                variant={renderer === "uim" ? "default" : "outline"}
                className="justify-start"
                disabled={!canSwitchRenderer}
                onClick={() => setRenderer("uim")}
              >
                Google UI Modules (gstatic web components)
              </Button>
            </div>
          </section>

          <section className={cn(panelClass, "flex flex-col gap-4 p-6 shadow-none")}>
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-section-title font-medium">3. Audio Transport & Composers</h3>
              <StatusChip>{transport}</StatusChip>
            </div>
            <p className="text-sm leading-6 text-muted-foreground">
              Select the default voice/turn transport and which text composers mount in the standalone cockpit.
            </p>
            <div className="flex flex-col gap-1.5">
              <span className="text-xs font-medium text-muted-foreground">Audio & Turn Transport</span>
              <div className="grid grid-cols-2 gap-2" role="group" aria-label="Audio transport">
                {(
                  [
                    ["browser", "Browser Mic"],
                    ["paired", "Paired Browsers"],
                    ["phone", "Twilio Phone"],
                    ["chooser", "Operator Chooser"],
                  ] as const
                ).map(([value, label]) => (
                  <Button
                    key={value}
                    size="sm"
                    variant={transport === value ? "default" : "outline"}
                    onClick={() => setTransport(value)}
                  >
                    {label}
                  </Button>
                ))}
              </div>
            </div>
            <div className="flex flex-col gap-1.5">
              <span className="text-xs font-medium text-muted-foreground">Transcript Composers</span>
              <div className="grid grid-cols-3 gap-2" role="group" aria-label="Transcript composers">
                {(
                  [
                    ["both", "Both"],
                    ["agent-only", "Agent Only"],
                    ["none", "Audio Only"],
                  ] as const
                ).map(([value, label]) => (
                  <Button
                    key={value}
                    size="sm"
                    variant={composers === value ? "default" : "outline"}
                    onClick={() => setComposers(value)}
                  >
                    {label}
                  </Button>
                ))}
              </div>
            </div>
          </section>

          <section className={cn(panelClass, "flex flex-col gap-4 p-6 shadow-none lg:col-span-3")}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-section-title font-medium">4. Companion Binding & Readiness (A1–A10)</h3>
                <p className="text-sm text-muted-foreground">
                  Paste either a Companion Agent or Conversation Profile resource name to auto-discover the matching binding and run A1–A10 readiness checks.
                </p>
              </div>
              {readinessPassed !== null ? (
                <StatusChip>{readinessPassed ? "Ready (A1–A10 Passed)" : "Needs Attention"}</StatusChip>
              ) : null}
            </div>
            <div className="grid gap-3 md:grid-cols-2">
              <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
                Companion Agent Resource
                <Input
                  aria-label="Companion Agent Resource"
                  placeholder="projects/cymbal-demo/locations/global/companionAgents/..."
                  value={companionAgentInput}
                  onChange={event => setCompanionAgentInput(event.target.value)}
                />
              </label>
              <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
                Conversation Profile Resource
                <Input
                  aria-label="Conversation Profile Resource"
                  placeholder="projects/cymbal-demo/locations/global/conversationProfiles/..."
                  value={conversationProfileInput}
                  onChange={event => setConversationProfileInput(event.target.value)}
                />
              </label>
            </div>
            <div className="flex flex-wrap items-center gap-3">
              <Button size="sm" variant="outline" onClick={() => void handleResolveBinding()}>
                Auto-Discover Binding
              </Button>
              <Button size="sm" onClick={() => void handleRunReadiness()}>
                Run Readiness Checks
              </Button>
              {bindingMessage ? <span className="text-xs text-muted-foreground">{bindingMessage}</span> : null}
            </div>
            {readinessChecks.length > 0 ? (
              <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-5" role="list" aria-label="Readiness checks">
                {readinessChecks.map(check => {
                  const isPass = check.passed ?? check.status === "pass";
                  return (
                    <div key={check.id} className="flex flex-col gap-1 rounded-lg border bg-muted/30 p-3 text-xs">
                      <div className="flex items-center justify-between gap-1">
                        <span className="font-semibold">{check.id} · {check.label ?? check.title}</span>
                        <StatusChip>{isPass ? "PASS" : "FAIL"}</StatusChip>
                      </div>
                      <span className="text-muted-foreground">{check.detail}</span>
                    </div>
                  );
                })}
              </div>
            ) : null}
          </section>

          <section
            data-testid="journey-readiness-matrix"
            className={cn(panelClass, "flex flex-col gap-4 p-6 shadow-none lg:col-span-3")}
          >
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="flex items-start gap-2.5">
                <ShieldCheck className="mt-0.5 size-5 shrink-0 text-primary" aria-hidden="true" />
                <div>
                  <div className="flex items-center gap-2">
                    <h3 className="text-section-title font-medium">5. Journey Readiness Matrix</h3>
                    <span data-testid="journey-readiness-overall-badge">
                      <StatusChip>{matrixOverallState.toUpperCase()}</StatusChip>
                    </span>
                    <span className="text-xs text-muted-foreground">v{profileVersion}</span>
                  </div>
                  <p className="text-sm text-muted-foreground">
                    Per-journey readiness evaluation across Desktop Text, Desktop 2-Mic Voice, 2-Browser Paired Room, Twilio Phone, and Replay.
                  </p>
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={evaluatingJourneys}
                  data-testid="evaluate-journeys-config-btn"
                  onClick={() => void handleEvaluateJourneys(false)}
                >
                  <CheckCircle2 className="size-3.5 text-primary" aria-hidden="true" />
                  Configuration only
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={evaluatingJourneys}
                  data-testid="evaluate-journeys-live-btn"
                  onClick={() => void handleEvaluateJourneys(true)}
                >
                  <RefreshCw className="size-3.5" aria-hidden="true" />
                  Check readiness
                </Button>
              </div>
            </div>

            {journeys.length > 0 ? (
              <div className="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-3">
                {journeys.map(journey => (
                  <div
                    key={journey.journey}
                    data-testid={`journey-card-${journey.journey}`}
                    className="flex flex-col justify-between gap-2.5 rounded-lg border bg-card p-3.5 text-xs"
                  >
                    <div className="flex flex-col gap-2">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-semibold text-foreground">
                          {JOURNEY_TITLES[journey.journey] ?? journey.journey}
                        </span>
                        <span data-testid={`journey-status-${journey.journey}`}>
                          <StatusChip>{journey.state.toUpperCase()}</StatusChip>
                        </span>
                      </div>
                      {journey.state === "blocked" || journey.state === "unverified" || journey.state === "stale" ? (
                        <p className="text-muted-foreground">{sayJourneyReadiness(journey)}</p>
                      ) : null}
                      {journey.checks.length > 0 ? (
                        <ul className="flex flex-col gap-1.5 border-t pt-2">
                          {journey.checks.map(check => (
                            <li
                              key={check.key}
                              data-testid={`readiness-check-${check.key}`}
                              className="flex flex-col gap-0.5"
                            >
                              <div className="flex items-center justify-between gap-1.5">
                                <span className="font-medium text-foreground">
                                  {check.key.startsWith("A") || check.key === "C1" ? `${check.key} · ` : ""}
                                  {check.label || check.key}
                                  {check.required ? "" : " (advisory)"}
                                </span>
                                <span className="text-muted-foreground">
                                  {STATUS_WORDS[check.status] ?? check.status}
                                </span>
                              </div>
                              <span className="text-muted-foreground">{check.message}</span>
                            </li>
                          ))}
                        </ul>
                      ) : null}
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <p className="text-xs text-muted-foreground">
                Status: <strong>{matrixOverallState}</strong>. Press <strong>Check readiness</strong> to evaluate all 7 demo and leave-behind journeys.
              </p>
            )}
          </section>

          <section className={cn(panelClass, "flex flex-col gap-4 p-6 shadow-none lg:col-span-3")}>
            <div className="flex items-center justify-between gap-2">
              <div>
                <h3 className="text-section-title font-medium">Standalone & Developer Surfaces</h3>
                <p className="text-sm text-muted-foreground">
                  Direct shortcuts to the standalone presenter cockpit, guided walkthrough, deterministic tape replay, and component catalog.
                </p>
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-3">
              <a href="/index.html" className={buttonVariants({ variant: "outline", size: "sm" })}>
                Standalone Presenter Cockpit
                <ArrowUpRight data-icon="inline-end" aria-hidden="true" />
              </a>
              <a href="/demo.html" className={buttonVariants({ variant: "outline", size: "sm" })}>
                Demo Director Portal
                <ArrowUpRight data-icon="inline-end" aria-hidden="true" />
              </a>
              <a href="/guided.html?mode=demo" className={buttonVariants({ variant: "outline", size: "sm" })}>
                Guided Demo Walkthrough
                <ArrowUpRight data-icon="inline-end" aria-hidden="true" />
              </a>
              <a href="/replay.html" className={buttonVariants({ variant: "outline", size: "sm" })}>
                Companion Tape Replay
                <ArrowUpRight data-icon="inline-end" aria-hidden="true" />
              </a>
              <a href="/catalog.html" className={buttonVariants({ variant: "outline", size: "sm" })}>
                Component Catalog
                <ArrowUpRight data-icon="inline-end" aria-hidden="true" />
              </a>
            </div>
          </section>
        </div>
      ) : activeTab === "people" ? (
        <div className="grid gap-5 lg:grid-cols-3">
          <section className={cn(panelClass, "flex flex-col gap-4 p-6 shadow-none lg:col-span-1")}>
            <h3 className="text-section-title font-medium">Invite Person to Tenant</h3>
            <p className="text-sm text-muted-foreground">
              Mint a revocable 7-day personal HMAC invite link bound to the recipient’s email address and role.
            </p>
            <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
              Email Address
              <Input
                aria-label="Email Address"
                placeholder="stakeholder@customer.example.com"
                value={inviteEmail}
                onChange={event => setInviteEmail(event.target.value)}
              />
            </label>
            <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
              Role
              <Select
                aria-label="Role"
                value={inviteRole}
                onChange={event => setInviteRole(event.target.value as TenantRole)}
              >
                <option value="caller">Caller (Locked to Caller Seat)</option>
                <option value="agent">Agent (Caller + Agent Seats)</option>
                <option value="admin">Admin (Full Backplane & Roster)</option>
              </Select>
            </label>
            <Button onClick={() => void handleUpsertPerson()}>
              Generate 7-Day Invite Link
            </Button>
            {lastInviteUrl ? (
              <div className="flex flex-col gap-1 rounded-lg border bg-muted/40 p-3 text-xs">
                <span className="font-medium">Personal 7-Day Invite Link</span>
                <span className="font-mono break-all">{lastInviteUrl}</span>
              </div>
            ) : null}
            {rosterNotice ? (
              <p role="alert" className="text-xs text-muted-foreground">
                {rosterNotice}
              </p>
            ) : null}
          </section>

          <section className={cn(panelClass, "flex flex-col gap-4 p-6 shadow-none lg:col-span-2")}>
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-section-title font-medium">Tenant Roster ({rosterPeople.length})</h3>
              <Button size="sm" variant="outline" onClick={() => void loadRoster()}>
                <RefreshCw className="size-3.5" aria-hidden="true" />
                Refresh Roster
              </Button>
            </div>
            {rosterPeople.length === 0 ? (
              <EmptyState
                Icon={Users}
                title="No roster members yet"
                subtitle="Add a customer stakeholder or colleague on the left to generate their 7-day personal invite link."
              />
            ) : (
              <div className="flex flex-col gap-2" role="list" aria-label="Tenant roster">
                {rosterPeople.map(person => (
                  <div
                    key={person.email}
                    className="flex flex-wrap items-center justify-between gap-3 rounded-lg border p-3 text-xs"
                  >
                    <div className="flex flex-col gap-1">
                      <span className="font-medium">{person.email}</span>
                      <span className="text-muted-foreground">
                        Added by {person.added_by}
                      </span>
                    </div>
                    <div className="flex items-center gap-2">
                      <StatusChip>{person.role.toUpperCase()}</StatusChip>
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => void handleMutatePerson("rotate_nonce", person.email)}
                      >
                        Rotate Link
                      </Button>
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => void handleMutatePerson("remove", person.email)}
                      >
                        Remove
                      </Button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>
      ) : (
        <div className="grid gap-5 lg:grid-cols-3">
          <section className={cn(panelClass, "flex flex-col gap-4 p-6 shadow-none lg:col-span-1")}>
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-section-title font-medium">Archived Calls</h3>
              <Button
                size="sm"
                variant="outline"
                disabled={loadingCalls}
                onClick={() => void loadArchivedCalls()}
              >
                <RefreshCw className="size-3.5" aria-hidden="true" />
                Refresh
              </Button>
            </div>
            {judgeError ? (
              <p role="alert" className="text-xs text-muted-foreground">
                {judgeError}
              </p>
            ) : null}
            {calls.length === 0 ? (
              <EmptyState
                Icon={ClipboardCheck}
                title={loadingCalls ? "Loading call archive…" : "No completed calls yet"}
                subtitle="When a call ends, the gateway archives the full transcript and runs the Vertex AI Gemini QA Judge."
                className="p-0 py-4"
              />
            ) : (
              <div className="flex flex-col gap-2" role="list" aria-label="Completed call archive list">
                {calls.map(item => {
                  const selected = item.call_id === selectedCall?.call_id;
                  const evalResult = item.evaluation;
                  return (
                    <button
                      key={item.call_id}
                      type="button"
                      onClick={() => setSelectedCallId(item.call_id)}
                      className={cn(
                        "flex flex-col gap-1.5 rounded-lg border p-3 text-left text-xs transition-colors",
                        selected ? "border-primary bg-muted" : "bg-card hover:bg-muted/50",
                      )}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono font-medium">{item.call_id}</span>
                        <StatusChip>
                          {evalResult
                            ? `${evalResult.passed ? "PASS" : "REVIEW"} · ${evalResult.overall_score}/5`
                            : "Pending QA"}
                        </StatusChip>
                      </div>
                      <span className="text-muted-foreground">
                        {item.modality.toUpperCase()} · {item.seating} · {item.transcript.length} turns
                      </span>
                      {item.agent_email || item.caller_email ? (
                        <span className="text-muted-foreground">
                          {item.agent_email ? `Agent: ${item.agent_email}` : ""}
                          {item.agent_email && item.caller_email ? " · " : ""}
                          {item.caller_email ? `Caller: ${item.caller_email}` : ""}
                        </span>
                      ) : null}
                    </button>
                  );
                })}
              </div>
            )}
          </section>

          <section className={cn(panelClass, "flex flex-col gap-5 p-6 shadow-none lg:col-span-2")}>
            {selectedCall ? (
              <>
                <div className="flex flex-wrap items-center justify-between gap-3 border-b pb-4">
                  <div className="flex flex-col gap-1">
                    <div className="flex items-center gap-2">
                      <h3 className="text-section-title font-medium">
                        Call QA Evaluation · <span className="font-mono">{selectedCall.call_id}</span>
                      </h3>
                      {selectedCall.evaluation ? (
                        <StatusChip>
                          {selectedCall.evaluation.passed ? "PASSED" : "NEEDS REVIEW"}
                        </StatusChip>
                      ) : null}
                    </div>
                    <p className="text-xs text-muted-foreground">
                      Ended {selectedCall.ended_at} · {selectedCall.companion_guidances.length} proactive guidances · {selectedCall.tool_calls.length} tool calls
                      {selectedCall.agent_email ? ` · Agent: ${selectedCall.agent_email}` : ""}
                      {selectedCall.caller_email ? ` · Caller: ${selectedCall.caller_email}` : ""}
                    </p>
                  </div>
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={evaluatingCallId === selectedCall.call_id}
                    onClick={() => void handleRunEvaluation(selectedCall.call_id)}
                  >
                    <Sparkles data-icon="inline-start" aria-hidden="true" />
                    {evaluatingCallId === selectedCall.call_id
                      ? "Evaluating with Gemini…"
                      : selectedCall.evaluation
                        ? "Re-run Gemini QA Judge"
                        : "Run Gemini QA Judge"}
                  </Button>
                </div>

                {selectedCall.evaluation ? (
                  <div className="flex flex-col gap-4">
                    <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                      <div className="rounded-lg border bg-muted/50 p-3">
                        <span className="text-xs text-muted-foreground">Overall Score</span>
                        <p className="text-lg font-semibold">{selectedCall.evaluation.overall_score} / 5</p>
                      </div>
                      <div className="rounded-lg border bg-muted/50 p-3">
                        <span className="text-xs text-muted-foreground">Guidance Relevance</span>
                        <p className="text-lg font-semibold">{selectedCall.evaluation.guidance_relevance_score} / 5</p>
                      </div>
                      <div className="rounded-lg border bg-muted/50 p-3">
                        <span className="text-xs text-muted-foreground">Grounding Faithfulness</span>
                        <p className="text-lg font-semibold">{selectedCall.evaluation.grounding_faithfulness_score} / 5</p>
                      </div>
                      <div className="rounded-lg border bg-muted/50 p-3">
                        <span className="text-xs text-muted-foreground">Tool Accuracy</span>
                        <p className="text-lg font-semibold">{selectedCall.evaluation.tool_accuracy_score} / 5</p>
                      </div>
                    </div>

                    <div className="rounded-lg border bg-muted/40 p-4">
                      <h4 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                        Gemini Judge Rationale ({selectedCall.evaluation.model ?? "gemini-3.8-flash"})
                      </h4>
                      <p className="mt-1.5 text-sm leading-6">{selectedCall.evaluation.summary_rationale}</p>
                    </div>

                    {selectedCall.evaluation.findings.length > 0 ? (
                      <div className="flex flex-col gap-2">
                        <h4 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                          Findings ({selectedCall.evaluation.findings.length})
                        </h4>
                        {selectedCall.evaluation.findings.map((finding, index) => (
                          <div key={`${finding.category}-${index}`} className="flex items-start justify-between gap-3 rounded-lg border p-3 text-xs">
                            <div className="flex flex-col gap-1">
                              <span className="font-medium">{finding.category.replace(/_/g, " ")}</span>
                              <span className="text-muted-foreground">{finding.observation}</span>
                            </div>
                            <StatusChip>{finding.severity.toUpperCase()}</StatusChip>
                          </div>
                        ))}
                      </div>
                    ) : null}
                  </div>
                ) : (
                  <p className="text-sm text-muted-foreground">
                    No Gemini QA evaluation has been recorded for this call yet. Click “Run Gemini QA Judge” to score the archived transcript and Companion guidance bundle.
                  </p>
                )}

                {selectedCall.transcript.length > 0 ? (
                  <div className="flex flex-col gap-2 border-t pt-4">
                    <h4 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                      Archived Transcript ({selectedCall.transcript.length} turns)
                    </h4>
                    <div className="flex max-h-60 flex-col gap-2 overflow-y-auto pr-1 text-xs">
                      {selectedCall.transcript.map((turn, index) => (
                        <div key={index} className="rounded border bg-muted/30 px-3 py-2">
                          <span className="font-semibold">{turn.speaker}: </span>
                          <span>{turn.text}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                ) : null}
              </>
            ) : (
              <EmptyState
                Icon={Sparkles}
                title="Select a completed call"
                subtitle="Choose an archived call on the left to inspect its Firestore transcript bundle and Vertex AI Gemini QA Judge evaluation."
              />
            )}
          </section>
        </div>
      )}
    </section>
  );
}
