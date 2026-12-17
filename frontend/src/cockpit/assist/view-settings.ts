export type AssistRenderer = "react" | "uim";

interface AssistViewSettings {
  default: "custom" | "google-ui-modules";
  allow_switch: boolean;
}

export function validateAssistViewSettings(value: unknown): AssistViewSettings {
  if (value === undefined) return { default: "custom", allow_switch: true };
  if (!value || typeof value !== "object" || Array.isArray(value) || Object.prototype.toString.call(value) !== "[object Object]") throw new Error("assist_view must be a TOML table.");
  const fields = value as Record<string, unknown>;
  if (Object.keys(fields).some(key => key !== "default" && key !== "allow_switch")) throw new Error("Unknown assist_view setting.");
  const selected = fields.default === undefined ? "custom" : fields.default;
  const switching = fields.allow_switch === undefined ? true : fields.allow_switch;
  if (selected !== "custom" && selected !== "google-ui-modules") throw new Error('assist_view.default must be "custom" or "google-ui-modules".');
  if (typeof switching !== "boolean") throw new Error("assist_view.allow_switch must be a boolean.");
  return { default: selected, allow_switch: switching };
}

declare const __ASSIST_VIEW_SETTINGS__: AssistViewSettings | undefined;

/** The host build embeds only presentation settings; no live API is needed. */
export function assistViewSettings(): AssistViewSettings {
  return validateAssistViewSettings(typeof __ASSIST_VIEW_SETTINGS__ === "undefined" ? undefined : __ASSIST_VIEW_SETTINGS__);
}

/** Undefined when the bundle carries no embedded table (tests, unbuilt dev). */
export function embeddedAssistViewSettings(): AssistViewSettings | undefined {
  return typeof __ASSIST_VIEW_SETTINGS__ === "undefined" ? undefined : assistViewSettings();
}
