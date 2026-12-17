import { useCallback, useEffect, useRef, useState } from "react";

import {
  PresenterApiError,
  type PresenterAccessClient,
  type PresenterAuthority,
  type PresenterCallResponse,
  type PresenterSessionResponse,
} from "./presenterApi";

export type PresenterSessionPhase = "bootstrapping" | "ready" | "takeover" | "unavailable";

interface PresenterSessionState {
  phase: PresenterSessionPhase;
  session: PresenterSessionResponse | null;
  authority: PresenterAuthority | null;
  call: PresenterCallResponse | null;
  notice: string | null;
  takeOver(): Promise<void>;
  retry(): Promise<void>;
  updateCall(call: PresenterCallResponse | null): void;
}

interface PresenterSessionOptions {
  renewalMs?: number | undefined;
}

interface BootstrapReady {
  status: "ready";
  session: PresenterSessionResponse;
  authority: PresenterAuthority;
  call: PresenterCallResponse | null;
}

interface BootstrapTakeover {
  status: "takeover";
  session: PresenterSessionResponse;
  notice: string;
}

type BootstrapResult = BootstrapReady | BootstrapTakeover;

const DEFAULT_RENEWAL_MS = 15_000;

function isMissingSession(error: unknown): boolean {
  return error instanceof PresenterApiError && error.status === 404;
}

function isControllerConflict(error: unknown): boolean {
  return error instanceof PresenterApiError && error.status === 409;
}

function safeMessage(error: unknown): string {
  return error instanceof PresenterApiError
    ? error.message
    : "The protected presenter runtime is unavailable. Try again when the service is ready.";
}

export function usePresenterSession(
  client: PresenterAccessClient,
  options: PresenterSessionOptions = {},
): PresenterSessionState {
  const renewalMs = options.renewalMs ?? DEFAULT_RENEWAL_MS;
  const [phase, setPhase] = useState<PresenterSessionPhase>("bootstrapping");
  const [session, setSession] = useState<PresenterSessionResponse | null>(null);
  const [authority, setAuthority] = useState<PresenterAuthority | null>(null);
  const [call, setCall] = useState<PresenterCallResponse | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const bootstrapRef = useRef<Promise<BootstrapResult> | null>(null);
  const mountedRef = useRef(false);
  const leaseExpiresAtRef = useRef<number>(0);

  const bootstrap = useCallback((): Promise<BootstrapResult> => {
    if (bootstrapRef.current !== null) return bootstrapRef.current;
    const operation = (async (): Promise<BootstrapResult> => {
      await client.primeBrowser();
      let restored: PresenterSessionResponse;
      let created = false;
      try {
        restored = await client.recoverSession();
      } catch (error) {
        if (!isMissingSession(error)) throw error;
        restored = await client.createSession();
        created = true;
      }

      let activeAuthority: PresenterAuthority;
      if (created) {
        activeAuthority = {
          controllerId: client.controllerId,
          epoch: restored.controllerEpoch,
        };
        const expires = new Date(restored.controllerLeaseExpiresAt).getTime();
        leaseExpiresAtRef.current = Number.isFinite(expires) ? expires : Date.now() + 30_000;
      } else {
        try {
          const controller = await client.claimController(false);
          activeAuthority = {
            controllerId: client.controllerId,
            epoch: controller.epoch,
          };
          const expires = new Date(controller.leaseExpiresAt).getTime();
          leaseExpiresAtRef.current = Number.isFinite(expires) ? expires : Date.now() + 30_000;
        } catch (error) {
          if (isControllerConflict(error)) {
            return {
              status: "takeover",
              session: restored,
              notice: safeMessage(error),
            };
          }
          throw error;
        }
      }
      return {
        status: "ready",
        session: restored,
        authority: activeAuthority,
        call: await client.getCurrentCall(activeAuthority),
      };
    })();
    bootstrapRef.current = operation;
    return operation;
  }, [client]);

  const applyBootstrap = useCallback(async () => {
    setPhase("bootstrapping");
    setNotice(null);
    try {
      const result = await bootstrap();
      if (!mountedRef.current) return;
      setSession(result.session);
      if (result.status === "takeover") {
        setAuthority(null);
        setCall(null);
        setNotice(result.notice);
        setPhase("takeover");
        return;
      }
      setAuthority(result.authority);
      setCall(result.call);
      setPhase("ready");
    } catch (error) {
      if (!mountedRef.current) return;
      setAuthority(null);
      setCall(null);
      setNotice(safeMessage(error));
      setPhase("unavailable");
    }
  }, [bootstrap]);

  useEffect(() => {
    mountedRef.current = true;
    void applyBootstrap();
    return () => {
      mountedRef.current = false;
    };
  }, [applyBootstrap]);

  useEffect(() => {
    if (phase !== "ready" || authority === null) return;
    let active = true;
    let timer: number | null = null;
    const renew = async () => {
      try {
        const controller = await client.claimController(false);
        if (!mountedRef.current) return;
        const expires = new Date(controller.leaseExpiresAt).getTime();
        leaseExpiresAtRef.current = Number.isFinite(expires) ? expires : Date.now() + 30_000;
        setAuthority({ controllerId: client.controllerId, epoch: controller.epoch });
        setNotice(null);
      } catch (error) {
        if (!mountedRef.current) return;
        if (isControllerConflict(error)) {
          setAuthority(null);
          setNotice(safeMessage(error));
          setPhase("takeover");
          return;
        }
        if (Date.now() < leaseExpiresAtRef.current) {
          setNotice(safeMessage(error));
          if (active && mountedRef.current) {
            timer = window.setTimeout(() => void renew(), renewalMs);
          }
          return;
        }
        setAuthority(null);
        setNotice(safeMessage(error));
        setPhase("unavailable");
        return;
      }
      if (active && mountedRef.current) {
        timer = window.setTimeout(() => void renew(), renewalMs);
      }
    };
    timer = window.setTimeout(() => void renew(), renewalMs);
    return () => {
      active = false;
      if (timer !== null) window.clearTimeout(timer);
    };
  }, [authority, client, phase, renewalMs]);

  const takeOver = useCallback(async () => {
    if (session === null) return;
    setPhase("bootstrapping");
    setNotice(null);
    try {
      const controller = await client.claimController(true);
      const expires = new Date(controller.leaseExpiresAt).getTime();
      leaseExpiresAtRef.current = Number.isFinite(expires) ? expires : Date.now() + 30_000;
      const activeAuthority = {
        controllerId: client.controllerId,
        epoch: controller.epoch,
      };
      const restoredCall = await client.getCurrentCall(activeAuthority);
      if (!mountedRef.current) return;
      setAuthority(activeAuthority);
      setCall(restoredCall);
      setPhase("ready");
    } catch (error) {
      if (!mountedRef.current) return;
      setAuthority(null);
      setNotice(safeMessage(error));
      setPhase(isControllerConflict(error) ? "takeover" : "unavailable");
    }
  }, [client, session]);

  const retry = useCallback(async () => {
    bootstrapRef.current = null;
    await applyBootstrap();
  }, [applyBootstrap]);

  return {
    phase,
    session,
    authority,
    call,
    notice,
    takeOver,
    retry,
    updateCall: setCall,
  };
}
