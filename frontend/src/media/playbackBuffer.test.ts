import { describe, expect, it, vi } from "vitest";

import { PeerJitterBuffer } from "./playbackBuffer";

const frame = (length = 320) => Float32Array.from({ length }, () => 0.25);

describe("PeerJitterBuffer", () => {
  it("starts inside the 100-150 ms target and re-buffers after underrun", () => {
    const events = vi.fn();
    const buffer = new PeerJitterBuffer(16_000, events);

    for (let index = 0; index < 5; index += 1) buffer.push(frame());
    expect(buffer.render(128)).toEqual(new Float32Array(128));
    buffer.push(frame());
    expect([...buffer.render(128)]).toEqual(Array.from({ length: 128 }, () => 0.25));
    expect(events).toHaveBeenCalledWith({ bufferMs: 120, type: "playback.start" });

    for (let index = 0; index < 20; index += 1) buffer.render(128);
    expect(events).toHaveBeenCalledWith({ type: "playback.underrun" });
    expect(buffer.playing).toBe(false);
  });

  it("caps live audio at 500 ms by shedding the oldest complete frames", () => {
    const events = vi.fn();
    const buffer = new PeerJitterBuffer(16_000, events);

    for (let index = 0; index < 26; index += 1) buffer.push(frame());

    expect(buffer.bufferedMilliseconds).toBe(500);
    expect(events).toHaveBeenCalledWith({ shedMilliseconds: 20, type: "playback.shed" });
  });

  it("clears all queued audio on teardown", () => {
    const buffer = new PeerJitterBuffer(16_000, () => undefined);
    for (let index = 0; index < 6; index += 1) buffer.push(frame());

    buffer.clear();

    expect(buffer.bufferedMilliseconds).toBe(0);
    expect(buffer.playing).toBe(false);
  });

  it("sizes its 120 ms start target and 500 ms cap in the sample rate it actually stores", () => {
    // After device-rate resampling, the buffer holds 48 kHz samples, not the
    // 16 kHz wire rate. Duration math must scale with the storage rate.
    const events = vi.fn();
    const buffer = new PeerJitterBuffer(48_000, events);

    // 120 ms of 48 kHz audio: 5,760 samples, delivered as 18 frames of 320.
    for (let index = 0; index < 17; index += 1) buffer.push(frame());
    expect(buffer.render(128)).toEqual(new Float32Array(128));
    buffer.push(frame());
    expect(buffer.bufferedMilliseconds).toBe(120);
    expect([...buffer.render(128)].every((value) => value === 0.25)).toBe(true);
    expect(events).toHaveBeenCalledWith({ bufferMs: 120, type: "playback.start" });

    // 500 ms of 48 kHz audio is 24,000 samples; one more 320-sample frame sheds.
    const shedBuffer = new PeerJitterBuffer(48_000, events);
    for (let index = 0; index < 76; index += 1) shedBuffer.push(frame());
    expect(shedBuffer.bufferedMilliseconds).toBe(500);
    shedBuffer.push(frame());
    expect(shedBuffer.bufferedMilliseconds).toBe(500);
  });
});
