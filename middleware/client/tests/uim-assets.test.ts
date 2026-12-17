import {describe, expect, it} from 'vitest';
import {changedUimAssets, UIM_MODULE_SCRIPTS} from '../src/uim/assets.js';

describe('reviewed UIM asset identities', () => {
  const baseline = UIM_MODULE_SCRIPTS.pinned.map((url, index) => ({url, sha256: `hash-${index}`}));

  it('accepts the loaded version pair regardless of observation order', () => {
    expect(changedUimAssets([...baseline].reverse(), baseline)).toEqual([]);
  });

  it('reports changed bytes at the same URL', () => {
    const changed = baseline.map(asset => ({...asset}));
    changed[1]!.sha256 = 'changed';
    expect(changedUimAssets(changed, baseline)).toEqual([baseline[1]!.url]);
  });

  it('reports version replacement and removed assets', () => {
    const replacement = {url: 'https://www.gstatic.com/agent-assist-ui-modules/v1.1/companion_agent.js', sha256: 'new'};
    expect(changedUimAssets([baseline[0]!, replacement], baseline)).toEqual([replacement.url, baseline[1]!.url]);
    expect(changedUimAssets([baseline[0]!], baseline)).toEqual([baseline[1]!.url]);
    expect(changedUimAssets(baseline, [])).toEqual(baseline.map(asset => asset.url));
  });
});
