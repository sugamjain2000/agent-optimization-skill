// @vitest-environment node
import { readFileSync } from 'node:fs';
import { describe, expect, it, vi } from 'vitest';
import { companionStateReducer, createInitialState, validateRecording } from '@gecx/companion-kit/replay';
import { companionStateReducer as liveReducer } from '../../../middleware/client/src/core/reducer.js';

const golden = JSON.parse(readFileSync(new URL('../../../demo-build/demo-example/03-build/companion-replay/recordings/declined-card.json', import.meta.url), 'utf8'));

describe('canonical replay without a live client', () => {
  it('replays the unchanged golden with the same canonical state as the live consumer', () => {
    const recording = validateRecording(golden);
    let replay = createInitialState(recording.events[0]!.conversationId);
    let live = createInitialState(replay.conversationId);
    for (const event of recording.events) {
      replay = companionStateReducer(replay, event);
      live = liveReducer(live, event);
      expect(replay).toEqual(live);
    }
    expect(replay.guidances).toHaveLength(4);
    expect(replay.pendingGates).toEqual({});
    expect(replay.summary).not.toBeNull();
    expect(replay.toolExecutions.some(tool => tool.state === 'COMPLETED')).toBe(true);
  });

  it('does not need the clock or randomness to reconstruct a recording', () => {
    const now = vi.spyOn(Date, 'now').mockImplementation(() => { throw new Error('clock used'); });
    const random = vi.spyOn(Math, 'random').mockImplementation(() => { throw new Error('random used'); });
    try {
      const recording = validateRecording(golden);
      const fold = () => recording.events.reduce(companionStateReducer, createInitialState(recording.events[0]!.conversationId));
      expect(fold()).toEqual(fold());
    } finally { now.mockRestore(); random.mockRestore(); }
  });
});
