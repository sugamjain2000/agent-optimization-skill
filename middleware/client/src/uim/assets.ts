/** The loader and upstream observer use the same URLs. */
export const UIM_MODULE_SCRIPTS = {
  // Companion v1.1's Markdown bootstrap hides coaching; retain the tested pair.
  pinned: [
    'https://www.gstatic.com/agent-assist-ui-modules/v1.17/common.js',
    'https://www.gstatic.com/agent-assist-ui-modules/v1.0/companion_agent.js',
  ],
  staging: [
    'https://www.gstatic.com/agent-assist-ui-modules/staging/common.js',
    'https://www.gstatic.com/agent-assist-ui-modules/staging/companion_agent.js',
  ],
} as const;

export interface UimAssetIdentity { url: string; sha256: string }

/** Report replacements and removed URLs, including a changed version pair. */
export function changedUimAssets(
  observed: readonly UimAssetIdentity[], baseline: readonly UimAssetIdentity[],
): string[] {
  const current = new Map(observed.map(asset => [asset.url, asset.sha256]));
  const previous = new Map(baseline.map(asset => [asset.url, asset.sha256]));
  return [...new Set([...current.keys(), ...previous.keys()])]
    .filter(url => current.get(url) !== previous.get(url));
}
