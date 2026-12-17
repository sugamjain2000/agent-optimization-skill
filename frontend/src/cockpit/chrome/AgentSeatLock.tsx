import { ShieldCheck } from "lucide-react";

import { Button } from "@/baseline/components/ui/button";

import { panelClass } from "./primitives";

interface AgentSeatLockProps {
  phase: "bootstrapping" | "takeover" | "unavailable";
  notice?: string | null | undefined;
  onTakeOver?: (() => void | Promise<void>) | undefined;
  onRetry?: (() => void | Promise<void>) | undefined;
  takeOverLabel?: string | undefined;
  retryLabel?: string | undefined;
  replayHref?: string | undefined;
  pending?: boolean | undefined;
}

/**
 * Protected presenter / Agent Desktop seat-conflict and connection-recovery
 * boundary card. Surfaces a clear 1-click "Use Here Instead" takeover action
 * when another browser tab holds the active controller lease.
 */
export function AgentSeatLock({
  phase,
  notice,
  onTakeOver,
  onRetry,
  takeOverLabel = "Use Here Instead",
  retryLabel = "Retry protected connection",
  replayHref = "/replay.html",
  pending = false,
}: AgentSeatLockProps) {
  const takeover = phase === "takeover";
  const unavailable = phase === "unavailable";
  const heading = takeover
    ? "Presenter open in another tab"
    : unavailable
      ? "Protected presenter unavailable"
      : "Connecting protected presenter";
  const description =
    notice ??
    (takeover
      ? "Your account already has an active presenter tab open. Continue in the original tab, or click Use Here Instead to move your session to this tab."
      : "Restoring the signed browser session and presenter controller.");

  return (
    <main className="grid h-dvh place-items-center bg-muted p-6">
      <section
        aria-label="Agent seat"
        aria-live="polite"
        data-testid="agent-seat-lock"
        className={`${panelClass} w-full max-w-lg p-6`}
      >
        <ShieldCheck className="mb-4 size-7 text-primary" aria-hidden="true" />
        <h1 className="text-lg font-semibold">{heading}</h1>
        <p
          className="mt-2 text-sm text-muted-foreground"
          role={unavailable ? "alert" : "status"}
        >
          {description}
        </p>
        {takeover || unavailable ? (
          <div className="mt-5 flex flex-wrap items-center gap-2">
            {takeover && onTakeOver ? (
              <Button disabled={pending} onClick={() => void onTakeOver()}>
                {takeOverLabel}
              </Button>
            ) : null}
            {onRetry ? (
              <Button
                disabled={pending}
                variant={takeover ? "outline" : "outline"}
                onClick={() => void onRetry()}
              >
                {takeover ? "Retry" : retryLabel}
              </Button>
            ) : null}
          </div>
        ) : null}
        {replayHref ? (
          <>
            <p className="mt-5 text-sm">
              <a
                className="text-primary underline underline-offset-4"
                href={replayHref}
                target="_blank"
                rel="noopener noreferrer"
              >
                Open Companion Replay in a separate tab
              </a>
            </p>
            <p className="mt-1 text-xs text-muted-foreground">
              Scripted playback. This presenter stays open while its connection is restored.
            </p>
          </>
        ) : null}
      </section>
    </main>
  );
}
