import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
  disposePreparedVoiceMedia,
  retainPreparedVoiceMedia,
} from "../../media/preparedMedia";
import { preflightVoiceMedia, type VoiceResourcePort } from "../../media/VoiceMediaResources";
import {
  createActionId,
  createRoomAccessClient,
  type CallResponse,
  type ControllerAuthority,
  type PresenceResponse,
  type PublicAccessResponse,
  type RoomAccessClient,
  type RoomRole,
  type SessionResponse, TAB_CONTROLLER_STORAGE_KEY } from "./roomApi";

type EntryPhase = "disabled" | "loading" | "idle" | "joined" | "conflict" | "unavailable";

interface RoomNotice {
  code: string;
  message: string;
}

interface RoomEntryState {
  phase: EntryPhase;
  access: PublicAccessResponse | null;
  session: SessionResponse | null;
  authority: ControllerAuthority | null;
  presence: PresenceResponse | null;
  call: CallResponse | null;
  notice: RoomNotice | null;
  actionPending: boolean;
}

export interface RoomEntryController extends RoomEntryState {
  retry(): Promise<void>;
  join(role: RoomRole): Promise<void>;
  takeOver(): Promise<void>;
  leave(): Promise<void>;
  setAvailable(available: boolean): Promise<void>;
  startChat(): Promise<void>;
  startVoice(): Promise<void>;
  acceptCall(): Promise<void>;
  declineCall(): Promise<void>;
  endCall(): Promise<void>;
  resetCall(): Promise<void>;
}

interface UseRoomEntryOptions {
  enabled: boolean;
  client?: RoomAccessClient;
}

const PUBLIC_POLL_MS = 5_000;
const CONTROLLER_RENEW_MS = 15_000;
const PRESENCE_HEARTBEAT_MS = 15_000;
const HEARTBEAT_PRESENCE_STATES = new Set(["available", "reserved", "active"]);
const CALL_POLL_MS = 2_000;
const ACCEPTED_CALL_STATES = new Set<CallResponse["state"]>(["active", "reconnecting", "complete", "failed"]);
const TERMINAL_CALL_STATES = new Set<CallResponse["state"]>(["declined", "expired", "failed", "complete"]);
const MEDIA_HANDOFF_CALL_STATES = new Set<CallResponse["state"]>(["connecting", "active", "reconnecting"]);
type CallAction = "start" | "accept" | "decline" | "end" | "reset";
type VoiceCallAction = Extract<CallAction, "start" | "accept">;

interface PendingVoiceAction {
  action: VoiceCallAction;
  offeredCallId: string | null;
  resources: VoiceResourcePort;
}

function errorNotice(error: unknown): RoomNotice {
  if (typeof error === "object" && error !== null) {
    const candidate = error as { code?: unknown; message?: unknown };
    if (typeof candidate.code === "string" && typeof candidate.message === "string") {
      return { code: candidate.code, message: candidate.message };
    }
  }
  return { code: "ROOM_UNAVAILABLE", message: "The signed room is unavailable. Try again." };
}

function voiceMediaNotice(): RoomNotice {
  return {
    code: "VOICE_MEDIA_UNAVAILABLE",
    message: "Microphone access is required before starting or accepting a voice call.",
  };
}

function errorCode(error: unknown): string | null {
  if (typeof error !== "object" || error === null) return null;
  const code = (error as { code?: unknown }).code;
  return typeof code === "string" ? code : null;
}

function errorStatus(error: unknown): number | null {
  if (typeof error !== "object" || error === null) return null;
  const status = (error as { status?: unknown }).status;
  return typeof status === "number" ? status : null;
}

function outcomeMayBeUnknown(error: unknown): boolean {
  const status = errorStatus(error);
  return status === null || status === 0 || status >= 500;
}

function canRecoverSession(error: unknown): boolean {
  return new Set(["SESSION_REQUIRED", "SESSION_EXPIRED"]).has(errorCode(error) ?? "");
}

export function isControlConflict(error: unknown): boolean {
  return new Set(["SESSION_CONTROLLED_ELSEWHERE", "STALE_CONTROLLER"]).has(errorCode(error) ?? "");
}

function initialState(enabled: boolean): RoomEntryState {
  return {
    phase: enabled ? "loading" : "disabled",
    access: null,
    session: null,
    authority: null,
    presence: null,
    call: null,
    notice: null,
    actionPending: false,
  };
}

