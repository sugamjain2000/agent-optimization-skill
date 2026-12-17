import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { GuidedDemoScript } from "../../../demo-mode/recordingScript";
import type { PresentationTrack } from "./types";
import { presentationFrame } from "./playback";

interface Position { script: GuidedDemoScript; track: PresentationTrack; beatIndex: number; elapsedMs: number; playing: boolean; generation: number }

/**
 * One Next, one beat. There is no timed play-through: a moving beat is left to
 * finish, a beat stopped part-way (tab hidden, options opened) finishes, and
 * only a completed beat (or the start) moves on to the next one.
 */
function nextStep({ beatIndex, elapsedMs, playing }: Position, track: PresentationTrack): "wait" | "finish" | "advance" | "end" {
  const beat = track.beats[beatIndex];
  const partWay = !!beat && elapsedMs < beat.durationMs;
  if (partWay) return playing ? "wait" : "finish";
  return beatIndex + 1 < track.beats.length ? "advance" : "end";
}

/** One cancellable local timer. Pauses consume no wall time and never catch up. */
export function usePresentationPlayback(script: GuidedDemoScript, track: PresentationTrack) {
  const [position, setPosition] = useState<Position>({ script, track, beatIndex: -1, elapsedMs: 0, playing: false, generation: 0 });
  if (position.script !== script || position.track !== track) setPosition({ script, track, beatIndex: -1, elapsedMs: 0, playing: false, generation: position.generation + 1 });
  const [ready, setReady] = useState(true);
  const positionRef = useRef(position);
  useLayoutEffect(() => { positionRef.current = position; }, [position]);
  const clock = useRef({ last: 0, timer: undefined as ReturnType<typeof setTimeout> | undefined });
  const cancel = useCallback(() => { clearTimeout(clock.current.timer); clock.current.timer = undefined; }, []);
  const pause = useCallback(() => { cancel(); setPosition(value => ({ ...value, playing: false })); }, [cancel]);
  const seek = useCallback((beatIndex: number, elapsedMs = 0, playing = false) => {
    cancel();
    setPosition(value => ({ ...value, beatIndex: Math.max(-1, Math.min(track.beats.length - 1, beatIndex)), elapsedMs: Math.max(0, Math.min(track.beats[beatIndex]?.durationMs ?? 0, elapsedMs)), playing, generation: value.generation + 1 }));
  }, [cancel, track]);
  const next = useCallback(() => {
    const current = positionRef.current;
    const step = nextStep(current, track);
    if (step === "finish") setPosition(value => ({ ...value, playing: true }));
    else if (step === "advance") seek(current.beatIndex + 1, 0, true);
  }, [seek, track]);
  const back = useCallback(() => seek(positionRef.current.beatIndex - 1), [seek]);
  const restart = useCallback(() => seek(-1), [seek]);
  useEffect(() => {
    const onVisibility = () => { if (document.hidden) pause(); };
    document.addEventListener("visibilitychange", onVisibility);
    return () => document.removeEventListener("visibilitychange", onVisibility);
  }, [pause]);
  const hasStarted = position.beatIndex >= 0;
  useEffect(() => {
    if (!position.playing || !ready || !hasStarted) return;
    const generation = position.generation;
    clock.current.last = performance.now();
    const tick = () => {
      const current = positionRef.current;
      if (!current.playing || current.generation !== generation || document.hidden) return;
      const now = performance.now();
      // A stalled foreground callback is an interruption, not permission to burst.
      const delta = Math.min(100, Math.max(0, now - clock.current.last));
      clock.current.last = now;
      setPosition(value => {
        if (!value.playing || value.generation !== generation) return value;
        const beat = track.beats[value.beatIndex];
        if (!beat) return value;
        const duration = beat.durationMs;
        // Land on every authored cue, even when a short timing or delayed
        // callback would otherwise skip the visible draft/send phase.
        const nextCue = beat.cues.find(cue => cue.atMs > value.elapsedMs)?.atMs ?? duration;
        const elapsedMs = Math.min(duration, nextCue, value.elapsedMs + delta);
        if (value.elapsedMs >= duration) return { ...value, playing: false };
        return { ...value, elapsedMs };
      });
      clock.current.timer = setTimeout(tick, 40);
    };
    clock.current.timer = setTimeout(tick, 40);
    return cancel;
  }, [position.playing, position.generation, hasStarted, ready, track, cancel]);
  const effectiveAtMs = track.beats[position.beatIndex]?.cues.filter(cue => cue.atMs <= position.elapsedMs).at(-1)?.atMs ?? -1;
  const frame = useMemo(() => presentationFrame(script, track, position.beatIndex, effectiveAtMs), [script, track, position.beatIndex, effectiveAtMs]);
  const step = nextStep(position, track);
  // Next is available exactly when it would act: not while a beat moves, not after the last one.
  return { ...frame, beatIndex: position.beatIndex, elapsedMs: position.elapsedMs, playing: position.playing, animating: step === "wait", ended: step === "end", generation: position.generation, ready, setReady, total: track.beats.length, pause, next, back, restart, seek };
}
export type PresentationPlayback = ReturnType<typeof usePresentationPlayback>;
