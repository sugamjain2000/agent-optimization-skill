export const uimHostStyles = `
[data-companion-uim-host] { height: 100%; min-height: 0; min-width: 0; overflow: auto; }
[data-companion-uim-host] agent-assist-companion-agent {
  display: block;
  height: 100%;
  min-width: 0;
  font-family: "Google Sans Text", "Google Sans", Roboto, Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Arial, sans-serif;
  --mat-sys-plain-font-family: "Google Sans Text", "Google Sans", Roboto, Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Arial, sans-serif;
  --mat-sys-brand-font-family: "Google Sans", "Google Sans Text", Roboto, Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Arial, sans-serif;
}
[data-companion-uim-host][data-hide-guidance-subtitle] .suggestion-subtitle { display: none; }
/* Google's v1 module uses light DOM with Angular attribute-scoped styles.
 * The cockpit already supplies the outer gutter. Remove the module's second
 * gutter so its top card and bottom Companion panel align with sibling panels.
 * Keep native card surfaces, inner spacing, and the resize handle unchanged.
 */
[data-companion-uim-host] agent-assist-companion-agent .companion-agent-container {
  background-color: var(--companion-uim-background, transparent);
  padding: 0;
  font-family: "Google Sans Text", "Google Sans", Roboto, Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Arial, sans-serif;
}

/* Native source cards have a fixed flex basis and a non-wrapping row. Keep
 * all provider citations accessible without making them the cockpit's
 * intrinsic minimum width. These overrides change layout only.
 */
[data-companion-uim-host] companion-agent-grounding.chat-mode .sources-section .sources-list {
  flex-wrap: wrap;
}

[data-companion-uim-host] companion-agent-grounding.chat-mode .sources-section .sources-list .source-card {
  flex-grow: 1;
  flex-shrink: 1;
  min-width: 0;
  max-width: 100%;
}
/* Hover-only parameter controls otherwise disappear from the tab order.
 * Preserve Google's controls and styling when keyboard focus enters the card.
 */
[data-companion-uim-host] companion-agent-tool:focus-within companion-agent-entity .parameter-actions .action-btn[data-test-id] {
  visibility: visible;
  opacity: 1;
}
/* Google's Run recipe overrides Material's disabled colors. Reuse the native
 * theme's neutral surfaces for application-owned submission, in either theme.
 */
[data-companion-uim-host] companion-agent-tool .tool-item .item-status-section .run-button[data-test-id][aria-busy="true"]:disabled {
  background-color: var(--mat-sys-surface-container-high);
  color: var(--mat-sys-on-surface-variant);
  cursor: progress;
}
/* Conceal only the temporary native Settings navigation, preserving layout. */
[data-companion-uim-host][data-uim-theme-syncing] agent-assist-companion-agent,
body:has([data-companion-uim-host][data-uim-theme-syncing]) .settings-dropdown-panel {
  visibility: hidden;
}
/* Ensure native workflow cards and suggested workflow launchers wrap cleanly in narrow dock panes. */
[data-companion-uim-host] companion-agent-active-workflow,
[data-companion-uim-host] companion-agent-suggested-workflows {
  display: block;
  min-width: 0;
  max-width: 100%;
}
/* Collapsed "Your assistant": the next-best-action card takes the height and the
 * assistant keeps only its header and resize handle, which open it again.
 */
[data-companion-uim-host][data-assistant-collapsed] agent-assist-companion-agent .next-best-action-wrapper {
  flex: 1 1 auto !important;
}
[data-companion-uim-host][data-assistant-collapsed] agent-assist-companion-agent .reactive-container-wrapper {
  flex: 0 0 auto !important;
  min-height: 0 !important;
}
[data-companion-uim-host][data-assistant-collapsed] agent-assist-companion-agent .reactive-content {
  display: none !important;
}
`;
