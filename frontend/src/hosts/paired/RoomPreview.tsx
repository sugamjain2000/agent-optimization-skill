import { useAssistView } from "../../cockpit/assist/useAssistView";
import { ConsoleThemeSelector } from "../../cockpit/chrome/ConsoleTheme";
import { Activity, ArrowLeft, ArrowUpRight, FileText, Headphones, ListChecks, MessageSquare, Monitor, Phone, Users } from "lucide-react";
import { useEffect, useId, useMemo, useState } from "react";

import { useDemo } from "@/api/useDemo";
import { Button, buttonVariants } from "@/baseline/components/ui/button";
import { Input } from "@/baseline/components/ui/input";
import { Select } from "@/baseline/components/ui/select";
import { cn } from "@/baseline/lib/utils";

import { EmptyState, panelClass, StatusChip } from "../../cockpit/chrome/primitives";
import { surfaceFlags, type SurfaceFlags } from "../replay/surfaceFlags";
import { BackplaneView, type BackplaneSavePayload } from "./BackplaneView";
import { CallerCharacterPicker, type CharacterSelection } from "./CallerCharacterPicker";
import { isRoomFixtureKey, roomFixtures, type RoomFixtureKey } from "./fixtures";
import { PairedCallExperience } from "./PairedCallExperience";
import { createRoomAccessClient, type RoomAccessClient, TAB_CONTROLLER_STORAGE_KEY } from "./roomApi";
import type { KitClientFactory } from "./usePairedConversation";
import { useRoomEntry } from "./useRoomEntry";

type Role = "caller" | "agent";
type TenantRole = "caller" | "agent" | "admin";

interface TenantUserIdentity {
  email: string;
  role: TenantRole;
}

interface RoomPreviewProps {
  initialFixture?: RoomFixtureKey | undefined;
  initialRole?: Role | undefined;
  initialTenantUser?: TenantUserIdentity | null | undefined;
  mode?: "fixture" | "live" | undefined;
  client?: RoomAccessClient | undefined;
  kitClientFactory?: KitClientFactory | undefined;
}

interface RoleCardProps {
  role: Role;
  taken: boolean;
  blocked: boolean;
  ready?: boolean | undefined;
  status?: string | undefined;
  onJoin: () => void;
}

function RoleCard({ role, taken, blocked, ready, status, onJoin }: RoleCardProps) {
  const id = useId();
  const caller = role === "caller";
  const Icon = caller ? Phone : Headphones;
  return (
    <section aria-labelledby={id} className={cn(panelClass, "flex flex-col gap-5 p-6 shadow-none")}>
      <div className="flex items-center justify-between gap-3">
        <Icon className="size-6 text-primary" aria-hidden="true" />
        <StatusChip>{status ?? (ready ? "Ready" : taken ? "Seat taken" : blocked ? "Unavailable" : "Seat open")}</StatusChip>
      </div>
      <div className="flex flex-col gap-3">
        <h3 id={id} className="text-section-title font-medium">{caller ? "Be the Caller" : "Be the Agent"}</h3>
        <p className="text-sm leading-6 text-muted-foreground">
          {caller ? "Choose a character and a reason to call. Your private brief gives you a place to start." : "Follow the transcript, get proactive guidance, and ask your Companion for help."}
        </p>
      </div>
      <Button className="mt-auto" disabled={blocked || taken} onClick={onJoin} size="lg">Join as {caller ? "Caller" : "Agent"}</Button>
    </section>
  );
}

