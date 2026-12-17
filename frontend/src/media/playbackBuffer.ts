const TARGET_BUFFER_MS = 120;
const MAX_BUFFER_MS = 500;

export type PlaybackBufferEvent =
  | { bufferMs: number; type: "playback.start" }
  | { type: "playback.underrun" }
  | { shedMilliseconds: number; type: "playback.shed" };

interface QueuedFrame {
  offset: number;
  samples: Float32Array;
}

export class PeerJitterBuffer {
  private readonly emit: (event: PlaybackBufferEvent) => void;
  /** The rate samples are actually stored at (after any resampling), not
   * necessarily the 16 kHz wire rate. Duration math must use this. */
  private readonly sampleRate: number;
  private readonly targetSamples: number;
  private readonly maxSamples: number;
  private frames: QueuedFrame[] = [];
  private sampleCount = 0;
  playing = false;

  constructor(sampleRate: number, emit: (event: PlaybackBufferEvent) => void) {
    this.sampleRate = sampleRate;
    this.targetSamples = (sampleRate * TARGET_BUFFER_MS) / 1_000;
    this.maxSamples = (sampleRate * MAX_BUFFER_MS) / 1_000;
    this.emit = emit;
  }

  get bufferedMilliseconds(): number {
    return Math.round((this.sampleCount / this.sampleRate) * 1_000);
  }

  push(samples: Float32Array): void {
    if (samples.length === 0) return;
    this.frames.push({ offset: 0, samples });
    this.sampleCount += samples.length;
    let shedSamples = 0;
    while (this.sampleCount > this.maxSamples && this.frames.length > 0) {
      const oldest = this.frames.shift();
      if (!oldest) break;
      const remaining = oldest.samples.length - oldest.offset;
      this.sampleCount -= remaining;
      shedSamples += remaining;
    }
    if (shedSamples > 0) {
      this.emit({
        shedMilliseconds: Math.round((shedSamples / this.sampleRate) * 1_000),
        type: "playback.shed",
      });
    }
  }

  render(length: number): Float32Array {
    const output = new Float32Array(length);
    if (!this.playing && this.sampleCount >= this.targetSamples) {
      this.playing = true;
      this.emit({ bufferMs: this.bufferedMilliseconds, type: "playback.start" });
    }
    if (!this.playing) return output;
    if (this.sampleCount < length) {
      this.playing = false;
      this.emit({ type: "playback.underrun" });
      return output;
    }

    let outputOffset = 0;
    while (outputOffset < length) {
      const frame = this.frames[0];
      if (!frame) break;
      const available = frame.samples.length - frame.offset;
      const count = Math.min(available, length - outputOffset);
      output.set(frame.samples.subarray(frame.offset, frame.offset + count), outputOffset);
      frame.offset += count;
      outputOffset += count;
      this.sampleCount -= count;
      if (frame.offset === frame.samples.length) this.frames.shift();
    }
    return output;
  }

  clear(): void {
    this.frames = [];
    this.sampleCount = 0;
    this.playing = false;
  }
}

