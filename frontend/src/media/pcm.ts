export const MEDIA_PROTOCOL_VERSION = "media_protocol_v1" as const;
export const PCM_HEADER = 0x01;
export const PCM_SAMPLE_RATE = 16_000;

const PCM_SAMPLES_PER_FRAME = 320;
const PCM_PAYLOAD_BYTES = PCM_SAMPLES_PER_FRAME * Int16Array.BYTES_PER_ELEMENT;
export const PCM_FRAME_BYTES = PCM_PAYLOAD_BYTES + 1;

function toPcm16(value: number): number {
  const clamped = Math.max(-1, Math.min(1, value));
  return clamped < 0 ? Math.round(clamped * 0x8000) : Math.round(clamped * 0x7fff);
}

export function encodePcmFrame(samples: ArrayLike<number>): ArrayBuffer {
  if (samples.length !== PCM_SAMPLES_PER_FRAME) {
    throw new Error("Direct-human PCM frames must contain exactly 320 samples.");
  }
  const frame = new ArrayBuffer(PCM_FRAME_BYTES);
  const bytes = new Uint8Array(frame);
  const view = new DataView(frame);
  bytes[0] = PCM_HEADER;
  for (let index = 0; index < samples.length; index += 1) {
    view.setInt16(1 + index * 2, toPcm16(samples[index] ?? 0), true);
  }
  return frame;
}

export function decodePeerPcmFrame(value: ArrayBuffer): Int16Array {
  const bytes = new Uint8Array(value);
  if (
    bytes[0] !== PCM_HEADER ||
    bytes.byteLength < 321 ||
    bytes.byteLength > 3_201 ||
    (bytes.byteLength - 1) % 2 !== 0
  ) {
    throw new Error("Peer frame is not valid direct-human PCM.");
  }
  const samples = new Int16Array((bytes.byteLength - 1) / 2);
  const view = new DataView(value);
  for (let index = 0; index < samples.length; index += 1) {
    samples[index] = view.getInt16(1 + index * 2, true);
  }
  return samples;
}

/**
 * Continuous linear resampler. Source phase is retained across worklet chunks,
 * so an arbitrary 44.1/48 kHz callback boundary cannot duplicate or skip time.
 */
export class StreamingPcm16Encoder {
  readonly sourceSampleRate: number;
  readonly targetSampleRate: number;
  private readonly sourceStep: number;
  private source: number[] = [];
  private sourceOffset = 0;
  private nextSourcePosition = 0;
  private frameSamples: number[] = [];

  constructor(sourceSampleRate: number, targetSampleRate = PCM_SAMPLE_RATE) {
    if (!Number.isFinite(sourceSampleRate) || sourceSampleRate <= 0) {
      throw new Error("The browser audio sample rate is invalid.");
    }
    this.sourceSampleRate = sourceSampleRate;
    this.targetSampleRate = targetSampleRate;
    this.sourceStep = sourceSampleRate / targetSampleRate;
  }

  push(chunk: Float32Array): ArrayBuffer[] {
    if (chunk.length === 0) return [];
    for (const value of chunk) this.source.push(value);
    const frames: ArrayBuffer[] = [];
    const sourceEnd = this.sourceOffset + this.source.length;

    while (Math.floor(this.nextSourcePosition) + 1 < sourceEnd) {
      const leftGlobal = Math.floor(this.nextSourcePosition);
      const leftIndex = leftGlobal - this.sourceOffset;
      const fraction = this.nextSourcePosition - leftGlobal;
      const left = this.source[leftIndex] ?? 0;
      const right = this.source[leftIndex + 1] ?? left;
      this.frameSamples.push(left + (right - left) * fraction);
      this.nextSourcePosition += this.sourceStep;

      if (this.frameSamples.length === PCM_SAMPLES_PER_FRAME) {
        frames.push(encodePcmFrame(this.frameSamples));
        this.frameSamples = [];
      }
    }

    const nextFloor = Math.floor(this.nextSourcePosition);
    const discard = Math.max(0, nextFloor - this.sourceOffset);
    if (discard > 0) {
      this.source.splice(0, discard);
      this.sourceOffset += discard;
    }
    return frames;
  }

  reset(): void {
    this.source = [];
    this.sourceOffset = 0;
    this.nextSourcePosition = 0;
    this.frameSamples = [];
  }
}

/**
 * Continuous linear resampler for peer playback: 16 kHz wire samples in,
 * device-rate samples out. Source phase is retained across worklet chunks
 * (mirroring StreamingPcm16Encoder's approach in the opposite direction), so
 * an arbitrary device callback boundary cannot duplicate or skip time.
 */
export class PeerPlaybackResampler {
  readonly sourceSampleRate: number;
  readonly targetSampleRate: number;
  private readonly sourceStep: number;
  private source: number[] = [];
  private sourceOffset = 0;
  private nextSourcePosition = 0;

  constructor(targetSampleRate: number, sourceSampleRate = PCM_SAMPLE_RATE) {
    if (!Number.isFinite(targetSampleRate) || targetSampleRate <= 0) {
      throw new Error("The playback device sample rate is invalid.");
    }
    this.sourceSampleRate = sourceSampleRate;
    this.targetSampleRate = targetSampleRate;
    this.sourceStep = sourceSampleRate / targetSampleRate;
  }

  push(chunk: Float32Array): Float32Array {
    if (chunk.length === 0) return new Float32Array(0);
    for (const value of chunk) this.source.push(value);
    const sourceEnd = this.sourceOffset + this.source.length;
    const output: number[] = [];

    while (Math.floor(this.nextSourcePosition) + 1 < sourceEnd) {
      const leftGlobal = Math.floor(this.nextSourcePosition);
      const leftIndex = leftGlobal - this.sourceOffset;
      const fraction = this.nextSourcePosition - leftGlobal;
      const left = this.source[leftIndex] ?? 0;
      const right = this.source[leftIndex + 1] ?? left;
      output.push(left + (right - left) * fraction);
      this.nextSourcePosition += this.sourceStep;
    }

    const nextFloor = Math.floor(this.nextSourcePosition);
    const discard = Math.max(0, nextFloor - this.sourceOffset);
    if (discard > 0) {
      this.source.splice(0, discard);
      this.sourceOffset += discard;
    }
    return Float32Array.from(output);
  }

  reset(): void {
    this.source = [];
    this.sourceOffset = 0;
    this.nextSourcePosition = 0;
  }
}
