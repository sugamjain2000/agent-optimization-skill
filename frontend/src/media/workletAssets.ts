import captureWorkletUrl from "./worklets/capture.worklet.ts?worker&url";
import playbackWorkletUrl from "./worklets/playback.worklet.ts?worker&url";

export const CAPTURE_WORKLET_SOURCE = `
const PCM_HEADER = 1;
const PCM_SAMPLE_RATE = 16000;
const PCM_SAMPLES_PER_FRAME = 320;
const PCM_FRAME_BYTES = 641;
function toPcm16(value) {
  const clamped = Math.max(-1, Math.min(1, value));
  return clamped < 0 ? Math.round(clamped * 32768) : Math.round(clamped * 32767);
}
function encodePcmFrame(samples) {
  const frame = new ArrayBuffer(PCM_FRAME_BYTES);
  const bytes = new Uint8Array(frame);
  const view = new DataView(frame);
  bytes[0] = PCM_HEADER;
  for (let index = 0; index < samples.length; index += 1) {
    view.setInt16(1 + index * 2, toPcm16(samples[index] ?? 0), true);
  }
  return frame;
}
class StreamingPcm16Encoder {
  constructor(sourceSampleRate, targetSampleRate = PCM_SAMPLE_RATE) {
    this.sourceStep = sourceSampleRate / targetSampleRate;
    this.source = [];
    this.sourceOffset = 0;
    this.nextSourcePosition = 0;
    this.frameSamples = [];
  }
  push(chunk) {
    if (chunk.length === 0) return [];
    for (const value of chunk) this.source.push(value);
    const frames = [];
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
  reset() {
    this.source = [];
    this.sourceOffset = 0;
    this.nextSourcePosition = 0;
    this.frameSamples = [];
  }
}
class PilotCaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.encoder = new StreamingPcm16Encoder(sampleRate);
    this.muted = true;
    this.port.onmessage = (event) => {
      const value = event.data;
      if (value && typeof value === "object" && value.type === "capture.muted" && typeof value.muted === "boolean") {
        this.muted = value.muted;
        if (this.muted) this.encoder.reset();
      }
    };
  }
  process(inputs) {
    const channel = inputs[0]?.[0];
    if (this.muted || !channel || channel.length === 0) return true;
    for (const frame of this.encoder.push(channel)) {
      this.port.postMessage({ frame, type: "pcm.frame" }, [frame]);
    }
    return true;
  }
}
registerProcessor("pilot-capture-v1", PilotCaptureProcessor);
`;

export const PLAYBACK_WORKLET_SOURCE = `
const PCM_SAMPLE_RATE = 16000;
const TARGET_BUFFER_MS = 120;
const MAX_BUFFER_MS = 500;
class PeerPlaybackResampler {
  constructor(targetSampleRate, sourceSampleRate = PCM_SAMPLE_RATE) {
    this.sourceStep = sourceSampleRate / targetSampleRate;
    this.source = [];
    this.sourceOffset = 0;
    this.nextSourcePosition = 0;
  }
  push(chunk) {
    if (chunk.length === 0) return new Float32Array(0);
    for (const value of chunk) this.source.push(value);
    const sourceEnd = this.sourceOffset + this.source.length;
    const output = [];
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
  reset() {
    this.source = [];
    this.sourceOffset = 0;
    this.nextSourcePosition = 0;
  }
}
class PeerJitterBuffer {
  constructor(rate, emit) {
    this.sampleRate = rate;
    this.targetSamples = (rate * TARGET_BUFFER_MS) / 1000;
    this.maxSamples = (rate * MAX_BUFFER_MS) / 1000;
    this.emit = emit;
    this.frames = [];
    this.sampleCount = 0;
    this.playing = false;
  }
  get bufferedMilliseconds() {
    return Math.round((this.sampleCount / this.sampleRate) * 1000);
  }
  push(samples) {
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
        shedMilliseconds: Math.round((shedSamples / this.sampleRate) * 1000),
        type: "playback.shed",
      });
    }
  }
  render(length) {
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
  clear() {
    this.frames = [];
    this.sampleCount = 0;
    this.playing = false;
  }
}
class PilotPlaybackProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.resampler = new PeerPlaybackResampler(sampleRate);
    this.buffer = new PeerJitterBuffer(sampleRate, (event) => this.port.postMessage(event));
    this.port.onmessage = (event) => {
      const value = event.data;
      if (!value || typeof value !== "object") return;
      if (value.type === "playback.clear") {
        this.resampler.reset();
        this.buffer.clear();
        return;
      }
      if (value.type === "playback.frame" && value.samples instanceof Float32Array) {
        this.buffer.push(this.resampler.push(value.samples));
      }
    };
  }
  process(_inputs, outputs) {
    const output = outputs[0]?.[0];
    if (!output) return true;
    output.set(this.buffer.render(output.length));
    return true;
  }
}
registerProcessor("pilot-playback-v1", PilotPlaybackProcessor);
`;

export async function addWorkletModule(
  audioWorklet: { addModule(url: string): Promise<void> },
  source: string,
  fallbackUrl: string,
): Promise<void> {
  if (typeof URL !== "undefined" && typeof URL.createObjectURL === "function") {
    const blob = new Blob([source], { type: "application/javascript" });
    const blobUrl = URL.createObjectURL(blob);
    try {
      await audioWorklet.addModule(blobUrl);
      return;
    } finally {
      if (typeof URL.revokeObjectURL === "function") {
        URL.revokeObjectURL(blobUrl);
      }
    }
  }
  await audioWorklet.addModule(fallbackUrl);
}

export { captureWorkletUrl, playbackWorkletUrl };
