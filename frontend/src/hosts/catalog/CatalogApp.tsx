import { setConsoleTheme, useConsoleTheme } from "../../cockpit/chrome/ConsoleTheme";
// The fixture-driven catalog: the canonical visual surface (cockpit UI
// spec). Renders the palette and every fixture scenario in all four theme
// states. Catalog chrome uses Tailwind utilities over the semantic tokens
// only — no brand values are authored here.
import { CompanionProvider, type CompanionEnvelopeV1 } from "@gecx/companion-kit";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";

import { AssistPanel } from "../../cockpit/assist/AssistPanel";
import { UimAssistPanel } from "../../cockpit/assist/uim/UimAssistPanel";
import { CockpitGrid } from "../../cockpit/CockpitGrid";
import { fixtureScenarios } from "../../fixtures/events";
import { foldChrome } from "../../state/conversationState";
import { RoomPreview } from "../paired/RoomPreview";
import { GuidedAgentApp } from "../guided/GuidedAgentApp";
import { CardGallery } from "./CardGallery";
import { useScenarioClient } from "./useScenarioClient";

const COLOR_TOKENS = [
  "background",
  "foreground",
  "card",
  "popover",
  "primary",
  "primary-foreground",
  "secondary",
  "secondary-foreground",
  "muted",
  "muted-foreground",
  "accent",
  "accent-foreground",
  "destructive",
  "border",
  "input",
  "ring",
  "success",
  "warning",
] as const;

const ELEVATION_TOKENS = ["raised", "lifted", "overlay", "modal"] as const;

