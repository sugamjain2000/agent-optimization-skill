import { useState, type ReactNode } from "react";
import { Button } from "@/baseline/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/baseline/components/ui/dialog";
import { PanelHeader } from "../chrome/primitives";
import { tid } from "../testids";

export interface AudioRecoveryAction {
  label: "Enable audio" | "Reconnect audio";
  pending: boolean;
  onRecover(): void;
}

interface CallControlsViewProps {
  status: string;
  statusLabel?: string | undefined;
  startLabel?: string | undefined;
  onStart?: (() => void) | undefined;
  onEnd?: (() => void) | undefined;
  endPending?: boolean | undefined;
  muted?: boolean | undefined;
  onToggleMute?: (() => void) | undefined;
  error?: string | null | undefined;
  audioRecovery?: AudioRecoveryAction | undefined;
  options?: ReactNode | undefined;
  children?: ReactNode | undefined;
}

/** Shared visual controls; the host owns live or recorded behavior. */
export function CallControlsView({ status, statusLabel = "Call status", startLabel = "Start interaction", onStart, onEnd, endPending, muted, onToggleMute, error, audioRecovery, options, children }: CallControlsViewProps) {
  const [confirmingEnd, setConfirmingEnd] = useState(false);
  // The panel owns exactly one scroll container around its growing content
  // (modality and caller-audio choices, voice recovery). The Replay playback
  // strip stays OUTSIDE the scroller so its options menu — which opens upward
  // through the panel's visible overflow — is never clipped (row 52).
  return <section aria-label="Call controls" className="flex min-h-0 flex-col">
    <div className="overflow-hidden rounded-t-xl"><PanelHeader title="Call controls" dot /></div>
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="space-y-3 p-3">
        <p className="text-xs tabular-nums text-muted-foreground" aria-label={statusLabel}>{status}</p>
        {options}
        <div className="grid gap-2">
          <Button size="sm" disabled={!onStart} onClick={onStart}>{startLabel}</Button>
          <Button size="sm" disabled={!onEnd || endPending} onClick={() => setConfirmingEnd(true)}
            className="bg-destructive-container text-destructive-container-foreground hover:bg-destructive-container/80">
            {endPending ? "Ending…" : "End conversation"}
          </Button>
          {muted !== undefined ? <Button size="sm" variant="outline" disabled={!onToggleMute} onClick={onToggleMute}>{muted ? "Unmute" : "Mute"}</Button> : null}
          {audioRecovery ? <Button size="sm" variant="outline" disabled={audioRecovery.pending} onClick={audioRecovery.onRecover}>
            {audioRecovery.pending ? audioRecovery.label === "Enable audio" ? "Enabling audio…" : "Reconnecting…" : audioRecovery.label}
          </Button> : null}
        </div>
        {error ? <p role="alert" className="text-xs text-destructive">{error}</p> : null}
      </div>
    </div>
    {children ? <div data-testid={tid.replayPlayback} className="shrink-0 space-y-2 border-t p-3"><h3 className="text-xs font-semibold text-muted-foreground">Replay playback</h3>{children}</div> : null}
    <Dialog open={confirmingEnd} onOpenChange={setConfirmingEnd}>
      <DialogContent><DialogHeader><DialogTitle>End conversation?</DialogTitle><DialogDescription>This ends the interaction for both participants.</DialogDescription></DialogHeader>
        <DialogFooter><Button variant="outline" onClick={() => setConfirmingEnd(false)}>Cancel</Button><Button disabled={!onEnd || endPending} onClick={() => { setConfirmingEnd(false); onEnd?.(); }} className="bg-destructive-container text-destructive-container-foreground hover:bg-destructive-container/80">Confirm end</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  </section>;
}
