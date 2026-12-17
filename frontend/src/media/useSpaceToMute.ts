import { useEffect, useRef } from "react";

import type { MediaRole } from "./protocol";

/** Where the presenter's one microphone goes: a role, or null for Muted. */
export type KeyRoute = MediaRole | null;

/** What a key does: `mute` is Space's mute-all, `live` makes one role live. */
type MicKeyAction = { type: "mute" } | { type: "live"; role: MediaRole };

/**
 * The microphone's keys, all in this one table. Space mutes all: a tap toggles between Muted and the last live
 * role, and held while muted it talks as that role until released. The arrows follow the switcher's
 * Caller / Muted / Agent layout: ArrowLeft makes the Caller live, ArrowRight the Agent.
 */
const MIC_KEYS: Readonly<Record<string, MicKeyAction>> = {
  " ": { type: "mute" },
  ArrowLeft: { type: "live", role: "caller" },
  ArrowRight: { type: "live", role: "agent" },
};

/** Space down at least this long is a hold, shorter is a tap. A typical tap is about 100 ms. */
export const HOLD_TO_TALK_MS = 275;

interface SpaceToMuteOptions {
  /** The microphone's controls work. While false the keys do nothing, and the last live role is forgotten. */
  enabled: boolean;
  route: KeyRoute;
  /** Moves the microphone, as the switcher does. */
  select: (route: KeyRoute) => void;
  keys?: Readonly<Record<string, MicKeyAction>> | undefined;
  /** The clock taps and holds are measured on. */
  now?: (() => number) | undefined;
}

const NOT_TEXT = new Set(["button", "checkbox", "color", "file", "hidden", "image", "radio", "range", "reset", "submit"]);
const ARROW_ROLES = [
  "radiogroup",
  "radio",
  "slider",
  "spinbutton",
  "listbox",
  "option",
  "combobox",
  "menu",
  "menubar",
  "menuitem",
  "menuitemradio",
  "menuitemcheckbox",
  "tablist",
  "tab",
  "tree",
  "treeitem",
  "grid",
  "scrollbar",
]
  .map((role) => `[role="${role}"]`)
  .join(",");

function editableRegion(element: Element): boolean {
  const region = element.closest("[contenteditable]");
  return region !== null && region.getAttribute("contenteditable") !== "false";
}

/** An editable text field takes Space as a character; read-only and disabled ones do not. */
function typesText(element: Element | null): boolean {
  if (!element) return false;
  if (element instanceof HTMLTextAreaElement) return !element.readOnly && !element.disabled;
  if (element instanceof HTMLInputElement) return !NOT_TEXT.has(element.type) && !element.readOnly && !element.disabled;
  return editableRegion(element) && element.closest('[aria-readonly="true"],[aria-disabled="true"]') === null;
}

/** Text fields (read-only too, for the caret), selects, radio groups, sliders and other composite widgets move with the arrows. */
function usesArrows(element: Element | null): boolean {
  if (!element) return false;
  if (element instanceof HTMLTextAreaElement || element instanceof HTMLSelectElement) return true;
  if (element instanceof HTMLInputElement) return element.type === "radio" || element.type === "range" || !NOT_TEXT.has(element.type);
  return editableRegion(element) || element.closest(ARROW_ROLES) !== null;
}

function focusedElement(event: KeyboardEvent): Element | null {
  const first = event.composedPath()[0] ?? event.target;
  return first instanceof Element ? first : null;
}

const defaultNow = () => performance.now();

/**
 * Keyboard control of one in-app microphone (`MIC_KEYS`), for the Agent Desktop's 2-Mic Voice.
 * The keys do nothing until a role has been live once, chosen by hand; after that Space toggles between Muted and
 * that role and never changes who it is, while the arrows do. Space types in an editable text field, the arrows
 * stay with elements that use them, key repeat is ignored, and a handled key's default (scrolling, pressing the
 * focused button) is prevented. Losing window focus mid-hold ends the hold.
 */
export function useSpaceToMute({ enabled, route, select, keys = MIC_KEYS, now = defaultNow }: SpaceToMuteOptions): void {
  const latest = useRef({ enabled, route, select, keys, now });
  latest.current = { enabled, route, select, keys, now };
  const lastLive = useRef<MediaRole | null>(null);
  if (!enabled) lastLive.current = null;
  else if (route !== null) lastLive.current = route;
  const hold = useRef<{ key: string; at: number; fromMuted: boolean } | null>(null);

  useEffect(() => {
    let listeningKeyUp = false;
    const stopKeyUp = () => {
      if (!listeningKeyUp) return;
      listeningKeyUp = false;
      window.removeEventListener("keyup", up);
    };
    const up = (event: KeyboardEvent) => {
      const held = hold.current;
      if (!held || event.key !== held.key) return;
      event.preventDefault();
      hold.current = null;
      stopKeyUp();
      if (held.fromMuted && latest.current.now() - held.at >= HOLD_TO_TALK_MS) latest.current.select(null);
    };
    const blur = () => {
      const held = hold.current;
      hold.current = null;
      stopKeyUp();
      if (held?.fromMuted) latest.current.select(null);
    };
    const down = (event: KeyboardEvent) => {
      const { enabled: on, route: current, select: choose, keys: map, now: clock } = latest.current;
      const action = map[event.key];
      const last = lastLive.current;
      if (!action || !on || last === null) return;
      if (event.defaultPrevented || event.isComposing || event.ctrlKey || event.metaKey || event.altKey) return;
      const target = focusedElement(event);
      if (action.type === "mute" ? typesText(target) : usesArrows(target)) return;
      event.preventDefault();
      if (event.repeat) return;
      if (action.type === "live") {
        if (current !== action.role) choose(action.role);
        return;
      }
      hold.current = { key: event.key, at: clock(), fromMuted: current === null };
      if (!listeningKeyUp) {
        listeningKeyUp = true;
        window.addEventListener("keyup", up);
      }
      choose(current === null ? last : null);
    };
    window.addEventListener("keydown", down);
    window.addEventListener("blur", blur);
    return () => {
      stopKeyUp();
      window.removeEventListener("keydown", down);
      window.removeEventListener("blur", blur);
    };
  }, []);
}
