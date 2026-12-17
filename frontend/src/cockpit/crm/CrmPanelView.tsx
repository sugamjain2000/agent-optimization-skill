import { ContactRound } from "lucide-react";
import { Fragment } from "react";

import { EmptyState, PanelHeader } from "../chrome/primitives";

export interface HandoffWhisperData {
  origin?: "stage" | "phone" | "chat" | string | undefined;
  source?: "live" | "configured" | string | undefined;
  reason?: string | null | undefined;
  summary?: string | null | undefined;
  customerName?: string | null | undefined;
  verified?: boolean | undefined;
  details?: Record<string, unknown> | null | undefined;
  maxWords?: number | undefined;
}

interface DetailRow {
  label: string;
  value: string;
}

const MAX_DETAIL_ROWS = 6;
const MAX_VALUE_CHARS = 120;
const DEFAULT_MAX_WORDS = 48;
const WRAPPERS = new Set(["params", "details", "metadata"]);
const SHOWN_HANDOFF_KEYS = new Set([
  "reason",
  "escalationreason",
  "handoffreason",
  "summary",
  "handoffsummary",
  "customerid",
  "memberid",
  "patientid",
  "customername",
  "membername",
  "patientname",
  "name",
  "verified",
  "hipaaverified",
  "isverified",
  "sessionescalated",
  "escalated",
  "escalate",
  "handoff",
  "handedoff",
  "livehandoff",
  "transfer",
  "transferred",
  "liveagent",
  "liveagenthandoff",
  "humanfollowup",
  "humanhandoff",
  "agenthandoff",
  "agenttransfer",
  "transfertohuman",
]);

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function clipDetail(text: string): string {
  return text.length <= MAX_VALUE_CHARS ? text : `${text.slice(0, MAX_VALUE_CHARS - 1).trimEnd()}…`;
}

