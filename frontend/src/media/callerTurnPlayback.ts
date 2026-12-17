import { useCallback, useMemo, useState } from "react";

export interface CallerTurnItem {
  index?: number | undefined;
  text: string;
  languageCode?: string | undefined;
  language_code?: string | undefined;
}

export interface CallerTurnAuthority {
  controllerId: string;
  epoch: number;
  scheme?: "presenter" | "paired" | undefined;
}

export function normalizeCallerTurns(
  raw: ReadonlyArray<string | CallerTurnItem> | undefined,
): CallerTurnItem[] {
  if (!Array.isArray(raw)) return [];
  const normalized: CallerTurnItem[] = [];
  for (const item of raw) {
    if (typeof item === "string") {
      const trimmed = item.trim();
      if (trimmed) {
        normalized.push({ index: normalized.length, text: trimmed, languageCode: "en-US" });
      }
    } else if (item && typeof item === "object" && typeof item.text === "string" && item.text.trim()) {
      const lang = (item.languageCode ?? item.language_code ?? "en-US").trim() || "en-US";
      normalized.push({
        index: typeof item.index === "number" ? item.index : normalized.length,
        text: item.text.trim(),
        languageCode: lang,
        language_code: lang,
      });
    }
  }
  return normalized;
}

function base64ToArrayBuffer(b64: string): ArrayBuffer {
  const binary = atob(b64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) {
    bytes[i] = binary.charCodeAt(i);
  }
  return bytes.buffer;
}

