import { describe, expect, it } from "vitest";

import {
  PCM_FRAME_BYTES,
  PCM_SAMPLE_RATE,
  PeerPlaybackResampler,
  StreamingPcm16Encoder,
  decodePeerPcmFrame,
} from "./pcm";

function ramp(length: number): Float32Array {
  return Float32Array.from({ length }, (_, index) =>
    Math.sin((index / length) * Math.PI * 4),
  );
}

describe("StreamingPcm16Encoder", () => {
  it.each([44_100, 48_000])(
    "continuously converts split %i Hz input into exact 20 ms 16 kHz frames",
    (sampleRate) => {
      const input = ramp(Math.ceil(sampleRate * 0.06) + 2);
      const split = Math.floor(input.length * 0.41);
      const encoder = new StreamingPcm16Encoder(sampleRate);

      const frames = [
        ...encoder.push(input.subarray(0, split)),
        ...encoder.push(input.subarray(split)),
      ];

      expect(frames).toHaveLength(3);
      expect(frames.every((frame) => frame.byteLength === PCM_FRAME_BYTES)).toBe(true);
      expect(frames.every((frame) => new Uint8Array(frame)[0] === 0x01)).toBe(true);
    },
  );

  it("preserves stream phase across arbitrary input chunk boundaries", () => {
    const input = ramp(2_650);
    const whole = new StreamingPcm16Encoder(44_100).push(input);
    const splitEncoder = new StreamingPcm16Encoder(44_100);
    const split = [
      ...splitEncoder.push(input.subarray(0, 137)),
      ...splitEncoder.push(input.subarray(137, 1_003)),
      ...splitEncoder.push(input.subarray(1_003)),
    ];

    expect(split.map((value) => [...new Uint8Array(value)])).toEqual(
      whole.map((value) => [...new Uint8Array(value)]),
    );
  });

  it("clamps Float32 extrema and decodes only direct-human PCM frames", () => {
    const input = new Float32Array(961);
    input.fill(2, 0, 320);
    input.fill(-2, 320, 640);
    const [frame] = new StreamingPcm16Encoder(48_000).push(input);

    expect(frame).toBeDefined();
    const pcm = decodePeerPcmFrame(frame!);
    expect(pcm).toHaveLength(320);
    expect(pcm[0]).toBe(32_767);
    expect(() => decodePeerPcmFrame(Uint8Array.from([0x02, 0, 0]).buffer)).toThrow(
      /direct-human PCM/i,
    );
  });
});

describe("PeerPlaybackResampler", () => {
  it.each([44_100, 48_000])(
    "keeps %i Hz playback output aligned with elapsed 16 kHz input across many frames with no cumulative drift",
    (deviceSampleRate) => {
      const resampler = new PeerPlaybackResampler(deviceSampleRate);
      const frameSamples = 320; // 20 ms of 16 kHz peer audio, matching a wire frame.
      const frameCount = 500; // 10 s of continuous audio delivered as many small frames.
      let total = 0;

      for (let index = 0; index < frameCount; index += 1) {
        total += resampler.push(ramp(frameSamples)).length;
      }

      const elapsedSeconds = (frameCount * frameSamples) / PCM_SAMPLE_RATE;
      const expectedSamples = elapsedSeconds * deviceSampleRate;
      // Interpolation always holds back a fractional final source sample
      // pending its neighbor, a fixed lookahead bounded by the source/target
      // rate ratio. It must not grow with frame count (that would be drift).
      expect(Math.abs(total - expectedSamples)).toBeLessThanOrEqual(4);
    },
  );

  it.each([44_100, 48_000])(
    "does not accumulate drift as more %i Hz frames are processed",
    (deviceSampleRate) => {
      const gapAfter = (frameCount: number): number => {
        const resampler = new PeerPlaybackResampler(deviceSampleRate);
        let total = 0;
        for (let index = 0; index < frameCount; index += 1) {
          total += resampler.push(ramp(320)).length;
        }
        const expected = ((frameCount * 320) / PCM_SAMPLE_RATE) * deviceSampleRate;
        return Math.abs(total - expected);
      };

      // A drifting (non-stateful) resampler would lose a slice of a source
      // sample on every frame boundary, so the gap would scale with frame
      // count. A correctly stateful one keeps the same tiny fixed gap.
      const gapAt500Frames = gapAfter(500);
      const gapAt5000Frames = gapAfter(5_000);
      expect(gapAt5000Frames).toBeLessThanOrEqual(gapAt500Frames + 2);
    },
  );

  it("produces identical output whether 16 kHz input arrives whole or split across arbitrary frame boundaries", () => {
    const input = ramp(2_650);
    const whole = new PeerPlaybackResampler(44_100).push(input);
    const splitResampler = new PeerPlaybackResampler(44_100);
    const streamed = [
      ...splitResampler.push(input.subarray(0, 137)),
      ...splitResampler.push(input.subarray(137, 1_003)),
      ...splitResampler.push(input.subarray(1_003)),
    ];

    expect(streamed).toEqual([...whole]);
  });

  it("clears carried fractional phase and buffered samples on reset", () => {
    const resampler = new PeerPlaybackResampler(48_000);
    resampler.push(ramp(200));

    resampler.reset();
    const afterReset = resampler.push(ramp(200));
    const fresh = new PeerPlaybackResampler(48_000).push(ramp(200));

    expect(afterReset).toEqual(fresh);
  });

  it("rejects an invalid device sample rate", () => {
    expect(() => new PeerPlaybackResampler(0)).toThrow(/sample rate/i);
    expect(() => new PeerPlaybackResampler(Number.NaN)).toThrow(/sample rate/i);
  });
});
