import { describe, expect, it, vi } from "vitest";

import {
  disposePreparedVoiceMedia,
  retainPreparedVoiceMedia,
  takePreparedVoiceMedia,
} from "./preparedMedia";
import type { VoiceResourcePort } from "./VoiceMediaResources";

describe("preparedMedia", () => {
  it("retains, takes, and disposes voice media resources", async () => {
    const fakeClose = vi.fn().mockResolvedValue(undefined);
    const mockResources = {
      close: fakeClose,
      muted: false,
    } as unknown as VoiceResourcePort;

    await retainPreparedVoiceMedia("call-123", "caller", mockResources);

    const taken = takePreparedVoiceMedia("call-123", "caller");
    expect(taken).toBe(mockResources);

    const empty = takePreparedVoiceMedia("call-123", "caller");
    expect(empty).toBeNull();

    await retainPreparedVoiceMedia("call-456", "agent", mockResources);
    await disposePreparedVoiceMedia("call-456", "agent");
    expect(fakeClose).toHaveBeenCalled();
  });
});
