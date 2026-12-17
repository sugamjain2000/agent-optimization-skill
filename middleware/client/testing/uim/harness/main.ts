import './style.css';
import { mountUim, type UimHost, type UimTheme } from '../../../src/uim/index';

const CONVERSATION = 'projects/cymbal-harness/locations/us-central1/conversations/harness-call';
const STANDBY = 'projects/cymbal-harness/locations/us-central1/conversations/standby';
const PROFILE = 'projects/cymbal-harness/locations/us-central1/conversationProfiles/harness-profile';

// Connector observability: _uiModuleFlags.debug makes common.js console.table
// every dispatched UI-module event; the target listener list records them for
// the tests.
Object.assign(window, {_uiModuleFlags: {debug: true}, _uiModuleEventTarget: document.createElement('div'), replayLog: [] as string[]});
const target = (window as unknown as {_uiModuleEventTarget: HTMLElement})._uiModuleEventTarget;
for (const name of ['event-based-connection-established', 'conversation-started',
  'conversation-initialization-requested', 'conversation-initialized', 'existing-conversation-loaded',
  'conversation-profile-received', 'dialogflow-api-authentication-error', 'analyze-content-requested',
  'tool-action-requested', 'tool-action-response-received', 'companion-reactive-stream-request',
  'active-conversation-selected',
  'static-configuration-requested', 'error-received']) {
  target.addEventListener(name, event => {
    (window as unknown as {replayLog: string[]}).replayLog.push(`${name} ${JSON.stringify((event as CustomEvent).detail ?? null)}`);
    console.log(`[uim-event] ${name} ${JSON.stringify((event as CustomEvent).detail ?? null)}`);
  });
}

type Scenario = {schemaVersion: number; id: string; title: string; steps: Array<{
  label: string; speaker?: string; text?: string;
  /** Attach/detach the conversation binding without remounting the module. */
  bind?: boolean; unbind?: boolean;
  socketEvents?: Array<{data_type: string; data: unknown}>;
}>};
const assets = import.meta.glob('../scenarios/*.json', {eager: true, import: 'default'}) as Record<string, Scenario>;
const id = new URLSearchParams(location.search).get('scenario') ?? 'connector-guidance';
const scenario = Object.values(assets).find(item => item.id === id && item.schemaVersion === 2);
if (!scenario) throw new Error('Unknown connector replay scenario');
const widget = document.querySelector<HTMLElement>('#widget')!;
const status = document.querySelector<HTMLElement>('#status')!;
const transcript = document.querySelector<HTMLOListElement>('#transcript')!;
const next = document.querySelector<HTMLButtonElement>('#next')!;
let host: UimHost | undefined;
let cursor = 0, generation = 0;
async function mountHost(conversationName: string) {
  if (host) {
    // The connector, its socket, and the module element persist; the swap
    // joins the new room and dispatches active-conversation-selected.
    // settled resolves once the join is issued.
    host.update({conversationName, interactive: conversationName !== STANDBY});
    await host.settled;
    return;
  }
  host = mountUim(widget, {
    conversationName,
    conversationProfileName: PROFILE,
    notifierToken: 'harness-token',
    channel: 'voice', theme: 'light',
    // Standby is display-only; a bound conversation is interactive.
    interactive: conversationName !== STANDBY,
    onStatus: (state, error) => { status.textContent = error ?? state; },
  });
  Object.assign(window, {uimHost: host});
  await host.ready;
}
async function reset() {
  cursor = 0;
  generation += 1;
  transcript.replaceChildren(); next.disabled = true;
  // The panel mounts on standby before a call binds.
  await mountHost(STANDBY);
  next.disabled = false;
  status.textContent = `Ready: ${scenario!.title}`;
}
next.onclick = async () => {
  const step = scenario!.steps[cursor++];
  if (!step) return;
  const room = step.bind ? CONVERSATION : step.unbind ? STANDBY : undefined;
  const logBefore = room
    ? (await fetch('/replay-api/proxy-log').then(r => r.json()) as unknown[]).length
    : 0;
  if (step.bind) await mountHost(CONVERSATION);
  if (step.unbind) await mountHost(STANDBY);
  if (room) {
    // settled means the join frame was emitted on the socket; the notifier
    // registers room membership a beat later — confirm this bind's own join
    // landed before emits run.
    for (let i = 0; i < 50; i++) {
      const log = await fetch('/replay-api/proxy-log').then(r => r.json()) as Array<{path?: string}>;
      if (log.slice(logBefore).some(entry => entry.path?.includes(`join-conversation ${room}`))) break;
      await new Promise(done => setTimeout(done, 100));
    }
  }
  if (step.text) {const li = document.createElement('li'); li.textContent = `${step.speaker}: ${step.text}`; transcript.append(li);}
  for (const event of step.socketEvents ?? []) {
    const response = await fetch('/replay-api/emit', {method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({data_type: event.data_type, data: JSON.stringify(event.data)})});
    if (!response.ok) throw new Error('Replay emit failed');
  }
  next.disabled = cursor === scenario!.steps.length;
  status.textContent = `Checkpoint ${cursor}: ${step.label}`;
};
document.querySelector<HTMLButtonElement>('#reset')!.onclick = () => {void reset();};
document.querySelector<HTMLSelectElement>('#theme')!.onchange = event => host?.update({theme:(event.target as HTMLSelectElement).value as UimTheme});
void reset();