async function playCallerWavAudio(
  audioWavBase64: string | undefined,
  durationMs: number | undefined,
): Promise<void> {
  const fallbackMs = Math.min(Math.max(durationMs ?? 20, 5), 80);
  const AudioCtx =
    typeof window !== "undefined"
      ? window.AudioContext ??
        (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
      : undefined;

  if (!AudioCtx || !audioWavBase64) {
    await new Promise<void>((resolve) => setTimeout(resolve, fallbackMs));
    return;
  }

  let ctx: AudioContext | null = null;
  try {
    ctx = new AudioCtx();
    if (ctx.state === "suspended" && typeof ctx.resume === "function") {
      await ctx.resume();
    }
    const rawBuffer = base64ToArrayBuffer(audioWavBase64);
    const audioBuffer = await ctx.decodeAudioData(rawBuffer);
    const source = ctx.createBufferSource();
    source.buffer = audioBuffer;
    source.connect(ctx.destination);
    await new Promise<void>((resolve) => {
      let settled = false;
      const done = () => {
        if (settled) return;
        settled = true;
        resolve();
      };
      source.onended = done;
      source.start(0);
      setTimeout(done, Math.max(durationMs ?? 50, 20) + 250);
    });
  } catch {
    await new Promise<void>((resolve) => setTimeout(resolve, fallbackMs));
  } finally {
    if (ctx && typeof ctx.close === "function") {
      void ctx.close().catch(() => undefined);
    }
  }
}

interface CallerTurnAudioResponse {
  ok?: boolean;
  session_id?: string;
  call_id?: string;
  audio_wav_base64?: string;
  audio_base64?: string;
  duration_ms?: number;
  injected_bytes?: number;
}

export async function synthesizeAndPlayCallerTurn(options: {
  sessionId: string;
  text: string;
  voiceName: string;
  languageCode: string;
  authority: CallerTurnAuthority;
}): Promise<void> {
  const response = await fetch("/api/v1/voice/caller-turn-audio", {
    method: "POST",
    credentials: "same-origin",
    headers: {
      "Content-Type": "application/json",
      "X-Presenter-Controller-ID": options.authority.controllerId,
      "X-Presenter-Controller-Epoch": String(options.authority.epoch),
    },
    body: JSON.stringify({
      session_id: options.sessionId,
      call_id: options.sessionId,
      text: options.text,
      voice_name: options.voiceName,
      language_code: options.languageCode,
      controller_id: options.authority.controllerId,
      controller_epoch: options.authority.epoch,
    }),
  });
  if (!response.ok) {
    throw new Error(`Caller turn audio failed (${response.status})`);
  }
  const payload = (await response.json()) as CallerTurnAudioResponse;
  const wavB64 = payload.audio_wav_base64 ?? payload.audio_base64;
  await playCallerWavAudio(wavB64, payload.duration_ms);
}

export function useCallerTurnQueue(options: {
  sessionId: string | null | undefined;
  authority: CallerTurnAuthority | null | undefined;
  rawCallerTurns?: ReadonlyArray<string | CallerTurnItem> | undefined;
  callerTtsVoice?: string | undefined;
  customerLanguage?: string | undefined;
  autoAdvanceAgentMic?: boolean | undefined;
  onBeforeSpeak?: (() => void) | undefined;
  onAutoAdvanceAgent?: (() => void) | undefined;
}) {
  const {
    sessionId,
    authority,
    rawCallerTurns,
    callerTtsVoice = "Charon",
    customerLanguage,
    autoAdvanceAgentMic = true,
    onBeforeSpeak,
    onAutoAdvanceAgent,
  } = options;
  const callerTurns = useMemo(() => normalizeCallerTurns(rawCallerTurns), [rawCallerTurns]);
  const [currentCallerTurnIndex, setCurrentCallerTurnIndex] = useState(0);
  const [callerTurnSpeaking, setCallerTurnSpeaking] = useState(false);
  const [callerTurnError, setCallerTurnError] = useState<string | null>(null);

  const selectCallerTurn = useCallback(
    (index: number) => {
      const maxIdx = Math.max(0, callerTurns.length - 1);
      setCurrentCallerTurnIndex(Math.min(Math.max(0, index), maxIdx));
    },
    [callerTurns.length],
  );

  const speakCallerTurn = useCallback(
    async (text: string, voiceName?: string, languageOverride?: string) => {
      const cleaned = text.trim();
      if (!cleaned || !sessionId || !authority || callerTurnSpeaking) return;
      onBeforeSpeak?.();
      setCallerTurnSpeaking(true);
      setCallerTurnError(null);
      try {
        await synthesizeAndPlayCallerTurn({
          sessionId,
          text: cleaned,
          voiceName: voiceName || callerTtsVoice || "Charon",
          languageCode:
            languageOverride ??
            customerLanguage ??
            callerTurns[currentCallerTurnIndex]?.languageCode ??
            "en-US",
          authority,
        });
        setCurrentCallerTurnIndex((idx) => (idx + 1 < callerTurns.length ? idx + 1 : idx));
        if (autoAdvanceAgentMic) onAutoAdvanceAgent?.();
      } catch (error) {
        setCallerTurnError(
          error instanceof Error ? error.message : "Caller turn audio synthesis failed.",
        );
      } finally {
        setCallerTurnSpeaking(false);
      }
    },
    [
      authority,
      autoAdvanceAgentMic,
      callerTtsVoice,
      callerTurnSpeaking,
      callerTurns,
      currentCallerTurnIndex,
      customerLanguage,
      onAutoAdvanceAgent,
      onBeforeSpeak,
      sessionId,
    ],
  );

  const playCallerTurn = useCallback(
    async (index?: number) => {
      const targetIdx = typeof index === "number" ? index : currentCallerTurnIndex;
      const item = callerTurns[targetIdx];
      if (!item || !sessionId || !authority || callerTurnSpeaking) return;
      setCurrentCallerTurnIndex(targetIdx);
      await speakCallerTurn(item.text, callerTtsVoice, customerLanguage ?? item.languageCode);
    },
    [authority, callerTtsVoice, callerTurnSpeaking, callerTurns, currentCallerTurnIndex, customerLanguage, sessionId, speakCallerTurn],
  );

  return {
    callerTurns,
    currentCallerTurnIndex,
    callerTurnSpeaking,
    callerTurnError,
    selectCallerTurn,
    playCallerTurn,
    speakCallerTurn,
  };
}