function humanizeKey(key: string): string {
  const words = key
    .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
    .replace(/[_\-.]+/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .toLowerCase();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

function humanizeReason(reason: string): string {
  return /^[A-Za-z0-9]+([_-][A-Za-z0-9]+)+$/.test(reason) ? humanizeKey(reason) : reason;
}

function formatDetailValue(value: unknown): string | null {
  if (typeof value === "string") {
    return value.trim() ? clipDetail(value.trim().replace(/\s+/g, " ")) : null;
  }
  if (typeof value === "number") {
    return Number.isFinite(value) ? String(value) : null;
  }
  if (typeof value === "boolean") {
    return value ? "Yes" : "No";
  }
  if (Array.isArray(value)) {
    const items = value
      .map((item) => (isObject(item) || Array.isArray(item) ? null : formatDetailValue(item)))
      .filter((item): item is string => item !== null);
    return items.length ? clipDetail(items.join(", ")) : null;
  }
  return null;
}

function isShownHandoffKey(key: string): boolean {
  return SHOWN_HANDOFF_KEYS.has(key.toLowerCase().replace(/[^a-z0-9]/g, ""));
}

function detailRows(details: unknown): DetailRow[] {
  if (!isObject(details)) return [];
  const rows: DetailRow[] = [];
  const add = (key: string, value: unknown) => {
    const text = formatDetailValue(value);
    if (text !== null && rows.length < MAX_DETAIL_ROWS) {
      rows.push({ label: humanizeKey(key), value: text });
    }
  };
  for (const [key, value] of Object.entries(details)) {
    if (isObject(value)) {
      const wrapper = WRAPPERS.has(key.toLowerCase());
      for (const [child, childValue] of Object.entries(value)) {
        if (!wrapper || !isShownHandoffKey(child)) {
          add(wrapper ? child : `${key} ${child}`, childValue);
        }
      }
    } else if (!isShownHandoffKey(key)) {
      add(key, value);
    }
  }
  return rows;
}

function clipWords(text: string, maxWords: number): string {
  const words = text.split(/\s+/).filter(Boolean);
  return words.length <= maxWords
    ? words.join(" ")
    : `${words.slice(0, maxWords).join(" ").replace(/[,;:]$/, "")}.`;
}

export function HandoffWhisperBanner({
  handoff,
}: {
  handoff?: HandoffWhisperData | null | undefined;
}) {
  if (!handoff || (!handoff.reason && !handoff.summary)) return null;

  const maxWords = handoff.maxWords ?? DEFAULT_MAX_WORDS;
  const generated = handoff.source !== "configured";
  const more = generated ? detailRows(handoff.details) : [];

  return (
    <section
      aria-label="Handoff notes"
      data-testid="handoff-whisper-banner"
      className="space-y-2 rounded-xl border border-primary/30 bg-secondary/25 p-3 text-xs text-foreground shadow-(--elevation-raised)"
    >
      <div className="flex items-center justify-between gap-2">
        <h3 className="font-semibold tracking-wider text-primary uppercase">Handoff notes</h3>
        {generated && handoff.verified ? (
          <span
            className="rounded bg-success px-1.5 py-0.5 text-overline font-bold text-primary-foreground uppercase"
            data-testid="handoff-notes-verified"
          >
            Verified
          </span>
        ) : null}
      </div>

      {generated && handoff.customerName ? (
        <p
          className="flex flex-wrap items-center gap-x-2 font-semibold text-foreground"
          data-testid="handoff-notes-customer"
        >
          {handoff.customerName}
          {handoff.verified ? null : (
            <span
              className="rounded border border-border bg-card px-1.5 py-0.5 text-overline font-bold text-muted-foreground uppercase"
              data-testid="handoff-notes-unverified"
            >
              Not verified
            </span>
          )}
        </p>
      ) : null}

      {handoff.reason ? (
        <p data-testid="handoff-notes-reason">
          <span className="text-muted-foreground">Reason: </span>
          {humanizeReason(handoff.reason)}
        </p>
      ) : null}

      {handoff.summary ? (
        <p className="leading-relaxed" data-testid="handoff-notes-summary">
          {clipWords(handoff.summary, maxWords)}
        </p>
      ) : null}

      {more.length > 0 ? (
        <div data-testid="handoff-notes-details">
          <p className="text-muted-foreground">More from the agent</p>
          <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5">
            {more.map((row) => (
              <Fragment key={row.label}>
                <dt className="text-muted-foreground">{row.label}</dt>
                <dd className="min-w-0 break-words">{row.value}</dd>
              </Fragment>
            ))}
          </dl>
        </div>
      ) : null}
    </section>
  );
}

function Field({ label, value }: { label: string; value: string }) {
  return (
    <div className="min-w-0">
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className="break-words text-sm font-semibold">{value}</p>
    </div>
  );
}

export interface CustomerContext {
  fields: Array<{ label: string; value: string }>;
  activity: string[];
}

const PROFILE_FIELDS = [
  { label: "Name", aliases: ["name", "customer", "member"], fallback: "—" },
  { label: "Phone", aliases: ["phone", "phone number"], fallback: "—" },
  { label: "Email", aliases: ["email", "email address"], fallback: "—" },
  { label: "ID", aliases: ["id", "member id", "customer id"], fallback: "—" },
];

function isProfileField(label: string) {
  return PROFILE_FIELDS.some(field => field.aliases.includes(label.trim().toLowerCase()));
}

export function hasCrmContent(customer: CustomerContext) {
  return customer.fields.some(field => !isProfileField(field.label) && field.value.trim()) || customer.activity.some(item => item.trim());
}

export function ScreenPopView({ customer, active }: { customer: CustomerContext; active: boolean }) {
  return <section aria-label="Screen pop" className="@container">
    <PanelHeader title="Screen pop" />
    {active ? <dl className="grid grid-cols-1 gap-x-3 gap-y-3 p-3 @3xs:grid-cols-2">
      {PROFILE_FIELDS.map(field => <div key={field.label} className={field.label === "Email" ? "min-w-0 @3xs:col-span-2" : "min-w-0"}>
        <dt className="text-xs text-muted-foreground">{field.label}</dt>
        <dd className="break-words text-sm font-semibold">{customer.fields.find(value => field.aliases.includes(value.label.trim().toLowerCase()) && value.value.trim())?.value ?? field.fallback}</dd>
      </div>)}
    </dl> : <p className="p-3 text-sm text-muted-foreground">No customer loaded</p>}
  </section>;
}

// Rendered only until the package descriptor resolves (or if it fails to
// load) and no `customer` override was supplied — an em dash, never a
// stale demo name, so the card never claims a member it hasn't confirmed.
const LOADING_CUSTOMER: CustomerContext = {
  fields: [
    { label: "Member", value: "—" },
    { label: "Member ID", value: "—" },
    { label: "Plan", value: "—" },
    { label: "Card", value: "—" },
  ],
  activity: [],
};

interface CrmPanelViewProps {
  active?: boolean | undefined;
  customer?: CustomerContext | undefined;
  profileSeparated?: boolean | undefined;
}

export function CrmPanelView({ active = false, customer, profileSeparated = false }: CrmPanelViewProps) {
  const resolved = customer ?? LOADING_CUSTOMER;
  const fields = resolved.fields.filter(field => !profileSeparated || !isProfileField(field.label));
  const cases = profileSeparated ? fields.filter(field => /case/i.test(field.label)) : [];
  const accounts = fields.filter(field => !cases.includes(field));

  return (
    <div className="grid h-full grid-rows-[auto_minmax(0,1fr)]">
      <PanelHeader title={profileSeparated ? "CRM" : "Customer record"} />
      {active ? (
        <div className="flex min-h-0 flex-col gap-4 overflow-y-auto p-3">
          {accounts.length ? <section className="space-y-2">
            {profileSeparated ? <h3 className="text-xs font-semibold">Accounts / products</h3> : null}
            <div className="grid gap-3">
              {accounts.map(field => <Field key={field.label} {...field} />)}
            </div>
          </section> : null}
          {resolved.activity.length ? <section>
            <p className="text-overline font-medium tracking-wide text-muted-foreground uppercase">
              {profileSeparated ? "Recent interactions" : "Recent activity"}
            </p>
            <ul className="mt-2 divide-y">
              {resolved.activity.map((item) => (
                <li
                  key={item}
                  className="py-2 text-xs text-muted-foreground"
                >
                  {item}
                </li>
              ))}
            </ul>
          </section> : null}
          {cases.length ? <section className="space-y-2">
            <h3 className="text-xs font-semibold">Open cases</h3>
            {cases.map(field => <Field key={field.label} {...field} />)}
          </section> : null}
        </div>
      ) : (
        <EmptyState
          Icon={ContactRound}
          title="No customer loaded"
          subtitle="The member record appears when a conversation starts."
        />
      )}
    </div>
  );
}