function Swatch({ token, themeKey }: { token: string; themeKey: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const [resolved, setResolved] = useState("");

  useLayoutEffect(() => {
    if (ref.current) {
      setResolved(getComputedStyle(ref.current).backgroundColor);
    }
  }, [themeKey]);

  return (
    <div className="flex items-center gap-3">
      <div
        ref={ref}
        className="size-10 shrink-0 rounded-md border"
        style={{ background: `var(--${token})` }}
      />
      <div className="min-w-0">
        <div className="truncate font-mono text-xs">--{token}</div>
        <div className="truncate text-xs text-muted-foreground">{resolved}</div>
      </div>
    </div>
  );
}

// Each scenario mounts its cockpit only while expanded — six simultaneous
// cockpits (resizable groups + assistant-ui runtimes) made the page janky.
function ScenarioView({
  name,
  events,
  defaultOpen = false,
}: {
  name: string;
  events: CompanionEnvelopeV1[];
  defaultOpen?: boolean;
}) {
  const [open, setOpen] = useState(defaultOpen);
  // One stream, two consumers: the kit client replays it for assist
  // state (and takes the actions), the chrome fold covers the host view.
  const chrome = useMemo(() => foldChrome(events), [events]);
  const { client, assist, actions } = useScenarioClient(events);
  return (
    <article>
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
        className="mb-2 flex items-center gap-1.5 font-mono text-sm font-semibold"
      >
        <span className="text-muted-foreground">{open ? "▾" : "▸"}</span>
        {name}
      </button>
      {open ? (
        <>
          <CockpitGrid
            chrome={chrome}
            assist={assist}
            client={client}
            actions={actions}
            // Voice transports have no composer; the transcript just streams.
            composerPolicy={
              chrome.modality === "voice" ? { caller: "hidden", agent: "hidden" } : undefined
            }
            assistPanel={
              <AssistPanel
                assist={assist}
                onAsk={actions.onAsk}
                feedActions={actions}
                onGenerateSummary={actions.onGenerateSummary}
              />
            }
            className="h-[34rem] overflow-hidden rounded-xl border shadow-(--elevation-raised)"
          />
          <details className="mt-2">
            <summary className="cursor-pointer text-xs text-muted-foreground">
              {events.length} events
            </summary>
            <ul className="mt-2 flex flex-col gap-1">
              {events.map((entry) => (
                <EventChip key={entry.eventId} event={entry} />
              ))}
            </ul>
          </details>
        </>
      ) : null}
    </article>
  );
}

// Compare the two assistance panels against the same fixture and chrome tokens.
// Google's components load only on request because the CDN injects its own styles.
function ShellParityView() {
  const [loadModule, setLoadModule] = useState(false);
  const { client, assist } = useScenarioClient(fixtureScenarios.liveTextRich);

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <div className="flex h-[28rem] flex-col overflow-hidden rounded-xl border shadow-(--elevation-raised)">
        <div className="border-b bg-card px-3 py-2 text-xs font-semibold text-muted-foreground">
          Custom UI
        </div>
        <div className="min-h-0 flex-1 overflow-auto">
          <CompanionProvider client={client} autoConnect={false}>
            <AssistPanel assist={assist} />
          </CompanionProvider>
        </div>
      </div>
      <div
        className="flex h-[28rem] flex-col overflow-hidden rounded-xl border shadow-(--elevation-raised)"
      >
        <div className="border-b bg-card px-3 py-2 text-xs font-semibold text-muted-foreground">
          Google UI modules
        </div>
        <div className="min-h-0 flex-1 overflow-auto">
          {loadModule ? (
            <UimAssistPanel />
          ) : (
            <div className="flex h-full flex-col items-center justify-center gap-3 p-6 text-center">
              <p className="text-sm text-muted-foreground">
                Loads Google&apos;s live module from gstatic.com and injects its
                own Angular Material stylesheet. The module attaches through the
                gateway&apos;s notifier and proxy, so without a live backend it
                stays on its loading state.
              </p>
              <button
                type="button"
                className="rounded-md border px-3 py-1.5 text-sm"
                onClick={() => setLoadModule(true)}
              >
                Load Google module
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function EventChip({ event }: { event: CompanionEnvelopeV1 }) {
  return (
    <li className="flex items-baseline gap-2 rounded-md border bg-card px-2 py-1 text-xs">
      <span className="font-mono text-muted-foreground">{event.sequence}</span>
      <span className="font-mono">{event.payload.type}</span>
      <span className="ml-auto truncate text-muted-foreground">{event.kind}</span>
    </li>
  );
}

export function CatalogApp() {
  const { dark } = useConsoleTheme();
  const setDark = (next: (value: boolean) => boolean) => setConsoleTheme(next(dark) ? "dark" : "light");
  const [gecx, setGecx] = useState(false);
  // Swatches resolve computed colors only after the root classes are
  // applied; child effects run before parent effects, so the applied key
  // must be state set from this effect, not derived during render.
  const [themeKey, setThemeKey] = useState("stock-light");

  useEffect(() => {
    const root = document.documentElement;
    root.classList.toggle("dark", dark);
    root.classList.toggle("gecx", gecx && !dark);
    root.classList.toggle("gecx-dark", gecx && dark);
    setThemeKey(`${gecx ? "gecx" : "stock"}-${dark ? "dark" : "light"}`);
    return () => root.classList.remove("dark", "gecx", "gecx-dark");
  }, [dark, gecx]);

  const toggle =
    "rounded-md border px-3 py-1.5 text-sm data-[on=true]:bg-primary data-[on=true]:text-primary-foreground";

  return (
    <div className="min-h-dvh bg-background text-foreground">
      <header className="sticky top-0 z-10 flex items-center gap-3 border-b bg-background/95 px-6 py-3">
        <h1 className="text-base font-semibold">Console catalog</h1>
        <span className="text-xs text-muted-foreground">
          fixtures → components, reviewed stock-first
        </span>
        <div className="ml-auto flex gap-2">
          <button className={toggle} data-on={gecx} onClick={() => setGecx((value) => !value)}>
            {gecx ? "GECX theme on" : "Use GECX theme"}
          </button>
          <button className={toggle} data-on={dark} onClick={() => setDark((value) => !value)}>
            {dark ? "Dark on" : "Dark"}
          </button>
        </div>
      </header>

      <main className="mx-auto flex max-w-6xl flex-col gap-10 px-6 py-8">
        <section>
          <h2 className="mb-2 text-sm font-semibold uppercase tracking-wide text-muted-foreground">Waiting room & caller characters</h2>
          <p className="mb-4 text-sm text-muted-foreground">Frontend-only rehearsal. Choose a role and use Preview state to inspect availability and recovery cases. No backend or microphone is connected.</p>
          <div className="overflow-hidden rounded-xl border"><RoomPreview /></div>
        </section>
        <section>
          <h2 className="mb-2 text-sm font-semibold uppercase tracking-wide text-muted-foreground">Guided Agent demo</h2>
          <div className="overflow-hidden rounded-xl border"><GuidedAgentApp initialMode="demo" className="h-180" /></div>
        </section>
        <section>
          <h2 className="mb-2 text-sm font-semibold uppercase tracking-wide text-muted-foreground">
            Assist view comparison
          </h2>
          <p className="mb-4 text-sm text-muted-foreground">
            The theming pass in one place: the same fixture assist state, fed to
            both shells, so a `--radius`/border/primary change shows up on both
            sides at once. The Google panel uses the same light shell as the live console.
          </p>
          <ShellParityView />
        </section>
        <section>
          <h2 className="mb-4 text-sm font-semibold uppercase tracking-wide text-muted-foreground">
            Palette
          </h2>
          <div className="grid grid-cols-2 gap-x-8 gap-y-3 sm:grid-cols-3 lg:grid-cols-4">
            {COLOR_TOKENS.map((token) => (
              <Swatch key={token} token={token} themeKey={themeKey} />
            ))}
          </div>
        </section>

        <section>
          <h2 className="mb-4 text-sm font-semibold uppercase tracking-wide text-muted-foreground">
            Elevation and radius
          </h2>
          <div className="flex flex-wrap items-end gap-6">
            {ELEVATION_TOKENS.map((token) => (
              <div
                key={token}
                className="flex h-20 w-32 items-center justify-center rounded-lg border bg-card text-xs"
                style={{ boxShadow: `var(--elevation-${token})` }}
              >
                {token}
              </div>
            ))}
            <div className="flex h-20 w-32 items-center justify-center rounded-lg bg-primary text-xs text-primary-foreground">
              radius-lg
            </div>
          </div>
        </section>

        <section>
          <h2 className="mb-1 text-sm font-semibold uppercase tracking-wide text-muted-foreground">
            Assist cards
          </h2>
          <p className="mb-4 text-sm text-muted-foreground">
            Every card that can appear in the assist rail, as a standalone specimen at
            rail width — the design-tweaking surface. Workflow and gate cards follow
            the kit contract and join the registry with the migration.
          </p>
          <CardGallery />
        </section>

        <section>
          <h2 className="mb-1 text-sm font-semibold uppercase tracking-wide text-muted-foreground">
            Scenarios
          </h2>
          <p className="mb-4 text-sm text-muted-foreground">
            Each typed fixture stream rendered through the cockpit, stock-first. The
            raw event timeline sits behind each disclosure.
          </p>
          <div className="flex flex-col gap-6">
            {Object.entries(fixtureScenarios).map(([name, events]) => (
              <ScenarioView
                key={name}
                name={name}
                events={events}
                defaultOpen={name === "liveTextRich"}
              />
            ))}
          </div>
        </section>
      </main>
    </div>
  );
}