export function useRoomEntry({ enabled, client: suppliedClient }: UseRoomEntryOptions): RoomEntryController {
  const generatedClient = useMemo(() => suppliedClient ?? createRoomAccessClient({ controllerStorageKey: TAB_CONTROLLER_STORAGE_KEY }), [suppliedClient]);
  const [state, setState] = useState<RoomEntryState>(() => initialState(enabled));
  const mounted = useRef(true);
  const bootstrapStarted = useRef(false);
  const refreshInFlight = useRef(false);
  const renewInFlight = useRef(false);
  const heartbeatInFlight = useRef(false);
  const callRefreshInFlight = useRef(false);
  const authorityRef = useRef<ControllerAuthority | null>(null);
  const pendingJoinRef = useRef<{ role: RoomRole; idempotencyKey: string } | null>(null);
  const pendingPresenceRef = useRef<{ state: "offline" | "available"; idempotencyKey: string } | null>(null);
  const pendingCallActionsRef = useRef<Partial<Record<CallAction, { callId: string | null; idempotencyKey: string }>>>({});
  const pendingVoiceActionRef = useRef<PendingVoiceAction | null>(null);

  const disposePendingVoiceAction = useCallback(async () => {
    const pending = pendingVoiceActionRef.current;
    pendingVoiceActionRef.current = null;
    await pending?.resources.close();
  }, []);

  const reconcilePendingVoiceAction = useCallback(async (call: CallResponse) => {
    const pending = pendingVoiceActionRef.current;
    if (pending === null) return;
    const exactCall = pending.action === "start" || pending.offeredCallId === call.callId;
    const canHandoff = exactCall
      && call.modality === "voice"
      && MEDIA_HANDOFF_CALL_STATES.has(call.state);
    if (canHandoff) {
      const role: RoomRole = pending.action === "start" ? "caller" : "agent";
      await retainPreparedVoiceMedia(call.callId, role, pending.resources);
      if (pendingVoiceActionRef.current === pending) {
        pendingVoiceActionRef.current = null;
        delete pendingCallActionsRef.current[pending.action];
      }
      return;
    }
    const incompatible = !exactCall
      || call.modality !== "voice"
      || TERMINAL_CALL_STATES.has(call.state);
    if (incompatible) {
      delete pendingCallActionsRef.current[pending.action];
      await disposePendingVoiceAction();
    }
  }, [disposePendingVoiceAction]);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      void disposePendingVoiceAction();
    };
  }, [disposePendingVoiceAction]);

  useEffect(() => {
    authorityRef.current = state.authority;
  }, [state.authority]);

  useEffect(() => {
    const pending = pendingVoiceActionRef.current;
    if (pending === null) return;
    const lostAuthority = state.phase !== "joined" || state.authority === null;
    if (lostAuthority) void disposePendingVoiceAction();
  }, [disposePendingVoiceAction, state.authority, state.phase]);

  const applySession = useCallback(async (session: SessionResponse, reclaimAttempted = false) => {
    if (!mounted.current) return;
    if (!session.controller.controlledByThisTab) {
      // "Not this tab" also covers our own lease having lapsed (a reload, or
      // a tab hidden past the browser's timer throttling): the server still
      // holds our persisted controller id and renews it without a take-over.
      // Try that once before showing Tab Recovery; a genuine other-tab
      // controller answers 409 and lands in the conflict state below.
      if (!reclaimAttempted) {
        const reclaimed = await generatedClient.claimController(false)
          .then(() => generatedClient.getCurrentSession())
          .catch((): SessionResponse | null => null);
        if (!mounted.current) return;
        if (reclaimed !== null) {
          await applySession(reclaimed, true);
          return;
        }
      }
      authorityRef.current = null;
      setState(current => ({
        ...current,
        phase: "conflict",
        session,
        authority: null,
        presence: null,
        call: null,
        notice: {
          code: "SESSION_CONTROLLED_ELSEWHERE",
          message: "This seat is active in another tab. Return there or explicitly take over here.",
        },
      }));
      return;
    }
    const authority = { controllerId: generatedClient.controllerId, epoch: session.controller.epoch };
    authorityRef.current = authority;
    let call: CallResponse | null = null;
    let notice: RoomNotice | null = null;
    if (session.activeCallId !== null) {
      try {
        call = await generatedClient.getCall(session.activeCallId, authority);
      } catch (error) {
        if (!mounted.current) return;
        notice = errorNotice(error);
      }
    } else if (session.role === "agent") {
      try {
        call = await generatedClient.getCurrentOffer(authority);
      } catch (error) {
        if (!mounted.current) return;
        notice = errorNotice(error);
      }
    }
    if (call !== null) await reconcilePendingVoiceAction(call);
    if (!mounted.current) return;
    setState(current => ({
      ...current,
      phase: "joined",
      session,
      authority,
      call,
      notice: notice ?? (pendingPresenceRef.current === null ? null : current.notice),
      actionPending: false,
    }));
  }, [generatedClient, reconcilePendingVoiceAction]);

  const bootstrap = useCallback(async () => {
    if (!enabled) return;
    setState(current => ({ ...current, phase: "loading", notice: null, actionPending: false }));
    try {
      const access = await generatedClient.getPublicAccess();
      if (!mounted.current) return;
      setState(current => ({ ...current, access }));
      try {
        const session = await generatedClient.getCurrentSession();
        await applySession(session);
      } catch (currentError) {
        if (!canRecoverSession(currentError)) throw currentError;
        try {
          const recovered = await generatedClient.recoverSession();
          await applySession(recovered);
        } catch (recoverError) {
          if (!canRecoverSession(recoverError)) throw recoverError;
          if (!mounted.current) return;
          authorityRef.current = null;
          setState(current => ({
            ...current,
            phase: "idle",
            session: null,
            authority: null,
            presence: null,
            call: null,
            notice: errorCode(currentError) === "SESSION_EXPIRED"
              ? { code: "SESSION_EXPIRED", message: "Your previous session ended. Join the room again." }
              : null,
          }));
        }
      }
    } catch (error) {
      if (!mounted.current) return;
      authorityRef.current = null;
      setState(current => ({
        ...current,
        phase: isControlConflict(error) && current.session !== null ? "conflict" : "unavailable",
        authority: null,
        notice: errorNotice(error),
        actionPending: false,
      }));
    }
  }, [applySession, enabled, generatedClient]);

  useEffect(() => {
    if (!enabled || bootstrapStarted.current) return;
    bootstrapStarted.current = true;
    void bootstrap();
  }, [bootstrap]);

  const refreshPublic = useCallback(async () => {
    if (refreshInFlight.current) return;
    refreshInFlight.current = true;
    try {
      const access = await generatedClient.getPublicAccess();
      if (mounted.current) setState(current => ({ ...current, access }));
    } catch (error) {
      if (mounted.current) setState(current => ({ ...current, notice: errorNotice(error) }));
    } finally {
      refreshInFlight.current = false;
    }
  }, [generatedClient]);

  useEffect(() => {
    if (!enabled || state.phase === "loading") return;
    const timer = window.setInterval(() => void refreshPublic(), PUBLIC_POLL_MS);
    return () => window.clearInterval(timer);
  }, [enabled, refreshPublic, state.phase]);

  useEffect(() => {
    if (!enabled) return;
    const release = () => {
      const authority = authorityRef.current;
      if (authority === null) return;
      void generatedClient.releaseController(authority).catch(() => {
        // Page teardown is best effort; the server lease remains the recovery fence.
      });
    };
    window.addEventListener("pagehide", release);
    return () => window.removeEventListener("pagehide", release);
  }, [enabled, generatedClient]);

  // Claims (or renews) the controller lease and folds the resulting
  // authority/epoch into state. Shared by the periodic renew, the
  // visibility/focus catch-up, and the conflict-retry path below, so a
  // successful claim always lands in the same place. Throws on failure so
  // callers can distinguish "renewed" from "still conflicted".
  const claimAuthority = useCallback(async (): Promise<ControllerAuthority> => {
    const controller = await generatedClient.claimController(false);
    const authority = { controllerId: generatedClient.controllerId, epoch: controller.epoch };
    if (mounted.current) {
      authorityRef.current = authority;
      setState(current => current.session === null ? current : {
        ...current,
        authority,
        session: {
          ...current.session,
          controller: {
            controlledByThisTab: true,
            epoch: controller.epoch,
            leaseExpiresAt: controller.leaseExpiresAt,
          },
        },
      });
    }
    return authority;
  }, [generatedClient]);

  // The interval body, factored out so a tab that was hidden/occluded past
  // the browser's intensive-timer throttling can catch up immediately on
  // visibilitychange/focus instead of waiting for the next throttled tick.
  const renewController = useCallback(() => {
    if (renewInFlight.current || !mounted.current) return;
    if (state.phase !== "joined" || state.authority === null) return;
    renewInFlight.current = true;
    void (async () => {
      try {
        await claimAuthority();
        if (!mounted.current) return;
        await applySession(await generatedClient.getCurrentSession());
      } catch (error) {
        if (!mounted.current) return;
        if (isControlConflict(error)) authorityRef.current = null;
        setState(current => ({
          ...current,
          phase: isControlConflict(error) ? "conflict" : current.phase,
          authority: isControlConflict(error) ? null : current.authority,
          notice: errorNotice(error),
        }));
      } finally {
        renewInFlight.current = false;
      }
    })();
  }, [applySession, claimAuthority, generatedClient, state.authority, state.phase]);

  useEffect(() => {
    if (!enabled || state.phase !== "joined" || state.authority === null) return;
    const timer = window.setInterval(renewController, CONTROLLER_RENEW_MS);
    return () => window.clearInterval(timer);
  }, [enabled, renewController, state.authority, state.phase]);

  useEffect(() => {
    if (!enabled) return;
    const handleVisibilityChange = () => {
      if (document.visibilityState === "visible") renewController();
    };
    const handleFocus = () => renewController();
    document.addEventListener("visibilitychange", handleVisibilityChange);
    window.addEventListener("focus", handleFocus);
    return () => {
      document.removeEventListener("visibilitychange", handleVisibilityChange);
      window.removeEventListener("focus", handleFocus);
    };
  }, [enabled, renewController]);

  // Fires one heartbeat outside the regular interval below. Shared by the
  // periodic timer (while presence is locally known to be available) and the
  // offer poll's stale-reserved catch-up (REQ-G7): both just need the same
  // "ask the server, fold in whatever presence comes back" behavior.
  const runHeartbeat = useCallback(() => {
    if (heartbeatInFlight.current) return;
    const authority = authorityRef.current;
    if (authority === null) return;
    heartbeatInFlight.current = true;
    void generatedClient.heartbeatPresence(authority).then(
      presence => {
        if (mounted.current) setState(current => ({ ...current, presence }));
      },
      error => {
        if (mounted.current) setState(current => ({ ...current, presence: null, notice: errorNotice(error) }));
      },
    ).finally(() => {
      heartbeatInFlight.current = false;
    });
  }, [generatedClient]);

  // The seat is occupied while available, reserved by an offer, or on a call:
  // all three are liveness, so the lease is renewed through all of them. Stopping
  // at "reserved" let a 45s lease lapse under a longer offer, so the expiry
  // found nothing to restore and the Agent came back offline (REQ-G7).
  useEffect(() => {
    if (!enabled || state.authority === null || !HEARTBEAT_PRESENCE_STATES.has(state.presence?.state ?? "")) return;
    const timer = window.setInterval(runHeartbeat, PRESENCE_HEARTBEAT_MS);
    return () => window.clearInterval(timer);
  }, [enabled, runHeartbeat, state.authority, state.presence?.state]);

  const refreshCall = useCallback(async () => {
    if (callRefreshInFlight.current || state.authority === null || state.session === null) return;
    const pendingCallerStart = state.call === null
      && state.session.role === "caller"
      && pendingVoiceActionRef.current?.action === "start";
    if (state.call === null && state.session.role !== "agent" && !pendingCallerStart) return;
    callRefreshInFlight.current = true;
    try {
      if (pendingCallerStart) {
        await applySession(await generatedClient.getCurrentSession());
        return;
      }
      const isOfferPoll = state.call === null && state.session.role === "agent";
      const call = state.call === null
        ? isOfferPoll ? await generatedClient.getCurrentOffer(state.authority) : null
        : await generatedClient.getCall(state.call.callId, state.authority);
      if (!mounted.current) return;
      if (call !== null) {
        await reconcilePendingVoiceAction(call);
        if (call.state !== "offering") delete pendingCallActionsRef.current.start;
        if (ACCEPTED_CALL_STATES.has(call.state)) {
          delete pendingCallActionsRef.current.accept;
        }
      } else if (isOfferPoll && state.presence?.state === "reserved") {
        // The offer already resolved (expired/declined) server-side and, per
        // REQ-G7, a live lease means the server put presence straight back to
        // available — but the browser's last known presence is still the
        // stale "reserved" from before the offer ended. One heartbeat now
        // picks that up instead of waiting on the (paused) presence timer.
        runHeartbeat();
      }
      setState(current => ({ ...current, call, notice: null }));
    } catch (error) {
      if (mounted.current) setState(current => ({ ...current, notice: errorNotice(error) }));
    } finally {
      callRefreshInFlight.current = false;
    }
  }, [applySession, generatedClient, reconcilePendingVoiceAction, runHeartbeat, state.authority, state.call, state.presence?.state, state.session]);

  useEffect(() => {
    if (!enabled || state.phase !== "joined" || state.authority === null || state.session === null) return;
    const terminal = state.call !== null && TERMINAL_CALL_STATES.has(state.call.state);
    const pendingCallerStart = state.call === null
      && state.session.role === "caller"
      && pendingVoiceActionRef.current?.action === "start";
    if (terminal || (state.call === null && state.session.role !== "agent" && !pendingCallerStart)) return;
    const timer = window.setInterval(() => void refreshCall(), CALL_POLL_MS);
    return () => window.clearInterval(timer);
  }, [enabled, refreshCall, state.actionPending, state.authority, state.call, state.phase, state.session]);

  const join = useCallback(async (role: RoomRole) => {
    if (state.access === null || state.actionPending) return;
    if (pendingJoinRef.current !== null && pendingJoinRef.current.role !== role) {
      setState(current => ({
        ...current,
        notice: {
          code: "JOIN_OUTCOME_UNKNOWN",
          message: `The ${pendingJoinRef.current?.role ?? "previous"} join is still being reconciled. Retry that seat.`,
        },
      }));
      return;
    }
    const pending = pendingJoinRef.current ?? { role, idempotencyKey: createActionId("join") };
    pendingJoinRef.current = pending;
    setState(current => ({ ...current, actionPending: true, notice: null }));
    try {
      const session = await generatedClient.join(role, state.access, pending.idempotencyKey);
      pendingJoinRef.current = null;
      await applySession(session);
    } catch (error) {
      try {
        await generatedClient.recoverSession();
        const recovered = await generatedClient.getCurrentSession();
        pendingJoinRef.current = null;
        await applySession(recovered);
        return;
      } catch {
        if (!outcomeMayBeUnknown(error)) pendingJoinRef.current = null;
      }
      if (mounted.current) setState(current => ({ ...current, actionPending: false, notice: errorNotice(error) }));
      await refreshPublic();
    }
  }, [applySession, generatedClient, refreshPublic, state.access, state.actionPending]);

  const takeOver = useCallback(async () => {
    if (state.session === null || state.actionPending) return;
    setState(current => ({ ...current, actionPending: true, notice: null }));
    try {
      await generatedClient.claimController(true);
      await applySession(await generatedClient.getCurrentSession());
    } catch (error) {
      if (mounted.current) setState(current => ({ ...current, actionPending: false, notice: errorNotice(error) }));
    }
  }, [applySession, generatedClient, state.actionPending, state.session]);

  const leave = useCallback(async () => {
    if (state.authority === null || state.actionPending) return;
    setState(current => ({ ...current, actionPending: true, notice: null }));
    try {
      await disposePendingVoiceAction();
      if (state.call?.modality === "voice" && state.session !== null) {
        await disposePreparedVoiceMedia(state.call.callId, state.session.role);
      }
      await generatedClient.leaveSession(state.authority);
      const access = await generatedClient.getPublicAccess();
      if (!mounted.current) return;
      authorityRef.current = null;
      pendingPresenceRef.current = null;
      setState({
        phase: "idle",
        access,
        session: null,
        authority: null,
        presence: null,
        call: null,
        notice: null,
        actionPending: false,
      });
    } catch (error) {
      if (mounted.current) setState(current => ({ ...current, actionPending: false, notice: errorNotice(error) }));
    }
  }, [disposePendingVoiceAction, generatedClient, state.actionPending, state.authority, state.call, state.session]);

  const setAvailable = useCallback(async (available: boolean) => {
    if (state.authority === null || state.session?.role !== "agent" || state.actionPending) return;
    const target = available ? "available" : "offline";
    if (pendingPresenceRef.current !== null && pendingPresenceRef.current.state !== target) {
      setState(current => ({
        ...current,
        notice: {
          code: "PRESENCE_OUTCOME_UNKNOWN",
          message: "The previous availability change is still being reconciled. Retry the same action.",
        },
      }));
      return;
    }
    const pending = pendingPresenceRef.current ?? { state: target, idempotencyKey: createActionId("presence") };
    pendingPresenceRef.current = pending;
    setState(current => ({ ...current, actionPending: true, notice: null }));
    try {
      const presence = await generatedClient.setPresence(
        target,
        state.authority,
        pending.idempotencyKey,
      );
      pendingPresenceRef.current = null;
      if (mounted.current) setState(current => ({ ...current, presence, actionPending: false }));
    } catch (error) {
      if (!outcomeMayBeUnknown(error)) pendingPresenceRef.current = null;
      if (mounted.current) setState(current => ({ ...current, actionPending: false, notice: errorNotice(error) }));
    }
  }, [generatedClient, state.actionPending, state.authority, state.session?.role]);

  const runCallAction = useCallback(async (
    action: CallAction,
    callId: string | null,
    invoke: (idempotencyKey: string, authority: ControllerAuthority) => Promise<CallResponse>,
    options?: {
      beforeCommit?: (call: CallResponse) => Promise<void>;
      onFailure?: (error: unknown, ambiguous: boolean) => Promise<void>;
      refreshOnFailure?: boolean;
    },
  ) => {
    const authority = state.authority;
    if (state.actionPending || authority === null) return;
    const existing = pendingCallActionsRef.current[action];
    if (existing !== undefined && existing.callId !== callId) {
      setState(current => ({
        ...current,
        notice: {
          code: "CALL_ACTION_OUTCOME_UNKNOWN",
          message: "The previous call action is still being reconciled.",
        },
      }));
      return;
    }
    const pending = existing ?? { callId, idempotencyKey: createActionId(action) };
    pendingCallActionsRef.current[action] = pending;
    setState(current => ({ ...current, actionPending: true, notice: null }));
    const commit = async (call: CallResponse) => {
      await options?.beforeCommit?.(call);
      delete pendingCallActionsRef.current[action];
      if (!mounted.current) return;
      setState(current => ({ ...current, call, actionPending: false, notice: null }));
    };
    try {
      await commit(await invoke(pending.idempotencyKey, authority));
    } catch (error) {
      // A stale lease surfaces as a control conflict even though this tab
      // is still the rightful holder (see the module-level renew comment).
      // Reclaim once and retry the same request with the same idempotency
      // key before falling back to the conflict notice.
      let failure: unknown = error;
      if (isControlConflict(error)) {
        const reclaimed = await claimAuthority().catch(() => null);
        if (reclaimed !== null) {
          try {
            await commit(await invoke(pending.idempotencyKey, reclaimed));
            return;
          } catch (retryError) {
            failure = retryError;
          }
        }
      }
      const ambiguous = outcomeMayBeUnknown(failure);
      if (!ambiguous) delete pendingCallActionsRef.current[action];
      await options?.onFailure?.(failure, ambiguous);
      if (mounted.current) setState(current => ({ ...current, actionPending: false, notice: errorNotice(failure) }));
      if (options?.refreshOnFailure !== false) await refreshCall();
    }
  }, [claimAuthority, refreshCall, state.actionPending, state.authority]);

  const runVoiceCallAction = useCallback(async (
    action: VoiceCallAction,
    offeredCallId: string | null,
    role: RoomRole,
    invoke: (idempotencyKey: string, authority: ControllerAuthority) => Promise<CallResponse>,
  ) => {
    if (state.actionPending) return;
    const existing = pendingVoiceActionRef.current;
    if (existing !== null && (existing.action !== action || existing.offeredCallId !== offeredCallId)) {
      setState(current => ({
        ...current,
        notice: {
          code: "VOICE_CALL_OUTCOME_UNKNOWN",
          message: "The previous voice call action is still being reconciled.",
        },
      }));
      return;
    }

    setState(current => ({ ...current, actionPending: true, notice: null }));
    let pending = existing;
    if (pending === null) {
      try {
        const resources = await preflightVoiceMedia();
        if (!mounted.current) {
          await resources.close();
          return;
        }
        pending = { action, offeredCallId, resources };
        pendingVoiceActionRef.current = pending;
      } catch {
        if (mounted.current) {
          setState(current => ({ ...current, actionPending: false, notice: voiceMediaNotice() }));
        }
        return;
      }
    }

    const resources = pending.resources;
    await runCallAction(action, offeredCallId, invoke, {
      beforeCommit: async call => {
        if (!mounted.current || pendingVoiceActionRef.current?.resources !== resources) {
          throw {
            code: "VOICE_MEDIA_RELEASED",
            message: "The prepared voice connection is no longer available.",
            status: 409,
          };
        }
        if (
          call.modality !== "voice"
          || (offeredCallId !== null && call.callId !== offeredCallId)
        ) {
          throw {
            code: "CALL_STATE_CONFLICT",
            message: "The returned voice call did not match this signed offer.",
            status: 409,
          };
        }
        await retainPreparedVoiceMedia(call.callId, role, resources);
        if (pendingVoiceActionRef.current?.resources === resources) {
          pendingVoiceActionRef.current = null;
        }
      },
      onFailure: async (_error, ambiguous) => {
        if (ambiguous) return;
        if (pendingVoiceActionRef.current?.resources === resources) {
          pendingVoiceActionRef.current = null;
          await resources.close();
        }
      },
      refreshOnFailure: false,
    });
  }, [runCallAction, state.actionPending]);

  const startChat = useCallback(async () => {
    if (state.authority === null || state.session?.role !== "caller" || state.call !== null) return;
    if (pendingVoiceActionRef.current?.action === "start") {
      setState(current => ({
        ...current,
        notice: { code: "VOICE_CALL_OUTCOME_UNKNOWN", message: "Retry the previous voice call action first." },
      }));
      return;
    }
    await runCallAction("start", null, (key, authority) => generatedClient.startCall("chat", authority, key));
  }, [generatedClient, runCallAction, state.authority, state.call, state.session?.role]);

  const startVoice = useCallback(async () => {
    if (state.authority === null || state.session?.role !== "caller" || state.call !== null) return;
    await runVoiceCallAction(
      "start",
      null,
      "caller",
      (key, authority) => generatedClient.startCall("voice", authority, key),
    );
  }, [generatedClient, runVoiceCallAction, state.authority, state.call, state.session?.role]);

  const acceptCall = useCallback(async () => {
    if (state.authority === null || state.session?.role !== "agent" || state.call === null) return;
    const callId = state.call.callId;
    if (state.call.modality === "voice") {
      await runVoiceCallAction(
        "accept",
        callId,
        "agent",
        (key, authority) => generatedClient.acceptCall(callId, authority, key),
      );
      return;
    }
    await runCallAction("accept", callId, (key, authority) => generatedClient.acceptCall(callId, authority, key));
  }, [generatedClient, runCallAction, runVoiceCallAction, state.authority, state.call, state.session?.role]);

  const declineCall = useCallback(async () => {
    if (state.authority === null || state.session?.role !== "agent" || state.call === null) return;
    const callId = state.call.callId;
    await runCallAction("decline", callId, (key, authority) => generatedClient.declineCall(callId, authority, key));
  }, [generatedClient, runCallAction, state.authority, state.call, state.session?.role]);

  const endCall = useCallback(async () => {
    if (state.authority === null || state.call === null) return;
    const callId = state.call.callId;
    await runCallAction("end", callId, (key, authority) => generatedClient.endCall(callId, authority, key));
  }, [generatedClient, runCallAction, state.authority, state.call]);

  const resetCall = useCallback(async () => {
    if (state.authority === null || state.call === null) return;
    const callId = state.call.callId;
    await runCallAction("reset", callId, (key, authority) => generatedClient.resetCall(callId, authority, key));
  }, [generatedClient, runCallAction, state.authority, state.call]);

  return {
    ...state,
    retry: bootstrap,
    join,
    takeOver,
    leave,
    setAvailable,
    startChat,
    startVoice,
    acceptCall,
    declineCall,
    endCall,
    resetCall,
  };
}
