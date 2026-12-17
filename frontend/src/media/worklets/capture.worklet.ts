import { StreamingPcm16Encoder } from "../pcm";

declare const sampleRate: number;
declare function registerProcessor(
  name: string,
  processorCtor: new () => AudioWorkletProcessor,
): void;
declare class AudioWorkletProcessor {
  readonly port: MessagePort;
}

class PilotCaptureProcessor extends AudioWorkletProcessor {
  private readonly encoder = new StreamingPcm16Encoder(sampleRate);
  private muted = true;

  constructor() {
    super();
    this.port.onmessage = (event: MessageEvent<unknown>) => {
      const value = event.data;
      if (
        typeof value === "object" &&
        value !== null &&
        "type" in value &&
        value.type === "capture.muted" &&
        "muted" in value &&
        typeof value.muted === "boolean"
      ) {
        this.muted = value.muted;
        if (this.muted) this.encoder.reset();
      }
    };
  }

  process(inputs: Float32Array[][]): boolean {
    const channel = inputs[0]?.[0];
    if (this.muted || !channel || channel.length === 0) return true;
    for (const frame of this.encoder.push(channel)) {
      this.port.postMessage({ frame, type: "pcm.frame" }, [frame]);
    }
    return true;
  }
}

registerProcessor("pilot-capture-v1", PilotCaptureProcessor);
