import { PeerPlaybackResampler } from "../pcm";
import { PeerJitterBuffer, type PlaybackBufferEvent } from "../playbackBuffer";

declare const sampleRate: number;
declare function registerProcessor(
  name: string,
  processorCtor: new () => AudioWorkletProcessor,
): void;
declare class AudioWorkletProcessor {
  readonly port: MessagePort;
}

class PilotPlaybackProcessor extends AudioWorkletProcessor {
  // The wire stays at 16 kHz; incoming peer frames are resampled to this
  // device's actual output rate before they enter the jitter buffer, which
  // is sized in that same device rate.
  private readonly resampler = new PeerPlaybackResampler(sampleRate);
  private readonly buffer = new PeerJitterBuffer(sampleRate, (event: PlaybackBufferEvent) => {
    this.port.postMessage(event);
  });

  constructor() {
    super();
    this.port.onmessage = (event: MessageEvent<unknown>) => {
      const value = event.data;
      if (typeof value !== "object" || value === null || !("type" in value)) return;
      if (value.type === "playback.clear") {
        this.resampler.reset();
        this.buffer.clear();
        return;
      }
      if (
        value.type === "playback.frame" &&
        "samples" in value &&
        value.samples instanceof Float32Array
      ) {
        this.buffer.push(this.resampler.push(value.samples));
      }
    };
  }

  process(_inputs: Float32Array[][], outputs: Float32Array[][]): boolean {
    const output = outputs[0]?.[0];
    if (!output) return true;
    output.set(this.buffer.render(output.length));
    return true;
  }
}

registerProcessor("pilot-playback-v1", PilotPlaybackProcessor);
