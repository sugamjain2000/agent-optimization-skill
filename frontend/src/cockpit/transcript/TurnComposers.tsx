// Two separate speaker composers, mirroring the Agent Assist simulator:
// each participant gets its own labeled input with its own send action.
// Deliberately hand-rolled — a demoer supplies both sides of the call.
//
// Availability is a TRANSPORT property, never assumed: voice calls have no
// composer (the transcript streams in the background), and text transports
// may be owned by an external chat service delivering turns directly to
// the backend. Nothing in the cockpit may depend on a composer existing.
import { Headphones, SendHorizontal, User } from "lucide-react";
import { useEffect, useRef, useState, type ComponentType } from "react";

import { Button } from "@/baseline/components/ui/button";
import { Input } from "@/baseline/components/ui/input";
import { tid } from "../testids";

export interface ComposerDraft { text: string; nonce: string; }

export type SendTurn = (authorRole: "end_user" | "human_agent", text: string) => void | boolean | Promise<boolean | void>;

/** interactive: usable input; readonly: visible but not usable (turns come
 * from the connected channel); hidden: not rendered at all (e.g. voice). */
export type ComposerAvailability = "interactive" | "readonly" | "hidden";

export interface ComposerPolicy {
  caller?: ComposerAvailability | undefined;
  agent?: ComposerAvailability | undefined;
}

export function languageShortCode(tag?: string): string {
  const code = (tag || "es-US").trim().split(/[-_]/)[0]?.toUpperCase();
  return code || "ES";
}

export function languageDisplayName(tag?: string): string {
  const code = languageShortCode(tag).toLowerCase();
  const known: Record<string, string> = {
    es: "Español",
    fr: "Français",
    pt: "Português",
    de: "Deutsch",
    it: "Italiano",
    ja: "日本語",
    ko: "한국어",
    zh: "中文",
    hi: "हिन्दी",
    ar: "العربية",
  };
  if (known[code]) {
    return known[code];
  }
  try {
    const resolved = new Intl.DisplayNames(["en"], { type: "language" }).of(code);
    if (resolved) return resolved;
  } catch {
    // Fallback to uppercase short code
  }
  return code.toUpperCase();
}

function SpeakerComposer({
  label,
  placeholder,
  Icon,
  onSend,
  autoFocus,
  availability,
  readOnlyPlaceholder,
  draft,
  stagedReply,
  sending = false,
}: {
  label: string;
  placeholder: string;
  Icon: ComponentType<{ className?: string }>;
  onSend?: ((text: string) => void | boolean | Promise<boolean | void>) | undefined;
  autoFocus?: boolean | undefined;
  availability: ComposerAvailability;
  readOnlyPlaceholder?: string | undefined;
  draft?: string | undefined;
  stagedReply?: ComposerDraft | undefined;
  sending?: boolean | undefined;
}) {
  const [text, setText] = useState(stagedReply?.text ?? "");
  const [appliedReply, setAppliedReply] = useState(stagedReply);
  if (stagedReply !== appliedReply) {
    setAppliedReply(stagedReply);
    if (stagedReply) setText(stagedReply.text);
  }
  const [isSending, setIsSending] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (stagedReply) input.current?.focus();
  }, [stagedReply]);
  const disabled = availability !== "interactive" || !onSend;
  const effectiveSending = sending || isSending;
  const effectivePlaceholder =
    availability === "readonly"
      ? readOnlyPlaceholder ?? "Turns arrive from the connected channel"
      : onSend
        ? placeholder
        : "Start a conversation first";

  const send = () => {
    const trimmed = text.trim();
    if (disabled || !trimmed || !onSend || effectiveSending) {
      return;
    }
    input.current?.focus();
    let maybePromise: void | boolean | Promise<boolean | void>;
    try {
      maybePromise = onSend(trimmed);
    } catch {
      return;
    }
    if (maybePromise instanceof Promise) {
      setIsSending(true);
      void maybePromise
        .then((ok) => {
          if (ok !== false) {
            setText((current) => (current === trimmed ? "" : current));
          }
        })
        .catch(() => undefined)
        .finally(() => {
          setIsSending(false);
          input.current?.focus();
        });
    } else {
      if (maybePromise !== false) {
        setText((current) => (current === trimmed ? "" : current));
      }
      input.current?.focus();
    }
  };

  return (
    <div data-testid={label === "Caller" ? tid.composerCaller : tid.composerAgent}>
      <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
        <Icon className="size-3.5" />
        {label}
      </label>
      <div className="mt-1 flex items-center gap-1 rounded-full border bg-card pr-1 focus-within:ring-1 focus-within:ring-ring">
        <Input
          ref={input}
          type="text"
          appearance="embedded"
          value={draft ?? text}
          onChange={(event) => setText(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter") {
              event.preventDefault();
              send();
            }
          }}
          placeholder={effectivePlaceholder}
          disabled={disabled && draft === undefined}
          readOnly={availability === "readonly"}
          autoFocus={autoFocus}
          aria-label={`${label} message`}
          className="h-auto min-w-0 flex-1 rounded-none px-4 py-2 placeholder:text-muted-foreground"
        />
        <Button
          type="button"
          size="icon"
          variant="ghost"
          className="size-8 shrink-0 rounded-full"
          disabled={disabled || !text.trim() || effectiveSending}
          onClick={send}
          aria-label={effectiveSending ? "Sending message" : `Send as ${label}`}
          aria-pressed={effectiveSending || undefined}
        >
          <SendHorizontal className="size-4" />
        </Button>
      </div>
    </div>
  );
}

export function TurnComposers({
  onSendTurn,
  autoFocus,
  policy = {},
  readOnlyPlaceholder,
  agentDraft,
  stagedReply,
  sending,
  translationActive,
  customerLanguage,
}: {
  onSendTurn?: SendTurn | undefined;
  autoFocus?: boolean | undefined;
  policy?: ComposerPolicy | undefined;
  readOnlyPlaceholder?: string | undefined;
  agentDraft?: string | undefined;
  stagedReply?: ComposerDraft | undefined;
  sending?: boolean | undefined;
  translationActive?: boolean | undefined;
  customerLanguage?: string | undefined;
}) {
  const caller = policy.caller ?? "interactive";
  const agent = policy.agent ?? "interactive";
  if (caller === "hidden" && agent === "hidden") {
    return null;
  }
  const callerPlaceholder = translationActive
    ? `Type the caller's message (${languageDisplayName(customerLanguage)} → English)`
    : "Type the caller's message";
  return (
    <div className="flex flex-col gap-2">
      {caller !== "hidden" ? (
        <SpeakerComposer
          label="Caller"
          placeholder={callerPlaceholder}
          Icon={User}
          autoFocus={autoFocus}
          availability={caller}
          readOnlyPlaceholder={readOnlyPlaceholder}
          onSend={onSendTurn ? (text) => onSendTurn("end_user", text) : undefined}
        />
      ) : null}
      {agent !== "hidden" ? (
        <SpeakerComposer
          label="Agent"
          draft={agentDraft}
          stagedReply={stagedReply}
          sending={sending}
          placeholder="Type the agent's message"
          Icon={Headphones}
          availability={agent}
          readOnlyPlaceholder={readOnlyPlaceholder}
          onSend={onSendTurn ? (text) => onSendTurn("human_agent", text) : undefined}
        />
      ) : null}
    </div>
  );
}
