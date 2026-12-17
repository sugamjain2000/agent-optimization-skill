import { Headphones, Radio, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";

import { Button, buttonVariants } from "@/baseline/components/ui/button";
import { cn } from "@/baseline/lib/utils";

import type { CustomerContext } from "../../cockpit/crm/CrmPanelView";
import { DisclaimerView } from "../../cockpit/chrome/DisclaimerView";
import { EmptyState } from "../../cockpit/chrome/primitives";
import type { GuidedDemoScript } from "../../demo-mode/recordingScript";
import type { RoomAccessClient } from "../paired/roomApi";
import { RecordingPlayerView } from "./RecordingPlayer";
import { ServingRevisionLabel } from "../ServingRevisionLabel";
import { GuidedLiveSeat } from "./GuidedLiveSeat";
import { useGuidedDemo } from "./useGuidedDemo";
import { useRecordingScript } from "./useRecordingScript";

/** Owns the replay's position across the "Go live" toggle: `useGuidedDemo`
 * stays mounted (its checkpoint index intact) while `live` only switches
 * which pane is rendered, so "Back to walkthrough" resumes at the same
 * checkpoint it left. */
function GuidedDemoHost({ script, liveClient, customer, disclaimer }: { script: GuidedDemoScript; liveClient?: RoomAccessClient | undefined; customer: CustomerContext; disclaimer: string }) {
  const demo = useGuidedDemo(script);
  const [live, setLive] = useState(false);

  if (live) return <GuidedLiveSeat onBack={() => setLive(false)} client={liveClient} />;

  return <RecordingPlayerView playback={demo} customer={customer} customerVisible
    header={<div />} footer={<footer className="border-t bg-card px-4 py-1.5 text-overline text-muted-foreground"><DisclaimerView disclaimer={disclaimer} /></footer>}
    navigationExtra={<Button variant="outline" onClick={() => setLive(true)}><Radio data-icon="inline-start" aria-hidden="true" />Go live</Button>}
    controls={<div className="flex h-full flex-col gap-3 p-4">
      <h2 className="text-sm font-medium">Explore Agent Assist</h2>
      <p className="text-xs leading-5 text-muted-foreground">Follow one recorded conversation from the first suggestion to the final summary.</p>
      <p className="text-xs leading-5 text-muted-foreground">Back revisits a checkpoint. Advance reveals the next one.</p>
    </div>}
  />;
}

interface GuidedAgentAppProps {
  initialMode?: "live" | "demo" | undefined;
  /** The future paired host supplies its validated call state here. */
  liveCallBusy?: boolean | undefined;
  className?: string | undefined;
  /** Test seam: skip the `/api/v1/demo` + recording fetch entirely and
   * replay this already-compiled script. */
  script?: GuidedDemoScript | undefined;
  /** Test seam: the room client "Go live" hands to `useRoomEntry`. */
  liveClient?: RoomAccessClient | undefined;
  customer?: CustomerContext | undefined;
  disclaimer?: string | undefined;
}

function GuidedAgentAppContent({
  script: injectedScript,
  initialMode = "live",
  liveCallBusy = false,
  className,
  liveClient,
  customer = { fields: [], activity: [] },
  disclaimer = "",
  loading = false,
  error = null,
}: GuidedAgentAppProps & { loading?: boolean | undefined; error?: string | null | undefined }) {
  const script = injectedScript;

  const [mode, setMode] = useState(liveCallBusy ? "live" : initialMode);
  useEffect(() => {
    if (liveCallBusy) setMode("live");
  }, [liveCallBusy]);
  const showingDemo = mode === "demo" && !liveCallBusy;

  return (
    <div className={cn("flex h-dvh flex-col bg-muted text-foreground", className)}>
      <header className="flex h-15 shrink-0 items-center justify-between gap-4 border-b bg-card px-6">
        <div className="flex items-center gap-3">
          <Headphones className="size-5 text-primary" aria-hidden="true" />
          <h1 className="text-sm font-medium">Agent Assist</h1>
          <span className="text-xs text-muted-foreground">Agent workspace</span>
          <ServingRevisionLabel />
        </div>
        <nav aria-label="Agent workspace navigation" className="flex items-center gap-3">
          <a href="/join.html" className={buttonVariants({ variant: "ghost", size: "sm" })}>Waiting room</a>
          <Button
            role="switch"
            aria-label="Demo mode"
            aria-checked={showingDemo}
            variant={showingDemo ? "default" : "outline"}
            disabled={liveCallBusy}
            onClick={() => setMode(showingDemo ? "live" : "demo")}
          >
            <Sparkles data-icon="inline-start" />
            Demo mode {showingDemo ? "on" : "off"}
          </Button>
        </nav>
      </header>
      {showingDemo ? (
        script ? (
          <GuidedDemoHost key={`${script.packageId}:${script.golden ?? ""}`} script={script} liveClient={liveClient} customer={customer} disclaimer={disclaimer} />
        ) : loading ? (
          <div className="flex flex-1 items-center justify-center">
            <EmptyState Icon={Radio} title="Loading the recording…" subtitle="Fetching this demo's walkthrough." />
          </div>
        ) : (
          <p role="alert" className="p-6 text-sm text-destructive">{error} Check this demo's recording configuration and reload.</p>
        )
      ) : (
        <div className="flex flex-1 items-center justify-center">
          <EmptyState
            Icon={Radio}
            title={liveCallBusy ? "A live call is in progress." : "Live assistance is not connected yet."}
            subtitle={liveCallBusy ? "Finish the call before entering Demo mode." : "Turn on Demo mode to explore the Companion examples."}
          />
        </div>
      )}
    </div>
  );
}

function LoadedGuidedAgentApp(props: GuidedAgentAppProps) {
  const fetched = useRecordingScript();
  return <GuidedAgentAppContent {...props} script={fetched.script ?? undefined} loading={fetched.loading} error={fetched.error}
    customer={props.customer ?? fetched.package?.customerCard} disclaimer={props.disclaimer ?? fetched.package?.brand.disclaimer} />;
}

export function GuidedAgentApp(props: GuidedAgentAppProps) {
  return props.script !== undefined ? <GuidedAgentAppContent {...props} /> : <LoadedGuidedAgentApp {...props} />;
}
