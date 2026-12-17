import { describe, expect, it, vi } from 'vitest';
import type { GuidanceItem } from '../src/core/types.js';

const state = vi.hoisted(() => ({ guidances: [] as GuidanceItem[] }));
vi.mock('../src/react/CompanionContext.js', () => ({ useCompanionContext: () => ({ state }) }));
vi.mock('react', async importOriginal => ({
  ...await importOriginal<typeof import('react')>(),
  useMemo: (compute: () => unknown) => compute(),
}));

import { useCompanionGuidance } from '../src/react/useCompanion.js';

describe('nullable canonical guidance in React selectors', () => {
  it('omits absent wire actions/replies and normalizes nullable confidence for presentation', () => {
    state.guidances = [
      { id: 'missing', title: 'No reply', suggestedReply: null, suggestedAction: null },
      { id: 'reply', title: 'Reply', suggestedReply: { text: 'Hello', confidence: null } },
    ];
    const result = useCompanionGuidance();
    expect(result.activeChecklist).toEqual([]);
    expect(result.suggestedReplies).toEqual([{ text: 'Hello', confidence: undefined }]);
    expect(state.guidances[0]!.suggestedAction).toBeNull();
    expect(state.guidances[1]!.suggestedReply?.confidence).toBeNull();
  });
});