export function RoomPreview({ initialFixture = "open", initialRole, initialTenantUser, mode = "fixture", client, kitClientFactory }: RoomPreviewProps) {
  const id = useId();
  const { renderer, onRendererChange } = useAssistView();
  const { package: loadedPackage } = useDemo();
  const live = mode === "live";
  const liveClient = useMemo(() => client ?? createRoomAccessClient({ controllerStorageKey: TAB_CONTROLLER_STORAGE_KEY }), [client]);
  const entry = useRoomEntry({ enabled: live, client: liveClient });
  const [fixtureKey, setFixtureKey] = useState<RoomFixtureKey>(initialFixture);
  const [fixtureRole, setFixtureRole] = useState<Role | null>(initialRole ?? null);
  const [fixtureAvailable, setFixtureAvailable] = useState(false);
  const [selection, setSelection] = useState<CharacterSelection>({ characterId: "open", scenarioId: "" });
  const [tenantUser, setTenantUser] = useState<TenantUserIdentity | null>(initialTenantUser ?? null);
  const [callerInviteEmail, setCallerInviteEmail] = useState("");
  const [callerInviteUrl, setCallerInviteUrl] = useState<string | null>(null);
  const [backplaneOpen, setBackplaneOpen] = useState(() => {
    try {
      return new URLSearchParams(window.location.search).get("view") === "backplane";
    } catch {
      return false;
    }
  });
  const [flags, setFlags] = useState<SurfaceFlags>(() => surfaceFlags());

  useEffect(() => {
    if (!live) return;
    let cancelled = false;
    if (initialTenantUser === undefined) {
      void fetch("/api/v1/tenant/status")
        .then(async res => {
          if (!res.ok || cancelled) return;
          const data = (await res.json()) as { user?: TenantUserIdentity | null };
          if (!cancelled && data.user) {
            setTenantUser(data.user);
          }
        })
        .catch(() => {});
    }
    let hasLocalOverride: boolean;
    try {
      hasLocalOverride = window.localStorage.getItem("gecx.surface.seating") !== null;
    } catch {
      hasLocalOverride = false;
    }
    if (!hasLocalOverride) {
      void fetch("/api/v1/backplane/runtime-profile")
        .then(async res => {
          if (!res.ok || cancelled) return;
          const prof = (await res.json()) as {
            version?: number;
            preset_id?: string;
            seating?: "paired" | "single-player" | "telephony";
            transport?: SurfaceFlags["transport"];
            composers?: SurfaceFlags["composers"];
          };
          if (cancelled || typeof prof.version !== "number" || typeof prof.preset_id !== "string") {
            return;
          }
          setFlags(
            surfaceFlags({
              seating: prof.seating === "paired" ? "paired" : "single-player",
              ...(prof.transport ? { transport: prof.transport } : {}),
              ...(prof.composers ? { composers: prof.composers } : {}),
            }),
          );
        })
        .catch(() => {});
    }
    return () => {
      cancelled = true;
    };
  }, [initialTenantUser, live]);

  async function handleInviteCaller() {
    if (!callerInviteEmail.trim()) return;
    try {
      const response = await fetch("/api/v1/tenant/caller-invite", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email: callerInviteEmail.trim() }),
      });
      if (!response.ok) return;
      const data = (await response.json()) as { invite_url?: string };
      if (data.invite_url) {
        setCallerInviteUrl(data.invite_url);
        setCallerInviteEmail("");
      }
    } catch {
      // Ignore in offline preview
    }
  }

  const isCallerOnly = tenantUser?.role === "caller";
  const fixture = roomFixtures[fixtureKey];
  const role = live ? entry.session?.role ?? null : fixtureRole;
  const available = live ? entry.presence?.state === "available" : fixtureAvailable;
  const notice = live ? entry.notice?.message ?? null : "notice" in fixture ? fixture.notice : null;
  const singlePlayerSurface = live && flags.seating === "single-player";
  const roomBlocked = singlePlayerSurface
    || (live ? entry.phase !== "idle" || entry.access === null : fixture.blocked);
  const callerTaken = live ? entry.access?.callerStatus.occupancy === "claimed" : fixture.callerTaken;
  const agentTaken = live ? entry.access?.agentStatus.occupancy === "claimed" : fixture.agentTaken;
  const callerStatus = live && entry.phase === "loading"
    ? "Checking"
    : live && entry.access?.callerStatus.tabState === "disconnected" ? "Reconnecting" : undefined;
  const agentStatus = live && entry.phase === "loading"
    ? "Checking"
    : live && entry.access?.agentStatus.tabState === "disconnected" ? "Reconnecting" : undefined;

  function handleBackplaneSave(saved: BackplaneSavePayload) {
    setFlags(saved.flags);
    onRendererChange?.(saved.renderer);
    setBackplaneOpen(false);
  }

  function leave() {
    if (live) {
      void entry.leave();
      return;
    }
    setFixtureRole(null);
    setFixtureAvailable(false);
    setSelection({ characterId: "open", scenarioId: "" });
  }

  function join(nextRole: Role) {
    if (live) void entry.join(nextRole);
    else setFixtureRole(nextRole);
  }

  function toggleAvailability() {
    if (live) void entry.setAvailable(!available);
    else setFixtureAvailable(value => !value);
  }

  const connectionLabel = !live
    ? "Offline preview"
    : entry.phase === "loading"
      ? "Connecting"
      : entry.phase === "unavailable"
        ? "Room unavailable"
        : entry.phase === "conflict"
          ? "Tab recovery"
          : "Signed room";

  const readinessTitle = entry.call !== null
    ? `Call ${entry.call.state}`
    : live && entry.session !== null && entry.session.activeCallId !== null
      ? "Call status unavailable"
    : role === "caller"
      ? live
        ? agentTaken ? "Agent has joined" : "Waiting for an Agent"
        : fixture.agentReady ? "Agent is ready" : "Waiting for an Agent"
      : entry.presence?.state === "reserved"
        ? "Call waiting"
        : entry.presence?.state === "active"
          ? "Call active"
          : available ? "Waiting for a Caller" : live && entry.presence === null ? "Availability not set" : "You are offline";

  if (
    live
    && role !== null
    && entry.call !== null
    && (
      new Set(["active", "reconnecting"]).has(entry.call.state)
      || (entry.call.modality === "voice" && entry.call.state === "connecting")
    )
  ) {
    return <PairedCallExperience role={role} entry={entry} client={liveClient} kitClientFactory={kitClientFactory} />;
  }

  return (
    <section className="bg-muted text-foreground" aria-label={live ? "Waiting room" : "Waiting room preview"}>
      <nav className="flex h-15 items-center justify-between gap-4 border-b bg-card px-6" aria-label="Demo navigation">
        <span className="flex items-center gap-2 text-sm font-medium">
          <Headphones className="size-5 text-primary" aria-hidden="true" />
          Agent Assist Demo Console
          {loadedPackage ? (
            <span className="font-normal text-muted-foreground">· {loadedPackage.brand.displayName}</span>
          ) : null}
        </span>
        <div className="flex items-center gap-3">
          {tenantUser ? <StatusChip>{tenantUser.email} ({tenantUser.role})</StatusChip> : null}
          <StatusChip>{connectionLabel}</StatusChip>
          {!isCallerOnly ? (
            <Button
              size="sm"
              variant={backplaneOpen ? "default" : "outline"}
              onClick={() => setBackplaneOpen(value => !value)}
            >
              <Activity data-icon="inline-start" aria-hidden="true" />
              Backplane
            </Button>
          ) : null}
          <ConsoleThemeSelector />
        </div>
      </nav>

      <div className="mx-auto flex max-w-5xl flex-col gap-6 px-8 py-8">

        {backplaneOpen && !isCallerOnly ? (
          <BackplaneView
            initialFlags={flags}
            initialRenderer={renderer}
            canSwitchRenderer={Boolean(onRendererChange)}
            packageName={loadedPackage?.brand.displayName}
            onSaveAndReturn={handleBackplaneSave}
            onClose={() => setBackplaneOpen(false)}
          />
        ) : role === null ? (
          <>
            <header className="flex max-w-2xl flex-col gap-3">
              <h2 className="text-page-title font-medium leading-tight">Gemini Enterprise for Customer Experience: Agent Assist</h2>
              <p className="text-sm leading-6 text-muted-foreground">Delivers an intelligent AI companion directly into a conversation — combining real-time transcription, next-best guidance and automated summaries directly to the end user. So agents spend less time searching and more time connecting with customers.</p>
            </header>
            <section className="grid grid-cols-3 gap-6 border-b pb-6" aria-label="What Agent Assist offers">
              {[
                { Icon: ListChecks, title: "Guidance in the moment", description: "Surface relevant next steps as the conversation unfolds." },
                { Icon: MessageSquare, title: "Answers on demand", description: "Ask your Companion a question and get answers grounded in your knowledge." },
                { Icon: FileText, title: "A faster wrap-up", description: "Turn the conversation into a summary for the agent to review." },
              ].map(({ Icon, title, description }) => (
                <div key={title} className="flex flex-col gap-2">
                  <Icon className="size-5 text-primary" aria-hidden="true" />
                  <h3 className="text-sm font-medium">{title}</h3>
                  <p className="text-sm leading-6 text-muted-foreground">{description}</p>
                </div>
              ))}
            </section>
            <div className="flex items-baseline justify-between gap-4">
              <h2 className="text-section-title font-medium">Try both sides of the conversation</h2>
              <span className="text-xs text-muted-foreground">One room · One Caller · One Agent</span>
            </div>
            {singlePlayerSurface ? (
              <div className="flex flex-wrap items-center justify-between gap-4 rounded-lg border bg-card p-4 text-sm leading-6 text-muted-foreground">
                <p>
                  This deployment composes a single-player surface — one presenter plays both roles.
                </p>
                <div className="flex items-center gap-2">
                  <a href="/index.html" className={buttonVariants({ size: "sm" })}>
                    Open Solo Presenter Console
                    <ArrowUpRight data-icon="inline-end" aria-hidden="true" />
                  </a>
                  <Button size="sm" variant="outline" onClick={() => setBackplaneOpen(true)}>
                    Configure in Backplane
                  </Button>
                </div>
              </div>
            ) : null}
            {notice ? <div role="alert" className="flex items-center justify-between gap-4 rounded-lg border bg-card p-4 text-sm leading-6"><span>{notice}</span>{live && entry.phase === "unavailable" ? <Button size="sm" variant="outline" onClick={() => void entry.retry()}>Try again</Button> : null}</div> : null}
            <div className="grid grid-cols-2 gap-5">
              <RoleCard role="caller" taken={callerTaken} blocked={roomBlocked || entry.actionPending} status={callerStatus} onJoin={() => join("caller")} />
              {!isCallerOnly ? (
                <RoleCard role="agent" taken={agentTaken} ready={!live && fixture.agentReady} blocked={roomBlocked || entry.actionPending} status={agentStatus} onJoin={() => join("agent")} />
              ) : null}
            </div>
            <div className="flex items-center gap-2 text-xs text-muted-foreground">
              <Monitor className="size-4 shrink-0" aria-hidden="true" />
              <p>Two-person sessions use separate browsers or profiles. Exploring on your own? Open the standalone demo.</p>
            </div>
          </>
        ) : (
          <>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <Button variant="ghost" size="sm" disabled={live && entry.authority === null} onClick={leave}><ArrowLeft data-icon="inline-start" aria-hidden="true" />{live ? "Leave room" : "Leave preview room"}</Button>
              <StatusChip>{role === "caller" ? "Caller seat" : "Agent seat"}</StatusChip>
            </div>
            {notice ? <p role="alert" className="rounded-lg border bg-card p-4 text-sm leading-6">{notice}</p> : null}
            {live && entry.call !== null ? (
              <PairedCallExperience role={role} entry={entry} client={liveClient} kitClientFactory={kitClientFactory} />
            ) : <div className="grid items-start gap-5 lg:grid-cols-5">
              <section className={cn(panelClass, "p-6 shadow-none lg:col-span-3")}>
                {role === "caller" ? <CallerCharacterPicker selection={selection} onChange={setSelection} characters={loadedPackage?.callerBriefs ?? null} /> : (
                  <div className="flex flex-col gap-5">
                    <p className="text-overline font-medium uppercase tracking-wide text-muted-foreground">Agent workspace</p>
                    <h2 className="text-section-title font-medium">Ready to help.</h2>
                    <p className="text-sm leading-6 text-muted-foreground">Go available when you are ready to receive a call.</p>
                    <ul className="flex flex-col gap-3 text-sm leading-6 text-muted-foreground">
                      <li>Follow the live transcript.</li>
                      <li>Get proactive guidance as you talk.</li>
                      <li>Ask your Companion for answers when you need them.</li>
                    </ul>
                    <a href="/guided.html?mode=demo" className={cn(buttonVariants(), "self-start")}>Explore guided demo<ArrowUpRight data-icon="inline-end" aria-hidden="true" /></a>
                    <a href="/demo.html" className={cn(buttonVariants({ variant: "outline" }), "self-start")}>Preview Agent cockpit<ArrowUpRight data-icon="inline-end" aria-hidden="true" /></a>
                  </div>
                )}
              </section>
              <section className={cn(panelClass, "flex flex-col gap-5 p-6 shadow-none lg:col-span-2")} aria-label="Room readiness">
                <div role="status" aria-live="polite">
                  <EmptyState
                    Icon={role === "caller" ? Headphones : Users}
                    title={entry.phase === "conflict" ? "Another tab controls this seat" : !live && fixture.blocked ? "Room not ready" : readinessTitle}
                    subtitle={entry.phase === "conflict" ? "Return to the active tab, or take over here to fence its controller." : role === "caller" ? "Read your brief while the other participant gets ready." : "You decide when you are ready to receive a call."}
                    className="p-0 py-3"
                  />
                </div>
                {entry.phase === "conflict" ? (
                  <Button disabled={entry.actionPending} onClick={() => void entry.takeOver()}>Take over this session</Button>
                ) : role === "agent" ? (
                  <div className="flex flex-col gap-4">
                    <Button disabled={(!live && fixture.blocked) || entry.actionPending} onClick={toggleAvailability} variant={available ? "outline" : "default"}>{available ? "Go offline" : "Go available"}</Button>
                    <div className="flex flex-col gap-2 border-t pt-4">
                      <span className="text-xs font-medium text-muted-foreground">Invite a Caller to This Room</span>
                      <Input
                        aria-label="Caller Email"
                        placeholder="caller@customer.example.com"
                        value={callerInviteEmail}
                        onChange={event => setCallerInviteEmail(event.target.value)}
                      />
                      <Button size="sm" variant="outline" onClick={() => void handleInviteCaller()}>
                        Invite a Caller
                      </Button>
                      {callerInviteUrl ? (
                        <p className="font-mono text-xs break-all" role="status">
                          {callerInviteUrl}
                        </p>
                      ) : null}
                    </div>
                  </div>
                ) : live ? (
                  <div className="flex flex-col gap-2">
                    <Button disabled={entry.actionPending || !agentTaken} onClick={() => void entry.startChat()}>
                      <MessageSquare data-icon="inline-start" aria-hidden="true" />
                      Start text call
                    </Button>
                    <Button disabled={entry.actionPending || !agentTaken} variant="outline" onClick={() => void entry.startVoice()}>
                      <Phone data-icon="inline-start" aria-hidden="true" />
                      Start voice call
                    </Button>
                  </div>
                ) : (
                  <div className="flex flex-col gap-2">
                    <Button disabled>
                      <MessageSquare data-icon="inline-start" aria-hidden="true" />
                      Start text call
                    </Button>
                    <Button disabled variant="outline">
                      <Phone data-icon="inline-start" aria-hidden="true" />
                      Start voice call
                    </Button>
                  </div>
                )}
              </section>
            </div>}
          </>
        )}
        <footer className="flex items-start justify-between gap-4 border-t pt-4 text-xs text-muted-foreground">
          <div className="flex flex-col gap-3">
            <p>{live ? "Signed room access is connected. Voice controls are not available in this lobby." : "Preview only. Calls and shared room sessions aren’t connected."}</p>
            {!live ? <details>
              <summary className="w-fit cursor-pointer rounded-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring">Preview controls</summary>
              <div className="mt-3 flex items-center gap-3">
                <label htmlFor={`${id}-fixture`}>Preview state</label>
                <Select id={`${id}-fixture`} className="max-w-64 bg-background text-control text-foreground" value={fixtureKey} onChange={event => { if (isRoomFixtureKey(event.target.value)) setFixtureKey(event.target.value); }}>
                  {Object.entries(roomFixtures).map(([key, entry]) => <option value={key} key={key}>{entry.label}</option>)}
                </Select>
              </div>
            </details> : null}
          </div>
          <a href="https://cloud.google.com/gemini-enterprise-cx/agent-assist" target="_blank" rel="noreferrer" className="flex items-center gap-1 rounded-sm text-primary underline-offset-4 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring">About Agent Assist<ArrowUpRight className="size-3" aria-hidden="true" /></a>
        </footer>
      </div>
    </section>
  );
}
